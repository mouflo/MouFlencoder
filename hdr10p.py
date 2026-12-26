"""HDR10+ → Dolby Vision (24/12) : les fichiers HDR10 de la médiathèque qui ont du HDR10+, pour leur générer une couche Dolby Vision.

Emby marque « HDR 10 » aussi bien les HDR10 simples que les HDR10+ : on les repère en lisant UNE image par fichier (dv.info),
une seule fois ; le résultat est gardé tant que la taille du fichier ne change pas. La génération elle-même est le travail « gen »
du module Dolby Vision (analyse → copie de test → remplacement, avec tous ses contrôles).
Sert aussi à donner le type (Dolby Vision, HDR10+, HDR10) des versions trouvées par la recherche (médiathèque, téléchargements, Corbeille)."""
import os
import threading
import time

import core
import dv

ETAT = {"actif": False, "fait": 0, "total": 0, "fin": 0.0}
_VERROU = threading.Lock()


def init_db():
    core.sql("CREATE TABLE IF NOT EXISTS h10_scan(path TEXT PRIMARY KEY, size INTEGER, dv INTEGER, hp INTEGER, hdr INTEGER, err TEXT, ts REAL)")


def _taille(path):
    try:
        return round(os.path.getsize(path) / 1048576)
    except OSError:
        return None


def type_video(path, lire=True):
    """Type de la vidéo d'un fichier : {"dv": profil ou None, "hp": HDR10+, "hdr": HDR10 (PQ)}. Une image lue, puis gardée en base."""
    mo = _taille(path)
    if mo is None:
        return None
    r = core.sql("SELECT size, dv, hp, hdr, err FROM h10_scan WHERE path=?", (path,), one=True)
    if r and abs((r["size"] or 0) - mo) <= 2:
        return {"dv": r["dv"], "hp": bool(r["hp"]), "hdr": bool(r["hdr"]), "err": r["err"]}
    if not lire:
        return None
    err, d = None, {"dv_profile": None, "hdr10plus": False, "transfer": None}
    try:
        d = dv.info(path)
    except Exception as e:  # noqa: BLE001
        err = str(e)[:200] or "lecture impossible"
    t = {"dv": d.get("dv_profile"), "hp": bool(d.get("hdr10plus")), "hdr": d.get("transfer") == "smpte2084", "err": err}
    core.sql("INSERT OR REPLACE INTO h10_scan(path, size, dv, hp, hdr, err, ts) VALUES(?,?,?,?,?,?,?)",
             (path, mo, t["dv"], 1 if t["hp"] else 0, 1 if t["hdr"] else 0, err, time.time()))
    return t


def _hdr10_mediatheque():
    """Fichiers de la médiathèque marqués HDR10 par Emby, sans Dolby Vision."""
    return [x for x in core.load_library()["items"] if str(x.get("vr") or "").lower().replace(" ", "").startswith("hdr10")]


def balayer():
    """Lit une image de chaque fichier HDR10 pas encore lu (ou qui a changé). Un seul balayage à la fois."""
    if not _VERROU.acquire(blocking=False):
        return
    try:
        a_lire = [x["p"] for x in _hdr10_mediatheque() if type_video(x["p"], lire=False) is None]
        ETAT.update(actif=bool(a_lire), fait=0, total=len(a_lire))
        for p in a_lire:
            type_video(p)
            ETAT["fait"] += 1
            time.sleep(0.2)
        ETAT.update(actif=False, fin=time.time())
    finally:
        _VERROU.release()


def _boucle():
    time.sleep(60)
    while True:
        try:
            balayer()
        except Exception:  # noqa: BLE001
            ETAT["actif"] = False
        time.sleep(1800)    # les nouveaux fichiers arrivent dans le cache Emby toutes les 30 min


def demarrer():
    init_db()
    threading.Thread(target=_boucle, daemon=True).start()


