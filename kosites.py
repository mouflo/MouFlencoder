"""Recherche de sous-titres coréens en ligne pour le module « Coréen » (02/12/2026).
Sites avec API (OpenSubtitles, SubDL, SubSource) : recherche par numéro IMDb (lu dans le .nfo du film), téléchargement des meilleurs
candidats, puis chaque fichier passe dans l'analyse habituelle (synchro + contenu) ; rien n'est intégré sans clic.
Sites sans API (sites coréens) : liens directs vers leur page de résultats, avec le titre coréen trouvé sur Wikidata et un mode d'emploi."""
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import core

UA = "MouFlencoder v1.0"
EXT_ST = (".srt", ".ass", ".ssa", ".smi")
TAILLE_MAX = 20 * 2**20
PAR_SITE = 4                     # fichiers téléchargés au plus par site et par recherche (quotas : OpenSubtitles ≈ 20 par jour)
CLES = {                         # nom dans secrets.env : (site, libellé)
    "OPENSUBTITLES_API_KEY": ("opensubtitles", "Clé API"),
    "OPENSUBTITLES_USER": ("opensubtitles", "Identifiant"),
    "OPENSUBTITLES_PASSWORD": ("opensubtitles", "Mot de passe"),
    "SUBDL_API_KEY": ("subdl", "Clé API"),
    "SUBSOURCE_API_KEY": ("subsource", "Clé API"),
}


class Erreur(Exception):
    pass


def cle(n):
    return os.environ.get(n, "").strip()


