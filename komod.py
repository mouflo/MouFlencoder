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
import koafaire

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
    for col in ("groupe INTEGER", "source TEXT", "delai INTEGER DEFAULT 0", "pose INTEGER DEFAULT 0"):          # recherche en ligne (02/12) : candidats d'une même recherche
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
    # 08/12 : la copie posée à côté du film pour le contrôle dans Emby n'est pas un nouveau sous-titre (Ballerina revenu après validation)
    poses = {r["film"] for r in core.sql("SELECT film FROM ko WHERE pose=1 AND film IS NOT NULL")}
    n = 0
    for x in core.load_library()["items"]:
        if x["c"] != "films":
            continue
        s = coreen.srt_coreen(x["p"])
        if s and str(s) not in connus and x["p"] not in poses:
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


_RATES = {}     # 15/12 : fiche → [premier contrôle raté, dernier essai] (piste pas encore vue après le remux)


def _suivre():
    """Intégrations en cours : résultat du remux (file d'attente), puis vérification de la piste dans le film livré."""
    for r in core.sql("SELECT * FROM ko WHERE statut='integration'"):
        if r["job"] == 0:   # validé pendant le traitement du film : il repasse à l'encodeur dès que ce traitement est fini
            film = _film_actuel(r["film"]) or r["film"]
            if core.sql("SELECT 1 FROM queue WHERE path IN (?,?) AND status='running'", (r["film"], film), one=True):
                continue
            core.enqueue([film], kind="remux", series=os.path.basename(os.path.dirname(film)), cat=core.cat_of(film), front=True)
            j = core.sql("SELECT MAX(id) m FROM queue WHERE path=? AND status IN ('queued','running')", (film,), one=True)["m"]
            core.sql("UPDATE ko SET job=?, film=? WHERE id=?", (j, film, r["id"]))
            continue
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
            e = _RATES.get(r["id"])
            if e and time.time() - e[1] < 60:
                continue        # piste pas trouvée au dernier essai : le film n'est relu qu'une fois par minute
            film = _film_actuel(r["film"])
            pistes = coreen.pistes_coreennes(film) if film else []
            n = a.get("lignes_ass") or a.get("repliques") or 0     # ASS d'origine gardé : son nombre de lignes
            m = coreen.marge_forces(film) if pistes else 400       # + forcés FR (07/12) : leur vrai nombre (09/12)
            ok = [p for p in pistes if p[0].startswith("SubStation") and -max(2, n * 0.02) <= p[1] - n <= max(2, n * 0.02) + m]
            if ok:
                _RATES.pop(r["id"], None)
                core.sql("UPDATE ko SET statut='fait', film=?, detail=?, fini=? WHERE id=?",
                         (film, f"intégré : piste « Coréen (ASS) », {ok[0][1]} répliques", time.time(), r["id"]))
                if r["origine"] == "depot":
                    shutil.rmtree(Path(r["fichier"]).parent, ignore_errors=True)
                if r["groupe"]:
                    for o in core.sql("SELECT id FROM ko WHERE groupe=? AND id!=? AND statut IN ('pret','refuse','reserve','a_analyser','erreur')",
                                      (r["groupe"], r["id"])):
                        _oublier(o["id"])     # recherche en ligne : les autres candidats ne servent plus
                continue
            # 15/12 (Hellboy - The Crooked Man) : piste bien intégrée, mais non vue juste après le remplacement du
            # fichier de 21 Go sur le NAS ; on relit une fois par minute pendant 10 min avant de déclarer une erreur
            e = e or _RATES.setdefault(r["id"], [time.time(), 0])
            if time.time() - e[0] < 600:
                e[1] = time.time()
                continue
            _RATES.pop(r["id"], None)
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
    # 26/12 (1.60) : le renommage corrige aussi langue et codecs (« VF2 » devenu « VFF », Sans un bruit) : le registre
    # garde l'ancien nom (orig_path) et le nouveau (path) ; on suit la chaîne, sinon la fiche finit en erreur puis réanalysée
    vus = {p}
    for _ in range(3):
        r = core.sql("SELECT path FROM registry WHERE orig_path=? AND path IS NOT NULL AND path!=orig_path "
                     "ORDER BY id DESC LIMIT 1", (p,), one=True)
        if not r or r["path"] in vus:
            break
        p = r["path"]
        if os.path.isfile(p):
            return p
        vus.add(p)
    return None


