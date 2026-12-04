"""Module « Coréen » (02/12/2026) : ajouter des sous-titres coréens aux films choisis par l'utilisateur.
Un fichier déposé dans la page (ou trouvé à côté d'un film sur le NAS) est rattaché à son film (trouvé par le nom, ou choisi),
analysé en lecture seule (coréen ? synchro mesurée contre une piste texte du film, recalage si net, couverture, pistes coréennes
déjà présentes), puis intégré sur demande : le fichier est posé à côté du film et le remux habituel (media.py) l'ajoute en ASS,
en refaisant la même mesure. Rien de deviné : sans piste texte de référence ou avec une synchro douteuse, rien n'est intégré."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from flask import jsonify, request, send_file

import coreen
import core
import kosites
import koauto

DOSSIER = core.DATA / "ko"
DEPOT_NAS = Path(core.NAS_ROOT) / "MouFlencoder" / "Coreen-a-integrer"   # autre façon de donner un fichier : le copier ici
TAILLE_MAX = 20 * 2**20
ETAT = {"en_cours": None}
_verrou = threading.Lock()
_DEBUT = {"ok": False}


def _init():
    if _DEBUT["ok"]:
        return
    core.sql("""CREATE TABLE IF NOT EXISTS ko(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, nom TEXT, fichier TEXT, origine TEXT,
                film TEXT, statut TEXT, analyse TEXT, candidats TEXT, job INTEGER, detail TEXT, fini REAL)""")
    for col in ("groupe INTEGER", "source TEXT"):          # recherche en ligne (02/12) : candidats d'une même recherche
        try:
            core.sql(f"ALTER TABLE ko ADD COLUMN {col}")
        except Exception:  # noqa: BLE001 — colonne déjà là
            pass
    core.sql("""CREATE TABLE IF NOT EXISTS ko_rech(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, film TEXT, etat TEXT, journal TEXT, fini REAL)""")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    _DEBUT["ok"] = True


# ------------------------------------------------------------------ retrouver le film
def _mots(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return [m for m in re.split(r"[^a-z0-9]+", s) if m]


BRUIT = {"kor", "korean", "ko", "kr", "hangul", "srt", "ass", "ssa", "sub", "subs", "the", "a", "an", "le", "la", "les", "l", "de", "of"}
TECH = {"multi", "vff", "vfi", "vf2", "vfq", "vof", "vostfr", "truefrench", "french", "bluray", "web", "webdl", "webrip", "hdtv", "uhd",
        "x264", "x265", "h264", "h265", "hevc", "hdr", "hdr10", "dv", "remux", "custom", "imax", "extended", "proper", "repack"}


def partie_titre(s):
    """Mots du titre dans un nom de release : tout ce qui précède l'année, le SxxEyy, la résolution ou les mentions techniques."""
    out = []
    for m in _mots(s):
        if re.fullmatch(r"(19|20)\d\d|s\d{1,2}e\d{1,3}|\d{3,4}p", m) or m in TECH:
            break
        out.append(m)
    return {m for m in out if m not in BRUIT}


def candidats(nom):
    """Films (et épisodes) de la médiathèque qui peuvent correspondre au nom d'un fichier de sous-titres, le meilleur d'abord : [{p, titre, score}].
    Sûr (rattaché sans demander) seulement si le nom reprend celui d'un fichier vidéo, ou si un seul film a exactement ce titre
    (titre du film ou nom de sa release) et la même année (épisode : même SxxEyy). Sinon des propositions, et l'utilisateur choisit."""
    base = re.sub(r"\.(srt|ass|ssa|smi|mkv)$", "", nom, flags=re.I)
    tp = partie_titre(base)
    an = re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", base)
    ep = re.search(r"s(\d{1,2})\s*e(\d{1,3})", base, re.I)
    out = []
    for x in core.load_library()["items"]:
        if x["c"] == "anime":
            continue
        p = x["p"]
        stem = Path(p).stem
        if base.startswith(stem) or base.startswith(re.sub(r"-MouFlo(?=\]?$)", "", stem)):
            out.append({"p": p, "score": 100})
            continue
        if not tp:
            continue
        titres = [set(_mots(x["n"])) - BRUIT, partie_titre(stem)]
        egal = any(tp == ti for ti in titres if ti)
        commun = any(tp & ti for ti in titres)
        if x["c"] == "films":
            m = re.search(r"\((\d{4})\)", p)
            meme_an = bool(an and m and m.group(1) in an)
            if an and m and not meme_an:
                continue
            sc = (85 if meme_an else 70) if egal else (40 if commun and meme_an else 0)
        else:
            if not ep or (x.get("s"), x.get("e")) != (int(ep.group(1)), int(ep.group(2))):
                continue
            sc = 85 if egal else (40 if commun else 0)
        if sc:
            out.append({"p": p, "score": sc})
    out.sort(key=lambda c: -c["score"])
    for c in out:
        c["titre"] = os.path.basename(os.path.dirname(c["p"])) + " · " + os.path.basename(c["p"])
    sur = bool(out) and (out[0]["score"] == 100 or (out[0]["score"] >= 85 and not any(c["score"] >= 70 for c in out[1:])))
    return out[:8], sur