def _etape(t, j):
    """Où en est ce fichier, et le seul bouton utile (action : analyse, test, replace ; ou rien)."""
    if j:
        st, v, m = j["status"], j["verdict"], j["mode"]
        if st == "queued":
            return {"etat": "attente", "texte": "En attente dans les travaux (" + {"analyse": "analyse", "test": "copie de test", "replace": "remplacement"}.get(m, m) + ").", "action": None}
        if st == "running":
            return {"etat": "cours", "texte": "En cours : suis-le en haut de la page.", "action": None}
        if st == "done" and v == "GEN_OK":
            return {"etat": "pret", "texte": "Analyse réussie : une couche peut être générée. Fais d'abord une copie de test.", "action": "test"}
        if st == "done" and v == "FAIT" and m == "test":
            return {"etat": "test", "texte": "Copie de test prête dans « Tests DV » : regarde-la sur la télé, puis remplace.", "action": "replace"}
        if st == "done" and v == "FAIT" and m == "replace":
            return {"etat": "fait", "texte": "Fichier remplacé par la version Dolby Vision (original dans la Corbeille). Emby l'affichera bientôt en Dolby Vision.", "action": None}
        if st == "done" and v == "GEN_REFUS":
            return {"etat": "refus", "texte": j["summary"] or "Génération refusée.", "action": None}
        if st in ("error", "cancelled"):
            return {"etat": "erreur", "texte": ("Annulé" if st == "cancelled" else "Échec") + " : ton fichier n'a pas été touché. Relance l'analyse.", "action": "analyse"}
    if t is None:
        return {"etat": "inconnu", "texte": "Pas encore lu : le repérage passe sur chaque fichier une seule fois.", "action": None}
    if t.get("err"):
        return {"etat": "erreur", "texte": "Fichier illisible pour le moment.", "action": None}
    if t["dv"]:
        return {"etat": "dv", "texte": "A déjà une couche Dolby Vision (Emby ne l'a pas encore vue) : à voir dans « Contrôler ».", "action": None}
    if not t["hp"]:
        return {"etat": "sans", "texte": "HDR10 simple, sans HDR10+ : rien à partir de quoi générer une couche.", "action": None}
    return {"etat": "afaire", "texte": "A du HDR10+ : une couche Dolby Vision peut sans doute être générée. L'analyse le vérifie sans rien modifier.", "action": "analyse"}


def liste():
    jobs = {}     # dernier travail « couche depuis le HDR10+ » de chaque fichier
    for r in core.sql("SELECT id, base, mode, status, verdict, summary, finished FROM dv_jobs WHERE kind='gen' ORDER BY id"):
        jobs[r["base"]] = dict(r)
    out = []
    for x in _hdr10_mediatheque():
        t = type_video(x["p"], lire=False)
        j = jobs.get(x["p"])
        e = _etape(t, j)
        out.append({"p": x["p"], "n": x["n"], "c": x["c"], "s": x.get("s"), "e": x.get("e"), "sz": x["sz"], "h": x.get("h"),
                    "file": os.path.basename(x["p"]), "hp": t["hp"] if t else None, "job": j["id"] if j else None, **e})
    ordre = {"afaire": 0, "pret": 0, "test": 0, "attente": 1, "cours": 1, "erreur": 2, "refus": 3, "fait": 3, "dv": 4, "inconnu": 5, "sans": 6}
    out.sort(key=lambda x: (ordre.get(x["etat"], 9), x["c"] != "films", x["n"].lower(), x["s"] or 0, x["e"] or 0))
    return {"items": out, "scan": dict(ETAT)}


def types(paths):
    """Type de plusieurs fichiers trouvés par la recherche (30 au plus, une image lue par fichier pas encore connu)."""
    res = {}
    for p in paths[:30]:
        if isinstance(p, str) and p.startswith(core.NAS_ROOT) and os.path.isfile(p):
            res[p] = type_video(p)
    return res