def _remplacant(p):
    """08/12 : film remplacé par une autre version (Vaiana : « VF2 » devenu « VFF », mise à niveau Radarr) : le seul film
    du dossier, sinon None. Servi au gardien seulement : _film_actuel (intégration, reprise) ne suit que les renommages."""
    try:
        v = [f for f in Path(p).parent.iterdir() if f.is_file() and f.suffix.lower() in (".mkv", ".mp4", ".m4v", ".avi")
             and not f.stem.lower().endswith(("-trailer", "-sample"))]
    except OSError:
        return None
    return str(v[0]) if len(v) == 1 else None


_DEMARRAGE = time.time()
_GARDE = {"t": 0.0}


def _gardien():
    """Répare les fiches figées (redémarrage, passage retiré de la file) : aucune fiche ne reste dans un état que rien ne fait avancer."""
    # 08/12 : refusé faute de piste texte pour comparer, puis le film a été remuxé (pistes FR/EN ajoutées) : on réanalyse
    # (Y a-t-il un flic pour sauver la reine : refus du 03/12, pistes texte ajoutées le 06/12, refus jamais revus)
    for r in core.sql("""SELECT k.id, k.film FROM ko k WHERE k.statut='refuse' AND k.analyse LIKE '%"SANS_REFERENCE"%' AND k.film IS NOT NULL
                         AND EXISTS(SELECT 1 FROM queue q WHERE q.status='done' AND q.finished>COALESCE(k.fini, k.ts)
                                    AND q.path LIKE rtrim(k.film, replace(k.film, '/', '')) || '%')"""):
        if not os.path.isfile(r["film"]):
            continue        # film introuvable (renommé, la fiche est suivie plus bas) : rien à relire
        core.sql("UPDATE ko SET statut='a_analyser', analyse=NULL, detail='film modifié depuis le refus : nouvelle analyse' WHERE id=?", (r["id"],))
    # 08/12 : film renommé par un remux (« -MouFlo ») : la fiche suit, sinon plus d'images ni de pose ni d'intégration (Suicide Squad)
    for r in core.sql("SELECT id, film, analyse, statut FROM ko WHERE statut IN ('pret','refuse','reserve','a_analyser','choisir','erreur') AND film IS NOT NULL AND film!=''"):
        if os.path.isfile(r["film"]):
            continue
        neuf = _film_actuel(r["film"])
        if not neuf:
            autre = _remplacant(r["film"])
            if autre:   # autre version : l'ancienne analyse ne vaut plus (durée, montage, pistes) ; les fiches en attente suivent
                refaire = r["statut"] in ("pret", "refuse", "erreur")
                core.sql("UPDATE ko SET film=?, statut=?, analyse=?, detail=? WHERE id=?",
                         (autre, "a_analyser" if refaire else r["statut"], None if refaire else r["analyse"],
                          "film remplacé par une autre version : nouvelle analyse" if refaire else None, r["id"]))
            continue
        if neuf and neuf != r["film"]:
            a = json.loads(r["analyse"] or "{}")
            if a.get("film") == r["film"]:
                a["film"] = neuf
            core.sql("UPDATE ko SET film=?, analyse=? WHERE id=?", (neuf, json.dumps(a, ensure_ascii=False) if a else r["analyse"], r["id"]))
    for r in core.sql("SELECT id FROM ko WHERE statut='analyse'"):
        if r["id"] != ETAT["en_cours"]:
            core.sql("UPDATE ko SET statut='a_analyser', detail=? WHERE id=?", ("analyse interrompue (redémarrage) : relancée", r["id"]))
    for r in core.sql("SELECT id FROM ko_rech WHERE etat='en_cours' AND ts<?", (_DEMARRAGE,)):
        if r["id"] not in kosites.ACTIVES:
            core.sql("UPDATE ko_rech SET etat='erreur', journal=?, fini=? WHERE id=?",
                     (json.dumps({"erreur": "recherche interrompue (redémarrage du service)"}, ensure_ascii=False), time.time(), r["id"]))
    for r in core.sql("SELECT * FROM ko WHERE statut='integration' AND job>0"):
        if core.sql("SELECT 1 FROM queue WHERE id=?", (r["job"],), one=True):
            continue
        film = _film_actuel(r["film"]) or r["film"]
        autre = core.sql("SELECT id FROM queue WHERE path IN (?,?) AND status IN ('queued','running') ORDER BY id DESC",
                         (r["film"], film), one=True)
        if autre:
            core.sql("UPDATE ko SET job=?, film=? WHERE id=?", (autre["id"], film, r["id"]))
            continue
        a = json.loads(r["analyse"] or "{}")
        n = a.get("lignes_ass") or a.get("repliques") or 0
        pistes = coreen.pistes_coreennes(film) if os.path.isfile(film) else []
        m = coreen.marge_forces(film) if pistes else 400
        if n and any(p[0].startswith("SubStation") and -max(2, n * 0.02) <= p[1] - n <= max(2, n * 0.02) + m for p in pistes):
            core.sql("UPDATE ko SET statut='fait', film=?, detail=?, fini=? WHERE id=?",
                     (film, f"intégré : piste coréenne présente dans le film ({n} répliques)", time.time(), r["id"]))
            continue
        if a and film != r["film"]:
            a["film"] = film
        core.sql("UPDATE ko SET statut=?, job=NULL, pose=?, film=?, analyse=?, detail=? WHERE id=?",
                 ("pret" if (a or {}).get("verdict") in ("OK", "RECALE") else "refuse", 1 if coreen.srt_coreen(film) else 0, film, json.dumps(a, ensure_ascii=False) if a else r["analyse"],
                  "son passage dans la file a disparu (retiré de la file ?) : renvoie-le à l'encodeur", r["id"]))
    faits = {}
    for r in core.sql("SELECT id, film FROM ko WHERE statut='fait' AND film IS NOT NULL"):
        d = os.path.dirname(r["film"])
        faits[d] = max(faits.get(d, 0), r["id"])
    for r in core.sql("SELECT id, film FROM ko WHERE statut IN ('pret','reserve','refuse','erreur') AND COALESCE(pose,0)=0 AND film IS NOT NULL"):
        if faits.get(os.path.dirname(r["film"]), 0) > r["id"]:   # un autre fichier a été intégré à ce film depuis
            _oublier(r["id"])


