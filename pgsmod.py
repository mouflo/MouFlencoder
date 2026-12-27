"""Module « Sous-titres en image » (05/12) : films dont les sous-titres français et/ou anglais n'existent qu'en PGS (images).
Demande de l'utilisateur : chercher tout seul en ligne les SRT français complet, anglais complet et forcé français, les caler au mieux,
en poser une copie à côté du film (Film.fr.srt, Film.en.srt, Film.fr.forced.srt, noms reconnus par Emby) pour qu'il affine le délai
à l'œil, puis, une fois validés, les intégrer à l'harmonisation (ASS au style maison, PGS du même genre retirés par la règle existante).
Calage : contre les TEMPS de la piste PGS de la même langue (coreen.temps_pgs, sans OCR) ; vitesse, décalage, morceaux, couverture.
Films seulement (choix de l'utilisateur). Recherche automatique, un film à la fois, du site le plus libre au plus limité, arrêt au
premier fichier sûr par besoin (quotas). Rien n'est touché dans le film avant la validation."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

import core
import coreen
import kosites

DOSSIER = core.DATA / "pgs"
FLAG = ".pgs-valide"
NOMS = {("fr", "complet"): (".fr.srt", "fre", "VFF : Full", False), ("en", "complet"): (".en.srt", "eng", "VO : Full", False),
        ("fr", "force"): (".fr.forced.srt", "fre", "VFF : Forced", True)}
TEXTE = ("SubRip", "SubStation", "WebVTT")
ST = {"etape": "", "film": "", "scan": 0.0}
_lock = threading.Lock()


def init_db():
    core.sql("""CREATE TABLE IF NOT EXISTS pgs_films(path TEXT PRIMARY KEY, size INTEGER, besoins TEXT, etat TEXT, detail TEXT,
                resultat TEXT, maj REAL, essais INTEGER DEFAULT 0)""")


# ------------------------------------------------------------------ repérage
def besoins(info):
    """Ce qui manque en texte alors que le film l'a en image : [{lang, genre, pgs (id), k (rang parmi les sous-titres)}]."""
    subs = [t for t in info.get("tracks", []) if t["type"] == "subtitles"]
    lg = lambda t: t["properties"].get("language", "und")
    nom = lambda t: t["properties"].get("track_name") or ""
    nb = lambda t: int(t["properties"].get("tag_number_of_frames") or 0)
    # forcé pas signalé : < 300 et 5 fois moins qu'une piste de même langue (Venom 3 : « PGS French » 18 paquets contre 2 138)
    force = lambda t: bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", nom(t), re.I)) or (
        0 < nb(t) < 300 and any(x is not t and lg(x) == lg(t) and nb(x) > 5 * nb(t) for x in subs))
    pgs = lambda t: t["codec"].startswith("HDMV PGS")
    txt = lambda t: t["codec"].startswith(TEXTE)
    sdh = lambda t: bool(coreen.SDH_RX.search(nom(t)))
    ca = lambda t: bool(re.search(r"(?i)canad|qu[ée]b|\bVFQ\b|\bCA\b", nom(t))) or (t["properties"].get("language_ietf") or "").lower() == "fr-ca"
    out = []
    for code, langs in (("fr", coreen.FR), ("en", coreen.EN)):
        P = [t for t in subs if lg(t) in langs and pgs(t)]
        T = [t for t in subs if lg(t) in langs and txt(t)]
        pc = sorted([t for t in P if not force(t)], key=lambda t: (sdh(t), ca(t), -int(t["properties"].get("tag_number_of_frames") or 0)))
        if pc and not [t for t in T if not force(t)]:
            out.append({"lang": code, "genre": "complet", "pgs": pc[0]["id"], "k": subs.index(pc[0])})
        elif not pc and not [t for t in T if not force(t)]:
            # 27/12 : aucun sous-titre complet de cette langue (ni texte ni image) : référence = début des paroles
            out.append({"lang": code, "genre": "complet", "pgs": None, "k": None, "voix": True})
        if code == "fr":
            pf = sorted([t for t in P if force(t)], key=lambda t: (ca(t), t["id"]))
            if pf and not [t for t in T if force(t)]:
                out.append({"lang": "fr", "genre": "force", "pgs": pf[0]["id"], "k": subs.index(pf[0])})
    return out


def _info(path):
    import subprocess
    r = subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    return json.loads(r.stdout or "{}")