BONUS = re.compile(r"(?i)[-_. ](trailer|sample|featurette|teaser|behindthescenes|deleted|interview|scene|short)\.\w+$")   # bonus à la Emby : « -trailer.mp4 »


def rechercher(q):
    mots = _mots(q)
    if not mots:
        return []
    res = []
    for x in core.load_library()["items"]:
        if x["c"] != "anime" and all(m in _mots(x["p"].split("/Emby-Media/")[-1]) for m in mots) \
                and not BONUS.search(os.path.basename(x["p"])) and os.path.isfile(x["p"]):   # liste d'Emby : ancien nom possible
            res.append({"p": x["p"], "titre": os.path.basename(os.path.dirname(x["p"])) + " · " + os.path.basename(x["p"])})
            if len(res) >= 30:
                break
    if len(res) < 30:   # film tout juste ajouté, pas encore dans la liste copiée d'Emby : on regarde les dossiers de films du NAS
        vus = {r["p"] for r in res}
        racine = Path(core.NAS_ROOT) / "Emby-Media"
        try:
            for cat in sorted(racine.glob("Films*")):
                for d in cat.iterdir():
                    if d.is_dir() and all(m in _mots(d.name) for m in mots):
                        for f in sorted(d.glob("*.mkv")) + sorted(d.glob("*.mp4")):
                            if str(f) not in vus and not BONUS.search(f.name):
                                res.append({"p": str(f), "titre": d.name + " · " + f.name})
        except OSError:
            pass
    return res[:30]


# ------------------------------------------------------------------ dépôt
def _nouveau(nom, chemin, origine, film=None, groupe=None, source=None):
    """Ajoute un fichier ; rattache le film si c'est sûr. Renvoie l'identifiant."""
    _init()
    try:
        txt = coreen.texte_srt(chemin)
    except Exception:  # noqa: BLE001
        txt = ""
    ts = time.time()
    if not coreen.est_coreen(txt):
        core.sql("INSERT INTO ko(ts,nom,fichier,origine,film,statut,detail) VALUES(?,?,?,?,?,?,?)",
                 (ts, nom, str(chemin), origine, film, "refuse", "ce fichier n'est pas un sous-titre coréen lisible"))
    else:
        cands, sur = candidats(nom) if not film else ([], True)
        if not film and sur:
            film = cands[0]["p"]
        core.sql("INSERT INTO ko(ts,nom,fichier,origine,film,statut,candidats,groupe,source) VALUES(?,?,?,?,?,?,?,?,?)",
                 (ts, nom, str(chemin), origine, film, "a_analyser" if film else "choisir", json.dumps(cands), groupe, source))
    return core.sql("SELECT MAX(id) m FROM ko", one=True)["m"]


def deposer(fichiers):
    """Fichiers envoyés depuis la page : gardés dans data/ko/<id>/ (jamais sur le NAS avant l'intégration)."""
    out = []
    for f in fichiers:
        nom = os.path.basename(f.filename or "sous-titre.srt")
        if nom.lower().endswith(".zip"):     # archive téléchargée sur un site : chaque sous-titre qu'elle contient est déposé
            b = f.read(TAILLE_MAX + 1)
            l = kosites.fichiers_de(nom, b) if len(b) <= TAILLE_MAX else []
            if not l:
                out.append({"nom": nom, "erreur": "aucun sous-titre (.srt, .smi, .ass) dans cette archive"})
            for n, contenu in l:
                d = Path(tempfile.mkdtemp(dir=DOSSIER, prefix="d"))
                c = d / kosites._nom(n)
                c.write_bytes(contenu)
                out.append({"nom": c.name, "id": _nouveau(c.name, c, "depot")})
            continue
        if not re.search(r"\.(srt|ass|ssa|smi|mkv)$", nom, re.I):
            out.append({"nom": nom, "erreur": "format non accepté (.srt, .smi, .ass, .ssa, .zip ou .mkv de sous-titres)"})
            continue
        dossier = Path(tempfile.mkdtemp(dir=DOSSIER, prefix="d"))
        chemin = dossier / nom
        f.save(chemin)
        if chemin.stat().st_size > TAILLE_MAX:
            shutil.rmtree(dossier, ignore_errors=True)
            out.append({"nom": nom, "erreur": "fichier trop gros pour un sous-titre (plus de 20 Mo)"})
            continue
        out.append({"nom": nom, "id": _nouveau(nom, chemin, "depot")})
    return out