def boucle():
    dernier = 0.0
    while True:
        try:
            _init()
            _suivre()
            if time.time() - _GARDE["t"] > 60:
                _GARDE["t"] = time.time()
                try:
                    _gardien()
                except Exception:  # noqa: BLE001
                    pass
            if time.time() - dernier > 10:
                dernier = time.time()
                try:
                    koauto.tour(lambda kid, job, dv=False: integrer(kid, auto_job=job, dv=dv))
                except Exception:  # noqa: BLE001
                    pass
                try:
                    koafaire.tour()      # 08/12 : lot de nuit des films sans coréen
                except Exception:  # noqa: BLE001
                    pass
            # 08/12 : les fichiers du lot de nuit passent après tout le reste (une recherche lancée à la main n'attend pas)
            r = core.sql("SELECT * FROM ko WHERE statut='a_analyser' ORDER BY COALESCE(groupe IN (SELECT id FROM ko_rech WHERE lot=1), 0), id LIMIT 1", one=True)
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
def _ass_t(s):
    h, m, rest = s.split(":")
    return (int(h) * 3600 + int(m) * 60) * 100 + round(float(rest) * 100)


def _ass_s(c):
    c = max(0, c)
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def decaler(txt, ms):
    """Décale un sous-titre ASS ou SRT de ms millisecondes ; le style et les positions ne bougent pas."""
    if not ms:
        return txt
    if "[Events]" not in txt:
        return coreen.recaler(txt, 1.0, ms / 1000)
    out = []
    for l in txt.split("\n"):
        if l.startswith("Dialogue:"):
            p = l.split(",", 9)
            p[1] = _ass_s(_ass_t(p[1]) + round(ms / 10))
            p[2] = _ass_s(_ass_t(p[2]) + round(ms / 10))
            l = ",".join(p)
        out.append(l)
    return "\n".join(out)