def scanner():
    """Passe sur les films de la médiathèque (en-têtes seulement) : films à sous-titres seulement en image ajoutés, disparus retirés."""
    films = [x["p"] for x in core.load_library().get("items", []) if x.get("c") == "films"]
    connus = {r["path"]: r for r in core.sql("SELECT path, size, etat FROM pgs_films")}
    vus = set()
    for i, p in enumerate(films):
        ST["etape"] = f"repérage des films aux sous-titres en image : {i + 1} / {len(films)}"
        try:
            sz = os.path.getsize(p)
        except OSError:
            continue
        vus.add(p)
        k = connus.get(p)
        if k and k["size"] == sz:
            continue
        try:
            b = besoins(_info(p))
        except (ValueError, OSError):
            continue
        if not b:
            if k:
                core.sql("DELETE FROM pgs_films WHERE path=?", (p,))
            continue
        if k and k["etat"] in ("valide",):
            continue
        core.sql("INSERT OR REPLACE INTO pgs_films(path,size,besoins,etat,detail,resultat,maj,essais) VALUES(?,?,?,?,?,?,?,0)",
                 (p, sz, json.dumps(b), "a_chercher", None, None, time.time()))
    for p in connus:
        if p not in vus and not os.path.exists(p):
            core.sql("DELETE FROM pgs_films WHERE path=?", (p,))
    ST["scan"] = time.time()
    ST["etape"] = ""


# ------------------------------------------------------------------ calage
def decoder(b):
    """Texte d'un sous-titre français / anglais téléchargé. coreen.lire essaie le coréen (cp949) avant de remplacer les inconnus par
    « � » : un SRT en codage Windows y perdait tous ses accents (John Rambo, 05/12). Ici : UTF-8, UTF-16 (marque en tête),
    Windows Europe de l'Ouest (cp1252), et en dernier recours latin-1, qui ne perd jamais un caractère."""
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return b.decode("utf-16").lstrip("\ufeff")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def _langue_ok(txt, code):
    mots = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", txt.lower())
    if len(mots) < 50:
        return False
    vfr, ven = coreen._VIDE["fr"], coreen._VIDE["en"]
    nf, ne = sum(1 for m in mots if m in vfr), sum(1 for m in mots if m in ven)
    return nf > ne * 1.5 if code == "fr" else ne > nf * 1.5


def caler(txt, deb, genre):
    """Mesure d'un SRT contre les instants d'apparition de la piste PGS de même langue. Renvoie (sûr, mesure, texte recalé)."""
    if genre == "complet":
        m = coreen.mesurer_synchro(None, txt, deb)
        if not m.get("v"):
            return False, m, txt
        t2 = coreen.recaler(txt, m["v"], m["d"], m.get("morceaux")) if m["verdict"] != "OK" else txt
        d0, f0 = min(coreen.debuts(t2) or [0]), coreen._fin(t2)
        couv = (min(f0, deb[-1]) - max(d0, deb[0])) / max(1.0, deb[-1] - deb[0])
        m["couverture"] = round(couv, 3)
        return m["verdict"] in ("OK", "RECALE") and couv >= 0.85, m, t2
    # forcé : quelques dizaines de répliques ; vitesse puis décalage par histogramme, part des répliques pile (0,3 s)
    import bisect
    from collections import Counter
    cib = coreen.debuts(txt)
    if len(cib) < 5 or len(deb) < 5:
        return False, {"phrase": f"trop peu de répliques ({len(cib)} / {len(deb)})"}, txt
    best = None
    for nom, v in coreen.VITESSES.items():
        c = Counter()
        for x in cib:
            for y in deb:
                if abs(y - x * v) < 600:
                    c[round((y - x * v) / 0.08)] += 1
        if not c:
            continue
        k = max(c, key=lambda k: c[k - 1] + c[k] + c[k + 1])
        d = k * 0.08
        pile = sum(1 for x in cib if (lambda y: any(abs(z - y) <= 0.3 for z in deb[max(0, bisect.bisect_left(deb, y) - 1):bisect.bisect_left(deb, y) + 1]))(x * v + d)) / len(cib)
        if best is None or pile > best[0]:
            best = (pile, nom, v, d)
    pile, nom, v, d = best
    ratio = len(cib) / len(deb)
    m = {"vitesse": nom, "v": v, "d": round(d, 3), "pile": round(pile, 3), "ratio": round(ratio, 2),
         "phrase": f"vitesse {nom}, décalage {d:+.2f} s, {pile * 100:.0f} % des répliques pile ({len(cib)} répliques pour {len(deb)} en image)"}
    t2 = coreen.recaler(txt, v, d) if (v != 1.0 or abs(d) >= 0.05) else txt
    return pile >= 0.6 and 0.5 <= ratio <= 2.0, m, t2