def scanner_nas():
    """Sous-titres coréens déjà posés à côté d'un film (jamais intégrés) et fichiers copiés dans MouFlencoder/Coreen-a-integrer."""
    _init()
    connus = {r["fichier"] for r in core.sql("SELECT fichier FROM ko")}   # un fichier oublié dans la page ne revient pas
    n = 0
    for x in core.load_library()["items"]:
        if x["c"] != "films":
            continue
        s = coreen.srt_coreen(x["p"])
        if s and str(s) not in connus:
            _nouveau(s.name, s, "nas", film=x["p"])
            connus.add(str(s))
            n += 1
    if DEPOT_NAS.is_dir():
        for f in sorted(DEPOT_NAS.iterdir()):
            if f.is_file() and re.search(r"\.(srt|ass|ssa|smi|mkv)$", f.name, re.I) and f.stat().st_size <= TAILLE_MAX:
                dossier = Path(tempfile.mkdtemp(dir=DOSSIER, prefix="d"))
                shutil.copyfile(f, dossier / f.name)
                _nouveau(f.name, dossier / f.name, "depot")
                f.unlink()
                n += 1
    return n


# ------------------------------------------------------------------ analyse (tâche de fond, un fichier à la fois)
def _analyser(r):
    if not r["film"] or not os.path.isfile(r["film"]):
        core.sql("UPDATE ko SET statut='erreur', detail=? WHERE id=?", ("film introuvable sur le NAS", r["id"]))
        return
    if not os.path.isfile(r["fichier"]):
        core.sql("UPDATE ko SET statut='erreur', detail=? WHERE id=?", ("fichier de sous-titres introuvable", r["id"]))
        return
    ETAT["en_cours"] = r["id"]
    core.sql("UPDATE ko SET statut='analyse', detail=NULL WHERE id=?", (r["id"],))
    try:
        with tempfile.TemporaryDirectory(dir="/var/tmp") as d:
            a = coreen.analyser(r["fichier"], r["film"], d)
        core.sql("UPDATE ko SET statut=?, analyse=?, fini=? WHERE id=?",
                 ("pret" if a["verdict"] in ("OK", "RECALE") else "refuse", json.dumps(a, ensure_ascii=False), time.time(), r["id"]))
    except Exception as e:  # noqa: BLE001
        core.sql("UPDATE ko SET statut='erreur', detail=? WHERE id=?", ("analyse impossible : " + str(e)[:200], r["id"]))
    finally:
        ETAT["en_cours"] = None


def _suivre():
    """Intégrations en cours : résultat du remux (file d'attente), puis vérification de la piste dans le film livré."""
    for r in core.sql("SELECT * FROM ko WHERE statut='integration'"):
        if r["job"] is None:   # posé pour une réparation Dolby Vision : son harmonisation l'intègre (koauto, 02/12)
            if core.sql("SELECT 1 FROM dv_jobs WHERE base=? AND status IN ('queued','running')", (r["film"],), one=True):
                continue
            q = {"status": "done", "detail": "réparation Dolby Vision terminée"}
        else:
            q = core.sql("SELECT status, detail FROM queue WHERE id=?", (r["job"],), one=True)
        if not q or q["status"] in ("queued", "running"):
            continue
        a = json.loads(r["analyse"] or "{}")
        if q["status"] == "done":
            film = _film_actuel(r["film"])
            pistes = coreen.pistes_coreennes(film) if film else []
            n = a.get("lignes_ass") or a.get("repliques") or 0     # ASS d'origine gardé : son nombre de lignes
            ok = [p for p in pistes if p[0].startswith("SubStation") and abs(p[1] - n) <= max(2, n * 0.02)]
            if ok:
                core.sql("UPDATE ko SET statut='fait', film=?, detail=?, fini=? WHERE id=?",
                         (film, f"intégré : piste « Coréen (ASS) », {ok[0][1]} répliques", time.time(), r["id"]))
                if r["origine"] == "depot":
                    shutil.rmtree(Path(r["fichier"]).parent, ignore_errors=True)
                if r["groupe"]:
                    for o in core.sql("SELECT id FROM ko WHERE groupe=? AND id!=? AND statut IN ('pret','refuse','reserve','a_analyser','erreur')",
                                      (r["groupe"], r["id"])):
                        _oublier(o["id"])     # recherche en ligne : les autres candidats ne servent plus
                continue
            core.sql("UPDATE ko SET statut='erreur', detail=? WHERE id=?",
                     ("remux terminé mais piste coréenne introuvable dans le film : " + (q["detail"] or "")[:200], r["id"]))
        else:
            core.sql("UPDATE ko SET statut='erreur', detail=? WHERE id=?", ("remux refusé : " + (q["detail"] or q["status"])[:240], r["id"]))