def correction(a):
    """Recalage trouvé par l'analyse (v, d, morceaux), à appliquer à la copie posée à côté du film (08/12 : Rambo Last Blood, +16,6 s
    trouvés mais copie d'origine posée, l'utilisateur devait retrouver le décalage à partir de zéro dans Emby). None s'il n'y a rien à corriger."""
    m = (a or {}).get("synchro") or {}
    if not m.get("v") or m.get("verdict") not in ("RECALE", "DOUTEUX"):
        return None
    v, d, mx = float(m["v"]), float(m.get("d") or 0), m.get("morceaux") or None
    if abs(v - 1) < 1e-6 and abs(d) < 0.05 and not mx:
        return None
    return v, d, mx


def recaler_txt(txt, cal):
    """Applique la correction de l'analyse à un SRT ou à un ASS (horaires seulement, t -> t * v + d, par morceaux)."""
    v, d, mx = cal
    if "[Events]" not in txt:
        return coreen.recaler(txt, v, d, mx)
    out = []
    for l in txt.split("\n"):
        if l.startswith("Dialogue:"):
            p = l.split(",", 9)
            dd = coreen._decalage(mx, _ass_t(p[1]) / 100) if mx else d
            for k in (1, 2):
                p[k] = _ass_s(max(0, round((_ass_t(p[k]) / 100 * v + dd) * 100)))
            l = ",".join(p)
        out.append(l)
    return "\n".join(out)