# ------------------------------------------------------------------ référence « voix » (27/12)
def _piste_voix(info):
    """Rang (0:a:N) de la piste audio où l'on entend le mieux les dialogues : VO anglaise, sinon la première."""
    a = [t for t in info.get("tracks", []) if t["type"] == "audio"]
    for i, t in enumerate(a):
        if t["properties"].get("language") in coreen.EN:
            return i
    return 0
def temps_voix(path):
    """Instants où une parole commence (fin d'un silence de 0,35 s, filtré sur la bande de la voix), en cache."""
    import subprocess
    f = DOSSIER / "voix" / (hashlib.sha1(f"{path}|{os.path.getsize(path)}".encode()).hexdigest()[:20] + ".json")
    if f.exists():
        d = json.loads(f.read_text())
        if isinstance(d, dict):
            return d
    k = _piste_voix(_info(path))
    r = subprocess.run(["nice", "-n", "19", "ffmpeg", "-nostdin", "-v", "info", "-i", str(path), "-map", f"0:a:{k}",
                        "-vn", "-ac", "1", "-ar", "16000", "-af",
                        "highpass=f=250,lowpass=f=3500,silencedetect=noise=-32dB:d=0.35", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=3600)
    deb = sorted(float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr))
    sil = [[float(a), float(b)] for a, b in re.findall(r"silence_start: ([0-9.]+)[\s\S]*?silence_end: ([0-9.]+)", r.stderr)]
    d = {"deb": deb, "sil": sil}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d))
    return d
VOIX = {}
def _parole(cs, sil, dt):
    """Part du temps d'affichage des répliques (décalées de dt) qui tombe pendant qu'on parle (hors silences)."""
    import bisect
    starts = [a for a, _ in sil]
    tot = parle = 0.0
    for a, b, _ in cs:
        a, b = a + dt, b + dt
        if b <= a:
            continue
        tot += b - a
        tais = 0.0
        i = max(0, bisect.bisect_left(starts, a) - 1)
        while i < len(sil) and sil[i][0] < b:
            tais += max(0.0, min(b, sil[i][1]) - max(a, sil[i][0]))
            i += 1
        parle += (b - a) - tais
    return parle / tot if tot else 0.0
def caler_voix(txt, deb):
    """Calage d'un SRT sur les débuts de paroles : toujours « à vérifier » (la voix n'est pas une référence exacte).
    Renvoie (score, mesure, texte recalé) ; score = part des répliques qui tombent sur un début de parole, 0 si inutilisable."""
    m = coreen.mesurer_synchro(None, txt, deb)
    if not m.get("v"):
        return 0, m, txt
    t2 = coreen.recaler(txt, m["v"], m["d"], m.get("morceaux")) if m.get("verdict") != "OK" else txt
    d0, f0 = min(coreen.debuts(t2) or [0]), coreen._fin(t2)
    couv = (min(f0, deb[-1]) - max(d0, deb[0])) / max(1.0, deb[-1] - deb[0])
    m["couverture"] = round(couv, 3)
    if couv < 0.85:
        return 0, m, t2
    cs, sil = coreen.cues(t2), VOIX.get("sil") or []
    if not sil or len(cs) < 50:
        return 0, m, t2
    pas = [x / 10 for x in range(-40, 41)]
    sc = {dt: _parole(cs, sil, dt) for dt in pas}
    meil = max(sc, key=sc.get)
    tri = sorted(sc.values())
    mediane = tri[len(tri) // 2]
    if abs(meil) >= 0.1:
        t2 = coreen.recaler(t2, 1.0, meil)
    m.update(parole=round(sc[meil], 3), parole_mediane=round(mediane, 3), ajuste=meil)
    net = sc[meil] - mediane        # netteté du pic : écart avec un décalage pris au hasard
    m["phrase"] = (f"calé sur la voix du film (aucun sous-titre de cette langue pour comparer) : décalage "
                   f"{m.get('d', 0) + meil:+.2f} s ; au bon calage, {sc[meil] * 100:.0f} % du temps des répliques "
                   f"tombe sur des paroles, contre {mediane * 100:.0f} % mal calé. À vérifier à l'œil sur les images.")
    return (net if net >= 0.05 else 0), m, t2
def image_srt(film, t, texte, dest, hdr):
    """Image du film à l'instant t avec la réplique du SRT incrustée (même rendu que les sous-titres maison)."""
    import subprocess
    srt = Path(dest).with_suffix(".srt")
    srt.write_text("1\n00:00:00,000 --> 00:00:10,000\n" + texte.replace("\\N", "\n") + "\n", encoding="utf-8")
    esc = str(srt).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    vf = f"{coreen.TONEMAP + ',' if hdr else ''}scale=640:-2,subtitles='{esc}':force_style='Fontsize=22'"
    rc = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{max(0.0, t + 0.4):.2f}",
                         "-i", str(film), "-frames:v", "1", "-vf", vf, "-q:v", "4", str(dest)],
                        capture_output=True, timeout=120)
    srt.unlink(missing_ok=True)
    return rc.returncode == 0 and Path(dest).exists() and Path(dest).stat().st_size > 0