def _http(url, data=None, headers=None, methode=None, brut=False, delai=30):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    if data is not None and not isinstance(data, bytes):
        data = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            b = r.read(TAILLE_MAX + 1)
    except urllib.error.HTTPError as e:
        corps = e.read(2000).decode("utf-8", "replace")
        raise Erreur(f"HTTP {e.code} : {corps[:200]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Erreur(f"site injoignable ({e})") from None
    if len(b) > TAILLE_MAX:
        raise Erreur("réponse trop grosse")
    return b if brut else json.loads(b.decode("utf-8", "replace") or "null")


# ------------------------------------------------------------------ identité du film
def identite(film):
    """{imdb, tmdb, titre, annee} : numéros lus dans le .nfo à côté du film (uniqueid du film, pas ceux des acteurs)."""
    p = Path(film)
    m = re.match(r"(.+?)\s*\((\d{4})\)$", p.parent.name)
    out = {"titre": m.group(1) if m else p.parent.name, "annee": int(m.group(2)) if m else None, "imdb": None, "tmdb": None}
    for nfo in sorted(p.parent.glob("*.nfo")):
        try:
            t = nfo.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        t = re.sub(r"(?s)<actor>.*?</actor>", "", t)
        for typ in ("imdb", "tmdb"):
            u = re.search(rf'<uniqueid[^>]*type="{typ}"[^>]*>\s*([^<\s]+)', t) or re.search(rf"<{typ}id>\s*([^<\s]+)", t)
            if u and not out[typ]:
                out[typ] = u.group(1)
        if not out["imdb"]:
            ids = set(re.findall(r"\btt\d{6,9}\b", t))
            if len(ids) == 1:
                out["imdb"] = ids.pop()
        if out["imdb"] and not re.fullmatch(r"tt\d{6,9}", out["imdb"]):
            out["imdb"] = None
        if out["tmdb"] and not out["tmdb"].isdigit():
            out["tmdb"] = None
    if not out["imdb"]:   # .nfo sans numéro (réécrit par Emby après un renommage, Thor Ragnarok 02/12) : Radarr le connaît toujours
        m = _radarr_film(str(p.parent))
        if m:
            out["imdb"] = m.get("imdbId") or None
            out["tmdb"] = out["tmdb"] or (str(m["tmdbId"]) if m.get("tmdbId") else None)
            out["annee"] = out["annee"] or m.get("year")
    return out


_RADARR = {"t": 0.0, "films": {}}


def _radarr_film(dossier):
    """Fiche Radarr du film rangé dans ce dossier (liste gardée 10 minutes), ou None."""
    try:
        import renamer
        if time.time() - _RADARR["t"] > 600:
            b, k = renamer.acces("radarr")
            if not (b and k):
                return None
            films = renamer._appel(b, k, "GET", "/api/v3/movie")
            _RADARR.update(t=time.time(), films={os.path.basename(x["path"].rstrip("/")): x for x in films})
        return _RADARR["films"].get(os.path.basename(dossier.rstrip("/")))
    except Exception:  # noqa: BLE001
        return None


def titre_coreen(imdb):
    """Titre coréen du film sur Wikidata (gardé en cache), ou None."""
    if not imdb:
        return None
    cache = core.get("ko_titres") or {}
    if imdb in cache:
        return cache[imdb] or None
    t = None
    try:
        r = _http("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": f"haswbstatement:P345={imdb}", "format": "json", "srlimit": 1}), delai=15)
        hits = r.get("query", {}).get("search", [])
        if hits:
            q = hits[0]["title"]
            e = _http("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "wbgetentities", "ids": q, "props": "labels", "languages": "ko", "format": "json"}), delai=15)
            t = e["entities"][q].get("labels", {}).get("ko", {}).get("value")
    except (Erreur, KeyError, ValueError):
        return None            # pas mis en cache : on réessaiera
    cache[imdb] = t or ""
    core.put("ko_titres", cache)
    return t


# ------------------------------------------------------------------ fichiers reçus
def fichiers_de(nom, b):
    """[(nom, octets)] des sous-titres contenus dans un téléchargement (fichier seul ou archive zip)."""
    if b[:4] == b"PK\x03\x04":
        out = []
        try:
            z = zipfile.ZipFile(io.BytesIO(b))
        except zipfile.BadZipFile:
            return []
        for i in z.infolist():
            n = os.path.basename(i.filename)
            if n and not n.startswith(".") and n.lower().endswith(EXT_ST) and 0 < i.file_size <= TAILLE_MAX:
                out.append((n, z.read(i)))
        return out
    return [(nom, b)] if nom.lower().endswith(EXT_ST) else []


def _nom(n):
    n = re.sub(r"[^\w.\- ()\[\]가-힣]+", "_", os.path.basename(n)).strip(" ._") or "sous-titre.srt"
    return n if n.lower().endswith(EXT_ST) else n + ".srt"


# ------------------------------------------------------------------ sites avec API
def moviehash(film):
    """Empreinte OpenSubtitles : taille + somme des 64 premiers et des 64 derniers Kio (entiers 64 bits)."""
    import struct
    taille = os.path.getsize(film)
    if taille < 131072:
        return None
    h = taille
    with open(film, "rb") as f:
        for pos in (0, taille - 65536):
            f.seek(pos)
            for (v,) in struct.iter_unpack("<q", f.read(65536)):
                h = (h + v) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


class OpenSubtitles:
    nom, max_dl = "OpenSubtitles", 3            # compte gratuit : 10 à 20 téléchargements par jour
    base = "https://api.opensubtitles.com/api/v1/"

    def actif(self):
        return all(cle(k) for k in ("OPENSUBTITLES_API_KEY", "OPENSUBTITLES_USER", "OPENSUBTITLES_PASSWORD"))

    def _h(self, jeton=None):
        h = {"Api-Key": cle("OPENSUBTITLES_API_KEY")}
        if jeton:
            h["Authorization"] = "Bearer " + jeton
        return h

    def connexion(self):
        r = _http(self.base + "login", {"username": cle("OPENSUBTITLES_USER"), "password": cle("OPENSUBTITLES_PASSWORD")}, self._h())
        if not r or not r.get("token"):
            raise Erreur("connexion refusée")
        hote = re.sub(r"^https?://", "", r.get("base_url") or "api.opensubtitles.com").strip("/")
        return r["token"], f"https://{hote}/api/v1/", (r.get("user") or {}).get("allowed_downloads")

    def chercher(self, ident, film):
        if not ident["imdb"]:
            return []
        p = {"imdb_id": int(ident["imdb"][2:]), "languages": "ko", "ai_translated": "exclude", "machine_translated": "exclude"}
        mh = moviehash(film)
        if mh:
            p["moviehash"] = mh
        r = _http(self.base + "subtitles?" + urllib.parse.urlencode(sorted(p.items())), headers=self._h())
        out = []
        for it in (r or {}).get("data", []):
            a = it.get("attributes") or {}
            if a.get("language") != "ko" or not a.get("files"):
                continue
            out.append({"id": str(a["files"][0]["file_id"]), "release": a.get("release") or a["files"][0].get("file_name") or "",
                        "note": (2 if a.get("moviehash_match") else 0) + (1 if a.get("from_trusted") else 0), "dl": a.get("download_count") or 0,
                        "detail": "même fichier vidéo (empreinte identique)" if a.get("moviehash_match") else ""})
        return sorted(out, key=lambda c: (-c["note"], -c["dl"]))

    def telecharger(self, c, etat):
        if "jeton" not in etat:
            etat["jeton"], etat["base"], _ = self.connexion()
        r = _http(etat["base"] + "download", {"file_id": int(c["id"])}, self._h(etat["jeton"]))   # format d'origine (SMI, ASS…), pas converti
        if not r or not r.get("link"):
            raise Erreur("lien de téléchargement absent")
        etat["restants"] = r.get("remaining")
        nom = urllib.parse.unquote(urllib.parse.urlparse(r["link"]).path.rsplit("/", 1)[-1]) or ""
        nom = r.get("file_name") or nom
        if not nom.lower().endswith(EXT_ST):
            nom = (c["release"] or c["id"]) + ".srt"
        return nom, _http(r["link"], brut=True)

    def tester(self):
        _, _, n = self.connexion()
        return "connexion réussie" + (f" ({n} téléchargements par jour)" if n else "")


class SubDL:
    nom, max_dl = "SubDL", 4

    def actif(self):
        return bool(cle("SUBDL_API_KEY"))

    def _rech(self, ident):
        p = {"api_key": cle("SUBDL_API_KEY"), "type": "movie", "languages": "KO", "subs_per_page": 30}
        if ident["imdb"]:
            p["imdb_id"] = ident["imdb"]
        elif ident["tmdb"]:
            p["tmdb_id"] = ident["tmdb"]
        else:
            return {"subtitles": []}
        try:
            return _http("https://api.subdl.com/api/v1/subtitles?" + urllib.parse.urlencode(p)) or {}
        except Erreur as e:
            if "can't find" in str(e).lower() or "HTTP 404" in str(e):
                return {"subtitles": []}
            raise

    def chercher(self, ident, film):
        r = self._rech(ident)
        if r.get("status") is False and "find" not in str(r.get("error", "")).lower():
            raise Erreur(str(r.get("error") or "recherche refusée"))
        return [{"id": s["url"], "release": s.get("release_name") or s.get("name") or "", "note": 0, "dl": 0, "detail": ""}
                for s in r.get("subtitles") or [] if str(s.get("language", "")).upper() in ("KO", "KOREAN") and s.get("url")]

    def telecharger(self, c, etat):
        return (c["release"] or "subdl") + ".zip", _http(urllib.parse.urljoin("https://dl.subdl.com", c["id"]), brut=True)

    def tester(self):
        r = self._rech({"imdb": "tt6751668", "tmdb": None})       # Parasite : forcément des sous-titres coréens
        if r.get("status") is False:
            raise Erreur(str(r.get("error") or "clé refusée"))
        return f"clé acceptée ({len(r.get('subtitles') or [])} sous-titres coréens pour Parasite)"


class SubSource:
    nom, max_dl = "SubSource", 4
    base = "https://api.subsource.net/api/v1/"

    def actif(self):
        return bool(cle("SUBSOURCE_API_KEY"))

    def _get(self, chemin, p=None, brut=False):
        return _http(self.base + chemin + ("?" + urllib.parse.urlencode(p) if p else ""), headers={"X-API-Key": cle("SUBSOURCE_API_KEY")}, brut=brut)

    def _film(self, ident):
        if not ident["imdb"]:
            return None
        d = (self._get("movies/search", {"searchType": "imdb", "imdb": ident["imdb"]}) or {}).get("data") or []
        return d[0].get("movieId") if d else None

    def chercher(self, ident, film):
        mid = self._film(ident)
        if not mid:
            return []
        d = (self._get("subtitles", {"movieId": mid, "language": "korean", "limit": 100}) or {}).get("data") or []
        out = []
        for s in d:
            if str(s.get("language", "")).lower() != "korean" or not s.get("subtitleId"):
                continue
            rel = s.get("releaseInfo")
            rel = " / ".join(rel) if isinstance(rel, list) else str(rel or "")
            out.append({"id": str(s["subtitleId"]), "release": rel, "note": 0, "dl": s.get("downloads") or 0, "detail": ""})
        return sorted(out, key=lambda c: -c["dl"])

    def telecharger(self, c, etat):
        return (c["release"].split(" / ")[0] or "subsource") + ".zip", self._get(f"subtitles/{c['id']}/download", brut=True)

    def tester(self):
        self._film({"imdb": "tt6751668"})
        return "clé acceptée"


SITES = [OpenSubtitles(), SubDL(), SubSource()]


# ------------------------------------------------------------------ sites sans API : liens directs
def liens(ident, ko):
    """Pages de résultats des sites sans API, avec le titre coréen quand on l'a (ces sites cherchent mal en anglais)."""
    t, q = ident["titre"], ko or ident["titre"]
    out = [
        {"site": "GOM (곰플레이어)", "url": "https://www.gomlab.com/subtitle-search?" + urllib.parse.urlencode(
            {"preface": "kr", "page": 1, "lang": "kr", "keyword": q[:30]}),
         "guide": "Liste des sous-titres coréens. Colonnes : 제목 = titre, 다운로드 수 = nombre de téléchargements, 등록일 = date. "
                  "Cliquez sur un titre, puis sur le bouton 다운로드 (télécharger) : une publicité s'affiche quelques secondes, puis le fichier arrive."},
    ] + ([{"site": "GOM, par le titre original", "url": "https://www.gomlab.com/subtitle-search?" + urllib.parse.urlencode(
            {"preface": "kr", "page": 1, "lang": "kr", "keyword": t[:30]}),
           "guide": "Même liste, cherchée avec le titre original : certains sous-titres y sont rangés sous ce nom."}] if ko and ko != t else []) + [
        {"site": "Cineaste (씨네스트)", "url": "https://www.cineaste.co.kr/bbs/board.php?" + urllib.parse.urlencode(
            {"bo_table": "psd_caption", "sfl": "wr_subject", "stx": q}),
         "guide": "Le site vérifie d'abord que vous n'êtes pas un robot (봇 검사 중 : patientez quelques secondes). Cliquez sur un titre ; "
                  "le fichier est en bas du message, à côté de 첨부파일 (pièce jointe). Une inscription peut être demandée pour télécharger."},
        {"site": "SubSource (page web)", "url": "https://subsource.net/search?" + urllib.parse.urlencode({"q": t}),
         "guide": "Choisissez le film, puis filtrez la langue « Korean ». Utile si la recherche automatique n'a rien donné."},
    ]
    if ident["imdb"]:
        out.append({"site": "OpenSubtitles (page web)", "url": f"https://www.opensubtitles.org/fr/search/sublanguageid-kor/imdbid-{ident['imdb'][2:]}",
                    "guide": "Liste des sous-titres coréens de ce film précis. Le bouton de téléchargement est sur la page de chaque sous-titre."})
    return out


# ------------------------------------------------------------------ recherche (tâche de fond)
_NOUVEAU = {"f": None}
_DOSSIER = {"d": None}


def recherches():
    try:
        rs = core.sql("SELECT * FROM ko_rech ORDER BY id DESC LIMIT 8")
    except Exception:  # noqa: BLE001
        return []
    return [{"id": r["id"], "path": r["film"], "film": os.path.basename(os.path.dirname(r["film"])), "etat": r["etat"], "journal": json.loads(r["journal"] or "{}"),
             "ts": r["ts"], "fini": r["fini"]} for r in rs]


ORDRE_SITES = ("SubSource", "SubDL", "OpenSubtitles")   # du plus libre au plus limité (7 200 / 2 000 requêtes, 20 téléchargements par jour)


def _attendre_analyses(ids, limite=3 * 3600):
    """Attend la fin de l'analyse des fichiers ids (faite par la boucle du module Coréen). Vrai si l'un d'eux est sûr."""
    t0 = time.time()
    while time.time() - t0 < limite:
        st = [r["statut"] for r in core.sql(f"SELECT statut FROM ko WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))]
        if "pret" in st or "integration" in st or "fait" in st:
            return True
        if not any(x in ("a_analyser", "analyse", "choisir") for x in st):
            return False
        time.sleep(5)
    return False


def _recherche(rid, film, auto=False):
    """Recherche sur tous les sites (ça ne coûte presque rien), puis téléchargement site par site, du plus libre au plus limité : un lot,
    son analyse (SMI d'abord, puis ASS, puis SRT), et on s'arrête dès qu'un fichier est sûr. OpenSubtitles (20 par jour) : un fichier à
    la fois. Moins de requêtes et de téléchargements (demande de l'utilisateur du 02/12)."""
    import tempfile
    import shutil
    import coreen
    journal = {}
    maj = lambda: core.sql("UPDATE ko_rech SET journal=? WHERE id=?", (json.dumps(journal, ensure_ascii=False), rid))
    ident = identite(film)
    deja = {r["source"] for r in core.sql("SELECT source FROM ko WHERE film=? AND source IS NOT NULL AND statut!='oublie'", (film,))}
    textes = set()
    trouves = []
    for s in sorted(SITES, key=lambda x: ORDRE_SITES.index(x.nom)):
        j = journal[s.nom] = {"etat": "cherche"}
        if not s.actif():
            j.update(etat="clé manquante")
            continue
        maj()
        try:
            c = s.chercher(ident, film)
            j.update(etat="trouvé", trouves=len(c))
            trouves.append((s, [x for x in c if f"{s.nom}:{x['id'].split('?')[0]}" not in deja][:s.max_dl], j))
        except Erreur as e:
            j.update(etat="erreur", erreur=str(e)[:160])
        maj()
    ordre = {".smi": 0, ".ass": 1, ".ssa": 1}
    total = 0
    for s, cands, j in trouves:
        lot = 1 if isinstance(s, OpenSubtitles) else len(cands)
        etat = {}
        while cands:
            pris, cands = cands[:lot], cands[lot:]
            recus = []
            for c in pris:
                try:
                    nom, b = s.telecharger(c, etat)
                except Erreur as e:
                    j["erreur"] = str(e)[:160]
                    if "406" in str(e) or "limit" in str(e).lower():
                        cands = []      # quota du jour atteint
                    continue
                for n, contenu in fichiers_de(nom, b):
                    d = Path(tempfile.mkdtemp(dir=_DOSSIER["d"], prefix="w"))
                    f = d / _nom(n)
                    f.write_bytes(contenu)
                    try:
                        txt = coreen.texte_srt(f)
                    except Exception:  # noqa: BLE001
                        txt = ""
                    cle_txt = re.sub(r"\s+", "", re.sub(r"\d{2}:\d{2}:\d{2}[,.]\d{3}", "", txt))[:20000]
                    if not coreen.est_coreen(txt) or cle_txt in textes:
                        j["ecartes"] = j.get("ecartes", 0) + 1       # pas coréen, ou même texte qu'un autre candidat
                        shutil.rmtree(d, ignore_errors=True)
                        continue
                    textes.add(cle_txt)
                    recus.append((f, f"{s.nom}:{c['id'].split('?')[0]}"))   # sans la clé que SubDL met dans ses liens
                    j["recus"] = j.get("recus", 0) + 1
                time.sleep(1)
            maj()
            if not recus:
                continue
            ids = [_NOUVEAU["f"](f.name, f, "depot", film=film, groupe=rid, source=src)
                   for _, (f, src) in sorted(enumerate(recus), key=lambda e: (ordre.get(e[1][0].suffix.lower(), 2), e[0]))]
            total += len(ids)
            j["etape"] = "analyse"
            maj()
            bon = _attendre_analyses(ids)
            j.pop("etape", None)
            if bon:
                j["resultat"] = "un fichier sûr : on s'arrête là"
                for s2, c2, j2 in trouves:          # sites suivants : rien téléchargé
                    if j2 is not j and "recus" not in j2 and j2.get("etat") == "trouvé":
                        j2["etat_suite"] = "pas utile"
                core.sql("UPDATE ko_rech SET etat=?, journal=?, fini=? WHERE id=?", ("fini", json.dumps(journal, ensure_ascii=False), time.time(), rid))
                return
            maj()
    core.sql("UPDATE ko_rech SET etat=?, journal=?, fini=? WHERE id=?",
             ("fini" if total else "rien", json.dumps(journal, ensure_ascii=False), time.time(), rid))


def lancer(film, auto=False):
    import threading
    if not any(s.actif() for s in SITES):
        raise Erreur("aucun site configuré : renseignez au moins une clé dans « Sites de sous-titres »")
    if core.sql("SELECT 1 FROM ko_rech WHERE film=? AND etat='en_cours'", (film,), one=True):
        raise Erreur("une recherche est déjà en cours pour ce film")
    core.sql("INSERT INTO ko_rech(ts,film,etat,journal) VALUES(?,?,?,?)", (time.time(), film, "en_cours", "{}"))
    rid = core.sql("SELECT MAX(id) m FROM ko_rech", one=True)["m"]

    def tache():
        try:
            _recherche(rid, film, auto)
        except Exception as e:  # noqa: BLE001
            core.sql("UPDATE ko_rech SET etat='erreur', journal=?, fini=? WHERE id=?",
                     (json.dumps({"erreur": str(e)[:200]}, ensure_ascii=False), time.time(), rid))
    threading.Thread(target=tache, daemon=True).start()
    return rid


# ------------------------------------------------------------------ routes
def init_app(app, nouveau, dossier):
    from flask import jsonify, request
    import emby_settings
    _NOUVEAU["f"], _DOSSIER["d"] = nouveau, dossier
    try:   # recherche coupée par un redémarrage
        core.sql("UPDATE ko_rech SET etat='erreur', journal='{\"erreur\":\"interrompue par un redémarrage\"}' WHERE etat='en_cours'")
    except Exception:  # noqa: BLE001
        pass

    def film_ok(p):
        return bool(p) and p.startswith(core.NAS_ROOT) and os.path.isfile(p) and core.cat_of(p) != "anime"

    @app.get("/api/ko/sites")
    def ko_sites():
        out = {}
        for n, (site, lib) in CLES.items():
            v = cle(n)
            out[n] = {"site": site, "libelle": lib, "ok": bool(v), "indice": ("…" + v[-3:]) if len(v) >= 8 and "PASSWORD" not in n else ("enregistré" if v else "")}
        return jsonify(cles=out, actifs=[s.nom for s in SITES if s.actif()])

    @app.post("/api/ko/sites")
    def ko_sites_set():
        d = request.get_json(force=True) or {}
        f = core.DATA / "secrets.env"
        for n in CLES:
            v = str(d.get(n) or "").strip()
            if v:
                if len(v) > 200 or "\n" in v:
                    return jsonify(error=f"valeur invalide pour {CLES[n][1]}"), 400
                emby_settings.write_secret(f, n, v)
                os.environ[n] = v
        res = {}
        for s in SITES:
            if s.actif():
                try:
                    res[s.nom] = "✓ " + s.tester()
                except Erreur as e:
                    res[s.nom] = "✗ " + str(e)[:160]
        return jsonify(ok=True, tests=res)

    @app.get("/api/ko/liens")
    def ko_liens():
        p = request.args.get("path", "")
        if not film_ok(p):
            return jsonify(error="film introuvable"), 400
        ident = identite(p)
        ko = titre_coreen(ident["imdb"])
        return jsonify(ident=ident, titre_ko=ko, liens=liens(ident, ko), actifs=[s.nom for s in SITES if s.actif()])

    @app.post("/api/ko/chercher")
    def ko_chercher():
        p = (request.get_json(force=True) or {}).get("path", "")
        if not film_ok(p):
            return jsonify(error="film introuvable"), 400
        try:
            return jsonify(ok=True, id=lancer(p))
        except Erreur as e:
            return jsonify(error=str(e)), 400