def _film_actuel(p):
    """Le film a pu être renommé après le remux (« -MouFlo » ajouté à l'équipe)."""
    if os.path.isfile(p):
        return p
    q = Path(p)
    for c in (q.with_name(q.stem + "-MouFlo" + q.suffix), q.with_name(q.stem[:-1] + "-MouFlo]" + q.suffix) if q.stem.endswith("]") else None):
        if c and c.is_file():
            return str(c)
    return None


def boucle():
    dernier = 0.0
    while True:
        try:
            _init()
            _suivre()
            if time.time() - dernier > 10:
                dernier = time.time()
                try:
                    koauto.tour(lambda kid, job, dv=False: integrer(kid, auto_job=job, dv=dv))
                except Exception:  # noqa: BLE001
                    pass
            r = core.sql("SELECT * FROM ko WHERE statut='a_analyser' ORDER BY id LIMIT 1", one=True)
            if r and r["groupe"] and core.sql("SELECT 1 FROM ko WHERE groupe=? AND statut IN ('pret','integration','fait')", (r["groupe"],), one=True):
                # recherche en ligne : un candidat a déjà passé tous les contrôles, inutile de lire le film pour les autres
                core.sql("UPDATE ko SET statut='reserve' WHERE id=?", (r["id"],))
                continue
            if r:
                with _verrou:
                    _analyser(dict(r))
                continue
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)


def demarrer():
    threading.Thread(target=boucle, daemon=True).start()