# ------------------------------------------------------------------ recherche d'un film
def _ext(film, lang, genre):
    return Path(film).with_name(Path(film).stem + NOMS[(lang, genre)][0])


def chercher_film(path):
    """Recherche, calage et pose des SRT pour un film. Renvoie l'état final ('pret', 'rien', 'quota')."""
    r = core.sql("SELECT * FROM pgs_films WHERE path=?", (path,), one=True)
    besoins_ = json.loads(r["besoins"] or "[]")
    core.sql("UPDATE pgs_films SET etat='cherche', maj=? WHERE path=?", (time.time(), path))
    ST["film"] = os.path.basename(os.path.dirname(path))
    ident = kosites.identite(path)
    if not ident.get("imdb"):
        core.sql("UPDATE pgs_films SET etat='rien', detail=?, maj=? WHERE path=?", ("pas de numéro IMDb dans le .nfo : recherche impossible", time.time(), path))
        return "rien"
    ST["etape"] = "lecture des temps des sous-titres en image du film"
    temps = coreen.temps_pgs(path) if any(not b.get("voix") for b in besoins_) else {}
    if any(b.get("voix") for b in besoins_):
        ST["etape"] = "écoute de la bande son (débuts des paroles)"
        VOIX.clear()
        VOIX.update(temps_voix(path))
        temps[None] = VOIX["deb"]
    res, quota = {}, False
    for b in besoins_:
        cle = f"{b['lang']}_{b['genre']}"
        deb = temps.get(b["pgs"]) or []
        j = res[cle] = {"lang": b["lang"], "genre": b["genre"], "essais": [], "pgs_k": b["k"], "voix": bool(b.get("voix"))}
        meilleur = None     # 27/12 : besoins « voix » : on garde le meilleur candidat (score, nom, mesure, texte)
        if len(deb) < (50 if b["genre"] == "complet" else 5):
            j["phrase"] = "piste en image trop courte pour servir de référence"
            continue
        vus = set()
        for s in sorted(kosites.SITES, key=lambda x: kosites.ORDRE_SITES.index(x.nom)):
            if j.get("fichier") or not s.actif():
                continue
            ST["etape"] = f"{s.nom} : {b['lang']} {b['genre']}"
            try:
                cands = s.chercher(ident, path, b["lang"])
            except kosites.Erreur as e:
                j["essais"].append(f"{s.nom} : {str(e)[:80]}")
                continue
            if b["genre"] == "force":
                cands = [c for c in cands if c.get("force")]
            else:
                cands = [c for c in cands if not c.get("force")]
            etat = {}
            for c in cands[:s.max_dl]:
                try:
                    nom, contenu = s.telecharger(c, etat)
                except kosites.Erreur as e:
                    j["essais"].append(f"{s.nom} : {str(e)[:80]}")
                    if "406" in str(e) or "limit" in str(e).lower():
                        quota = True
                        break
                    continue
                for n, octets in kosites.fichiers_de(nom, contenu):
                    d = Path(tempfile.mkdtemp(dir=str(DOSSIER), prefix="t"))
                    f = d / kosites._nom(n)
                    f.write_text(decoder(octets), encoding="utf-8")      # réécrit en UTF-8 (accents gardés)
                    try:
                        txt = coreen.texte_srt(f)
                    except Exception:  # noqa: BLE001
                        txt = ""
                    shutil.rmtree(d, ignore_errors=True)
                    cle_txt = re.sub(r"\s+", "", re.sub(r"\d{2}:\d{2}:\d{2}[,.]\d{3}", "", txt))[:20000]
                    if not txt or "\ufffd" in txt or cle_txt in vus or not _langue_ok(txt, b["lang"]):
                        continue
                    vus.add(cle_txt)
                    if b.get("voix"):
                        sc, m, t2 = caler_voix(txt, deb)
                        j["essais"].append(f"{s.nom} « {n[:60]} » : pic {m.get('parole', 0) * 100:.0f} % / {m.get('parole_mediane', 0) * 100:.0f} %, décalage {m.get('d', 0) + m.get('ajuste', 0):+.2f} s")
                        # 27/12 : la voix départage mal (musique) : même source que le film (BluRay / WEB) et
                        # petit décalage d abord (Hôtel Transylvanie 3 : BluRay à 0 s, WEBRip à +1 s)
                        src = lambda x: "web" if re.search(r"(?i)web|itunes|netflix|amzn|amazon|dsnp", x) else "bd" if re.search(r"(?i)blu-?ray|bdrip|brrip|bd-?remux|\bbd\b", x) else ""
                        cle_sc = sc + (0.03 if src(n) and src(n) == src(os.path.basename(path)) else 0) - 0.01 * min(3.0, abs(m.get("d", 0) + m.get("ajuste", 0)))
                        if sc and (meilleur is None or cle_sc > meilleur[4]):
                            meilleur = (sc, f"{s.nom} : {n}", m, t2, cle_sc)
                        continue
                    sur, m, t2 = caler(txt, deb, b["genre"])
                    j["essais"].append(f"{s.nom} « {n[:60]} » : {'sûr' if sur else 'écarté'} ({m.get('phrase', '')[:120]})")
                    if sur:
                        dest = _ext(path, b["lang"], b["genre"])
                        dest.with_name(dest.name + ".part").write_text(t2, encoding="utf-8")
                        os.replace(dest.with_name(dest.name + ".part"), dest)
                        j.update(fichier=dest.name, source=f"{s.nom} : {n}", phrase=m.get("phrase", ""), mesure=m,
                                 repliques=t2.count("-->"), exemples=_exemples(t2, deb))
                        break
                if j.get("fichier"):
                    break
                time.sleep(1)
            if quota:
                break
        if meilleur and meilleur[0] >= 0.05:
            sc, src, m, t2, _ = meilleur
            dest = _ext(path, b["lang"], b["genre"])
            dest.with_name(dest.name + ".part").write_text(t2, encoding="utf-8")
            os.replace(dest.with_name(dest.name + ".part"), dest)
            j.update(fichier=dest.name, source=src, phrase=m.get("phrase", ""), mesure=m,
                     repliques=t2.count("-->"), exemples=_exemples_voix(t2))
        if quota:
            break
    trouves = [k for k, v in res.items() if v.get("fichier")]
    if quota and not trouves:
        core.sql("UPDATE pgs_films SET etat='a_chercher', detail=?, resultat=?, maj=?, essais=essais+1 WHERE path=?",
                 ("quota du jour atteint sur un site : nouvel essai plus tard", json.dumps(res, ensure_ascii=False), time.time(), path))
        return "quota"
    etat = "pret" if trouves else "rien"
    manque = [f"{v['lang']} {v['genre']}" for v in res.values() if not v.get("fichier")]
    det = (f"{len(trouves)} sous-titre(s) posé(s) à côté du film" if trouves else "aucun sous-titre sûr trouvé") + \
          (f" ; pas trouvé : {', '.join(manque)}" if manque and trouves else "")
    core.sql("UPDATE pgs_films SET etat=?, detail=?, resultat=?, maj=?, essais=essais+1 WHERE path=?",
             (etat, det, json.dumps(res, ensure_ascii=False), time.time(), path))
    return etat