def piste_decalee(film, piste, ms):
    """Piste coréenne déjà dans le MKV : copie décalée posée à côté du film, puis remux avec remplacement (sans réencodage)."""
    if not film or not os.path.isfile(film):
        raise ValueError("film introuvable")
    if core.cat_of(film) == "anime":
        raise ValueError("les animes ne passent pas par ce module")
    if core.sql("SELECT 1 FROM queue WHERE path=? AND status IN ('queued','running')", (film,), one=True):
        raise ValueError("ce film est déjà dans la file d'attente : réessaie quand il aura été traité")
    if coreen.srt_coreen(film):
        raise ValueError("un sous-titre coréen est déjà à côté du film : retire-le d'abord")
    loc = {**os.environ, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"}
    info = json.loads(subprocess.run(["mkvmerge", "-J", film], capture_output=True, text=True, env=loc).stdout or "{}")
    t = next((x for x in info.get("tracks", []) if x["id"] == piste and x["type"] == "subtitles"), None)
    if not t or t["properties"].get("language") != "kor":
        raise ValueError("cette piste n'est pas une piste coréenne du film")
    ass = t["codec"].startswith("SubStation")
    dest = Path(film).with_name(Path(film).stem + (".kor.ass" if ass else ".kor.srt"))
    tmp = Path(tempfile.mkdtemp(prefix="pistekor-")) / ("piste.ass" if ass else "piste.srt")
    subprocess.run(["mkvextract", "tracks", film, f"{piste}:{tmp}"], check=True, capture_output=True, env=loc)
    txt = decaler(tmp.read_text(encoding="utf-8", errors="replace"), ms)
    shutil.rmtree(tmp.parent, ignore_errors=True)
    dest.with_name(dest.name + ".part").write_text(txt, encoding="utf-8")
    os.replace(dest.with_name(dest.name + ".part"), dest)
    coreen.drapeau(film).write_text("remplacement demandé depuis la page MouFlencoder\n", encoding="utf-8")
    core.enqueue([film], kind="remux", series=os.path.basename(os.path.dirname(film)), cat=core.cat_of(film), front=True)
    return f"piste décalée de {ms:+d} ms : remux en tête de file pour la remplacer"


def _dest(film, r):
    ass = coreen.est_ass(r["fichier"])     # un ASS reste un ASS (positions, panneaux, effets gardés au remux)
    return Path(film).with_name(Path(film).stem + (".kor.ass" if ass else ".kor.srt"))


def _mettre_a_cote(kid, r, film, delai):
    """Pose (ou réécrit avec le nouveau délai) le sous-titre coréen à côté du film, sous un nom qu'Emby reconnaît."""
    dest = _dest(film, r)
    a = json.loads(r["analyse"] or "{}")
    cal = correction(a)
    present = coreen.srt_coreen(film)
    if present and str(present) == r["fichier"]:
        if not delai and not cal:
            core.sql("UPDATE ko SET delai=0, pose=1 WHERE id=?", (kid,))
            return
        # l'original est déjà à côté du film : mis à l'abri (il reste la source), la copie recalée prend sa place
        abri = Path(core.NAS_ROOT) / "MouFlencoder" / "Coreen-a-verifier"
        abri.mkdir(parents=True, exist_ok=True)
        cible = abri / present.name
        if cible.exists():
            cible = abri / f"{present.stem}.{int(time.time())}{present.suffix}"
        shutil.move(str(present), str(cible))
        core.sql("UPDATE ko SET fichier=? WHERE id=?", (str(cible), kid))
        r = dict(r, fichier=str(cible))
        present = coreen.srt_coreen(film)
    if present and present != dest:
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
        if present and present != dest:
            raise ValueError(f"encore un autre sous-titre coréen à côté du film ({present.name}) : retire-le d'abord")
    ass = coreen.est_ass(r["fichier"])
    src = coreen.lire(r["fichier"]) if ass else coreen.texte_srt(r["fichier"])     # toujours depuis l'original : rien ne s'additionne
    txt = decaler(recaler_txt(src, cal) if cal else src, delai)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_text(txt, encoding="utf-8")
    os.replace(tmp, dest)
    if coreen.srt_coreen(film) != dest:
        dest.unlink(missing_ok=True)
        raise ValueError("le sous-titre posé à côté du film n'est pas reconnu : rien n'est changé")
    a["pose_cal"] = bool(cal)
    core.sql("UPDATE ko SET delai=?, pose=1, analyse=? WHERE id=?", (delai, json.dumps(a, ensure_ascii=False), kid))


def poser(kid, forcer=False, delai=0):
    """Pose le sous-titre à côté du film, sans remux : l'utilisateur le vérifie dans Emby avant l'envoi à l'encodeur."""
    r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
    if not r:
        raise ValueError("introuvable")
    a = json.loads(r["analyse"] or "{}")
    douteux = r["statut"] in ("refuse", "pret") and a.get("doute")
    if not ((r["statut"] == "pret" and a.get("verdict") in ("OK", "RECALE")) or (douteux and forcer)):
        raise ValueError("ce sous-titre n'est pas posable (analyse non terminée ou refusée)")
    film = r["film"]
    if not os.path.isfile(film) or a.get("film") != film:
        raise ValueError("le film a changé depuis l'analyse : relance l'analyse")
    if core.cat_of(film) == "anime":
        raise ValueError("les animes ne passent pas par ce module")
    if core.sql("SELECT id FROM queue WHERE path=? AND status='running'", (film,), one=True):
        raise ValueError("ce film est en cours de traitement : le sous-titre ne peut pas être posé maintenant")
    _mettre_a_cote(kid, r, film, delai)
    return "sous-titre posé à côté du film : vérifie-le dans Emby, puis envoie-le à l'encodeur"


def deposer(kid):
    """Retire le sous-titre posé à côté du film, en le mettant à l'abri (jamais supprimé)."""
    r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
    if not r or not r["pose"]:
        raise ValueError("rien n'est posé à côté du film")
    if r["statut"] == "integration":
        raise ValueError("le sous-titre est déjà envoyé à l'encodeur")
    film = r["film"]
    if core.sql("SELECT id FROM queue WHERE path=? AND status='running'", (film,), one=True):
        raise ValueError("ce film est en cours de traitement : rien n'est retiré maintenant")
    present = coreen.srt_coreen(film)
    if present and present == _dest(film, r):
        abri = Path(core.NAS_ROOT) / "MouFlencoder" / "Coreen-a-verifier"
        abri.mkdir(parents=True, exist_ok=True)
        cible = abri / present.name
        if cible.exists():
            cible = abri / f"{present.stem}.{int(time.time())}{present.suffix}"
        shutil.move(str(present), str(cible))
    core.sql("UPDATE ko SET pose=0 WHERE id=?", (kid,))
    return "sous-titre retiré de côté du film, mis à l'abri dans MouFlencoder/Coreen-a-verifier"


def integrer(kid, remplacer=False, forcer=False, auto_job=None, dv=False, delai=0):
    """Pose le sous-titre à côté du film et met le film en tête de la file de remux. Renvoie un message, ou lève ValueError.
    forcer : l'utilisateur a vérifié les exemples d'un fichier douteux et confirme (drapeau « .kor-force » lu par media.py)."""
    r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
    if not r:
        raise ValueError("introuvable")
    a = json.loads(r["analyse"] or "{}")
    douteux = r["statut"] in ("refuse", "pret") and a.get("doute")
    if not ((r["statut"] == "pret" and a.get("verdict") in ("OK", "RECALE")) or (douteux and forcer)):
        raise ValueError("ce sous-titre n'est pas intégrable (analyse non terminée ou refusée)")
    film = r["film"]
    if not os.path.isfile(film) or a.get("film") != film:
        raise ValueError("le film a changé depuis l'analyse : relance l'analyse")
    if core.cat_of(film) == "anime":
        raise ValueError("les animes ne passent pas par ce module")
    if a.get("anciennes") and not remplacer:
        raise ValueError("le film a déjà une piste coréenne : choisis « Remplacer »")
    q = core.sql("SELECT id, status FROM queue WHERE path=? AND status IN ('queued','running') "
                 "ORDER BY CASE status WHEN 'queued' THEN 0 ELSE 1 END, id DESC", (film,), one=True)
    # film retenu par la vérification automatique : déjà dans la file, il prendra le sous-titre à son tour (pas de second passage)
    deja = auto_job or (q["id"] if q and q["status"] == "queued" else None)   # 07/12 : déjà dans la file, il prend le sous-titre à son tour
    apres = bool(q) and not deja   # en cours de traitement : il repasse à l'encodeur juste après
    dest = _dest(film, r)
    if not (r["pose"] and (r["delai"] or 0) == delai and coreen.srt_coreen(film) == dest and bool(a.get("pose_cal")) == bool(correction(a))):
        _mettre_a_cote(kid, r, film, delai)
    if remplacer:
        coreen.drapeau(film).write_text("remplacement demandé depuis la page MouFlencoder\n", encoding="utf-8")
    if douteux and forcer:
        coreen.drapeau_force(film).write_text(
            "doute levé par l'utilisateur après vérification des exemples dans la page MouFlencoder\n", encoding="utf-8")
    if dv:   # une réparation Dolby Vision de ce film attend dans sa file : son harmonisation intègre le sous-titre posé
        core.sql("UPDATE ko SET statut='integration', job=NULL, detail=NULL WHERE id=?", (kid,))
        if not auto_job and koauto.etat(film) in koauto.ETATS_RETENUS:      # 05/12 : le film n'est plus « à décider »
            koauto.marquer(film, "pose", "sous-titre choisi par l'utilisateur : la réparation Dolby Vision prévue l'intègre", kid=kid)
        return "sous-titre posé : la réparation Dolby Vision prévue l'intègre"
    if apres:
        core.sql("UPDATE ko SET statut='integration', job=0, detail=NULL WHERE id=?", (kid,))
        if koauto.etat(film) in koauto.ETATS_RETENUS:
            koauto.marquer(film, "pose", "sous-titre choisi par l'utilisateur : remux juste après le traitement en cours", kid=kid)
        return "sous-titre posé : le film est en cours de traitement, il repasse à l'encodeur juste après (sans réencodage)"
    if deja:
        core.sql("UPDATE ko SET statut='integration', job=?, detail=NULL WHERE id=?", (deja, kid))
        if not auto_job:
            koauto.marquer(film, "pose", "sous-titre choisi par l'utilisateur : intégré au passage prévu", kid=kid, job=deja)
        return "sous-titre posé : le film, déjà dans la file, l'intègre à son tour"
    core.enqueue([film], kind="remux", series=os.path.basename(os.path.dirname(film)), cat=core.cat_of(film), front=True)
    job = core.sql("SELECT MAX(id) m FROM queue WHERE path=? AND kind='remux'", (film,), one=True)["m"]
    core.sql("UPDATE ko SET statut='integration', job=?, detail=NULL WHERE id=?", (job, kid))
    if koauto.etat(film) in koauto.ETATS_RETENUS:      # 05/12 (Rebel Ridge) : sinon le film reste retenu et le remux ne part jamais
        koauto.marquer(film, "pose", "sous-titre choisi par l'utilisateur : remux ajouté en tête de file", kid=kid, job=job)
    return "en tête de la file : le remux ajoute la piste coréenne (sans réencodage)"


# ------------------------------------------------------------------ images des exemples
HDR_VF = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
          "format=yuv420p,scale=640:-2")     # HDR10 / Dolby Vision : couleurs ramenées en SDR, sinon l'image est délavée