# ------------------------------------------------------------------ intégration
def integrer(kid, remplacer=False, forcer=False, auto_job=None, dv=False):
    """Pose le sous-titre à côté du film et met le film en tête de la file de remux. Renvoie un message, ou lève ValueError.
    forcer : l'utilisateur a vérifié les exemples d'un fichier douteux et confirme (drapeau « .kor-force » lu par media.py)."""
    r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
    if not r:
        raise ValueError("introuvable")
    a = json.loads(r["analyse"] or "{}")
    douteux = r["statut"] == "refuse" and a.get("doute")
    if not ((r["statut"] == "pret" and a.get("verdict") in ("OK", "RECALE")) or (douteux and forcer)):
        raise ValueError("ce sous-titre n'est pas intégrable (analyse non terminée ou refusée)")
    film = r["film"]
    if not os.path.isfile(film) or a.get("film") != film:
        raise ValueError("le film a changé depuis l'analyse : relance l'analyse")
    if core.cat_of(film) == "anime":
        raise ValueError("les animes ne passent pas par ce module")
    if a.get("anciennes") and not remplacer:
        raise ValueError("le film a déjà une piste coréenne : choisis « Remplacer »")
    q = core.sql("SELECT id, status FROM queue WHERE path=? AND status IN ('queued','running')", (film,), one=True)
    # film retenu par la vérification automatique : déjà dans la file, il prendra le sous-titre à son tour (pas de second passage)
    deja = auto_job or (q["id"] if q and q["status"] == "queued" and koauto.etat(film) in koauto.ETATS_RETENUS else None)
    if q and not deja:
        raise ValueError("ce film est déjà dans la file d'attente : réessaie quand il aura été traité")
    present = coreen.srt_coreen(film)
    if present and str(present) != r["fichier"]:
        refuse = core.sql("SELECT id FROM ko WHERE fichier=? AND statut IN ('refuse','oublie')", (str(present),), one=True)
        if not refuse:
            raise ValueError(f"un autre sous-titre coréen est à côté du film ({present.name}) : retire-le d'abord")
        # fichier déjà refusé par l'analyse (texte décalé, synchro douteuse…) : mis à l'abri, jamais supprimé
        abri = Path(core.NAS_ROOT) / "MouFlencoder" / "Coreen-a-verifier"
        abri.mkdir(parents=True, exist_ok=True)
        cible = abri / present.name
        if cible.exists():
            cible = abri / f"{present.stem}.{int(time.time())}{present.suffix}"
        shutil.move(str(present), str(cible))
        core.sql("UPDATE ko SET statut='oublie', fichier=?, detail=? WHERE id=?",
                 (str(cible), "remplacé par un meilleur sous-titre ; fichier mis à l'abri dans MouFlencoder/Coreen-a-verifier", refuse["id"]))
        present = coreen.srt_coreen(film)
        if present and str(present) != r["fichier"]:
            raise ValueError(f"encore un autre sous-titre coréen à côté du film ({present.name}) : retire-le d'abord")
    if not present:
        ass = coreen.est_ass(r["fichier"])     # un ASS reste un ASS (positions, panneaux, effets gardés au remux)
        dest = Path(film).with_name(Path(film).stem + (".kor.ass" if ass else ".kor.srt"))
        txt = coreen.lire(r["fichier"]) if ass else coreen.texte_srt(r["fichier"])
        dest.with_name(dest.name + ".part").write_text(txt, encoding="utf-8")
        os.replace(dest.with_name(dest.name + ".part"), dest)
        if coreen.srt_coreen(film) != dest:
            dest.unlink(missing_ok=True)
            raise ValueError("le sous-titre posé à côté du film n'est pas reconnu : rien n'est changé")
    if remplacer:
        coreen.drapeau(film).write_text("remplacement demandé depuis la page MouFlencoder\n", encoding="utf-8")
    if douteux and forcer:
        coreen.drapeau_force(film).write_text(
            "doute levé par l'utilisateur après vérification des exemples dans la page MouFlencoder\n", encoding="utf-8")
    if dv:   # une réparation Dolby Vision de ce film attend dans sa file : son harmonisation intègre le sous-titre posé
        core.sql("UPDATE ko SET statut='integration', job=NULL, detail=NULL WHERE id=?", (kid,))
        return "sous-titre posé : la réparation Dolby Vision prévue l'intègre"
    if deja:
        core.sql("UPDATE ko SET statut='integration', job=?, detail=NULL WHERE id=?", (deja, kid))
        if not auto_job:
            koauto.marquer(film, "pose", "sous-titre choisi par l'utilisateur : intégré au passage prévu", kid=kid, job=deja)
        return "sous-titre posé : le film, déjà dans la file, l'intègre à son tour"
    core.enqueue([film], kind="remux", series=os.path.basename(os.path.dirname(film)), cat=core.cat_of(film), front=True)
    job = core.sql("SELECT MAX(id) m FROM queue WHERE path=? AND kind='remux'", (film,), one=True)["m"]
    core.sql("UPDATE ko SET statut='integration', job=?, detail=NULL WHERE id=?", (job, kid))
    return "en tête de la file : le remux ajoute la piste coréenne (sans réencodage)"


# ------------------------------------------------------------------ images des exemples
HDR_VF = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
          "format=yuv420p,scale=640:-2")     # HDR10 / Dolby Vision : couleurs ramenées en SDR, sinon l'image est délavée


def image(kid, k):
    """Image du film au moment de l'exemple k (créée à la demande, gardée dans data/ko/img)."""
    r = core.sql("SELECT film, analyse FROM ko WHERE id=?", (kid,), one=True)
    if not r or not r["film"] or not os.path.isfile(r["film"]):
        return None
    ex = (json.loads(r["analyse"] or "{}").get("exemples") or [])
    if not 0 <= k < len(ex):
        return None
    f = DOSSIER / "img" / f"{kid}_{k}.jpg"
    if f.exists():
        return f
    f.parent.mkdir(parents=True, exist_ok=True)
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0", r["film"]],
                        capture_output=True, text=True).stdout.strip().split(",")[0].strip()   # « smpte2084, » (virgule ajoutée par ffprobe)
    t = ex[k]["t"] + min(0.8, max(0.0, (ex[k]["fin"] - ex[k]["t"]) / 2))
    for vf in ([HDR_VF] if pr in ("smpte2084", "arib-std-b67") else []) + ["scale=640:-2"]:
        rc = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{t:.2f}", "-i", r["film"], "-frames:v", "1",
                             "-vf", vf, "-q:v", "4", str(f)], capture_output=True, timeout=120)
        if rc.returncode == 0 and f.exists() and f.stat().st_size > 0:
            return f
    return None