def _exemples_voix(txt, n=4):
    """n répliques réparties dans le film (instant, texte) : les images montrent la réplique sur la scène."""
    cs = [c for c in coreen.cues(txt) if c[2] and len(c[2]) > 12]
    return [{"t": cs[int(len(cs) * (k + 1) / (n + 1))][0], "texte": cs[int(len(cs) * (k + 1) / (n + 1))][2][:200]}
            for k in range(n)] if len(cs) > n else []
def _exemples(txt, deb, n=3):
    """n moments où une réplique du SRT tombe sur une apparition en image : (instant de l'image, texte du SRT)."""
    cs = coreen.cues(txt)
    out = []
    import bisect
    for k in range(n):
        i = int(len(cs) * (k + 1) / (n + 1))
        for a, b, x in cs[i:i + 30]:
            j = bisect.bisect_left(deb, a - 0.4)
            if j < len(deb) and abs(deb[j] - a) <= 0.4 and x:
                out.append({"t": deb[j], "texte": x[:200]})
                break
    return out


# ------------------------------------------------------------------ validation, intégration, ménage
def valider(path, ms=0):
    """Décalage choisi à l'œil appliqué aux SRT posés, puis harmonisation en tête de file (le remux les intègre)."""
    r = core.sql("SELECT * FROM pgs_films WHERE path=?", (path,), one=True)
    if not r or r["etat"] != "pret":
        raise ValueError("ce film n'a pas de sous-titres prêts à valider")
    res = json.loads(r["resultat"] or "{}")
    liste = []
    for v in res.values():
        if not v.get("fichier"):
            continue
        f = Path(path).with_name(v["fichier"])
        if not f.exists():
            raise ValueError(f"le fichier {v['fichier']} n'est plus à côté du film : relance la recherche")
        if "\ufffd" in f.read_text(encoding="utf-8", errors="replace"):
            raise ValueError(f"{v['fichier']} contient des caractères abîmés (accents perdus) : relance la recherche")
        if ms:
            txt = coreen.recaler(f.read_text(encoding="utf-8", errors="replace"), 1.0, ms / 1000)
            f.write_text(txt, encoding="utf-8")
        ext, lang, nom, force = NOMS[(v["lang"], v["genre"])]
        liste.append({"fichier": f.name, "lang": lang, "nom": nom, "force": force, "repliques": v.get("repliques") or 0})
    if not liste:
        raise ValueError("aucun sous-titre posé à valider")
    if core.sql("SELECT 1 FROM queue WHERE path=? AND status IN ('queued','running')", (path,), one=True):
        raise ValueError("ce film est déjà dans la file : réessaie quand il aura été traité")
    Path(path).with_name(Path(path).stem + FLAG).write_text(json.dumps(liste, ensure_ascii=False), encoding="utf-8")
    core.enqueue([path], kind="remux", series=os.path.basename(os.path.dirname(path)), cat="films", front=True)
    core.sql("UPDATE pgs_films SET etat='valide', detail=?, maj=? WHERE path=?",
             (f"validé{f' (décalage {ms:+d} ms)' if ms else ''} : remux en tête de file pour intégrer {len(liste)} sous-titre(s)", time.time(), path))
    return f"{len(liste)} sous-titre(s) validé(s) : le remux les intègre"