def image(kid, k):
    """Image du film au moment de l'exemple k (créée à la demande, gardée dans data/ko/img)."""
    r = core.sql("SELECT film, analyse FROM ko WHERE id=?", (kid,), one=True)
    film = _film_actuel(r["film"]) if r and r["film"] else None      # 08/12 : film renommé entre-temps (« -MouFlo »)
    if not film:
        return None
    r = dict(r, film=film)
    ex = (json.loads(r["analyse"] or "{}").get("exemples") or [])
    if not 0 <= k < len(ex):
        return None
    f = DOSSIER / "img" / f"{kid}_{k}.jpg"
    if f.exists():
        return f
    f.parent.mkdir(parents=True, exist_ok=True)
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0", r["film"]],
                        capture_output=True, text=True).stdout.strip().split(",")[0].strip()   # « smpte2084, » (virgule ajoutée par ffprobe)
    if ex[k].get("pgs_k") is not None:     # 05/12 : référence en image → le sous-titre PGS du film incrusté au même moment
        if coreen.image_pgs(r["film"], ex[k]["t_img"] + 0.4, ex[k]["pgs_k"], f, pr in ("smpte2084", "arib-std-b67")):
            return f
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
    # 27/12 : « LIMIT 300 » ne montrait plus aucune fiche faite (299 réserves + 111 intégrations récentes : « Terminés 0 »)
    # et les réserves d'un film déjà envoyé ou fait comptaient « en cours » (293) : toutes les fiches vivantes, les 150
    # dernières faites, et pas les réserves des films qui ont déjà leur sous-titre
    dos = lambda f: os.path.dirname(f or "")
    servis = {dos(r["film"]) for r in core.sql("SELECT film FROM ko WHERE statut IN ('fait','integration') AND film IS NOT NULL")}
    lignes = core.sql("SELECT * FROM ko WHERE statut NOT IN ('oublie','fait') ORDER BY id DESC") + \
        core.sql("SELECT * FROM ko WHERE statut='fait' ORDER BY id DESC LIMIT 150")
    for r in sorted(lignes, key=lambda r: -r["id"]):
        if r["statut"] == "reserve" and r["film"] and dos(r["film"]) in servis:
            continue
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

    @app.post("/api/ko/piste_decalee")
    def ko_piste_decalee():
        d = request.get_json(force=True) or {}
        if not d.get("confirm"):
            return jsonify(error="confirmation manquante"), 400
        try:
            return jsonify(ok=True, msg=piste_decalee(str(d.get("film") or ""), int(d.get("piste") or 0), int(d.get("delai") or 0)))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/ko/integrer")
    def ko_integrer():
        d = request.get_json(force=True) or {}
        if not d.get("confirm"):
            return jsonify(error="confirmation manquante"), 400
        pose = core.sql("SELECT pose FROM ko WHERE id=?", (int(d.get("id") or 0),), one=True)
        if not pose or not pose["pose"]:
            return jsonify(error="pose d'abord le sous-titre à côté du film (bouton « Poser à côté du film »)"), 400
        try:
            return jsonify(ok=True, msg=integrer(int(d.get("id") or 0), bool(d.get("remplacer")), bool(d.get("forcer")), delai=int(d.get("delai") or 0)))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/ko/poser")
    def ko_poser():
        d = request.get_json(force=True) or {}
        if not d.get("confirm"):
            return jsonify(error="confirmation manquante"), 400
        try:
            return jsonify(ok=True, msg=poser(int(d.get("id") or 0), bool(d.get("forcer")), int(d.get("delai") or 0)))
        except ValueError as e:
            return jsonify(error=str(e)), 400
    @app.post("/api/ko/deposer")
    def ko_deposer():
        d = request.get_json(force=True) or {}
        if not d.get("confirm"):
            return jsonify(error="confirmation manquante"), 400
        try:
            return jsonify(ok=True, msg=deposer(int(d.get("id") or 0)))
        except ValueError as e:
            return jsonify(error=str(e)), 400
    @app.get("/api/ko/image/<int:kid>/<int:k>")
    def ko_image(kid, k):
        f = image(kid, k)
        return send_file(f, mimetype="image/jpeg", max_age=86400) if f else (jsonify(error="image impossible"), 404)

    @app.post("/api/ko/oublier")
    def ko_oublier():
        d = request.get_json(force=True) or {}
        kid = int(d.get("id") or 0)
        r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
        if not r:
            return jsonify(error="introuvable"), 400
        if r["statut"] == "analyse" and ETAT["en_cours"] == kid:
            return jsonify(error="analyse en cours : attends sa fin (quelques minutes)"), 400
        if r["statut"] == "integration" and r["job"] and core.sql(
                "SELECT 1 FROM queue WHERE id=? AND status IN ('queued','running')", (r["job"],), one=True):
            return jsonify(error="ce sous-titre est dans la file de l'encodeur : retire d'abord le film de la file"), 400
        kosites.noter_refus(r["film"], r["fichier"])     # 09/12 : jamais repris, même sous un autre numéro ou sur un autre site
        if r["pose"]:
            core.sql("UPDATE ko SET statut='pret' WHERE id=?", (kid,))
            try:
                deposer(kid)
            except ValueError:
                pass
        _oublier(kid)
        if d.get("chercher") and r["film"]:
            # 09/12 (« Pas bon » : retirer et en chercher un autre) : relance par koafaire.tour dès que rien ne cherche,
            # sauf s'il reste un autre candidat pour ce film
            dos = os.path.dirname(r["film"]) + "/"
            if not core.sql("SELECT 1 FROM ko WHERE substr(film,1,?)=? AND statut IN ('a_analyser','analyse','choisir','pret','integration') LIMIT 1",
                            (len(dos), dos), one=True):
                core.sql("INSERT OR REPLACE INTO ko_afaire(path,etat,detail,ts) VALUES(?,?,?,?)",
                         (r["film"], "relance", "sous-titre retiré : nouvelle recherche", time.time()))
                return jsonify(ok=True, msg="Sous-titre retiré. Nouvelle recherche dans un instant : suivez-la dans « À faire »")
        return jsonify(ok=True)

    @app.post("/api/ko/reprendre")
    def ko_reprendre():
        kid = int((request.get_json(force=True) or {}).get("id") or 0)
        r = core.sql("SELECT * FROM ko WHERE id=?", (kid,), one=True)
        a = json.loads((r["analyse"] if r else None) or "{}")
        if not r or r["statut"] != "erreur" or a.get("verdict") not in ("OK", "RECALE", "DOUTEUX") or not r["film"]:
            return jsonify(error="ce sous-titre ne peut pas être repris : réanalyse-le"), 400
        film = _film_actuel(r["film"]) or r["film"]
        if a.get("film") != film:
            a["film"] = film
        core.sql("UPDATE ko SET statut=?, film=?, analyse=?, job=NULL, detail=NULL WHERE id=?",
                 ("pret" if a.get("verdict") in ("OK", "RECALE") else "refuse", film, json.dumps(a, ensure_ascii=False), kid))
        return jsonify(ok=True, msg="sous-titre remis dans « À valider »")

    @app.post("/api/ko/reserve")
    def ko_reserve():
        kid = int((request.get_json(force=True) or {}).get("id") or 0)
        core.sql("UPDATE ko SET statut='a_analyser', groupe=NULL WHERE id=? AND statut='reserve'", (kid,))   # sorti du groupe : analysé quand même
        return jsonify(ok=True)

    kosites.init_app(app, _nouveau, DOSSIER)
    koauto.init_app(app)
    koafaire.init_app(app)
    core.HOLD = koauto.retenus
    core.HOLD_DV = koauto.retenus_dv