def _oublier(kid):
    r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
    if not r:
        return
    if r["origine"] == "depot" and str(DOSSIER) in (r["fichier"] or ""):
        shutil.rmtree(Path(r["fichier"]).parent, ignore_errors=True)   # seule la copie déposée part, jamais un fichier du NAS
    for f in (DOSSIER / "img").glob(f"{kid}_*.jpg"):
        f.unlink(missing_ok=True)
    core.sql("UPDATE ko SET statut='oublie' WHERE id=?", (kid,))


# ------------------------------------------------------------------ page
def liste():
    _init()
    out = []
    for r in core.sql("SELECT * FROM ko WHERE statut!='oublie' ORDER BY id DESC LIMIT 300"):
        d = dict(r)
        d["analyse"] = json.loads(d["analyse"] or "null")
        d["candidats"] = json.loads(d["candidats"] or "[]")
        d["film_nom"] = (os.path.basename(os.path.dirname(d["film"])) + " · " + os.path.basename(d["film"])) if d["film"] else ""
        if d["statut"] == "integration" and d["job"]:
            q = core.sql("SELECT status FROM queue WHERE id=?", (d["job"],), one=True)
            d["file"] = q["status"] if q else ""
        if d["origine"] == "depot":
            d.pop("fichier", None)   # chemin interne : inutile dans la page
        out.append(d)
    return {"items": out, "en_cours": ETAT["en_cours"], "file": core.STATE.get("blocked") or "", "recherches": kosites.recherches(),
            "auto": koauto.liste(), "auto_on": koauto.actif()}


def init_app(app):
    @app.get("/api/ko/list")
    def ko_list():
        return jsonify(liste())

    @app.post("/api/ko/upload")
    def ko_upload():
        _init()
        return jsonify(items=deposer(request.files.getlist("f")))

    @app.post("/api/ko/scan")
    def ko_scan():
        return jsonify(ok=True, n=scanner_nas())

    @app.get("/api/ko/search")
    def ko_search():
        return jsonify(rechercher(request.args.get("q", "")))

    @app.post("/api/ko/film")
    def ko_film():
        d = request.get_json(force=True) or {}
        p = d.get("path") or ""
        if not p.startswith(core.NAS_ROOT) or not os.path.isfile(p):
            return jsonify(error="film introuvable sur le NAS"), 400
        core.sql("UPDATE ko SET film=?, statut='a_analyser', analyse=NULL, detail=NULL WHERE id=? AND statut IN ('choisir','pret','refuse','erreur')",
                 (p, int(d.get("id") or 0)))
        return jsonify(ok=True)

    @app.post("/api/ko/reanalyser")
    def ko_reanalyser():
        kid = int((request.get_json(force=True) or {}).get("id") or 0)
        core.sql("UPDATE ko SET statut='a_analyser', analyse=NULL, detail=NULL WHERE id=? AND film IS NOT NULL AND statut IN ('pret','refuse','erreur')", (kid,))
        return jsonify(ok=True)

    @app.post("/api/ko/integrer")
    def ko_integrer():
        d = request.get_json(force=True) or {}
        if not d.get("confirm"):
            return jsonify(error="confirmation manquante"), 400
        try:
            return jsonify(ok=True, msg=integrer(int(d.get("id") or 0), bool(d.get("remplacer")), bool(d.get("forcer"))))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/ko/image/<int:kid>/<int:k>")
    def ko_image(kid, k):
        f = image(kid, k)
        return send_file(f, mimetype="image/jpeg", max_age=86400) if f else (jsonify(error="image impossible"), 404)

    @app.post("/api/ko/oublier")
    def ko_oublier():
        kid = int((request.get_json(force=True) or {}).get("id") or 0)
        r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
        if not r or r["statut"] in ("integration", "analyse"):
            return jsonify(error="impossible pendant une analyse ou une intégration"), 400
        _oublier(kid)
        return jsonify(ok=True)

    @app.post("/api/ko/reserve")
    def ko_reserve():
        kid = int((request.get_json(force=True) or {}).get("id") or 0)
        core.sql("UPDATE ko SET statut='a_analyser', groupe=NULL WHERE id=? AND statut='reserve'", (kid,))   # sorti du groupe : analysé quand même
        return jsonify(ok=True)

    kosites.init_app(app, _nouveau, DOSSIER)
    koauto.init_app(app)
    core.HOLD = koauto.retenus
    core.HOLD_DV = koauto.retenus_dv