def _racines(video):
    v = Path(video)
    return {v.stem, re.sub(r"-MouFlo(?=\]?$)", "", v.stem)}


def externes_valides(video):
    """Pour media.py : [{chemin, lang, nom, force, repliques}] des SRT validés à côté du film (drapeau .pgs-valide)."""
    v = Path(video)
    for r in _racines(video):
        f = v.with_name(r + FLAG)
        if f.exists():
            try:
                l = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                return []
            return [dict(x, chemin=str(v.with_name(x["fichier"]))) for x in l if v.with_name(x["fichier"]).exists()]
    return []


def ranger_apres(orig, livre):
    """Après le remplacement du film : si chaque SRT validé est bien dans le fichier livré (piste texte de même langue et genre),
    les SRT posés et le drapeau sont retirés. Renvoie un texte pour le registre ("" si rien)."""
    l = externes_valides(orig)
    if not l:
        return ""
    info = _info(livre)
    subs = [t for t in info.get("tracks", []) if t["type"] == "subtitles" and t["codec"].startswith(TEXTE)]
    force = lambda t: bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", t["properties"].get("track_name") or "", re.I))
    ok = all(any(t["properties"].get("language") == x["lang"] and force(t) == x["force"] for t in subs) for x in l)
    if not ok:
        return "sous-titres validés non retrouvés dans le fichier livré : SRT gardés à côté du film"
    for x in l:
        Path(x["chemin"]).unlink(missing_ok=True)
    for r in _racines(orig):
        Path(orig).with_name(r + FLAG).unlink(missing_ok=True)
    core.sql("UPDATE pgs_films SET etat='fait', detail=?, maj=? WHERE path=? OR path=?",
             (f"intégré : {', '.join(x['nom'] for x in l)}", time.time(), str(orig), str(livre)))
    return f"sous-titres validés intégrés ({', '.join(x['nom'] for x in l)}), SRT posés retirés"


def ignorer(path):
    r = core.sql("SELECT resultat FROM pgs_films WHERE path=?", (path,), one=True)
    for v in json.loads((r and r["resultat"]) or "{}").values():
        if v.get("fichier"):
            Path(path).with_name(v["fichier"]).unlink(missing_ok=True)
    core.sql("UPDATE pgs_films SET etat='ignore', detail=?, maj=? WHERE path=?", ("ignoré par l'utilisateur", time.time(), path))


def image(path, cle, i):
    """Image du film au moment de l'exemple i du besoin cle, avec le sous-titre en image incrusté."""
    r = core.sql("SELECT resultat FROM pgs_films WHERE path=?", (path,), one=True)
    v = json.loads((r and r["resultat"]) or "{}").get(cle) or {}
    ex = v.get("exemples") or []
    if not 0 <= i < len(ex) or not os.path.isfile(path):
        return None
    f = DOSSIER / "img" / (hashlib.sha1(f"{path}|{cle}|{i}|{ex[i]['t']}".encode()).hexdigest()[:20] + ".jpg")
    if f.exists():
        return f
    f.parent.mkdir(parents=True, exist_ok=True)
    import subprocess
    tr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0", path],
                        capture_output=True, text=True).stdout.strip().split(",")[0].strip()
    if v.get("voix") or v.get("pgs_k") is None:
        return f if image_srt(path, ex[i]["t"], ex[i]["texte"], f, tr in ("smpte2084", "arib-std-b67")) else None
    return f if coreen.image_pgs(path, ex[i]["t"] + 0.4, v["pgs_k"], f, tr in ("smpte2084", "arib-std-b67")) else None


# ------------------------------------------------------------------ boucle automatique
def _gardien():
    """Films validés dont le passage dans la file a disparu (retiré de la file) ou a échoué : rien ne reste « validé » sans suite (07/12)."""
    for r in core.sql("SELECT path, maj FROM pgs_films WHERE etat='valide'"):
        p = r["path"]
        if not os.path.isfile(p) or core.sql("SELECT 1 FROM queue WHERE path=? AND status IN ('queued','running')", (p,), one=True):
            continue
        if not externes_valides(p):   # SRT posés et drapeau déjà retirés par ranger_apres : intégrés
            core.sql("UPDATE pgs_films SET etat='fait', detail=?, maj=? WHERE path=?", ("intégré", time.time(), p))
            continue
        der = core.sql("SELECT status, detail FROM queue WHERE path=? AND added>=? ORDER BY id DESC LIMIT 1", (p, (r["maj"] or 0) - 5), one=True)
        if der is None:
            core.enqueue([p], kind="remux", series=os.path.basename(os.path.dirname(p)), cat="films", front=True)
            core.sql("UPDATE pgs_films SET detail=?, maj=? WHERE path=?", ("validé : remis en tête de file (son passage avait disparu)", time.time(), p))
        else:
            raison = (der["detail"] or der["status"] or "")[:200]
            if der["status"] == "done":
                raison = "remux terminé mais sous-titres non retrouvés dans le film : " + raison
            core.sql("UPDATE pgs_films SET etat='erreur', detail=?, maj=? WHERE path=?", ("intégration refusée : " + raison, time.time(), p))


def reprendre(path):
    """Problème d'intégration réglé (fausse alerte corrigée, etc.) : on relance le remux avec les mêmes SRT validés."""
    r = core.sql("SELECT etat FROM pgs_films WHERE path=?", (path,), one=True)
    if not r or r["etat"] != "erreur":
        raise ValueError("ce film n'est pas en erreur")
    if not externes_valides(path):
        raise ValueError("les SRT validés ne sont plus à côté du film : relance la recherche")
    core.enqueue([path], kind="remux", series=os.path.basename(os.path.dirname(path)), cat="films", front=True)
    core.sql("UPDATE pgs_films SET etat='valide', detail=?, maj=? WHERE path=?", ("validé : remux relancé en tête de file", time.time(), path))
    return "remux relancé en tête de file"


def _avec_coreen():
    """Dossiers des films qui ont déjà une piste coréenne (Emby) ou un coréen validé (fiche faite ou en intégration)."""
    d = {os.path.dirname(r["film"]) for r in core.sql("SELECT film FROM ko WHERE statut IN ('fait','integration') AND film IS NOT NULL")}
    try:
        import koafaire
        d |= {os.path.dirname(f["path"]) for f in koafaire._emby() if f.get("ko")}
    except Exception:  # noqa: BLE001
        pass
    return d
def plus_tard():
    """Films à chercher qui ont déjà le coréen (liste « plus tard »)."""
    ko = _avec_coreen()
    return [r["path"] for r in core.sql("SELECT path FROM pgs_films WHERE etat='a_chercher'") if os.path.dirname(r["path"]) in ko]
def boucle():
    time.sleep(120)
    while True:
        try:
            _gardien()
        except Exception:  # noqa: BLE001
            pass
        try:
            ok, _ = core.allowed_now("paused", kind="remux")     # 08/12 : une recherche n'est pas un encodage, Tempo ne l'arrête pas
            if ok and any(s.actif() for s in kosites.SITES):
                if time.time() - ST["scan"] > 6 * 3600:
                    scanner()
                # 27/12 : d'abord les films qui n'ont pas encore de coréen (le FR/EN leur servira aussi de référence pour
                # le coréen) ; les films qui ont déjà le coréen passent ensuite (liste « plus tard »)
                rs = core.sql("SELECT path, detail FROM pgs_films WHERE etat='a_chercher' AND (essais=0 OR maj<?) "
                              "ORDER BY maj", (time.time() - 6 * 3600,))
                ko = _avec_coreen()
                rs = sorted(rs, key=lambda x: (not (x["detail"] or "").startswith("relanc"), os.path.dirname(x["path"]) in ko))
                r = rs[0] if rs else None
                if r and not os.path.isfile(r["path"]):
                    # 08/12 : fichier renommé ou remplacé : il passait en tête à chaque tour et bloquait tous les autres ;
                    # il repasse derrière, le balayage suivant le retire ou le reprend sous son nouveau nom
                    core.sql("UPDATE pgs_films SET maj=?, detail=? WHERE path=?", (time.time(), "film introuvable (renommé ?)", r["path"]))
                elif r:     # (pas de « continue » au-dessus : si tous étaient introuvables, la boucle tournerait sans pause)
                    if chercher_film(r["path"]) == "quota":
                        ST["etape"] = "quota du jour atteint : pause d'une heure"
                        time.sleep(3600)
                    ST["etape"], ST["film"] = "", ""
                    continue
        except Exception as e:  # noqa: BLE001
            ST["etape"] = f"erreur : {str(e)[:160]}"
            core.sql("UPDATE pgs_films SET etat='a_chercher', maj=? WHERE etat='cherche'", (time.time(),))
        time.sleep(60)


def demarrer():
    DOSSIER.mkdir(parents=True, exist_ok=True)
    init_db()
    core.sql("UPDATE pgs_films SET etat='a_chercher' WHERE etat='cherche'")
    threading.Thread(target=boucle, daemon=True).start()


def etat_page():
    compte = {r["etat"]: r["n"] for r in core.sql("SELECT etat, COUNT(*) n FROM pgs_films GROUP BY etat")}
    films = []
    for r in core.sql("SELECT * FROM pgs_films WHERE etat IN ('pret','valide','cherche','erreur') OR (etat IN ('fait','rien') AND maj>?) "
                      "OR (etat='a_chercher' AND detail LIKE 'relancée à la main%') ORDER BY "     # 08/12 : une relance reste visible
                      "CASE etat WHEN 'pret' THEN 0 WHEN 'cherche' THEN 1 WHEN 'valide' THEN 2 ELSE 3 END, maj DESC LIMIT 60",
                      (time.time() - 3 * 86400,)):
        d = dict(r)
        d["besoins"] = json.loads(d["besoins"] or "[]")
        d["resultat"] = json.loads(d["resultat"] or "{}")
        d["titre"] = os.path.basename(os.path.dirname(d["path"]))
        films.append(d)
    return {"compte": compte, "films": films, "etape": ST["etape"], "film": ST["film"], "scan": ST["scan"]}


def init_app(app):
    from flask import jsonify, request, send_file

    @app.get("/api/pgs/etat")
    def pgs_etat():
        return jsonify(etat_page())

    @app.post("/api/pgs/valider")
    def pgs_valider():
        d = request.get_json(force=True) or {}
        try:
            return jsonify(ok=True, msg=valider(d.get("path", ""), int(d.get("ms") or 0)))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/pgs/reprendre")
    def pgs_reprendre():
        try:
            return jsonify(ok=True, msg=reprendre((request.get_json(force=True) or {}).get("path", "")))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/pgs/ignorer")
    def pgs_ignorer():
        ignorer((request.get_json(force=True) or {}).get("path", ""))
        return jsonify(ok=True)

    @app.post("/api/pgs/relancer")
    def pgs_relancer():
        p = (request.get_json(force=True) or {}).get("path", "")
        core.sql("UPDATE pgs_films SET etat='a_chercher', essais=0, detail=?, maj=? WHERE path=?", ("relancée à la main : en attente de recherche (passe en premier)", time.time(), p))
        return jsonify(ok=True, msg="Recherche relancée : elle est dans « En cours »")

    @app.get("/api/pgs/image")
    def pgs_image():
        f = image(request.args.get("path", ""), request.args.get("cle", ""), int(request.args.get("i", "0") or 0))
        return send_file(str(f), mimetype="image/jpeg") if f else ("", 404)
