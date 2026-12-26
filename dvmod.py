"""Module Dolby Vision de MouFlencoder.

Trois travaux, dans une file à part, avec son propre bouton de pause ; mêmes protections automatiques que l'encodage
(Tempo, plages horaires, Emby, chaleur) et jamais en même temps qu'un encodage (une seule place, voir core.slot_take) :
  check   : contrôle de synchro d'un fichier qui a déjà une couche Dolby Vision (lecture seule) ;
  fix     : même contrôle, puis couche recalée et réinjectée (copie de test, ou remplacement avec l'original en Corbeille) ;
  hybrid  : la couche d'un fichier SOURCE va sur un fichier de BASE qui n'en a pas (analyse seule, copie de test ou remplacement).

Principe de la synchro, sans regarder le film : la couche DV annonce ses changements de plan (scene_refresh_flag) ; on détecte les
vrais changements de plan de la vidéo sur des images réduites à 64x36 (décodage GPU). On cherche les décalages qui font tomber
les plans de la couche pile sur de vraies coupes, morceau par morceau : on obtient une « carte » image de la vidéo -> image de la couche.
Convention : décalage = image vidéo - image couche ; > 0 : couche en avance (on lui ajoute des images), < 0 : en retard (on en retire).
La vidéo n'est jamais réencodée : seule la couche est reconstruite, puis réinjectée avec dovi_tool et remise en MKV avec mkvmerge."""
import array
import base64
import bisect
import hashlib
import itertools
import json
import os
import re
import shutil
import statistics
import struct
import signal
import subprocess
import tempfile
import threading
import time
import unicodedata
import zlib
from collections import Counter
from pathlib import Path

import atelier
import core
import dv

DOVI = str(core.BASE / "bin" / "dovi_tool")
HDR10P = str(core.BASE / "bin" / "hdr10plus_tool")
H10_SEI = b"\xb5\x00\x3c\x00\x01\x04"       # début d'un message HDR10+ (ST 2094-40) dans un SEI
WORKDV = Path("/var/tmp/mouflencoder-dv")
CACHE = WORKDV / "cache"
TESTS = core.MFE_DIR / "Tests DV"
NICE = ["nice", "-n", "15"]
W, H = 64, 36
TY = W * H * 2
TF = TY + W * (H // 2) * 2
FY = struct.Struct(f"<{W * H}H")
FUV = struct.Struct(f"<{W * (H // 2)}H")
FIGE_MIN = 35               # minutes sans aucun avancement (hors pause, Tempo, chaleur) : travail arrêté comme bloqué (au-dessus des délais internes, 30 min au plus)
# code PQ 10 bits (plage limitée) passé en 16 bits (x64) -> nits x 6,5535 (courbe PQ, SMPTE ST 2084), pour lutyuv (21/12)
_PQN = "clip((val/64-64)/876\\,0\\,1)"
_PQP = f"pow({_PQN}\\,1/78.84375)"
PQ_NITS = f"65535*pow(max({_PQP}-0.8359375\\,0)/(18.8515625-18.6875*{_PQP})\\,1/0.1593017578125)"
VERSION_MESURE = 2          # change si la façon de mesurer change : le cache est alors refait

ST = {"job": None, "step": "", "pct": 0.0, "cancel": False, "procs": [], "blocked": "", "attente": "", "etapes": [], "pre": None, "fige": ""}
PLAGE = {"a": 0.0, "b": 100.0}
_lock = threading.Lock()

LIBELLES = {
    "OK": ("Synchro parfaite", "ok"),
    "DECALE": ("Décalée : réparable", "warn"),
    "VARIABLE": ("Décalage variable : réparable", "warn"),
    "MONTAGE": ("Montage différent", "bad"),
    "INCOMPATIBLE": ("Ne correspond pas", "bad"),
    "INCERTAIN": ("Impossible à conclure", "mute"),
    "GENEREE": ("Couche générée, presque fixe : rien à corriger", "ok"),
    "PAS_DE_DV": ("Pas de Dolby Vision", "mute"),
    "HYBRIDE_OK": ("Hybride possible", "ok"),
    "HYBRIDE_ATTENTION": ("Hybride possible, avec réserves", "warn"),
    "HYBRIDE_REFUS": ("Hybride impossible", "bad"),
    "FAIT": ("Fichier fabriqué et vérifié", "ok"),
    "GEN_OK": ("Couche générable depuis le HDR10+", "ok"),
    "GEN_REFUS": ("Génération impossible", "bad"),
    "RETRAIT_REFUS": ("Retrait impossible", "bad"),
    "ATELIER_OK": ("Pistes comparées : à choisir", "ok"),
    "DEPLACE_REFUS": ("Déplacement impossible", "bad"),
    "ATELIER_REFUS": ("Pistes impossibles à recaler", "bad"),
}


class Annule(Exception):
    pass


# ---------------------------------------------------------------- base
def init_db():
    core.sql("""CREATE TABLE IF NOT EXISTS dv_jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, mode TEXT, base TEXT, src TEXT, force INTEGER DEFAULT 0,
        status TEXT, added REAL, started REAL, finished REAL, verdict TEXT, summary TEXT, result TEXT)""")
    core.sql("""CREATE TABLE IF NOT EXISTS dv_last(path TEXT PRIMARY KEY, job INTEGER, verdict TEXT, summary TEXT, size INTEGER, ts REAL)""")
    if "prio" not in [r[1] for r in core.sql("PRAGMA table_info(dv_jobs)")]:
        core.sql("ALTER TABLE dv_jobs ADD COLUMN prio INTEGER DEFAULT 0")   # ordre choisi dans la file (plus grand = plus tôt)
    if "opts" not in [r[1] for r in core.sql("PRAGMA table_info(dv_jobs)")]:
        core.sql("ALTER TABLE dv_jobs ADD COLUMN opts TEXT")               # choix de l'utilisateur (Atelier de pistes : pistes cochées, recalage)
    core.sql("CREATE TABLE IF NOT EXISTS dv_cote(cle TEXT PRIMARY KEY, ts REAL)")      # fichiers mis de côté par l'utilisateur (03/12)
    core.sql("CREATE TABLE IF NOT EXISTS atelier_lots(id INTEGER PRIMARY KEY AUTOINCREMENT, base_dir TEXT, autre_dir TEXT, created REAL, paires TEXT)")
    cols = [r[1] for r in core.sql("PRAGMA table_info(atelier_lots)")]
    if "kind" not in cols:                 # 05/12 : saisons d'hybrides (couche + pistes) à côté de celles de l'Atelier
        core.sql("ALTER TABLE atelier_lots ADD COLUMN kind TEXT DEFAULT 'atelier'")
    if "ecartes" not in cols:
        core.sql("ALTER TABLE atelier_lots ADD COLUMN ecartes TEXT")


def deplacer(d):
    """Monter (up), descendre (down), tout en haut (top) ou tout en bas (bottom) un ou plusieurs travaux en attente."""
    rows = [r["id"] for r in core.sql("SELECT id FROM dv_jobs WHERE status='queued' ORDER BY prio DESC, id")]
    rid = int(d.get("id", 0) or 0)
    if d.get("dir") in ("top", "bottom"):
        ids = {int(x) for x in (d.get("ids") or [rid])}
        sel = [r for r in rows if r in ids]
        rest = [r for r in rows if r not in ids]
        rows = sel + rest if d["dir"] == "top" else rest + sel
        n = len(sel)
    elif rid in rows:
        i = rows.index(rid)
        j = i + (-1 if d.get("dir") == "up" else 1)
        if not 0 <= j < len(rows):
            return 0
        rows[i], rows[j] = rows[j], rows[i]
        n = 1
    else:
        return 0
    for pos, x in enumerate(rows):
        core.sql("UPDATE dv_jobs SET prio=? WHERE id=?", (len(rows) - pos, x))
    return n


def deja_fait(kind, base, src=None, mode="analyse"):
    """Raison de ne pas relancer un travail (chaîne vide = à faire) : fichier déjà contrôlé et inchangé, couche déjà bonne, hybride déjà fabriqué."""
    try:
        mo = round(os.path.getsize(base) / 2**20)
    except OSError:
        return ""
    l = core.sql("SELECT verdict, size FROM dv_last WHERE path=?", (base,), one=True)
    inchange = bool(l) and abs((l["size"] or 0) - mo) <= 2
    if kind == "check" and inchange:
        return "déjà contrôlé (" + LIBELLES.get(l["verdict"], (l["verdict"], ""))[0].lower() + "), fichier inchangé"
    if kind in ("fix", "gen") and inchange and l["verdict"] == "OK" and mode != "analyse":
        return "couche déjà synchro (déjà contrôlée ou réparée)"
    if kind == "hybrid" and mode in ("test", "replace"):
        r = core.sql("SELECT finished FROM dv_jobs WHERE kind='hybrid' AND base=? AND verdict='FAIT' AND mode='replace' ORDER BY id DESC LIMIT 1", (base,), one=True)
        if r and os.path.getmtime(base) <= (r["finished"] or 0) + 60:
            try:
                h10 = src and sonde(src).get("hdr10plus") and not sonde(base).get("hdr10plus")
            except Exception:  # noqa: BLE001
                h10 = False
            if not h10:
                return "hybride déjà fabriqué sur ce fichier"
    return ""


def ajouter(kind, base, src=None, mode="analyse", force=False, front=False, opts=None):
    for p in [base] + ([src] if src else []):
        if not str(p).startswith(core.NAS_ROOT) or not os.path.isfile(p):
            raise ValueError("fichier introuvable sur le NAS : " + str(p))
    if not force and deja_fait(kind, base, src, mode):
        return 0
    if core.sql("SELECT 1 FROM dv_jobs WHERE kind=? AND base=? AND COALESCE(src,'')=? AND mode=? AND status IN ('queued','running')", (kind, base, src or "", mode), one=True):
        return 0
    if kind == "check" and core.sql("SELECT 1 FROM dv_last WHERE path=?", (base,), one=True):
        front = True   # recontrôle d'un fichier déjà contrôlé : en tête de file, pour ne plus avoir à s'en occuper (règle de l'utilisateur, 04/12)
    core.sql("INSERT INTO dv_jobs(kind,mode,base,src,force,status,added,opts) VALUES(?,?,?,?,?,'queued',?,?)",
             (kind, mode, base, src, 1 if force else 0, time.time(), json.dumps(opts) if opts else None))
    if front:   # en tête de file : passe devant tout ce qui attend
        core.sql("UPDATE dv_jobs SET prio=(SELECT COALESCE(MAX(prio),0)+1 FROM dv_jobs WHERE status='queued') WHERE id=(SELECT MAX(id) FROM dv_jobs)")
    return 1


def etat_page(limite=400):
    """limite : travaux en cours et en attente envoyés à la page (la file peut en compter des milliers) ; le total est dans nb_attente.
    Les derniers travaux finis sont envoyés à part : avant le 03/12, une file de plus de 400 travaux les masquait tous."""
    champs = "id,kind,mode,base,src,status,added,started,finished,verdict,summary"
    rows = core.sql(f"SELECT {champs} FROM dv_jobs WHERE status IN ('running','queued') ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, "
                    "-COALESCE(prio,0), id LIMIT ?", (int(limite),))
    rows = list(rows) + list(core.sql(f"SELECT {champs} FROM dv_jobs WHERE status NOT IN ('running','queued') ORDER BY id DESC LIMIT 200"))
    nb_attente = core.sql("SELECT COUNT(*) n FROM dv_jobs WHERE status='queued'", one=True)["n"]
    return {"current": {"id": (ST["job"] or {}).get("id"), "step": ST["step"], "pct": round(ST["pct"], 1), "blocked": ST["blocked"], "etapes": ST["etapes"], "pre": ST["pre"]} if ST["job"] else None,
            "attente": ST["attente"], "paused": bool(core.get("dv_paused")), "nb_attente": nb_attente,
            "jobs": [dict(r, name=os.path.basename(r["base"]), src_name=os.path.basename(r["src"] or ""), label=LIBELLES.get(r["verdict"] or "", ("", ""))[0],
                          tone=LIBELLES.get(r["verdict"] or "", ("", "mute"))[1]) for r in rows]}


def gene(verdict, a, fps=23.976):
    """Réponse simple à « faut-il chercher une autre version ? », d'après l'endroit et la durée des passages mal calés."""
    tv = " Une télé sans Dolby Vision n'est jamais concernée (image HDR10 normale)."
    if verdict == "OK":
        return {"tone": "ok", "court": "", "texte": "Rien à faire : la couche est bien calée sur tout le film."}
    if verdict in ("DECALE", "VARIABLE"):
        return {"tone": "warn", "court": "", "texte": "Pas besoin de chercher une autre version : la réparation recale la couche sur tout le film."}
    if verdict == "INCERTAIN":
        return {"tone": "mute", "court": "", "texte": "Impossible à dire : le contrôle n'a pas pu conclure." + tv}
    if verdict == "GENEREE":
        return {"tone": "ok", "court": "", "texte": "Pas gênant, rien à faire : cette couche ne suit pas les scènes, l'image est quasiment celle du HDR10. "
                                                   "À remplacer seulement si une version avec une vraie couche Dolby Vision se présente." + tv}
    if verdict == "INCOMPATIBLE":
        return {"tone": "bad", "court": "", "texte": "Gênant sur une télé Dolby Vision : la couche ne correspond pas à ce film, les réglages de luminosité tombent au hasard. Cherche une autre version." + tv}
    if verdict != "MONTAGE" or not (a or {}).get("segments"):
        return None
    n = a.get("n_video") or a.get("n_couche") or 1
    mal = [(max(0, s["debut"] + s["d"]), min(n, s["fin"] + s["d"])) for s in a["segments"] if s["d"]]
    if not mal:
        return None
    deb, fin = min(m[0] for m in mal), max(m[1] for m in mal)
    duree = sum(max(0, b - x) for x, b in mal) / fps
    combien = f"{duree:.0f} s" if duree < 90 else f"{duree / 60:.0f} min"
    fin_film = n - min(0.05 * n, 8 * 60 * fps)          # dernières minutes : générique de fin probable
    if deb >= fin_film:
        return {"tone": "ok", "court": "générique seulement",
                "texte": f"Pas gênant : seule la toute fin est touchée ({combien}, à partir de {fmt_hm(deb / fps)}), c'est probablement le générique. "
                         "Au pire, une luminosité un peu fausse sur le générique. Inutile de chercher une autre version." + tv}
    if fin <= 60 * fps:
        return {"tone": "ok", "court": "début seulement",
                "texte": f"Pas gênant : seule la première minute est touchée ({combien}), probablement les logos. Inutile de chercher une autre version." + tv}
    if duree <= max(20, 0.01 * n / fps) and duree <= 60:
        return {"tone": "warn", "court": "peu gênant",
                "texte": f"Peu gênant : {combien} du film concernées, vers {fmt_hm(deb / fps)}. Sur une télé Dolby Vision, la luminosité peut y être un peu fausse. "
                         "À remplacer seulement si une meilleure version se présente." + tv}
    return {"tone": "bad", "court": "gênant",
            "texte": f"Gênant sur une télé Dolby Vision : {combien} du film ont une luminosité réglée pour d'autres plans, à partir de {fmt_hm(deb / fps)}. "
                     "Cherche une autre version (ou une couche faite pour ce montage)." + tv}


def fmt_hm(s):
    s = int(s)
    return f"{s // 3600} h {s % 3600 // 60:02d}" if s >= 3600 else f"{s // 60} min"


def _cle_fichier(p):
    """Un même film garde la même clé avant et après le renommage « -MouFlo » (ajouté à la team : « -QTZ-MouFlo.mkv » ou « [QTZ-MouFlo].mkv »)."""
    return re.sub(r"-MouFlo(?=\]?\.[^.]+$)", "", p or "")


_REP = {"cle": None, "map": {}}


def _repares():
    """Fichiers dont la synchro a été réparée et remplacée : {clé du fichier: {"d": décalage max en images, "t": date}}.
    Le résultat des travaux est relu seulement quand une réparation s'ajoute."""
    cle = core.sql("SELECT COUNT(*) n, MAX(id) m FROM dv_jobs WHERE kind='fix' AND mode='replace' AND status='done'", one=True)
    cle = (cle["n"], cle["m"])
    if cle != _REP["cle"]:
        out = {}
        for r in core.sql("SELECT base, finished, result FROM dv_jobs WHERE kind='fix' AND mode='replace' AND status='done' ORDER BY id"):
            j = json.loads(r["result"] or "{}")
            seg = (j.get("synchro") or {}).get("segments") or []
            d = max((abs(s.get("d") or 0) for s in seg), default=None)
            for p in (r["base"], (j.get("livraison") or {}).get("livre")):
                if p:
                    out[_cle_fichier(p)] = {"d": d, "t": r["finished"]}
        _REP.update(cle=cle, map=out)
    return _REP["map"]


def _titre_nom(nom):
    """Nom lisible tiré du nom de fichier (fichier hors médiathèque : Provisoire, Téléchargements, Tests DV…, 03/12)."""
    st = Path(nom).stem
    e = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", st)
    if e:
        return re.sub(r"[ ._-]+", " ", st[:e.start()]).strip(" -") + " · " + e.group(0).upper()
    m = re.match(r"(.+?)[ ._(\[]+((?:19|20)\d\d)(?=[ ._)\]]|$)", st)
    return f"{re.sub(r'[._]+', ' ', m.group(1)).strip()} ({m.group(2)})" if m else st[:70]


def _titre(p):
    """Nom lisible : dossier du film, ou « Série · Saison » pour un épisode."""
    if "/Emby-Media/" not in str(p):
        return _titre_nom(Path(p).name)
    d = Path(p).parent
    if not re.match(r"(?i)(season|saison|s)\s*\d+$|specials?$", d.name):
        return d.name
    m = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", Path(p).name)
    return f"{d.parent.name} · " + (m.group(0).upper() if m else d.name)


def _etat_fichier(j, actif):
    """Où en est un fichier, d'après son dernier travail : « ok » (réglé), « a_voir » (problème ou décision à prendre), « file » (travail en attente ou en cours)."""
    v, st = j["verdict"] or "", j["status"]
    if actif:
        return "file", "En attente" if actif == "queued" else "En cours"
    if st == "skipped" or (st == "done" and v in ("OK", "GENEREE")):
        return "ok", ""
    if st == "done" and v == "FAIT":
        return ("a_voir", "Copie de test à valider") if j["mode"] == "test" else ("ok", "")
    if st == "done" and v in ("HYBRIDE_OK", "GEN_OK", "HYBRIDE_ATTENTION", "ATELIER_OK"):
        return "a_voir", "Décision à prendre"
    if st == "done" and v in ("DECALE", "VARIABLE"):
        return "a_voir", "Réparable, pas encore réparé"
    return "a_voir", ""


def historique():
    """Travaux terminés regroupés par fichier (30/11, demande : « un fichier corrigé et OK doit disparaître des erreurs ») :
    seul le dernier travail dit l'état du fichier ; les anciens restent consultables dans son historique."""
    rows = core.sql("SELECT id,kind,mode,base,src,status,added,started,finished,verdict,summary,opts FROM dv_jobs "
                    "WHERE status IN ('done','error','cancelled','skipped') ORDER BY COALESCE(finished,added), id")
    cotes = {r["cle"]: r["ts"] for r in core.sql("SELECT cle, ts FROM dv_cote")}
    actifs = {}
    for r in core.sql("SELECT base,status FROM dv_jobs WHERE status IN ('queued','running')"):
        k = _cle_fichier(r["base"])
        actifs[k] = "running" if r["status"] == "running" or actifs.get(k) == "running" else "queued"
    par = {}
    for r in rows:
        par.setdefault(_cle_fichier(r["base"]), []).append(dict(r, label=LIBELLES.get(r["verdict"] or "", ("", ""))[0],
                                                               tone=LIBELLES.get(r["verdict"] or "", ("", "mute"))[1], src_name=os.path.basename(r["src"] or "")))
    out = []
    for k, js in par.items():
        dern = next((j for j in reversed(js) if j["status"] != "skipped"), js[-1])     # « déjà fait » n'apprend rien de neuf
        etat, note = _etat_fichier(dern, actifs.get(k))
        if etat == "a_voir" and dern["kind"] == "hybrid" and dern["verdict"] == "HYBRIDE_OK" and dern["mode"] == "analyse" and '"lot"' in (dern.get("opts") or ""):
            etat, note = "ok", "suivi dans « Hybride › Une saison entière »"
        if etat == "a_voir" and dern["kind"] == "atelier" and '"lot"' in (dern.get("opts") or ""):
            etat, note = "ok", "suivi dans « Pistes › Une saison entière »"       # 03/12 : une saison ne remplit plus la liste « À regarder »
        if etat == "a_voir" and k in cotes and cotes[k] >= (dern["finished"] or dern["added"] or 0):
            etat = "cote"                                                          # mis de côté ; un nouveau travail le fait revenir
        dern.pop("opts", None)
        livre = ""
        if etat == "a_voir" and dern["verdict"] == "FAIT" and dern["mode"] == "test":   # 03/12 : « Déplacer » directement dans la liste
            try:
                r_ = core.sql("SELECT result FROM dv_jobs WHERE id=?", (dern["id"],), one=True)
                livre = ((json.loads(r_["result"] or "{}").get("livraison") or {}).get("livre") or "")
                livre = livre if os.path.exists(livre) else ""
            except Exception:  # noqa: BLE001
                livre = ""
        cs = None
        if etat == "a_voir":
            try:
                r_ = core.sql("SELECT result FROM dv_jobs WHERE id=?", (dern["id"],), one=True)
                cs = conseil(dern, json.loads((r_ and r_["result"]) or "{}"), livre)
            except Exception as e:  # noqa: BLE001
                cs = {"groupe": "voir", "quoi": "Résultat à lire dans le rapport.", "faire": "", "action": None, "err": str(e)[:120]}
        img = dern["id"] if etat == "a_voir" and (PLANCHES / f"{dern['id']}-fin.png").exists() else None
        out.append({"img": img, "conseil": cs, "livre": livre, "cle": k, "titre": _titre(dern["base"]), "fichier": os.path.basename(dern["base"]), "etat": etat, "note": note,
                    "dern": dern, "avant": [j for j in reversed(js) if j is not dern], "ts": dern["finished"] or dern["added"] or 0})
    out.sort(key=lambda x: -x["ts"])
    return out


GROUPES = {   # ordre d'affichage dans « À faire » (refonte du 03/12)
    "ranger": "Copies de test à ranger",
    "decider": "Analyses finies : à toi de choisir",
    "reparer": "Réparables en un clic",
    "verifier": "À vérifier à l'œil",
    "refaire": "Couche Dolby Vision à refaire ou à retirer",
    "erreur": "Travaux qui ont échoué",
    "voir": "Autres",
}


def conseil(j, res, livre=""):
    """Refonte du 03/12 (« je ne sais jamais ce qui doit être fait ») : pour un fichier « à faire », trois réponses en mots
    simples — ce qui se passe (quoi), ce qu'il faut faire (faire), et LE bouton qui le fait (action) ; le détail technique
    reste dans le rapport. action = {"type": move|fix|gen|strip|valider|relancer|rep, "label": …} (+ path, id)."""
    v, st, kind, mode = j["verdict"] or "", j["status"], j["kind"], j["mode"]
    base, nom = j["base"], os.path.basename(j["base"])
    a = res.get("synchro") or {}
    fps = 23.976
    A = lambda typ, label, **k: dict(k, type=typ, label=label)
    def c(groupe, quoi, faire, action=None, court=None, serie=None):
        return {"groupe": groupe, "quoi": quoi, "faire": faire, "action": action, "court": court, "serie": serie}
    if st == "cancelled":
        return c("erreur", "Ce travail a été annulé avant la fin. Rien n'a été modifié.",
                 "Relance-le si tu le veux toujours, sinon retire la ligne.", A("relancer", "↻ Relancer", id=j["id"]))
    if st == "error":
        s = j["summary"] or ""
        if "refusé par le NAS" in s or "Permission denied" in s:
            return c("erreur", "Le NAS a refusé de remplacer ce fichier : c'est un fichier téléchargé, il est protégé. Ton fichier n'a pas été touché.",
                     "Refais-le en copie de test : la copie ira dans « Tests DV », tu pourras ensuite la ranger où tu veux.",
                     A("relancer", "↻ Refaire en copie de test", id=j["id"], mode="test"))
        if "No such file" in s or "introuvable" in s:
            return c("erreur", "Le fichier a changé de nom ou de place pendant le travail (renommage Sonarr/Radarr). Ton fichier n'a pas été touché.",
                     "Relance : MouFlencoder retrouve le fichier sous son nouveau nom.", A("relancer", "↻ Relancer", id=j["id"]))
        return c("erreur", "Le travail a échoué en cours de route. Ton fichier n'a pas été touché.",
                 "Relance-le ; si ça échoue encore, ouvre le rapport et montre-le moi.", A("relancer", "↻ Relancer", id=j["id"]))
    if v == "FAIT" and mode == "test":
        return c("ranger", "La copie de test est prête dans « Tests DV ». Ton fichier d'origine n'a pas changé.",
                 "Regarde-la sur la télé. Si elle te plaît, range-la à la place de l'original (il part dans la Corbeille, restaurable).",
                 A("move", "📦 Ranger la copie…", path=livre) if livre else A("rep", "Voir le rapport", id=j["id"]))
    if v in ("HYBRIDE_OK", "HYBRIDE_ATTENTION", "GEN_OK", "ATELIER_OK"):
        quoi = {"HYBRIDE_OK": "L'analyse est finie : l'hybride est possible.",
                "HYBRIDE_ATTENTION": "L'analyse est finie : l'hybride est possible, avec des réserves (expliquées dans le rapport).",
                "GEN_OK": "L'analyse est finie : une nouvelle couche Dolby Vision peut être fabriquée depuis le HDR10+ du fichier.",
                "ATELIER_OK": "Les pistes des deux fichiers sont comparées."}[v]
        faire = ("Ouvre le rapport, coche les pistes à garder, puis choisis copie de test ou remplacement." if v == "ATELIER_OK"
                 else "Ouvre le rapport et choisis : copie de test (rien n'est touché) ou remplacement direct.")
        return c("decider", quoi, faire, A("rep", "👉 Voir et choisir", id=j["id"]))
    if v.endswith("_REFUS"):
        return c("voir", "Impossible avec ces fichiers : " + (j["summary"] or "voir le rapport").split(" : ")[0].rstrip(".") + ".",
                 "Rien à faire ici. Essaie avec une autre version du film, puis retire cette ligne.", None)
    if kind == "fix" and v == "INCERTAIN" and (res.get("synchro") or {}).get("verdict") in ("DECALE", "VARIABLE", "GLISSE"):
        # 09/12 : la couche était vraiment décalée ; « classer » aurait gardé le décalage (The Mandalorian S02E08)
        return c("reparer", "La couche Dolby Vision est décalée et la réparation a été refusée au contrôle final. Ton fichier n'a pas été touché : il est toujours décalé.",
                 "Ne le classe pas. Réessaie la réparation en copie de test : regarde-la sur la télé, puis range-la si elle est bonne. Le rapport dit pourquoi le contrôle a refusé.",
                 A("fixtest", "🔧 Réessayer la réparation (copie de test)", path=base))
    if kind == "fix" and v == "INCERTAIN":
        return c("verifier", "Une réparation a été tentée, mais le contrôle final l'a refusée (le résultat n'était pas meilleur). Ton fichier n'a pas été touché.",
                 "Souvent, le fichier était bon (fausse alerte dans un générique). Regarde la planche d'images du rapport : si c'est bon, classe-le.",
                 A("valider", "✅ C'est bon, classer"))
    if v in ("DECALE", "VARIABLE"):
        d = ((a.get("segments") or [{}])[0]).get("d", 0)
        quoi = (f"La couche Dolby Vision est décalée de {abs(d) / fps:.1f} s par rapport à l'image : les réglages de lumière tombent au mauvais moment."
                if v == "DECALE" else "Le décalage entre la couche Dolby Vision et l'image change en cours de route (quelques images en plus ou en moins).")
        return c("reparer", quoi, "Répare-le : seule la couche est recalée (l'image n'est pas réencodée), l'original part dans la Corbeille.",
                 A("fix", "🔧 Réparer", path=base))
    if v == "MONTAGE":
        g = gene("MONTAGE", a) or {}
        if g.get("court") in ("générique seulement", "début seulement"):
            return c("verifier", "La couche a été faite pour une version très légèrement différente, mais seul " +
                     ("le générique de fin" if g["court"] == "générique seulement" else "le tout début (logos)") + " est concerné : ça ne se voit pas.",
                     "Rien à corriger : classe-le comme bon.", A("valider", "✅ C'est bon, classer"))
        n = a.get("n_video") or a.get("n_couche") or 1
        mal = [(max(0, s["debut"] + s["d"]), min(n, s["fin"] + s["d"])) for s in a.get("segments") or [] if s["d"]]
        duree = sum(max(0, y - x) for x, y in mal) / fps
        quand = f", vers {fmt_hm(min(x for x, _ in mal) / fps)}" if mal else ""
        combien = f"{duree:.0f} s" if duree < 90 else f"{duree / 60:.0f} min"
        return c("verifier", f"Version un peu différente de celle de la couche : {combien} d'images ont une lumière réglée pour d'autres plans{quand}"
                 + (f" ({g['court']})." if g.get("court") else "."),
                 "Regarde la planche d'images du rapport. Si ça ne te gêne pas, classe-le ; sinon cherche une autre version. Une télé sans Dolby Vision n'est jamais concernée.",
                 A("valider", "✅ C'est bon, classer"), court=f"{combien}{quand}" + (f" ({g['court']})" if g.get("court") else ""),
                 serie="Version un peu différente de celle de la couche : des images ont une lumière réglée pour d'autres plans.")
    if v == "INCOMPATIBLE" and res.get("autre_episode"):
        ae = res["autre_episode"]
        de = f"celle de {ae['proprietaire']['nom']}" if ae["proprietaire"] else "recopiée d'un autre épisode"
        quoi = f"La couche Dolby Vision n'est pas celle de cet épisode : c'est {de} (erreur de la release)."
        if ((res.get("hdr10plus") or {}).get("sur_coupes") or 0) >= 0.6:
            return c("refaire", quoi + " Le HDR10+ du fichier, lui, est bon.",
                     "Cherche une autre version de l'épisode ; sinon refais la couche à partir du HDR10+ (l'image n'est "
                     "pas réencodée, l'original part dans la Corbeille).", A("gen", "✨ Refaire la couche", path=base),
                     court=de, serie="La couche Dolby Vision est celle d'un autre épisode (erreur de la release).")
        return c("refaire", quoi, "Cherche une autre version de l'épisode ; sinon retire la couche : le fichier devient "
                 "un HDR10 normal, aux couleurs justes partout.", A("strip", "Retirer la couche", path=base),
                 court=de, serie="La couche Dolby Vision est celle d'un autre épisode (erreur de la release).")
    if v == "INCOMPATIBLE" and res.get("glissement"):
        g = res["glissement"]
        return c("refaire", f"La couche Dolby Vision glisse peu à peu : {abs(g['debut']):.0f} s d'écart au début, {abs(g['fin']):.0f} s à la fin. "
                 "Elle a été faite pour une version qui défile à une vitesse un peu différente.",
                 "Essaie le recalage plan par plan en copie de test (rien n'est touché) et regarde-la sur la télé. Sinon : une autre version, ou retirer la couche (le fichier devient un HDR10 normal).",
                 A("fixtest", "🔧 Recaler (copie de test)", path=base), court=f"{abs(g['debut']):.0f} s → {abs(g['fin']):.0f} s",
                 serie="La couche Dolby Vision glisse peu à peu (écart au début → à la fin) : elle a été faite pour une version qui défile à une vitesse un peu différente.")
    if v == "INCOMPATIBLE":
        hp = res.get("hdr10plus") or {}
        if (hp.get("sur_coupes") or 0) >= 0.6:
            return c("refaire", "La couche Dolby Vision ne correspond pas à l'image (mal fabriquée). Le HDR10+ du fichier, lui, est bon.",
                     "Refais la couche à partir du HDR10+ : l'image n'est pas réencodée, l'original part dans la Corbeille.",
                     A("gen", "✨ Refaire la couche", path=base))
        return c("refaire", "La couche Dolby Vision ne correspond pas à l'image et ne peut pas être recalée.",
                 "Retire la couche : le fichier devient un HDR10 normal, aux couleurs justes partout. Ou cherche une autre version du fichier.",
                 A("strip", "Retirer la couche", path=base))
    if v == "INCERTAIN":
        b = res.get("bulle")
        if b:
            return c("verifier", f"Un passage de {b['secondes']} s semble décalé, puis tout redevient normal : presque toujours une fausse alerte (générique).",
                     "Regarde la planche d'images du rapport : si c'est bon, classe-le.", A("valider", "✅ C'est bon, classer"))
        return c("verifier", "Le contrôle n'a pas pu trancher : ses différentes mesures ne sont pas d'accord.",
                 "Regarde la planche d'images du rapport. Si l'image et la lumière vont bien, classe-le.", A("valider", "✅ C'est bon, classer"))
    return c("voir", j["summary"] or "Résultat à lire dans le rapport.", "", A("rep", "Voir le rapport", id=j["id"]))


def valider(cle):
    """« C'est bon, classer » (03/12) : l'utilisateur a regardé, le fichier est bon. Le dernier contrôle (ou réparation refusée)
    du fichier passe à OK, avec la trace de l'ancien verdict ; il quitte « À faire » et compte comme bon dans « Contrôler »."""
    js = [r for r in core.sql("SELECT id,kind,base,verdict,result FROM dv_jobs WHERE status='done' AND kind IN ('check','fix') ORDER BY id DESC")
          if _cle_fichier(r["base"]) == cle]
    if not js:
        raise ValueError("aucun contrôle de ce fichier")
    j = js[0]
    res = json.loads(j["result"] or "{}")
    res["valide_main"] = {"ts": time.time(), "avant": j["verdict"]}
    txt = "Validé à l'œil : le fichier est bon, rien à corriger."
    core.sql("UPDATE dv_jobs SET verdict='OK', summary=?, result=? WHERE id=?", (txt, json.dumps(res, ensure_ascii=False), j["id"]))
    for p in {j["base"], suivre_renommage(j["base"])}:
        core.sql("INSERT INTO dv_last(path,job,verdict,summary,size,ts) VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET "
                 "job=excluded.job, verdict=excluded.verdict, summary=excluded.summary, ts=excluded.ts",
                 (p, j["id"], "OK", txt, round(os.path.getsize(p) / 2**20) if os.path.exists(p) else None, time.time()))
    core.sql("DELETE FROM dv_cote WHERE cle=?", (cle,))
    return True


def relancer(jid, mode=None):
    """« Relancer » (03/12) : le même travail, sur le fichier tel qu'il s'appelle aujourd'hui (renommé entre-temps ?)."""
    j = core.sql("SELECT * FROM dv_jobs WHERE id=?", (int(jid),), one=True)
    if not j:
        raise ValueError("travail introuvable")
    base, src = suivre_renommage(j["base"]), suivre_renommage(j["src"])
    if not os.path.exists(base):
        cle = _cle_fichier(j["base"])
        base = next((x["p"] for x in core.load_library()["items"] if _cle_fichier(x["p"]) == cle), base)
    opts = json.loads(j["opts"]) if j["opts"] else None
    return ajouter(j["kind"], base, src, mode=mode or j["mode"], force=True, front=True, opts=opts)


def mettre_de_cote(cle, oui=True):
    """« Réglé ou à mettre de côté » (03/12) : le fichier sort de « À regarder » et des « Problèmes » jusqu'à son prochain travail."""
    if oui:
        core.sql("INSERT INTO dv_cote(cle, ts) VALUES(?, ?) ON CONFLICT(cle) DO UPDATE SET ts=excluded.ts", (cle, time.time()))
    else:
        core.sql("DELETE FROM dv_cote WHERE cle=?", (cle,))
    return True


def oublier(ids):
    """Retire de l'historique des travaux terminés (jamais un travail en attente ou en cours). Le dernier verdict de la liste « Contrôler » reste."""
    ids = [int(i) for i in ids][:5000]
    for i in ids:
        core.sql("DELETE FROM dv_jobs WHERE id=? AND status IN ('done','error','cancelled','skipped')", (i,))
    return len(ids)


def detail(jid):
    r = core.sql("SELECT * FROM dv_jobs WHERE id=?", (jid,), one=True)
    if not r:
        return None
    d = dict(r)
    d["result"] = json.loads(d["result"] or "{}")
    d["label"], d["tone"] = LIBELLES.get(d["verdict"] or "", ("", "mute"))
    if d["kind"] in ("check", "fix") and d["status"] == "done":
        d["gene"] = gene(d["verdict"], d["result"].get("synchro"))
    try:                                                     # 21/12 : graphiques (couche livrée, sinon couche mesurée encore en cache)
        res, g = d["result"], []
        livres = (res.get("verification") or {}).get("graphs") or []
        if livres:
            g = [{"nom": n, "titre": titre_graphe(n), "livre": True} for n in livres]
        elif d["status"] == "done" and res.get("cache"):
            cache_ok = (Path(res["cache"]) / "rpu.bin").exists()
            for n in graphes_possibles(res.get("couche"), res["cache"]):
                if cache_ok or (PLANCHES / f"{jid}-g-{n}.png").exists():
                    g.append({"nom": n, "titre": titre_graphe(n)})
            if not g and res.get("couche"):
                d["graphs_perdus"] = True                    # cache nettoyé (10 jours) : il faut recontrôler
        d["graphs"] = g
        d["lum"] = (PLANCHES / f"{jid}-lum.json").exists()
    except Exception:  # noqa: BLE001
        d["graphs"] = []
    return d


def lumiere_courbe(jid):
    f = PLANCHES / f"{int(jid)}-lum.json"
    return json.loads(f.read_text()) if f.exists() else None


def bibliotheque():
    """Fichiers Dolby Vision de la médiathèque, avec le dernier verdict de contrôle."""
    lib = core.load_library()["items"]
    last = {r["path"]: dict(r) for r in core.sql("SELECT * FROM dv_last")}
    last_cle = {_cle_fichier(p): r for p, r in last.items()}
    repares = _repares()
    cotes = {r["cle"]: r["ts"] for r in core.sql("SELECT cle, ts FROM dv_cote")}
    en_file = {r["base"] for r in core.sql("SELECT base FROM dv_jobs WHERE status IN ('queued','running')")}
    out = []
    for x in lib:
        if not str(x.get("vr") or "").lower().startswith("dolby"):
            continue
        l = last.get(x["p"]) or last_cle.get(_cle_fichier(x["p"]))
        if l and abs((l["size"] or 0) - x["sz"]) > 2:      # le fichier a changé depuis le contrôle
            l = None
        g = None
        if l and l["verdict"] == "MONTAGE" and l["job"]:   # la gêne dépend de l'endroit touché : seul ce cas varie
            r = core.sql("SELECT result FROM dv_jobs WHERE id=?", (l["job"],), one=True)
            g = gene("MONTAGE", json.loads((r and r["result"]) or "{}").get("synchro"))
        out.append({"p": x["p"], "n": x["n"], "c": x["c"], "s": x.get("s"), "e": x.get("e"), "sz": x["sz"], "h": x.get("h"), "file": os.path.basename(x["p"]),
                    "v": l["verdict"] if l else "", "sum": l["summary"] if l else "", "ts": l["ts"] if l else None, "job": l["job"] if l else None,
                    "label": LIBELLES.get(l["verdict"], ("", ""))[0] if l else "", "tone": LIBELLES.get(l["verdict"], ("", "mute"))[1] if l else "", "q": x["p"] in en_file})
        if l and l["job"] and l["verdict"] not in ("OK", "DECALE", "VARIABLE"):   # couche fausse : une couche peut-elle être générée depuis le HDR10+ ?
            r = core.sql("SELECT result FROM dv_jobs WHERE id=?", (l["job"],), one=True)
            hp = json.loads((r and r["result"]) or "{}").get("hdr10plus") or {}
            out[-1]["g10"] = (hp.get("sur_coupes") or 0) >= 0.6
        ck = _cle_fichier(x["p"])
        out[-1]["cle"] = ck
        if l and ck in cotes and cotes[ck] >= (l["ts"] or 0):
            out[-1]["cote"] = True
        rp = repares.get(_cle_fichier(x["p"]))
        if rp and not (l and l["verdict"] in ("DECALE", "VARIABLE")):   # réparé, et pas redevenu décalé (originaux remis le 28/11)
            out[-1]["rep"] = rp
        if g and g["court"]:
            out[-1]["label"] += " · " + g["court"]
            out[-1]["tone"] = "mute" if g["tone"] == "ok" else g["tone"]
    out.sort(key=lambda x: (x["c"] != "films", x["n"].lower(), x["s"] or 0, x["e"] or 0))
    return out


_RECH = {"t": 0.0, "poub": []}


def _norm(s):
    """Texte comparable : minuscules, sans accents, ponctuation des noms de fichiers (. _ - ' [ ] ( )) changée en espaces (07/12)."""
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " " + re.sub(r"[\s._\-'’\[\]()+,]+", " ", s).strip() + " "


_RECH_VERROU = threading.Lock()


def rechercher(q, limit=40, k=None):
    """Recherche de fichiers pour l'hybride : médiathèque + téléchargements + « Poubelle » de Sonarr/Radarr + Corbeille et Remplaces de MouFlencoder (24/12).
    07/12 : sans accents ni ponctuation ; un seul parcours des téléchargements à la fois ; mots entiers du NOM d'abord."""
    mots = _norm(q).split()
    if len("".join(mots)) < 2:
        return []
    lib = core.load_library()["items"]
    with _RECH_VERROU:
        _recharger_poubelles()
    res, vus = [], set()
    for x in lib:
        if all(m in _norm(x["p"]) for m in mots):
            res.append({"p": x["p"], "sz": x["sz"], "o": "Médiathèque", "vr": x.get("vr"), "h": x.get("h")})
            vus.add(x["p"])
    for x in _RECH["poub"]:
        if x["p"] not in vus and all(m in _norm(x["p"]) for m in mots):
            res.append(x)
    # d'abord les fichiers dont le NOM contient tous les mots en entier, puis tous les mots en début de mot, puis le reste (dossier) ;
    # 03/12 : « transfor » montrait des One Piece « transformé » avant le Transformers des téléchargements, 13e et caché en bas de liste ;
    # pour la source Dolby Vision, les téléchargements passent devant la médiathèque
    rang = {"Téléchargements": 0, "Poubelle Sonarr/Radarr": 1, "Médiathèque": 2} if k == "src" else {"Médiathèque": 0, "Téléchargements": 1, "Poubelle Sonarr/Radarr": 2}
    rang.update({"Corbeille MouFlencoder": 3, "Remplaces MouFlencoder": 4})

    def niveau(p):
        n = _norm(os.path.basename(p))
        if all(f" {m} " in n for m in mots):
            return 0
        if all(f" {m}" in n for m in mots):
            return 1
        return 2 if all(m in n for m in mots) else 3
    res.sort(key=lambda r: (niveau(r["p"]), rang.get(r["o"], 5), -r["sz"]))
    return [dict(r, file=os.path.basename(r["p"])) for r in res[:limit]]


def _recharger_poubelles():
    if time.time() - _RECH["t"] > 120:
        poub, deja = [], set()
        # 24/12 : aussi la Corbeille et « Remplaces » de MouFlencoder (versions remplacées, plus profondes : Series/Show/Saison)
        for racine, prof, origine in ((Path(core.NAS_ROOT) / "Downloads" / "Poubelle", 3, None), (Path(core.NAS_ROOT) / "Downloads", 3, None),
                                      (core.CORBEILLE, 5, "Corbeille MouFlencoder"), (core.MFE_DIR / "Remplaces", 5, "Remplaces MouFlencoder")):
            for dp, dn, fn in os.walk(racine):
                dn[:] = [d for d in dn if not d.startswith((".", "@"))]
                if dp.count(os.sep) - str(racine).count(os.sep) > prof:
                    dn[:] = []
                for f in fn:
                    if f.lower().endswith((".mkv", ".mp4", ".m2ts", ".ts")):
                        p = os.path.join(dp, f)
                        if p in deja:            # la Poubelle est aussi sous Téléchargements : une seule fois
                            continue
                        deja.add(p)
                        try:
                            poub.append({"p": p, "sz": round(os.path.getsize(p) / 1048576), "o": origine or ("Téléchargements" if "Poubelle" not in p else "Poubelle Sonarr/Radarr")})
                        except OSError:
                            pass
        _RECH.update(t=time.time(), poub=poub)


RACCOURCIS = (("Provisoire", "Downloads/Provisoire"), ("Téléchargements", "Downloads"), ("Poubelle Sonarr/Radarr", "Downloads/Poubelle"),
              ("Films 4k", "Emby-Media/Films 4k"), ("Films HD", "Emby-Media/Films HD"), ("Séries", "Emby-Media/Series"))
VIDEO = (".mkv", ".mp4", ".m2ts", ".ts")


def parcourir(dossier=""):
    """Navigation dans les dossiers du NAS pour choisir un fichier (03/12 : « une case qui me permet d'aller naviguer dans mes dossiers »,
    depuis le téléphone, sans taper de chemin). Un seul dossier lu à la fois (une liste, aucun fichier ouvert) ; jamais en dehors du NAS."""
    racine = os.path.realpath(core.NAS_ROOT)
    d = os.path.realpath(dossier or racine)
    if not (d == racine or d.startswith(racine + os.sep)) or not os.path.isdir(d):
        raise ValueError("dossier introuvable sur le NAS")
    dossiers, fichiers = [], []
    with os.scandir(d) as it:
        for e in it:
            if e.name.startswith((".", "@", "#")):
                continue
            try:
                if e.is_dir():
                    dossiers.append({"n": e.name, "p": e.path})
                elif e.name.lower().endswith(VIDEO) and not e.name.endswith(".mfe.tmp"):
                    st = e.stat()
                    fichiers.append({"n": e.name, "p": e.path, "sz": round(st.st_size / 1048576), "mt": st.st_mtime})
            except OSError:
                pass
    cle = lambda x: x["n"].lower()
    dossiers.sort(key=cle)
    fichiers.sort(key=cle)
    rel = os.path.relpath(d, racine)
    return {"dir": d, "nom": "NAS" if rel == "." else os.path.basename(d), "chemin": "" if rel == "." else rel,
            "parent": None if d == racine else os.path.dirname(d), "dossiers": dossiers[:5000], "fichiers": fichiers[:5000],
            "trop": len(dossiers) > 5000 or len(fichiers) > 5000,
            "raccourcis": [{"n": n, "p": os.path.join(racine, r)} for n, r in RACCOURCIS if os.path.isdir(os.path.join(racine, r))]}


# ---------------------------------------------------------------- analyse d'un fichier
def sonde(path):
    """Identité vidéo d'un fichier : codec, définition, cadence, Dolby Vision, étiquettes HDR."""
    i = dv.info(path)
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt:stream_tags=NUMBER_OF_FRAMES,DURATION",
                        "-show_chapters", "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    js = json.loads(r.stdout or "{}")
    st = (js.get("streams") or [{}])[0]
    m, c = i.get("mastering") or {}, i.get("cll") or {}
    lum = lambda k: round(dv._frac(m[k]), 4) if k in m else None
    return {"codec": st.get("codec_name"), "pix": st.get("pix_fmt"), "w": i["w"], "h": i["h"], "fps": i["fps"], "dur": i["dur"],
            "dv": i["dv_profile"], "dv_compat": i["dv_compat"], "transfer": i["transfer"], "primaries": i["primaries"],
            "mast_max": lum("max_luminance"), "mast_min": lum("min_luminance"), "red_x": round(dv._frac(m["red_x"]), 3) if "red_x" in m else None,
            "maxcll": int(c["max_content"]) if c.get("max_content") else None, "maxfall": int(c["max_average"]) if c.get("max_average") else None,
            "hdr10plus": i["hdr10plus"], "size": os.path.getsize(path), "mtime": os.path.getmtime(path), "info": i,
            "generique": chapitres_generique(js.get("chapters"))}


GENERIQUE = re.compile(r"cr[ée]dit|g[ée]n[ée]rique|end ?titles|closing", re.I)


def chapitres_generique(chapters):
    """Chapitres nommés « Credits », « Générique »… (début, fin en secondes) : on n'y juge pas la synchro (03/12)."""
    return [(float(c["start_time"]), float(c["end_time"])) for c in chapters or []
            if GENERIQUE.search((c.get("tags") or {}).get("title") or "")]


def _etape(step, pct=None):
    ST["step"] = step
    if pct is not None:
        ST["pct"] = pct
    if ST["cancel"]:
        raise Annule("annulé")


def _lancer(cmd, **k):
    p = subprocess.Popen(cmd, start_new_session=True, **k)    # son propre groupe : pause et annulation atteignent aussi ses sous-programmes (mkvmerge de media.py)
    ST["procs"].append(p)
    return p


def _tuer():
    for p in ST["procs"]:
        _signal(p, signal.SIGKILL)
    ST["procs"].clear()


def _signal(p, sig):
    try:
        os.killpg(p.pid, sig)
    except OSError:
        try:
            os.kill(p.pid, sig)
        except OSError:
            pass


def _zone(a, b):
    """Part de la barre d'avancement réservée à l'étape qui commence."""
    PLAGE.update(a=a, b=b)
    ST["pct"] = max(ST["pct"], a)


def _avance(frac):
    ST["pct"] = max(ST["pct"], PLAGE["a"] + (PLAGE["b"] - PLAGE["a"]) * max(0.0, min(1.0, frac)))


LEGERS = ("atelier", "deplacer")   # 08/12 : lancés à la main, rien n'est encodé : Tempo ne les arrête pas, ils passent en tête


def _feu_rouge():
    """Mêmes protections que l'encodage en cours de fichier : pause manuelle (celle du module), jour rouge, Tempo inconnu, Emby qui transcode, chaleur.
    Atelier et déplacements : sans Tempo (comme les remux)."""
    leger = (ST.get("job") or {}).get("kind") in LEGERS
    return "en pause (manuel)" if core.get("dv_paused") else core.hard_block("remux" if leger else "encode")


def _garde(stop):
    """Comme l'encodage : gel immédiat (SIGSTOP) de tout ce qui tourne quand une protection se déclenche, reprise exacte (SIGCONT) ensuite.
    Et le même ralentissement : au-dessus de temp_cible, tout est suspendu, puis repart 3 °C plus bas (contrôle toutes les 0,5 s)."""
    def signal_tous(sig):
        for p in list(ST["procs"]):
            _signal(p, sig)
    r, n, arret, cede = "", 0, False, False
    vu, t_vu = None, time.time()               # surveillant : dernier avancement constaté (30/11, Gaulle bloqué des heures sans rien dire)
    while not stop.is_set():
        try:
            if n % 6 == 0:                             # protections toutes les 3 s
                try:
                    r = _feu_rouge()
                except Exception:  # noqa: BLE001
                    r = ""
            n += 1
            if r == "en pause (manuel)" and not cede and core.slot_owner() == "dv":
                core.slot_free("dv")                   # pause manuelle : le travail gelé cède la place, l'encodage peut tourner
                core.WANT["dv"] = False
                cede = True
            if not r and cede:                         # reprise : seulement quand l'encodage a fini son fichier
                if core.slot_take("dv"):
                    cede = False
                else:
                    r = "un encodage est en cours : reprise juste après"
            t, cible = core.read_temp(), core.get("temp_cible")
            if not r:
                if cible and t is not None and t > cible:
                    arret = True
                elif arret and (not cible or t is None or t <= cible - 3):
                    arret = False
            if r or arret:
                signal_tous(signal.SIGSTOP)            # à chaque tour : un programme lancé entre-temps est suspendu aussi
            else:
                signal_tous(signal.SIGCONT)
            ST["blocked"] = r or ""
            etat = (round(ST["pct"], 2), ST["step"])
            if r or arret or etat != vu:               # gelé exprès, ou ça avance : le compteur repart de zéro
                vu, t_vu = etat, time.time()
            elif time.time() - t_vu > FIGE_MIN * 60 and not ST["cancel"]:
                ST["fige"] = f"Bloqué : plus aucun avancement pendant {FIGE_MIN} min à l'étape « {ST['step'][:120]} ». Travail arrêté, rien n'a été modifié."
                ST["cancel"] = True
                signal_tous(signal.SIGCONT)
                _tuer()
        except Exception:  # noqa: BLE001   base occupée un instant (« database is locked », 03/12) : le gardien ne doit jamais mourir, sinon le travail reste gelé
            pass
        stop.wait(0.5)
    signal_tous(signal.SIGCONT)
    ST["blocked"] = ""


def _attendre_feu():
    while ST["blocked"]:
        if ST["cancel"]:
            raise Annule("annulé")
        time.sleep(2)


def _run(cmd, sortie=None, attendu=None, gui=False, journal=False, **k):
    """Commande suivie : gelable et annulable ; l'avancement vient de la taille du fichier produit (sortie / attendu) ou de mkvmerge --gui-mode."""
    _attendre_feu()
    err = tempfile.TemporaryFile()
    p = _lancer(cmd, stdout=subprocess.PIPE if gui else (err if journal else subprocess.DEVNULL), stderr=err, **k)
    if gui:
        for l in p.stdout:
            l = l.decode(errors="replace")
            if l.startswith("#GUI#progress"):
                try:
                    _avance(int(l.split()[1].rstrip("%")) / 100)
                except (ValueError, IndexError):
                    pass
    else:
        while p.poll() is None:
            if sortie and attendu:
                try:
                    _avance(os.path.getsize(sortie) / attendu * 0.98)
                except OSError:
                    pass
            time.sleep(1)
    p.wait()
    if p in ST["procs"]:
        ST["procs"].remove(p)
    err.seek(0)
    msg = err.read().decode(errors="replace")[-(4000 if journal else 400):]
    err.close()
    if ST["cancel"]:
        raise Annule("annulé")
    _avance(1)
    return p.returncode, msg


def _cle_cache(path, s):
    p5 = "|p5en81" if s.get("p5_en_81") else ""        # couche d'un profil 5 convertie en 8.1 : rangée à part (05/12)
    return hashlib.sha1(f"{path}|{s['size']}|{int(s['mtime'])}|{VERSION_MESURE}{p5}".encode()).hexdigest()[:16]


def _mode_rpu(s):
    """Options de dovi_tool pour extraire la couche : profil 7 → 8.1 (-m 2) ; profil 5 → 8.1 (-m 3) seulement quand il
    sert de source à un hybride (s["p5_en_81"]), car son image en couleurs Dolby (IPT) n'est pas celle d'un HDR10."""
    if s.get("dv") == 7:
        return ["-m", "2"]
    if s.get("dv") == 5 and s.get("p5_en_81"):
        return ["-m", "3"]
    return []


def _flux_hevc(path):
    """Flux HEVC brut (Annex B) de la piste vidéo, sur la sortie du processus, pour dovi_tool.
    MKV : mkvextract recopie les paquets tels quels. Surtout pas ffmpeg + hevc_mp4toannexb : il recopie devant chaque image clé les jeux
    de paramètres de l'en-tête MKV, et quand ils diffèrent de ceux du flux, dovi_tool refuse (« Invalid PPS index », SUPPLY 28/11)
    ou l'image est détruite (QTZ, incident du 28/11). Autres conteneurs : ffmpeg, seule voie."""
    if Path(path).suffix.lower() in (".mkv", ".mk3d"):
        tid = next(t["id"] for t in _pistes(path) if t["type"] == "video")
        try:   # sous-titres texte extraits dans la même lecture, pour le module Coréen (02/12) : jamais bloquant
            import coreen
            extra, fin = coreen.cache_en_passant(path)
        except Exception:  # noqa: BLE001
            extra, fin = [], None
        p = _lancer(NICE + ["mkvextract", "-q", str(path), "tracks", f"{tid}:/dev/stdout"] + extra,   # -q : sinon ses messages se mêlent au flux
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C.UTF-8"))
        if fin:
            ST.setdefault("fin_st", {})[p.pid] = fin
        return p
    return _lancer(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-bsf:v", "hevc_mp4toannexb", "-f", "hevc", "-"],
                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def _fin_flux(ff, ok):
    """Après dovi_tool. mkvextract ne s'arrête pas quand plus personne ne lit sa sortie : en cas d'échec, on l'arrête nous-mêmes."""
    if not ok:
        _signal(ff, signal.SIGKILL)
    try:
        ff.wait(timeout=60)
    except subprocess.TimeoutExpired:
        _signal(ff, signal.SIGKILL)
        ff.wait()
    fin = ST.get("fin_st", {}).pop(ff.pid, None)
    if fin:
        try:
            fin(ok and ff.returncode == 0)
        except Exception:  # noqa: BLE001
            pass
    if ff in ST["procs"]:
        ST["procs"].remove(ff)


class _Bits:
    def __init__(self, b):
        self.b, self.p = re.sub(rb"\x00\x00\x03", b"\x00\x00", b), 0

    def u(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.b[self.p >> 3] >> (7 - (self.p & 7))) & 1)
            self.p += 1
        return v

    def ue(self):
        z = 0
        while self.u(1) == 0:
            z += 1
        return (1 << z) - 1 + self.u(z)


def _sps(b):
    r = _Bits(b)
    r.u(4)
    msl = r.u(3)
    r.u(1)
    r.u(96)
    pp = [(r.u(1), r.u(1)) for _ in range(msl)]
    if msl:
        for _ in range(msl, 8):
            r.u(2)
    for pr, lv in pp:
        r.u(88 if pr else 0)
        r.u(8 if lv else 0)
    sid, cf = r.ue(), r.ue()
    sep = r.u(1) if cf == 3 else 0
    r.ue(), r.ue()
    if r.u(1):
        r.ue(), r.ue(), r.ue(), r.ue()
    r.ue(), r.ue()
    return sid, {"log2": r.ue() + 4, "sep": sep}


def _pps(b):
    r = _Bits(b)
    pid, sid = r.ue(), r.ue()
    return pid, {"sps": sid, "dep": r.u(1), "out": r.u(1), "extra": r.u(3)}


_REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def _rpu_valide(b):
    """RPU intacte : préfixe 0x19, fin 0x80 et somme de contrôle CRC32 (MPEG-2) juste (03/12 : une seule RPU abîmée au milieu
    de Pinocchio 2022 ou de Boston Strangler suffisait à faire échouer toute l'extraction)."""
    raw = re.sub(rb"\x00\x00\x03", b"\x00\x00", bytes(b))
    if len(raw) < 7 or raw[0] != 0x19 or raw[-1] != 0x80:
        return False
    c = zlib.crc32(raw[1:-5].translate(_REV)) ^ 0xFFFFFFFF
    return int(f"{c:032b}"[::-1], 2) == int.from_bytes(raw[-5:-1], "big")


def rpu_par_image(path, out):
    """Couche relue image par image, dans l'ordre d'affichage (03/12, Dexter New Blood SAKADOX : le flux porte une RPU par
    image, 82 280 en tout, mais dovi_tool n'en rend que 81 849 ; les 431 perdues faisaient « glisser » la couche jusqu'à
    16 s, alors que la synchro du fichier est parfaite : 95 % des plans pile une fois relue ainsi).
    Le flux sort de mkvextract tel quel ; pour chaque image : ordre d'affichage (POC des en-têtes HEVC) et sa RPU.
    Renvoie le nombre d'images écrites."""
    tid = next(tr["id"] for tr in _pistes(path) if tr["type"] == "video")
    pr = _lancer(NICE + ["mkvextract", "-q", str(path), "tracks", f"{tid}:/dev/stdout"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    SPS, PPS, pics = {}, {}, []
    st = {"cvs": -1, "lsb": 0, "msb": 0, "premier": True}

    def nal(b):
        if len(b) < 3:
            return
        ty, tid_ = (b[0] >> 1) & 0x3F, (b[1] & 7) - 1
        if ty == 33:
            i, v = _sps(b[2:200]); SPS[i] = v
        elif ty == 34:
            i, v = _pps(b[2:60]); PPS[i] = v
        elif ty <= 21 and b[2] >> 7:
            r = _Bits(b[2:64]); r.u(1)
            if 16 <= ty <= 23:
                r.u(1)
            pp = PPS[r.ue()]; q = SPS[pp["sps"]]
            r.u(pp["extra"]); r.ue()
            if pp["out"]:
                r.u(1)
            if q["sep"]:
                r.u(2)
            idr = ty in (19, 20)
            lsb = 0 if idr else r.u(q["log2"])
            if idr or 16 <= ty <= 18 or (ty == 21 and st["premier"]):
                st["cvs"] += 1; msb = 0
            else:
                M = 1 << q["log2"]
                msb = st["msb"] + M if lsb < st["lsb"] and st["lsb"] - lsb >= M // 2 else st["msb"] - M if lsb > st["lsb"] and lsb - st["lsb"] > M // 2 else st["msb"]
            st["premier"] = False
            if tid_ == 0 and not 6 <= ty <= 9 and ty % 2 == 1 or (tid_ == 0 and ty >= 16):
                st["lsb"], st["msb"] = lsb, msb
            pics.append([st["cvs"], msb + lsb, None])
        elif ty == 62 and pics and pics[-1][2] is None and _rpu_valide(b[2:]):   # RPU abîmée : on garde la précédente (Pinocchio, Boston Strangler)
            pics[-1][2] = bytes(b[2:])
    try:
        buf = b""
        while True:
            ch = pr.stdout.read(1 << 24)
            if not ch:
                break
            buf += ch
            pos = [m.start() for m in re.finditer(rb"\x00\x00\x01", buf)]
            for k in range(len(pos) - 1):
                b = buf[pos[k] + 3:pos[k + 1]]
                nal(b[:-1] if b.endswith(b"\x00") else b)
            buf = buf[pos[-1]:] if pos else buf[-3:]
            if ST["cancel"]:
                raise Annule("annulé")
        if buf.startswith(b"\x00\x00\x01"):
            nal(buf[3:])
    finally:
        _fin_flux(pr, True)
        if pr in ST["procs"]:
            ST["procs"].remove(pr)
    ordre = sorted(range(len(pics)), key=lambda i: (pics[i][0], pics[i][1]))
    prev, n = next((pics[i][2] for i in ordre if pics[i][2]), None), 0
    with open(out, "wb") as o:
        for i in ordre:
            x = pics[i][2] or prev
            if x is None:
                continue
            o.write(b"\x00\x00\x00\x01" + x)
            prev, n = x, n + 1
    return n


def mesurer(path, s, rpu=False, libelle="", p0=0.0, p1=100.0, cpu=False, lum=True):
    """Une lecture du fichier : petites images 64x36 -> par image Y, U, V moyens et saut avec l'image d'avant (statistiques),
    et, si rpu, la couche DV (HEVC : copie du flux vers dovi_tool ; AV1 : passage par un petit encodage x265 qui garde la couche).
    Résultat mis en cache (chemin, taille, date) : une analyse puis une fabrication ne relisent pas deux fois le film."""
    _zone(p0, p1)
    d = CACHE / _cle_cache(path, s)
    d.mkdir(parents=True, exist_ok=True)
    fs, fr = d / "stats.bin", d / "rpu.bin"
    if fs.exists() and (not rpu or fr.exists()):
        _avance(1)
        _etape(f"{libelle} : déjà mesuré (repris du cache)")
        return d
    _attendre_feu()
    attendu = max(1, int(s["dur"] * dv._frac(s["fps"])))
    hw = not cpu and (s["codec"] in ("hevc", "av1", "vp9") or (s["codec"] == "h264" and "10" not in (s["pix"] or "")))
    av1_rpu = rpu and s["codec"] == "av1"
    if rpu and s["codec"] not in ("hevc", "av1"):
        raise RuntimeError(f"couche Dolby Vision illisible dans un flux {s['codec']}")
    pre = ["-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"] if hw else []
    lum_pas = 0
    if av1_rpu:
        petit = "scale_vaapi=w=256:h=108:format=p010,hwdownload,format=p010le" if hw else "scale=256:108,format=p010le"
        filt = ["-filter_complex", f"[0:v:0]{petit},split=2[a][b];[b]scale={W}:{H}[b2]",
                "-map", "[b2]", "-fps_mode", "passthrough", "-f", "rawvideo", "-", "-map", "[a]", "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                "-x265-params", "log-level=error:pools=2:frame-threads=1:vbv-maxrate=5000:vbv-bufsize=5000:hrd=1", "-dolbyvision", "1", "-f", "hevc", str(d / "petit.hevc")]
    else:
        vf = f"scale_vaapi=w={W}:h={H}:format=p010,hwdownload,format=p010le" if hw else f"scale={W}:{H},format=p010le"
        filt = ["-map", "0:v:0", "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
        if lum and s.get("transfer") == "smpte2084" and not (d / "lum.bin").exists():
            # 21/12 : lumière réelle de l'image (nits), une image par seconde, dans la même lecture (rien de plus lu sur le NAS)
            pas = max(1, round(dv._frac(s["fps"]) or 24))
            grand = "scale_vaapi=w=1920:h=1080:format=p010,hwdownload,format=p010le" if hw else "scale=1920:1080"
            filt = ["-filter_complex", f"[0:v:0]split=2[m][k];[m]{vf}[o];[k]select=not(mod(n\\,{pas})),{grand},format=yuv420p16le,"
                    f"lutyuv=y={PQ_NITS},signalstats,metadata=print:file={d / 'lum.txt'},nullsink",
                    "-map", "[o]", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
            (d / "lum.txt").unlink(missing_ok=True)
            lum_pas = pas
    cmd = NICE + ["ffmpeg", "-v", "error", "-nostdin", "-y"] + pre + ["-i", str(path)] + filt
    th, err_rpu = None, []
    if rpu and not av1_rpu and not fr.exists():                 # déjà extraite par extraire_couche() : pas deux fois
        prof = _mode_rpu(s)                                     # profil 7 (Blu-ray complet) : converti en 8.1, la couche FEL/MEL est abandonnée

        def couche():
            ff = _flux_hevc(path)
            r = subprocess.run([DOVI] + prof + ["extract-rpu", "-", "-o", str(fr) + ".part"], stdin=ff.stdout, capture_output=True, text=True)
            ff.stdout.close()
            _fin_flux(ff, r.returncode == 0)
            if r.returncode or not Path(str(fr) + ".part").exists():
                err_rpu.append((r.stderr or r.stdout)[-300:])
        th = threading.Thread(target=couche, daemon=True)
        th.start()
    ys, us, vs, ds = (array.array("f") for _ in range(4))
    errf = tempfile.TemporaryFile()             # jamais un tuyau lu à la fin : plein (64 Ko d'avertissements), il bloque ffmpeg pour toujours
    proc = _lancer(cmd, stdout=subprocess.PIPE, stderr=errf, bufsize=TF * 256)
    prec, t_lect = None, time.time()
    while True:
        b = proc.stdout.read(TF)
        if len(b) < TF:
            break
        y = FY.unpack_from(b)
        uv = FUV.unpack_from(b, TY)
        ys.append(sum(y) / (64 * W * H))
        us.append(sum(uv[0::2]) / (64 * W * H / 4))
        vs.append(sum(uv[1::2]) / (64 * W * H / 4))
        ds.append(sum(abs(a - c) for a, c in zip(y, prec)) / (64 * W * H) if prec else 0.0)
        prec = y
        n = len(ys)
        if n % 240 == 0:
            ecoule = time.time() - t_lect
            reste = f", environ {max(1, round((attendu - n) * ecoule / n / 60))} min restantes" if n >= 2400 and n < attendu else ""
            _etape(f"{libelle} — {n:,} / {attendu:,} images{reste}".replace(",", " "))
            _avance(n / attendu)
    proc.wait()
    errf.seek(0)
    errs = errf.read().decode(errors="replace")[-400:]
    errf.close()
    if th:
        th.join()
    ST["procs"].clear()
    if ST["cancel"]:
        raise Annule("annulé")
    if lum_pas and (proc.returncode or not ys):              # la mesure de lumière ne doit jamais coûter le contrôle : on relit sans elle
        (d / "lum.txt").unlink(missing_ok=True)
        Path(str(fr) + ".part").unlink(missing_ok=True)
        ST["pct"] = p0
        return mesurer(path, s, rpu, libelle, p0, p1, cpu=cpu, lum=False)
    if not ys:
        if hw:                                               # décodage GPU refusé : on refait au processeur
            Path(str(fr) + ".part").unlink(missing_ok=True)
            ST["pct"] = p0
            return mesurer(path, s, rpu, libelle + " (processeur)", p0, p1, cpu=True)
        raise RuntimeError("lecture de la vidéo impossible : " + errs)
    if av1_rpu:
        r = subprocess.run([DOVI, "extract-rpu", str(d / "petit.hevc"), "-o", str(fr) + ".part"], capture_output=True, text=True)
        (d / "petit.hevc").unlink(missing_ok=True)
        if r.returncode:
            err_rpu.append(r.stderr[-300:])
    if rpu and not fr.exists():
        if err_rpu:
            raise RuntimeError("extraction de la couche Dolby Vision impossible : " + err_rpu[0])
        os.replace(str(fr) + ".part", fr)
    if rpu and not av1_rpu and Path(path).suffix.lower() in (".mkv", ".mk3d"):
        try:                       # couche du même fichier mais pas autant d'images que la vidéo : dovi_tool en a peut-être perdu
            n_r = info_couche(fr)["frames"]
            if n_r and abs(n_r - len(ys)) > 2:
                _etape("La couche n'a pas autant d'images que la vidéo : je la relis image par image")
                tmp = Path(str(fr) + ".img")
                if rpu_par_image(path, tmp) == len(ys) and info_couche(tmp)["frames"] == len(ys):
                    os.replace(fr, d / "rpu-dovi_tool.bin")
                    os.replace(tmp, fr)
                for x in d.glob("rpu.bin.*"):          # plans et réglages calculés sur l'ancienne couche
                    x.unlink(missing_ok=True)
                else:
                    tmp.unlink(missing_ok=True)
        except Annule:
            raise
        except Exception:  # noqa: BLE001
            pass
    with open(fs, "wb") as f:
        f.write(struct.pack("<I", len(ys)))
        for a in (ys, us, vs, ds):
            a.tofile(f)
    if lum_pas:
        try:
            lumiere_ecrire(d, lum_pas, len(ys))
        except Exception:  # noqa: BLE001
            pass
    return d


def lire_stats(d):
    with open(d / "stats.bin", "rb") as f:
        n = struct.unpack("<I", f.read(4))[0]
        out = []
        for _ in range(4):
            a = array.array("f")
            a.fromfile(f, n)
            out.append(a)
    return out


# ---------------------------------------------------------------- lumière et réglages HDR (21/12)
def lumiere_ecrire(d, pas, n_video):
    """lum.txt (signalstats d'une image sur `pas`, valeurs en nits x 6,5535) -> lum.bin : pas, puis pic et moyenne (nits) de chaque image mesurée."""
    pic, moy = array.array("f"), array.array("f")
    cur = {}
    with open(d / "lum.txt") as f:
        for l in f:
            if l.startswith("frame:"):
                if "YMAX" in cur and "YAVG" in cur:
                    pic.append(cur["YMAX"] / 6.5535)
                    moy.append(cur["YAVG"] / 6.5535)
                cur = {}
            elif "signalstats.YMAX=" in l or "signalstats.YAVG=" in l:
                k, v = l.strip().split("signalstats.", 1)[1].split("=", 1)
                cur[k] = float(v)
    if "YMAX" in cur and "YAVG" in cur:
        pic.append(cur["YMAX"] / 6.5535)
        moy.append(cur["YAVG"] / 6.5535)
    attendu = (n_video + pas - 1) // pas
    if abs(len(pic) - attendu) > 2:                  # mesure incomplète : on n'en garde rien plutôt qu'un faux pic
        raise RuntimeError(f"lumière : {len(pic)} images mesurées pour {attendu}")
    with open(d / "lum.bin", "wb") as f:
        f.write(struct.pack("<II", pas, len(pic)))
        pic.tofile(f)
        moy.tofile(f)
    (d / "lum.txt").unlink(missing_ok=True)


def lumiere_lire(d):
    try:
        with open(Path(d) / "lum.bin", "rb") as f:
            pas, n = struct.unpack("<II", f.read(8))
            pic, moy = array.array("f"), array.array("f")
            pic.fromfile(f, n)
            moy.fromfile(f, n)
        return pas, pic, moy
    except (OSError, EOFError, struct.error):
        return None


def lumiere_resume(d, fps, points=1200):
    """Résumé de la lumière mesurée + courbe réduite pour la page (pic et moyenne les plus hauts de chaque tranche)."""
    lu = lumiere_lire(d)
    if not lu:
        return None
    pas, pic, moy = lu
    n = len(pic)
    if not n:
        return None
    i_pic = max(range(n), key=pic.__getitem__)
    i_moy = max(range(n), key=moy.__getitem__)
    tri = sorted(pic)
    t = max(1, -(-n // points))
    courbe = [[round(i * pas / fps, 1), round(max(pic[i:i + t]), 1), round(max(moy[i:i + t]), 1)] for i in range(0, n, t)]
    return {"pas": pas, "mesures": n, "maxcll": round(pic[i_pic]), "maxcll_t": round(i_pic * pas / fps), "maxfall": round(moy[i_moy]),
            "maxfall_t": round(i_moy * pas / fps), "p99": round(tri[min(n - 1, int(n * 0.99))]), "mediane": round(tri[n // 2]),
            "moyenne": round(sum(moy) / n, 1), "courbe": courbe}


def _n(x):
    return "?" if x is None else f"{x:g}" if isinstance(x, (int, float)) and x < 10 else f"{round(x)}"


def l6_du_fichier(s):
    """Le L6 attendu d'après les étiquettes HDR10 du fichier (mastering + MaxCLL/MaxFALL), ou None si le fichier n'en a pas."""
    if not s.get("mast_max") or s.get("maxcll") is None or s.get("maxfall") is None:
        return None
    return {"mast_min": float(s.get("mast_min") or 0.0001), "mast_max": float(s["mast_max"]), "maxcll": float(s["maxcll"]), "maxfall": float(s["maxfall"])}


def meme_l6(a, b):
    return bool(a and b) and abs(a["mast_max"] - b["mast_max"]) <= 1 and abs((a["maxcll"] or 0) - (b["maxcll"] or 0)) <= 1 \
        and abs((a["maxfall"] or 0) - (b["maxfall"] or 0)) <= 1


def l6_editeur(l6):
    return {"max_display_mastering_luminance": int(round(l6["mast_max"])), "min_display_mastering_luminance": max(1, int(round(l6["mast_min"] * 10000))),
            "max_content_light_level": int(round(l6["maxcll"] or 0)), "max_frame_average_light_level": int(round(l6["maxfall"] or 0))}


def texte_l6(l6):
    return f"MaxCLL {_n(l6['maxcll'])} / MaxFALL {_n(l6['maxfall'])} nits, écran d'étalonnage {_n(l6['mast_max'])} nits"


def texte_trims(ic):
    t = []
    if ic.get("l2"):
        t.append("L2 pour les écrans de " + ", ".join(map(str, ic["l2"])) + " nits")
    if ic.get("l8"):
        t.append("L8 pour " + ", ".join(map(str, ic["l8"])) + " nits")
    return " ; ".join(t)


def controles_hdr(ic, s, lum=None):
    """Contrôles d'information sur les réglages de la couche et la lumière de l'image (ne changent jamais un verdict)."""
    ctl = []
    c = lambda nom, etat, texte: ctl.append({"nom": nom, "etat": etat, "texte": texte})
    if ic and ic.get("cm"):
        c("Version de la couche", "ok", f"CM v{ic['cm']} : " + ("version récente, avec des réglages fins par type d'écran (L8)."
                                                             if ic["cm"].startswith("4") else "version classique, la plus courante sur les Blu-ray."))
    if ic:
        tr = texte_trims(ic)
        c("Réglages par écran (trims)", "ok" if tr else "mute",
          f"{tr} : la télé choisit celui qui correspond à sa luminosité, comme l'a voulu l'étalonneur." if tr else
          "Aucun : la télé adapte l'image toute seule (courant pour les WEB-DL et les couches générées).")
        l6, f6 = ic.get("l6v"), l6_du_fichier(s)
        if not l6:
            c("L6 face au HDR10", "mute", "La couche n'a pas de L6 fixe" + (" (il change selon les scènes)." if "variable" in (ic.get("l6") or "") else "."))
        elif not f6:
            c("L6 face au HDR10", "mute", f"L6 de la couche : {texte_l6(l6)}. Le fichier n'a pas d'étiquettes MaxCLL/MaxFALL HDR10 : rien à comparer.")
        elif meme_l6(l6, f6):
            c("L6 face au HDR10", "ok", f"Identique aux étiquettes HDR10 du fichier ({texte_l6(l6)}).")
        else:
            c("L6 face au HDR10", "warn", f"Le L6 de la couche ({texte_l6(l6)}) n'est pas celui du HDR10 du fichier ({texte_l6(f6)}). "
              "Sans danger pour l'image ; certaines télés s'en servent pour adapter la luminosité. Signe fréquent d'une couche venue d'une "
              "autre version : un hybride MouFlencoder l'aligne sur le HDR10.")
    if lum:
        f = s.get("maxcll")
        h1, h2 = (fmt_hm(lum[k]).replace(" ", "\u00a0") for k in ("maxcll_t", "maxfall_t"))
        base = (f"Mesuré sur une image par seconde : pic {lum['maxcll']} nits (à {h1}), image la plus lumineuse en moyenne "
                f"{lum['maxfall']} nits (à {h2}), 99 % des images sous {lum['p99']} nits.")
        if not f:
            c("Lumière réelle de l'image", "mute", base + " Le fichier n'annonce pas de MaxCLL : rien à comparer.")
        elif lum["maxcll"] > f * 1.15 + 10:
            c("Lumière réelle de l'image", "warn", base + f" C'est plus que le MaxCLL annoncé par le fichier ({f} nits). Courant sur les disques et sans "
              "danger pour la couche Dolby Vision ; seule une télé qui se fie au MaxCLL (HDR10 seul) peut écraser les passages les plus lumineux.")
        else:
            c("Lumière réelle de l'image", "ok", base + f" Cohérent avec le MaxCLL annoncé ({f} nits).")
    return ctl


def controles_hdr_fabrique(ic, attendu):
    """Problèmes de réglages dans la couche d'un fichier fabriqué (liste vide = conforme)."""
    pb = []
    if attendu.get("cm") and ic.get("cm") != attendu["cm"]:
        pb.append(f"version de la couche changée (CM v{ic.get('cm')} au lieu de v{attendu['cm']})")
    for k, nom in (("l2", "L2"), ("l8", "L8")):
        if (ic.get(k) or []) != (attendu.get(k) or []):
            pb.append(f"trims {nom} perdus ou changés ({ic.get(k) or 'aucun'} au lieu de {attendu.get(k) or 'aucun'})")
    if attendu.get("l6v") and not meme_l6(ic.get("l6v"), attendu["l6v"]):
        pb.append(f"L6 inattendu ({texte_l6(ic['l6v']) if ic.get('l6v') else 'absent'} au lieu de {texte_l6(attendu['l6v'])})")
    return pb


GRAPHES = {"l1": "Luminosité de la couche, image par image (L1)", "h10": "HDR10+ (réglages dynamiques)"}


def graphes_possibles(ic, d=None):
    l = ["l1"] + [f"l2-{t}" for t in (ic or {}).get("l2") or [] if t in (100, 300, 600, 1000, 2000, 4000)]
    if d and (Path(d) / "hdr10plus.json").exists():
        l.append("h10")
    return l


def titre_graphe(nom):
    return GRAPHES.get(nom) or (f"Trims pour un écran de {nom[3:]} nits (L2)" if nom.startswith("l2-") else nom)


def tracer(nom, rpu, h10, titre, out):
    """Graphique de dovi_tool / hdr10plus_tool (environ 1 s). Renvoie le chemin du PNG ou None."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if nom == "h10":
        if not h10 or not Path(h10).exists():
            return None
        cmd = [HDR10P, "plot", "-i", str(h10), "-t", titre, "-o", str(out)]
    else:
        if not rpu or not Path(rpu).exists():
            return None
        cmd = [DOVI, "plot", "-i", str(rpu), "-t", titre, "-o", str(out)]
        if nom.startswith("l2-"):
            cmd += ["-p", "l2", "--target-nits", nom[3:]]
    r = subprocess.run(NICE + cmd, capture_output=True, timeout=300)
    return out if r.returncode == 0 and out.exists() else None


def graphe(jid, nom):
    """PNG d'un graphique d'un travail : déjà fait, sinon tracé depuis le cache des mesures (s'il n'a pas été nettoyé)."""
    if not re.fullmatch(r"l1|h10|l2-\d{3,4}", nom or ""):
        return None
    f = PLANCHES / f"{int(jid)}-g-{nom}.png"
    if f.exists():
        return f
    r = core.sql("SELECT base, result FROM dv_jobs WHERE id=?", (int(jid),), one=True)
    if not r:
        return None
    d = (json.loads(r["result"] or "{}")).get("cache")
    if not d:
        return None
    return tracer(nom, Path(d) / "rpu.bin", Path(d) / "hdr10plus.json", os.path.basename(r["base"])[:120], f)


def info_couche(rpu):
    """Résumé de la couche (dovi_tool info) + liste des images qui ouvrent un plan."""
    r = subprocess.run([DOVI, "info", "-i", str(rpu), "-s"], capture_output=True, text=True, timeout=600)
    t = r.stdout
    val = lambda k: next((l.split(":", 1)[1].strip() for l in t.splitlines() if l.strip().startswith(k) and ":" in l), "")
    lignes = t.splitlines()
    if not val("L6 metadata") and "L6 metadata" in (l.strip() for l in lignes):   # L6 qui change selon les scènes : un bloc de lignes, sans « : »
        i, n = [l.strip() for l in lignes].index("L6 metadata") + 1, 0
        while i + n < len(lignes) and lignes[i + n].startswith("    "):
            n += 1
        t += f"\n  L6 metadata: variable selon les scènes ({n} valeurs)"
    sc = Path(str(rpu) + ".scenes")
    if not sc.exists():
        subprocess.run([DOVI, "export", "-i", str(rpu), "-d", "scenes=" + str(sc)], capture_output=True, timeout=600)
    scenes = [int(x) for x in sc.read_text().split() if x.strip().isdigit()] if sc.exists() else []
    l5 = val("L5 offsets")
    nb = lambda k, txt: (lambda m: float(m.group(1)) if m else None)(re.search(k + r":\s*([\d.]+)", txt or ""))
    l6t, l1t = val("L6 metadata"), val("RPU content light level (L1)")
    m6 = re.search(r"([\d.]+)/([\d.]+) nits", l6t)
    trims = lambda k: [int(x) for x in re.findall(r"(\d+) nits", val(k))]
    cm = re.search(r"CM v([\d.]+)", val("DM version"))
    return {"frames": int(val("Frames") or 0), "profile": val("Profile"), "dm": val("DM version"), "shots": len(scenes), "mastering": val("RPU mastering display"),
            "l6": val("L6 metadata"), "l5": l5, "scenes": scenes,
            # 21/12 : réglages de la couche lus un par un (version CM, trims, L6, lumière annoncée par le L1)
            "cm": cm.group(1) if cm else "", "l2": trims("L2 trims"), "l8": trims("L8 trims"),
            "l6v": {"mast_min": float(m6.group(1)), "mast_max": float(m6.group(2)), "maxcll": nb("MaxCLL", l6t), "maxfall": nb("MaxFALL", l6t)}
            if m6 else None,
            "l1v": {"maxcll": nb("MaxCLL", l1t), "maxfall": nb("MaxFALL", l1t)} if l1t else None}


def nature_couche(rpu, ic):
    """Couche « générée » : réglages de luminosité (L1) presque fixes sur tout le film, souvent avec des coupes artificielles à intervalle régulier."""
    out = Path(str(rpu) + ".l1.csv")
    if not out.exists():
        subprocess.run([DOVI, "export", "-i", str(rpu), "-l", "level1=" + str(out)], capture_output=True, timeout=600)
    ch, dist, prec = 0, set(), None
    try:
        with open(out) as f:
            next(f, None)
            for l in f:
                v = l.strip().split(",", 1)[-1]
                dist.add(v)
                if prec is not None and v != prec:
                    ch += 1
                prec = v
    except OSError:
        return {"mesure": False}
    sc = [x for x in ic.get("scenes", []) if x > 0]
    ecarts = Counter(sc[i] - sc[i - 1] for i in range(1, len(sc)))
    grands = Counter({e: k for e, k in ecarts.items() if e >= 1000})
    reg = bool(grands) and grands.most_common(1)[0][1] >= max(3, 0.5 * sum(grands.values()))   # ex. une coupe toutes les 20 000 images
    n = ic.get("frames") or 1
    return {"mesure": True, "l1_changements": ch, "l1_distincts": len(dist), "coupes_regulieres": reg, "fixe": ch <= max(30, n // 3000)}


def expliquer(verdict, phrase, s, ic, nat, a, n_video):
    """Verdict et phrase compréhensibles pour les cas particuliers."""
    fps = dv._frac(s.get("fps") or "24000/1001") or 23.976
    ch = nat.get("l1_changements")
    if nat.get("fixe"):
        if verdict in ("INCOMPATIBLE", "INCERTAIN", "DECALE", "VARIABLE", "MONTAGE"):
            verdict = "GENEREE"
            phrase = (f"Couche générée automatiquement, presque fixe : {ch} changement{'s' if ch > 1 else ''} de réglage de luminosité sur tout le fichier"
                      + (", coupes artificielles à intervalle régulier" if nat.get("coupes_regulieres") else "")
                      + ". Elle ne suit pas les scènes : il n'y a rien à caler ni à corriger, l'image est quasiment celle du HDR10.")
        elif verdict == "OK":
            phrase += f" Remarque : couche presque fixe ({ch} changement{'s' if ch > 1 else ''} de réglage sur tout le fichier) : bien calée, mais elle apporte peu par rapport au HDR10."
    elif verdict == "INCERTAIN" and a.get("n_coupes", 99) < 30:
        phrase = (f"Très peu de changements de plan dans l'image ({a.get('n_coupes')}) : film en plans-séquences (comme 1917) ou très sombre. "
                  "La synchro ne peut pas être vérifiée ; ce n'est pas un défaut du fichier.")
    d = (ic.get("frames") or 0) - n_video
    if d and ic.get("frames"):
        sec = abs(d) / fps
        duree = f"{abs(d)} image{'s' if abs(d) > 1 else ''}, {sec:.2f} s" if sec < 10 else f"{abs(d)} images, {sec:.0f} s"
        if d > 0:
            phrase += f" La couche est plus longue que la vidéo ({duree}) : le surplus est simplement ignoré."
        else:
            phrase += f" La couche est plus courte que la vidéo ({duree}) : les dernières images n'ont pas de réglage Dolby Vision propre."
        if sec > 10:
            phrase += " Un tel écart laisse penser à une autre version du film."
    p, cpt = s.get("dv"), s.get("dv_compat")
    if p == 5:
        phrase += " Profil 5 : pas d'image HDR10 de secours, sur une télé sans Dolby Vision les couleurs seront fausses (violet, vert)."
    elif p == 7:
        phrase += " Profil 7 (Blu-ray complet, deux couches) : la Shield et Emby ne lisent que la couche principale, rien de faux pour toi."
    elif cpt in (2, 4):
        phrase += f" Profil {p}.{cpt} : couche prévue pour une image {'SDR' if cpt == 2 else 'HLG'}, pas pour du HDR10."
    return verdict, phrase


def coupes(ds):
    """Vraies coupes : saut brutal de l'image, nettement au-dessus de son voisinage."""
    out = []
    n = len(ds)
    for i in range(1, n - 1):
        v = ds[i]
        if v < 6 or v < ds[i - 1] or v < ds[i + 1]:
            continue
        loc = sorted(list(ds[max(0, i - 12):i]) + list(ds[i + 1:i + 13]))
        fond = loc[len(loc) // 2] if loc else 0
        if v > 3.5 * max(fond, 0.8):
            out.append(i)
    return out


def aligner(S, C, n_r, n_v):
    """Carte de synchro entre une couche (plans S, n_r images) et une vidéo (coupes C, n_v images), morceau par morceau."""
    S = [s for s in S if s > 0]
    res = {"n_plans": len(S), "n_coupes": len(C), "n_couche": n_r, "n_video": n_v, "segments": []}
    if len(S) < 30 or len(C) < 30:
        res.update(verdict="INCERTAIN", pile=0.0, phrase="Trop peu de changements de plan pour conclure (film très calme ou très sombre).")
        return res
    maxoff = max(400, abs(n_v - n_r) + 400)
    Cs, Cset = sorted(C), set(C)
    hist = Counter()
    for s in S:
        lo, hi = bisect.bisect_left(Cs, s - maxoff), bisect.bisect_right(Cs, s + maxoff)
        for c in Cs[lo:hi]:
            hist[c - s] += 1
    cands = [d for d, k in hist.most_common(16) if k >= max(6, 0.015 * len(S))]
    lab, cur = [], None
    for s in S:
        m = [d for d in cands if s + d in Cset]
        if not m:
            continue
        d = cur if cur in m else max(m, key=lambda x: hist[x])
        lab.append((s, d))
        cur = d
    runs = []
    for s, d in lab:
        if runs and runs[-1]["d"] == d:
            runs[-1]["e"], runs[-1]["n"] = s, runs[-1]["n"] + 1
        else:
            runs.append({"d": d, "b": s, "e": s, "n": 1})
    for seuil in (2, 4, 8):                      # on efface les coïncidences isolées, puis on recolle les morceaux voisins de même décalage
        runs = [r for r in runs if r["n"] >= seuil] or runs[:1]
        fus = []
        for r in runs:
            if fus and fus[-1]["d"] == r["d"]:
                fus[-1]["e"], fus[-1]["n"] = r["e"], fus[-1]["n"] + r["n"]
            else:
                fus.append(dict(r))
        runs = fus
    if not runs:
        res.update(verdict="INCOMPATIBLE", pile=0.0, phrase="Aucun plan de la couche ne tombe sur une vraie coupe de la vidéo.")
        return res
    runs[0]["b"] = 0
    segs = []
    for k, r in enumerate(runs):
        fin = runs[k + 1]["b"] if k + 1 < len(runs) else n_r
        tot = sum(1 for s in S if r["b"] <= s < fin) or 1
        segs.append({"debut": r["b"], "fin": fin, "d": r["d"], "pile": round(r["n"] / tot, 3), "plans": tot})
    pile = sum(r["n"] for r in runs) / len(S)
    carte = construire_carte(segs, n_r, n_v)
    dup = sum(1 for j in range(1, n_v) if carte[j] == carte[j - 1])
    sauts = sum(max(0, carte[j] - carte[j - 1] - 1) for j in range(1, n_v))
    tete = segs[0]["d"]
    res.update(segments=segs, pile=round(pile, 3), images_sans_donnees=dup, images_ignorees=sauts)
    milieu_ins = sum(max(0, segs[k + 1]["d"] - segs[k]["d"]) for k in range(len(segs) - 1))
    milieu_ret = sum(max(0, segs[k]["d"] - segs[k + 1]["d"]) for k in range(len(segs) - 1))
    res["insere"], res["retire"] = milieu_ins, milieu_ret
    if pile < 0.35:
        res.update(verdict="INCOMPATIBLE", phrase=f"Seulement {pile * 100:.0f} % des plans de la couche tombent sur une vraie coupe : la couche ne correspond pas à ce montage (autre version du film ?).")
    elif len(segs) == 1 and tete == 0:
        res.update(verdict="OK", phrase=f"Synchro parfaite : {pile * 100:.0f} % des plans tombent pile sur une vraie coupe.")
    elif len(segs) == 1:
        res.update(verdict="DECALE", phrase=phrase_decalage(tete) + f" ({pile * 100:.0f} % des plans pile une fois recalée).")
    elif milieu_ins <= 48 and milieu_ret <= 48:
        res.update(verdict="VARIABLE", phrase=f"Le décalage change {len(segs) - 1} fois en cours de route (quelques images en plus ou en moins) : réparable morceau par morceau ({pile * 100:.0f} % des plans pile).")
    else:
        res.update(verdict="MONTAGE", phrase=f"Les montages diffèrent : {milieu_ins / 23.976:.0f} s de vidéo en plus et {milieu_ret / 23.976:.0f} s en moins par rapport à la couche. "
                                             "Les scènes ajoutées n'auraient aucune donnée Dolby Vision : réparation déconseillée.")
    return res


def phrase_decalage(d):
    if d == 0:
        return "Synchro : rien à décaler"
    s = f"{abs(d)} image{'s' if abs(d) > 1 else ''} ({abs(d) / 23.976:.2f} s)"
    return (f"La couche est EN AVANCE de {s} : elle change de réglage avant la coupe. Correction : lui ajouter {abs(d)} image(s) au début" if d > 0 else
            f"La couche est EN RETARD de {s} : elle change de réglage après la coupe. Correction : lui retirer {abs(d)} image(s) au début")


def glissement(S, C, n_r, n_v, fps=23.976):
    """Couche qui glisse peu à peu (03/12, Dexter New Blood SAKADOX : 0 s au début, 16 s à la fin, faite pour une version qui
    défile à une autre vitesse). Ni décalage fixe ni sauts nets : aligner() n'y voit rien (moins de 1 % des plans pile).
    Tranches de 2 minutes : meilleur décalage de chacune, puis droite robuste (pente médiane) ; glissement si la plupart des
    tranches tombent sur la droite et que l'écart total dépasse 2 s."""
    S = [s for s in S if s > 0]
    if len(S) < 60 or len(C) < 60:
        return None
    Cs, W, marge = sorted(C), int(fps * 120), abs(n_v - n_r) + 900
    pts, hs = [], []
    for w0 in range(0, n_r, W):
        P = [s for s in S if w0 <= s < w0 + W]
        h = Counter()
        for s in P:
            for c in Cs[bisect.bisect_left(Cs, s - marge):bisect.bisect_right(Cs, s + marge)]:
                h[c - s] += 1
        if len(P) >= 8:
            hs.append((w0 + W / 2, h, len(P)))
        if h:
            d, k = h.most_common(1)[0]
            if k >= 3 and k >= 0.12 * len(P):
                pts.append((w0 + W / 2, d))
    if len(pts) < 6 or len(hs) < 8:
        return None
    pentes = sorted((pts[j][1] - pts[i][1]) / (pts[j][0] - pts[i][0]) for i in range(len(pts)) for j in range(i + 1, len(pts)) if pts[j][0] - pts[i][0] >= W * 3)
    if not pentes:
        return None
    a = pentes[len(pentes) // 2]
    b = sorted(d - a * x for x, d in pts)[len(pts) // 2]
    # seconde passe : chaque tranche a-t-elle un vrai pic tout près de la droite ? (mesures bruitées, Dexter S01E08)
    dedans = 0
    for x, h, n in hs:
        y = a * x + b
        pic = max((sum(h.get(d + e, 0) for e in (-1, 0, 1)) for d in range(int(y) - 24, int(y) + 25)), default=0)
        dedans += pic >= 3 and pic >= 0.12 * n
    d0, d1 = b, a * n_r + b
    if dedans < 0.6 * len(hs) or abs(d1 - d0) < 2 * fps:
        return None
    pts, dedans = hs, [None] * dedans
    return {"debut": round(d0 / fps, 1), "fin": round(d1 / fps, 1), "pente": a, "tranches": len(pts), "sur_la_droite": len(dedans)}


def segments_glissement(S, C, n_r, n_v, g, fps=23.976):
    """Réparation d'une couche qui glisse (03/12, Dexter New Blood) : chaque plan de la couche est rattaché à la vraie coupe
    la plus proche de la droite du glissement (30 images au plus), en gardant seulement les rattachements d'accord avec
    leurs voisins ; un morceau de carte par plan retrouvé. Banc du 03/12 (3 épisodes) : 1 % des plans pile avant,
    63 à 67 % après, synchro jugée parfaite."""
    a, b = g["pente"], g["debut"] * fps
    S = [s for s in S if s > 0]
    Cs = sorted(C)
    anc = []
    for s in S:
        y = s + a * s + b
        cand = Cs[bisect.bisect_left(Cs, y - 30):bisect.bisect_right(Cs, y + 30)]
        if cand:
            c = min(cand, key=lambda x: abs(x - y))
            anc.append((s, c - s))
    bons = [(s, d) for k, (s, d) in enumerate(anc) if abs(d - statistics.median(x[1] for x in anc[max(0, k - 6):k + 7])) <= 2]
    segs = []
    for s, d in bons:
        if not segs:
            segs.append({"debut": 0, "d": d})
        elif d != segs[-1]["d"]:
            segs.append({"debut": s, "d": d})
    for k, sg in enumerate(segs):
        sg["fin"] = segs[k + 1]["debut"] if k + 1 < len(segs) else n_r
    if not segs:
        return None, 0.0
    carte = construire_carte(segs, n_r, n_v)
    inv = {}
    for j in range(n_v):
        inv.setdefault(carte[j], j)
    prev = aligner([inv[s] for s in S if s in inv], C, n_v, n_v)
    return segs, (prev.get("pile") or 0.0) if prev.get("verdict") == "OK" else 0.0


def construire_carte(segs, n_r, n_v):
    """Pour chaque image de la vidéo, l'image de la couche à utiliser."""
    carte = array.array("i", [0]) * n_v
    k, vstarts = 0, [0] + [s["debut"] + s["d"] for s in segs[1:]]
    for j in range(n_v):
        while k + 1 < len(segs) and j >= vstarts[k + 1]:
            k += 1
        i = j - segs[k]["d"]
        if k + 1 < len(segs):
            i = min(i, segs[k + 1]["debut"] - 1)        # images ajoutées dans la vidéo : on garde le dernier réglage du plan
        carte[j] = max(0, min(n_r - 1, i))
    return carte


def _zone_active(stats, z):
    """Moyennes Y, U, V ramenées à l'image utile : les bandes noires (z = cadrage()) entrent dans les petites images 64x36 et assombrissent
    la moyenne ; sans ça, une base à bandes noires comparée à une source recadrée paraît « plus sombre » (Hulk, 29/11 : -38 au lieu de 0)."""
    if not z or not z.get("mesure"):
        return stats
    h, w = z.get("h") or 0, z.get("w") or 0
    if not h or not w:
        return stats
    f = 1 - ((h - z["top"] - z["bottom"]) * (w - z["left"] - z["right"])) / (h * w)
    if f < 0.01:
        return stats
    y, u, v, d = stats
    noir = z.get("noir", 64.0)
    fix = lambda arr, val: array.array("f", [(x - val * f) / (1 - f) for x in arr])
    return [fix(y, noir), fix(u, 512.0), fix(v, 512.0), d]


def _rect_commun(s, z, s2, z2):
    """Zones utiles des deux fichiers (sans bandes noires), ramenées au même format : la plus haute est recoupée au centre au format de l'autre
    (image ouverte 16:9 contre 2,39:1). -> (w, h, x, y) pour chacun, ou None."""
    def actif(s_, z_):
        if not z_ or not z_.get("mesure"):
            return [s_["w"], s_["h"], 0, 0]
        return [s_["w"] - z_["left"] - z_["right"], s_["h"] - z_["top"] - z_["bottom"], z_["left"], z_["top"]]
    a, b = actif(s, z), actif(s2, z2)
    if min(a[0], a[1], b[0], b[1]) <= 16:
        return None
    ra, rb = a[0] / a[1], b[0] / b[1]
    for r, cible in ((a, rb), (b, ra)):
        if r[0] / r[1] < cible - 0.01:                                  # plus haute que l'autre : on recoupe en hauteur, au centre
            h = round(r[0] / cible)
            r[3] += (r[1] - h) // 2
            r[1] = h
    return [x - x % 2 for x in a], [x - x % 2 for x in b]


def _moyennes_image(path, t, rect):
    """Y, U, V moyens (sur 1023) d'une image du film à t secondes, découpée sur rect, décodée au processeur (pas de bornage du noir)."""
    w, h, x, y = rect
    W2, H2 = 192, 80
    r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", str(path), "-map", "0:v:0", "-frames:v", "1",
                               "-vf", f"crop={w}:{h}:{x}:{y},scale={W2}:{H2}:flags=area,format=yuv420p10le", "-f", "rawvideo", "-"], capture_output=True, timeout=180)
    n = W2 * H2
    if len(r.stdout) < n * 3:
        return None
    v = struct.unpack(f"<{n * 3 // 2}H", r.stdout[:n * 3])
    return sum(v[:n]) / n, sum(v[n:n + n // 4]) / (n // 4), sum(v[n + n // 4:]) / (n // 4)


def comparer_couleurs_images(base, sb, z, src, ss, zs, carte, n=40):
    """Même étalonnage ? 40 images alignées par la carte, comparées directement sur l'image utile commune aux deux fichiers.
    Remplace la comparaison des petites images 64x36, faussée par les bandes noires et les cadrages différents (Hulk, 29/11 : -38 au lieu de 0)."""
    rc = _rect_commun(sb, z, ss, zs)
    if not rc:
        return None
    fb, fs_ = dv._frac(sb["fps"]) or 23.976, dv._frac(ss["fps"]) or 23.976
    dy, du, dvv = [], [], []
    for k in range(1, n + 1):
        _attendre_feu()
        if ST["cancel"]:
            raise Annule("annulé")
        j = len(carte) * k // (n + 1)
        i = carte[j]
        mb, ms = _moyennes_image(base, j / fb, rc[0]), _moyennes_image(src, i / fs_, rc[1])
        _avance(k / n)
        if not mb or not ms or ms[0] < 80:
            continue
        dy.append(mb[0] - ms[0]); du.append(mb[1] - ms[1]); dvv.append(mb[2] - ms[2])
    if len(dy) < 15:
        return {"verdict": "INCERTAIN", "n": len(dy), "phrase": "Trop peu d'images comparables."}
    q = lambda x: (round(statistics.median(x), 2), round(sorted(x)[len(x) // 20], 1), round(sorted(x)[-1 - len(x) // 20], 1))
    r = {"n": len(dy), "Y": q(dy), "U": q(du), "V": q(dvv), "methode": "images"}
    e_y, e_c = abs(r["Y"][0]), max(abs(r["U"][0]), abs(r["V"][0]))
    etal = max(r["Y"][2] - r["Y"][1], 0)
    if e_y <= 6 and e_c <= 5 and etal <= 20:
        r.update(verdict="IDENTIQUE", phrase=f"Même étalonnage : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023, {len(dy)} images comparées sur l'image utile), soit les petites différences de compression.")
    elif e_y <= 15 and e_c <= 12:
        r.update(verdict="PROCHE", phrase=f"Étalonnage proche mais pas identique : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023, {len(dy)} images). Les couleurs peuvent être légèrement faussées.")
    else:
        r.update(verdict="DIFFERENT", phrase=f"Étalonnage différent : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023, {len(dy)} images comparées sur l'image utile). La couche donnerait des couleurs fausses.")
    return r


def comparer_couleurs(src, tgt, carte, z_src=None, z_tgt=None):
    """Même étalonnage ? Images alignées par la carte, toutes les 24 images, en écartant les noires ; moyennes prises sur l'image utile seulement."""
    sy, su, sv, _ = _zone_active(src, z_src)
    ty, tu, tv, _ = _zone_active(tgt, z_tgt)
    dy, du, dvv = [], [], []
    for j in range(0, len(carte), 24):
        i = carte[j]
        if i >= len(sy) or (sy[i] < 80 and ty[j] < 80):
            continue
        dy.append(ty[j] - sy[i]); du.append(tu[j] - su[i]); dvv.append(tv[j] - sv[i])
    if len(dy) < 50:
        return {"verdict": "INCERTAIN", "n": len(dy), "phrase": "Trop peu d'images comparables."}
    q = lambda x: (round(statistics.median(x), 2), round(sorted(x)[len(x) // 20], 1), round(sorted(x)[-len(x) // 20], 1))
    r = {"n": len(dy), "Y": q(dy), "U": q(du), "V": q(dvv)}
    e_y, e_c = abs(r["Y"][0]), max(abs(r["U"][0]), abs(r["V"][0]))
    etal = max(r["Y"][2] - r["Y"][1], 0)
    if e_y <= 6 and e_c <= 5 and etal <= 14:
        r.update(verdict="IDENTIQUE", phrase=f"Même étalonnage : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023), soit les petites différences de compression.")
    elif e_y <= 15 and e_c <= 12:
        r.update(verdict="PROCHE", phrase=f"Étalonnage proche mais pas identique : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023). Les couleurs peuvent être légèrement faussées.")
    else:
        r.update(verdict="DIFFERENT", phrase=f"Étalonnage différent : écart de {e_y:.1f} en luminosité et {e_c:.1f} en couleur (sur 1023). La couche donnerait des couleurs fausses.")
    return r


def cadrage(path, s):
    """Bandes noires réelles de l'image -> zone active à écrire dans la couche (L5). Lignes et colonnes entièrement noires (luminance ≤ 100 sur 1023)
    sur 8 moments du film, image réduite en largeur seulement (lignes exactes) ; la plus grande zone vue l'emporte (une scène sombre ne réduit pas le cadre).
    cropdetect ne voyait pas des bandes à 0 (Hulk CiSCO, 29/11 : « image pleine » au lieu de 272 px en haut et en bas)."""
    h, w, LW = s["h"], s["w"], 480
    vus, noirs = [], []
    for k in range(1, 9):
        t = s["dur"] * k / 9
        r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.1f}", "-i", str(path), "-map", "0:v:0", "-frames:v", "1",
                                   "-vf", f"scale={LW}:{h}:flags=area,format=gray10le", "-f", "rawvideo", "-"], capture_output=True, timeout=300)
        if len(r.stdout) < LW * h * 2:
            continue
        px = struct.unpack(f"<{LW * h}H", r.stdout[:LW * h * 2])
        lig = [max(px[i * LW:(i + 1) * LW]) for i in range(h)]
        col = [max(px[j::LW]) for j in range(LW)]
        if max(lig) <= 100:
            continue                                                    # image noire (fondu) : rien à en tirer
        top = next(i for i, m in enumerate(lig) if m > 100)
        bottom = next(i for i, m in enumerate(reversed(lig)) if m > 100)
        left = next(j for j, m in enumerate(col) if m > 100)
        right = next(j for j, m in enumerate(reversed(col)) if m > 100)
        vus.append((top, bottom, left * w // LW, right * w // LW))
        bandes = [px[i * LW:(i + 1) * LW] for i in list(range(top)) + list(range(h - bottom, h))]
        if bandes:
            noirs.append(sum(sum(b) for b in bandes) / (len(bandes) * LW))
    if not vus:
        return {"top": 0, "bottom": 0, "left": 0, "right": 0, "h": h, "w": w, "phrase": "cadrage non mesuré (zone active laissée telle quelle)", "mesure": False}
    top, bottom, left, right = (min(v[i] for v in vus) for i in range(4))
    if top <= 4 and bottom <= 4:
        top = bottom = 0
    if left <= 8 and right <= 8:
        left = right = 0
    ph = "image pleine (aucune bande noire)" if not (top or bottom or left or right) else f"bandes noires : {top} px en haut, {bottom} px en bas, {left} px à gauche, {right} px à droite"
    return {"top": top, "bottom": bottom, "left": left, "right": right, "h": h, "w": w, "noir": round(statistics.median(noirs), 1) if noirs else 64.0,
            "phrase": ph, "mesure": True}


def extraire_couche(path, s, libelle):
    """Couche DV seule, sans décoder l'image (lecture rapide du fichier : ~1 min pour 10 Go), rangée dans le cache de mesurer() qui ne la refera pas.
    Sert à comparer les couches avant la longue relecture des images. AV1 : non (il faut décoder), renvoie None."""
    if s["codec"] != "hevc" or not s.get("dv"):
        return None
    d = CACHE / _cle_cache(path, s)
    d.mkdir(parents=True, exist_ok=True)
    fr = d / "rpu.bin"
    if fr.exists():
        return fr
    _attendre_feu()
    prof = _mode_rpu(s)
    ff = _flux_hevc(path)
    dx = _lancer([DOVI] + prof + ["extract-rpu", "-", "-o", str(fr) + ".part"], stdin=ff.stdout, stdout=subprocess.DEVNULL, stderr=(errf := tempfile.TemporaryFile()))
    ff.stdout.close()
    taille = max(1, s.get("size") or os.path.getsize(path))
    while dx.poll() is None:
        try:
            lu = next(int(l.split()[1]) for l in Path(f"/proc/{ff.pid}/io").read_text().splitlines() if l.startswith("rchar:"))
            _etape(f"{libelle} — {min(100, lu * 100 // taille)} % du fichier lu")
            _avance(min(1.0, lu / taille))
        except (OSError, StopIteration, ValueError):
            pass
        time.sleep(1)
    _fin_flux(ff, dx.returncode == 0)
    if dx in ST["procs"]:
        ST["procs"].remove(dx)
    if ST["cancel"]:
        raise Annule("annulé")
    if dx.returncode or not Path(str(fr) + ".part").exists():
        raise RuntimeError("extraction de la couche Dolby Vision impossible : " + (errf.seek(0) or errf.read().decode(errors="replace")[-300:]))
    os.replace(str(fr) + ".part", fr)
    return fr


def _l1(rpu):
    """Réglages de luminosité (L1) image par image, tels quels (une ligne de texte par image)."""
    out = Path(str(rpu) + ".l1.csv")
    if not out.exists():
        subprocess.run([DOVI, "export", "-i", str(rpu), "-l", "level1=" + str(out)], capture_output=True, timeout=600)
    try:
        with open(out) as f:
            next(f, None)
            return [l.strip().split(",", 1)[-1] for l in f]
    except OSError:
        return []


def comparer_couches(rb, icb, natb, rs, ics, nats):
    """Même couche ? Réglages image par image (L1) comparés DANS L'ORDRE, au meilleur décalage (±(écart de longueur + 300) images).
    Comparer les valeurs en vrac trompait : le Hulk CiSCO avait 92 % des valeurs de la J4CK, mais dans le désordre (29/11).
    {meme, recouvrement, decalage, differences: [phrases]}."""
    Lb, Ls = _l1(rb), _l1(rs)
    if not Lb or not Ls:
        return {"meme": False, "recouvrement": None, "differences": ["réglages image par image illisibles"]}
    lim = min(abs(len(Lb) - len(Ls)) + 300, 3000)
    score = lambda dd, pas: (lambda idx: sum(1 for i in idx if Lb[i] == Ls[i + dd]) / max(1, len(idx)))([i for i in range(0, len(Lb), pas) if 0 <= i + dd < len(Ls)])
    best = max(range(-lim, lim + 1), key=lambda dd: score(dd, 97))
    rec = score(best, 7)
    diff = []
    if icb.get("profile") != ics.get("profile"):
        diff.append(f"profil {icb.get('profile') or '?'} → {ics.get('profile') or '?'}")
    if icb.get("dm") != ics.get("dm"):
        diff.append(f"version {icb.get('dm') or '?'} → {ics.get('dm') or '?'}")
    if natb.get("fixe") and not nats.get("fixe"):
        diff.append(f"ta couche est générée et presque fixe ({natb.get('l1_changements')} changements de réglage), celle de la source suit les scènes ({nats.get('l1_changements')} changements)")
    elif abs((icb.get("shots") or 0) - (ics.get("shots") or 0)) > 5:
        diff.append(f"{icb.get('shots')} plans dans ta couche, {ics.get('shots')} dans celle de la source")
    return {"meme": rec >= 0.95, "recouvrement": round(rec, 3), "decalage": best, "differences": diff}


# ---------------------------------------------------------------- fabrication
def nals(rpu):
    data = Path(rpu).read_bytes()
    parts = data.split(b"\x00\x00\x00\x01")
    return [p for p in parts if p]


def couche_recalee(rpu_in, carte, out, zone=None, l6=None):
    """Couche reconstruite image par image selon la carte, repères de plan corrigés, zone active réglée ; l6 : L6 réécrit (hybride, 21/12)."""
    src = nals(rpu_in)
    n_r = len(src)
    if max(carte) >= n_r:
        raise RuntimeError("carte de synchro hors de la couche")
    brut = Path(str(out) + ".brut")
    with open(brut, "wb") as f:
        for i in carte:
            f.write(b"\x00\x00\x00\x01" + src[i])
    plans = set(info_couche(rpu_in)["scenes"])
    eteindre, allumer = [], []
    for j in range(1, len(carte)):
        a, b = carte[j - 1], carte[j]
        if b == a:
            eteindre.append(j)                              # image recopiée : ce n'est pas un nouveau plan
        elif b != a + 1:
            if any(a < s <= b for s in plans):              # on a sauté une coupe : le plan change ici
                allumer.append(j)
    if carte[0] != 0 and carte[0] not in plans:
        allumer.insert(0, 0)
    edits = {}
    for liste, val in ((eteindre, False), (allumer, True)):
        k = 0
        while k < len(liste):
            a = liste[k]
            while k + 1 < len(liste) and liste[k + 1] == liste[k] + 1:
                k += 1
            edits[f"{a}-{liste[k]}"] = val
            k += 1
    cfg = {}
    if edits:
        cfg["scene_cuts"] = edits
    if l6:
        cfg["level6"] = l6_editeur(l6)
    if zone is not None and zone.get("mesure"):
        cfg["active_area"] = {"crop": False, "presets": [{"id": 0, "left": zone["left"], "right": zone["right"], "top": zone["top"], "bottom": zone["bottom"]}], "edits": {"all": 0}}
    if cfg:
        j = Path(str(out) + ".json")
        j.write_text(json.dumps(cfg))
        r = subprocess.run([DOVI, "editor", "-i", str(brut), "-j", str(j), "-o", str(out)], capture_output=True, text=True, timeout=1800)
        if r.returncode:
            raise RuntimeError("dovi_tool editor : " + (r.stderr or r.stdout)[-300:])
        brut.unlink(missing_ok=True)
    else:
        os.replace(brut, out)
    n2 = info_couche(out)["frames"]
    if n2 != len(carte):
        raise RuntimeError(f"couche recalée : {n2} images au lieu de {len(carte)}")
    return out


def dossier_travail(base_size):
    besoin = base_size * 2.3
    libre = shutil.disk_usage("/var/tmp").free
    if libre > besoin + 5e9:
        d = WORKDV / ("fab-%d" % time.time())
    else:
        d = core.MFE_DIR / ".travail-dv" / ("fab-%d" % time.time())     # gros fichier : on travaille sur le NAS (plus lent, mais assez de place)
    d.mkdir(parents=True, exist_ok=True)
    return d


def preparer_video(base, s_base, rpu, work, a, b, hdr10p=None, note=None):
    """Prépare l'entrée vidéo (renvoie ses arguments mkvmerge) — vidéo de la base (sans réencodage) + couche recalée, puis audio, sous-titres, chapitres et pièces jointes de la base.
    hdr10p : JSON HDR10+ déjà recalé sur la base, injecté aussi (si l'injection échoue, le fichier est fait sans, raison dans note["hdr10p"]).
    a -> b : part de la barre d'avancement pour l'ensemble."""
    v0, bl, fix = work / "v.hevc", work / "bl.hevc", work / "fix.hevc"
    cut = lambda f: a + (b - a) * f
    _zone(cut(0), cut(0.25))
    _etape("Fabrication : copie de la vidéo")
    # mkvextract recopie les paquets tels quels (en-tête de piste au tout début seulement). Surtout pas ffmpeg + hevc_mp4toannexb :
    # il recopie les jeux de paramètres de l'en-tête MKV devant chaque image clé, et quand ils diffèrent de ceux du flux (QTZ), l'image est détruite (incident du 28/11).
    tid = next(t["id"] for t in _pistes(base) if t["type"] == "video")
    ts = work / "horodatages.txt"
    rc, err = _run(NICE + ["mkvextract", "--gui-mode", str(base), "tracks", f"{tid}:{v0}", "timestamps_v2", f"{tid}:{ts}"], gui=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    rc = 0 if rc == 1 else rc   # 1 = avertissements
    if rc:
        raise RuntimeError("copie de la vidéo impossible : " + err[-300:])
    taille_v = os.path.getsize(v0)
    if rpu is not None and ts.exists():           # 03/12, Transformers QTZ : conteneur à 208 804 images pour 206 370 lisibles (minutage en double)
        n_ts = max(0, sum(1 for _ in open(ts)) - 1)
        n_rpu = info_couche(rpu)["frames"]
        if n_ts and n_rpu and abs(n_ts - n_rpu) > 2:     # la liste de minutage compte toujours une ligne de plus (constaté le 03/12) : seul un vrai écart compte
            raise RuntimeError(f"minutage anormal dans ton fichier : {n_ts} images annoncées dans le conteneur pour {n_rpu} images réellement lisibles "
                               f"({abs(n_ts - n_rpu)} en double ou en trop). Fabriquer ici tasserait la vidéo et décalerait le son : arrêté avant de commencer, "
                               "rien n'est modifié. Une autre version propre du même encodage règle le problème.")
    _zone(cut(0.25), cut(0.42))
    if s_base.get("dv"):
        _etape("Fabrication : retrait de l'ancienne couche")
        rc, err = _run([DOVI, "remove", str(v0), "-o", str(bl)], sortie=bl, attendu=taille_v)
        if rc:
            raise RuntimeError("dovi_tool remove : " + err[-300:])
        v0.unlink()
    else:
        os.replace(v0, bl)
        _avance(1)
    _zone(cut(0.42), cut(0.55 if hdr10p else 0.67))
    if rpu is None:                      # retrait de la couche (_strip) : l'image HDR10 seule
        os.replace(bl, fix)
        _avance(1)
    else:
        _etape("Fabrication : injection de la couche")
        rc, err = _run([DOVI, "inject-rpu", "-i", str(bl), "--rpu-in", str(rpu), "-o", str(fix)], sortie=fix, attendu=taille_v)
        if rc:
            raise RuntimeError("dovi_tool inject-rpu : " + err[-300:])
        bl.unlink()
    if hdr10p:
        _zone(cut(0.55), cut(0.67))
        _etape("Fabrication : injection du HDR10+")
        h10 = work / "h10.hevc"
        rc, err = _run([HDR10P, "inject", "-i", str(fix), "-j", str(hdr10p), "-o", str(h10)], sortie=h10, attendu=taille_v, journal=True)
        if rc or not h10.exists():
            h10.unlink(missing_ok=True)
            if note is not None:
                note["hdr10p"] = "injection impossible (" + (err.strip().splitlines() or ["erreur"])[-1][:150] + ")"
        else:
            os.replace(h10, fix)
            if note is not None:
                note["hdr10p"] = ""
    _avance(1)
    vt = next(t for t in _pistes(base) if t["type"] == "video")["properties"]
    args = (["--timestamps", f"0:{ts}"] if ts.exists() else ["--default-duration", f"0:{s_base['fps']}p"]) + ["--language", f"0:{vt.get('language_ietf') or vt.get('language') or 'und'}"]
    if vt.get("track_name"):
        args += ["--track-name", f"0:{vt['track_name']}"]
    args += dv.mkv_hdr_args(s_base["info"]) + [str(fix)]
    return {"args": args, "tid": 0, "octets": os.path.getsize(fix), "dd": vt.get("default_duration") if ts.exists() else None, "fichier": str(fix)}


def assembler(base, s_base, rpu, work, sortie, a, b, hdr10p=None, note=None, pistes=None):
    """Fichier complet sans harmonisation (vidéo préparée + pistes de la base) : une seule écriture aussi."""
    vid = preparer_video(base, s_base, rpu, work, a, a + (b - a) * 0.67, hdr10p=hdr10p, note=note)
    _zone(a + (b - a) * 0.67, b)
    _etape("Fabrication : remise en MKV (audio, sous-titres, chapitres)")
    rc, err = _run(["mkvmerge", "--gui-mode", "-o", str(sortie)] + vid["args"] + (args_pistes(base, pistes) if pistes else ["-D", str(base)]),
                   gui=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    if rc >= 2:
        raise RuntimeError("mkvmerge : " + err[-300:])
    Path(vid["fichier"]).unlink(missing_ok=True)
    _cadence_origine(sortie, vid.get("dd"))
    return sortie


def _cadence_origine(sortie, dd):
    if dd:
        r = subprocess.run(["mkvpropedit", "-q", str(sortie), "--edit", "track:v1", "--set", f"default-duration={int(dd)}"], capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise RuntimeError("cadence d'origine impossible à remettre : " + (r.stderr or r.stdout)[-300:])


def video_de(base):
    """Entrée vidéo « telle quelle » d'un fichier (Atelier) : sa piste vidéo seule, avec sa couche Dolby Vision."""
    tid, octets = 0, 0
    for i, ty, pr in atelier._mkv_ids(base):
        if ty == "video":
            tid, octets = i, int(pr.get("tag_number_of_bytes") or 0)
            break
    return {"args": ["--no-audio", "--no-subtitles", "--no-attachments", "--no-chapters", "--no-global-tags", "--no-buttons", str(base)],
            "tid": tid, "octets": octets or os.path.getsize(base), "dd": None, "fichier": None}


MEDIA = core.BASE / "media.py"


def finir(base, s_base, vid, pistes_args, work, a, b, dv_attendu=True):
    """UNE seule écriture du film (03/12, demande de l'utilisateur : « pourquoi c'est pas fait dans la même passe ? ») : d'abord un petit fichier
    sans vidéo (audio, sous-titres, chapitres, pièces jointes), puis l'harmonisation écrit le film final en y ajoutant la vidéo préparée.
    Avant, le film était écrit deux fois (assemblage, puis harmonisation). Renvoie (fichier final, phrase sur l'harmonisation)."""
    env = dict(os.environ, LC_ALL="C.UTF-8")
    _zone(a, a + (b - a) * 0.12)
    _etape("Pistes : audio, sous-titres et chapitres (sans la vidéo)")
    leger = work / "pistes.mkv"
    rc, err = _run(["mkvmerge", "--gui-mode", "-o", str(leger)] + pistes_args, gui=True, env=env)
    if rc >= 2 or not leger.exists():
        raise RuntimeError("mkvmerge (pistes) : " + err[-300:])
    _zone(a + (b - a) * 0.12, b)
    out = work / "final.mkv"
    attendu = vid["octets"] + os.path.getsize(leger)
    if core.cat_of(base) == "anime":
        harmo = "pistes non touchées (anime : géré par Mouflanimexer)"
    elif not core.get("unify_remux"):
        harmo = "pistes non harmonisées (harmonisation désactivée dans les réglages)"
    else:
        _etape("Écriture du film en une passe : vidéo + pistes harmonisées (audio FR, sous-titres)")
        rc, msg = _run(NICE + [str(MEDIA), "--post", "series", str(leger), str(leger), str(out)], sortie=out, attendu=attendu, journal=True,
                       env=dict(env, MFE_ORIG=str(base), MFE_VIDEO=json.dumps({"args": vid["args"], "tid": vid["tid"], "octets": vid["octets"]})))
        if rc == 3:
            harmo = "pistes déjà harmonisées"
            out.unlink(missing_ok=True)
        elif rc != 0 or not out.exists():
            harmo = "pistes NON harmonisées (" + (msg.strip().splitlines() or ["échec"])[-1][:160] + ") : à repasser dans l'harmonisation"
            out.unlink(missing_ok=True)
        else:
            resume = next((l for l in msg.splitlines() if l.startswith("Remux :")), "Remux :")[7:].strip()
            retrait = next((l for l in msg.splitlines() if l.startswith("RETRAIT : ")), "")
            harmo = "pistes harmonisées" + (" (" + resume + ")" if resume else "") + (" ; retiré : " + retrait.split(" : ", 2)[-1] if retrait else "")
    if not out.exists():
        _etape("Écriture du film en une passe : vidéo + pistes")
        rc, err = _run(["mkvmerge", "--gui-mode", "-o", str(out)] + vid["args"] + [str(leger)], gui=True, env=env)
        if rc >= 2 or not out.exists():
            raise RuntimeError("mkvmerge : " + err[-300:])
    leger.unlink(missing_ok=True)
    if vid.get("fichier"):
        Path(vid["fichier"]).unlink(missing_ok=True)
    _cadence_origine(out, vid.get("dd"))
    if bool(sonde(out).get("dv")) != dv_attendu:
        raise RuntimeError("couche Dolby Vision " + ("absente" if dv_attendu else "encore présente") + " dans le fichier écrit : rien n'est remplacé")
    return out, harmo


def args_pistes(base, pistes, video=False):
    """Arguments mkvmerge de l'Atelier de pistes : les pistes cochées du fichier de base (avec ses chapitres et pièces jointes), puis celles de
    l'autre fichier, recalées. pistes = {"base": [numéros mkvmerge], "autre": {"path": ..., "ids": [...], "ms": {"numéro": décalage en ms}}}."""
    def sel(path, ids):
        types = {i: ty for i, ty, _ in atelier._mkv_ids(path)}
        au = [str(i) for i in ids if types.get(i) == "audio"]
        st = [str(i) for i in ids if types.get(i) == "subtitles"]
        return (["--audio-tracks", ",".join(au)] if au else ["--no-audio"]) + (["--subtitle-tracks", ",".join(st)] if st else ["--no-subtitles"])
    args = sel(base, [int(i) for i in pistes.get("base", [])]) + ([] if video else ["--no-video"]) + [str(base)]
    au = pistes.get("autre") or {}
    if au.get("ids"):
        ids = [int(i) for i in au["ids"]]
        args += ["--no-video", "--no-attachments", "--no-chapters", "--no-global-tags", "--no-buttons"] + sel(au["path"], ids)
        for i in ids:
            ms = int((au.get("ms") or {}).get(str(i), 0))
            if ms:
                args += ["--sync", f"{i}:{ms}"]
        args.append(str(au["path"]))
    return args


def nb_pistes_attendu(base, pistes):
    """Nombre de flux (ffprobe, pièces jointes comprises) du fichier fabriqué avec ces pistes."""
    nb = lambda p: len(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=index", "-of", "json", str(p)], capture_output=True, text=True).stdout)["streams"])
    retires = sum(1 for i, ty, _ in atelier._mkv_ids(base) if ty in ("audio", "subtitles") and i not in [int(x) for x in pistes.get("base", [])])
    return nb(base) - retires + len((pistes.get("autre") or {}).get("ids") or [])


def _cadence(path):
    """Durée d'une image annoncée dans l'en-tête de la piste vidéo (ns) : c'est elle que lisent la Shield et Emby pour régler la fréquence de la télé."""
    try:
        return int(next(t for t in _pistes(path) if t["type"] == "video")["properties"].get("default_duration") or 0)
    except (StopIteration, ValueError, TypeError):
        return 0


def _pistes(path):
    return json.loads(subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8")).stdout)["tracks"]


def _taille_longueur(path):
    """Taille des longueurs de NAL dans les paquets MKV (hvcC : lengthSizeMinusOne + 1)."""
    try:
        c = next(t for t in _pistes(path) if t["type"] == "video")["properties"].get("codec_private_data", "")
        return (bytes.fromhex(c)[21] & 3) + 1
    except (StopIteration, ValueError, IndexError):
        return 4


def _ps_entete(path):
    """Jeux de paramètres (VPS/SPS/PPS) de l'en-tête de piste du MKV (hvcC) : ceux en vigueur tant que le flux n'en donne pas d'autres."""
    ps = {}
    try:
        c = bytes.fromhex(next(t for t in _pistes(path) if t["type"] == "video")["properties"].get("codec_private_data", ""))
        i, narr = 23, c[22]
        for _ in range(narr):
            t, nb = c[i] & 63, int.from_bytes(c[i + 1:i + 3], "big")
            i += 3
            for _ in range(nb):
                ln = int.from_bytes(c[i:i + 2], "big")
                if t in (32, 33, 34):
                    ps[t] = c[i + 2:i + 2 + ln]
                i += 2 + ln
    except (StopIteration, ValueError, IndexError):
        pass
    return ps


def _nal_image(path):
    """Éléments du flux vidéo (hors couche DV), lus directement dans les paquets du MKV. Chaque tranche d'image est accompagnée des jeux
    de paramètres (VPS/SPS/PPS) en vigueur à ce moment-là : c'est ce qui décide de l'image décodée. Les répétitions d'un jeu ne comptent pas."""
    n = _taille_longueur(path)
    p = _lancer(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "data", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1 << 22)
    ps = _ps_entete(path)
    sei_vus = set()
    avant = set()          # métadonnées (SEI) avant la 1re image : une répétition identique ne compte pas (dovi_tool en ajoute une)
    try:
        f = p.stdout
        while True:
            h = f.read(n)
            if len(h) < n:
                break
            nal = f.read(int.from_bytes(h, "big"))
            if not nal:
                continue
            t = (nal[0] >> 1) & 63
            if t in (32, 33, 34):
                ps[t] = nal
            elif t in (35, 36, 37, 38, 62, 63):    # délimiteurs, fins de séquence, remplissage, couche DV : sans effet sur l'image
                continue
            elif t == 39 and len(nal) > 12 and nal[2] == 4 and H10_SEI in nal[3:12]:   # HDR10+ (repris d'une source) : sans effet sur l'image
                continue
            elif t in (39, 40) and nal in sei_vus:  # métadonnée répétée à l'identique (devant les images clés) : rien de nouveau
                continue
            elif avant is not None and t >= 32:
                avant.add(nal)
                if t in (39, 40) and len(sei_vus) < 5000:
                    sei_vus.add(nal)
            else:
                if t in (39, 40) and len(sei_vus) < 5000:
                    sei_vus.add(nal)
                if avant is not None:
                    yield b"".join(sorted(avant)), None
                    avant = None
                yield nal, ((ps.get(32), ps.get(33), ps.get(34)) if t < 32 else None)
    finally:
        p.kill()
        p.wait()
        if p in ST["procs"]:
            ST["procs"].remove(p)


def _empreintes(path, debut, n=96):
    """Empreinte de n images décodées à partir de « debut » secondes (même saut, même image clé pour les deux fichiers)."""
    r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-ss", str(debut), "-i", str(path), "-map", "0:v:0", "-frames:v", str(n), "-f", "framemd5", "-"],
                       capture_output=True, text=True, timeout=1800)
    return [l.split(",")[-1].strip() for l in r.stdout.splitlines() if l and not l.startswith("#")], len([l for l in r.stderr.splitlines() if l.strip()])


def _duree_video(path):
    """Durée de la piste vidéo seule (étiquette DURATION de la piste, sinon celle du flux), en secondes ; 0 si inconnue."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration:stream_tags=DURATION",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        st = json.loads(r.stdout)["streams"][0]
    except (ValueError, KeyError, IndexError):
        return 0.0
    t = (st.get("tags") or {}).get("DURATION") or ""
    if t.count(":") == 2:
        h, m, sec = t.split(":")
        try:
            return int(h) * 3600 + int(m) * 60 + float(sec)
        except ValueError:
            pass
    try:
        return float(st.get("duration") or 0)
    except ValueError:
        return 0.0


def _memes_images(e1, e2, ecart=4):
    """Mêmes images, avec au plus « ecart » images de différence de positionnement entre les deux fichiers."""
    if not e1 or not e2:
        return False
    if e1 == e2:
        return True
    for k in range(-ecart, ecart + 1):
        n = sum(1 for i in range(len(e2)) if 0 <= i + k < len(e1) and e1[i + k] == e2[i])
        if n >= 0.9 * (len(e2) - abs(k)):
            return True
    return False


def image_identique(base, sortie, dur, a=0.0, b=100.0):
    """La couche change, l'image jamais : toutes les tranches d'image doivent être identiques octet pour octet, et des passages décodés identiques au pixel.
    Renvoie la liste des problèmes (vide = image intacte)."""
    pb = []
    ca, cs = _cadence(base), _cadence(sortie)
    if ca and cs and abs(ca - cs) > 1000:
        pb.append(f"cadence annoncée modifiée : {1e9 / cs:.3f} images/s au lieu de {1e9 / ca:.3f}")
    _zone(a, a + (b - a) * 0.8)
    _etape("Vérification de l'image (comparaison avec l'original)")
    tb, ts = os.path.getsize(base), 0
    k = 0
    for x, y in itertools.zip_longest(_nal_image(base), _nal_image(sortie)):
        if ST["cancel"]:
            raise Annule("annulé")
        if x != y:
            if x is None or y is None:
                pb.append("flux vidéo de longueur différente de l'original")
            elif x[0] != y[0]:
                pb.append(f"flux vidéo modifié : l'élément n°{k} diffère de l'original")
            else:
                pb.append(f"réglages de décodage (VPS/SPS/PPS) différents de l'original à partir de l'élément n°{k} : image détruite")
            break
        k += 1
        ts += len(x[0])
        if k % 2000 == 0:
            _avance(min(0.99, ts / max(1, tb)))
    if not k:
        pb.append("aucune image lue")
    _zone(a + (b - a) * 0.8, b)
    dur = min(dur, _duree_video(base) or dur)        # l'audio ou les sous-titres peuvent durer plus longtemps que la vidéo
    for i, t in enumerate((0, max(0.0, dur / 2 - 5), max(0.0, dur - 60))):
        _attendre_feu()
        e1, err1 = _empreintes(base, t)
        if not e1 and t > 0:   # rien à décoder ici même dans l'original (fin de la vidéo) : on recule de 2 min (07/12)
            t = max(0.0, t - 120)
            e1, err1 = _empreintes(base, t)
        e2, err2 = _empreintes(sortie, t)
        if not e1 and not e2:
            pass   # rien de décodable dans les deux fichiers : la comparaison octet par octet du flux a déjà tout vérifié
        elif not _memes_images(e1, e2):
            pb.append(f"image décodée différente de l'original vers {fmt_hm(t)}")
        elif err2 > err1:
            pb.append(f"erreurs de décodage vers {fmt_hm(t)} ({err2} contre {err1} pour l'original)")
        _avance((i + 1) / 3)
    return pb


def generique_apres_recalage(a, g):
    """09/12 (The Mandalorian S02E08) : fichier réparé à 0 image d'écart partout, sauf le passage de générique que le contrôle
    avait déjà écarté (decale_sauf_generique : cartons semblables, la comparaison des plans s'y trompe). Le contrôle final,
    qui ne connaissait pas cette règle, refusait une réparation réussie. Exige : le début du film à 0 image, tout passage
    différent à l'intérieur de celui du contrôle (déplacé du décalage corrigé, 5 s de marge), pas plus de plans que lui (+2),
    et au moins 60 % des plans pile ailleurs."""
    segs = (a or {}).get("segments") or []
    if not g or len(segs) < 2 or segs[0]["d"] != 0:
        return None
    fps = g.get("fps") or 23.976
    lo, hi = g["debut"] - 5 * fps, g["debut"] + abs(g["d"]) + (g["secondes"] + 5) * fps
    hors = [x for x in segs if x["d"] != 0]
    zero = [x for x in segs if x["d"] == 0]
    if (not hors or any(x["debut"] < lo or x["fin"] > hi for x in hors)
            or sum(x.get("plans", 0) for x in hors) > g["plans"] + 2):
        return None
    tot = sum(x.get("plans", 0) for x in zero) or 1
    pile = sum(x["pile"] * x.get("plans", 0) for x in zero) / tot
    if pile < 0.6:
        return None
    return {"pile": round(pile, 3), "secondes": round(sum(x["fin"] - x["debut"] for x in hors) / fps),
            "plans": sum(x.get("plans", 0) for x in hors)}


def verifier(sortie, base, s_base, coupes_base, n_video, pile_attendue, a=0.0, b=100.0, h10_attendu=None, nb_attendu=None, generique=None,
             reglages=None, scenes_attendues=None):
    """Contrôle du fichier fabriqué : même vidéo, même durée, mêmes pistes, et sa couche tombe pile sur les coupes de la base, partout, sans décalage.
    h10_attendu : JSON HDR10+ injecté ; le HDR10+ relu dans le fichier doit lui être identique image par image (résultat à part, dans « hdr10p »)."""
    _attendre_feu()
    pb = image_identique(base, sortie, s_base["dur"], a, a + (b - a) * 0.6)
    a = a + (b - a) * 0.6
    _zone(a, b)
    _etape("Vérification du fichier fabriqué")
    s_out = sonde(sortie)
    if not s_out.get("dv"):
        pb.append("aucune couche Dolby Vision lue dans le fichier fabriqué")
    if abs(s_out["dur"] - s_base["dur"]) > 0.5:
        pb.append(f"durée différente ({s_out['dur']:.1f} s au lieu de {s_base['dur']:.1f} s)")
    nb = lambda p: len(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=index", "-of", "json", str(p)], capture_output=True, text=True).stdout)["streams"])
    if nb_attendu != -1 and nb(sortie) != (nb(base) if nb_attendu is None else nb_attendu):
        pb.append("nombre de pistes différent")
    d = WORKDV / ("verif-%d" % time.time())
    d.mkdir(parents=True, exist_ok=True)
    try:
        ff = _flux_hevc(sortie)
        dx = _lancer([DOVI, "extract-rpu", "-", "-o", str(d / "rpu.bin")], stdin=ff.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ff.stdout.close()
        taille = max(1, os.path.getsize(sortie))
        while dx.poll() is None:
            try:                                             # avancement : octets déjà lus dans le fichier
                lu = next(int(l.split()[1]) for l in Path(f"/proc/{ff.pid}/io").read_text().splitlines() if l.startswith("rchar:"))
                _avance(min(1.0, lu / taille) * (0.5 if h10_attendu else 0.95))
            except (OSError, StopIteration, ValueError):
                pass
            time.sleep(1)
        _fin_flux(ff, dx.returncode == 0)
        for x in (ff, dx):
            if x in ST["procs"]:
                ST["procs"].remove(x)
        if ST["cancel"]:
            raise Annule("annulé")
        ic = info_couche(d / "rpu.bin")
        if ic["frames"] != n_video:
            pb.append(f"la couche a {ic['frames']} images pour {n_video} images de vidéo")
        if reglages:                                     # 21/12 : version CM, trims et L6 tels qu'attendus
            pb_r = controles_hdr_fabrique(ic, reglages)
            pb += pb_r
            reg = {"ok": not pb_r, "texte": "; ".join(pb_r) if pb_r else
                   ("Réglages de la couche conservés : CM v" + (ic.get("cm") or "?") + (", " + texte_trims(ic) if texte_trims(ic) else ", sans trims")
                    + (", L6 " + texte_l6(ic["l6v"]) if ic.get("l6v") else "") + ".")}
        jid = (ST.get("job") or {}).get("id")
        if jid:                                          # graphiques de la couche livrée (sa couche n'est gardée nulle part ailleurs)
            graphs = [g for g in graphes_possibles(ic) if tracer(g, d / "rpu.bin", None, os.path.basename(sortie)[:120], PLANCHES / f"{jid}-g-{g}.png")]
        a = aligner(ic["scenes"], coupes_base, ic["frames"], n_video)
        if scenes_attendues is not None:    # 25/12 : couche générée (calée par construction) : elle doit être celle générée, plan pour plan
            ok = list(ic["scenes"]) == list(scenes_attendues)
            p0 = _pile(ic["scenes"], coupes_base)
            a = dict(a, verdict_brut=a["verdict"], verdict="OK" if ok else "DIFFERENTE", pile=round(p0, 3),
                     phrase=(f"Couche identique à celle générée ({len(ic['scenes'])} plans aux mêmes images), {p0 * 100:.0f} % des plans pile."
                             if ok else "la couche du fichier fabriqué n'est pas celle générée (plans à d'autres images)"))
        gt = generique_apres_recalage(a, generique) if a["verdict"] != "OK" else None
        if gt:      # 09/12 : seul reste le passage de générique déjà écarté au contrôle
            a = dict(a, verdict="OK", pile=gt["pile"], generique_tolere=gt,
                     phrase=f"Synchro parfaite (0 image d'écart) : {gt['pile'] * 100:.0f} % des plans pile. Seul le passage de générique "
                            f"déjà repéré au contrôle ({gt['secondes']} s, {gt['plans']} plans de cartons semblables) donne une autre mesure, sans valeur.")
        if a["verdict"] != "OK":
            pb.append("synchro du fichier fabriqué : " + a.get("phrase", a["verdict"]))
        elif a["pile"] < min(0.5, pile_attendue * 0.9):
            pb.append(f"synchro du fichier fabriqué trop faible ({a['pile'] * 100:.0f} %)")
        if h10_attendu:
            _zone(ST["pct"], b - (b - ST["pct"]) * 0.05)
            js = _h10_extraire(sortie, d / "h10.json", "Vérification : relecture du HDR10+ du fichier fabriqué")
            if not js:
                h10 = {"ok": False, "texte": "aucun HDR10+ relu dans le fichier fabriqué"}
            else:
                n1, n2, dif = _h10_meme(h10_attendu, js)
                debuts, _ = scenes_hdr10plus(js)
                sc = _pile(debuts, coupes_base)
                ok = n1 == n2 == n_video and not dif
                h10 = {"ok": ok, "images": n2, "differences": dif, "sur_coupes": round(sc, 3),
                       "texte": (f"HDR10+ présent sur les {n2:,} images".replace(",", "\u202f") + f", identique à celui de la source recalé ; {sc * 100:.0f} % de ses scènes sur les coupes" if ok
                                 else f"HDR10+ relu : {n2} images pour {n_video}, {dif} image(s) différente(s) de ce qui a été injecté")}
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return {"ok": not pb, "problemes": pb, "synchro": a if "a" in locals() else None, "taille": s_out["size"], "hdr10p": locals().get("h10"),
            "reglages": locals().get("reg"), "graphs": locals().get("graphs")}


def harmoniser(base, sortie, work, n_video, a, b, dv_attendu=True):
    """Pistes mises au standard de MouFlencoder (audio FR en premier, sous-titres ASS, marqueur) sur le fichier corrigé, avant la livraison :
    une seule copie vers le NAS, et le fichier n'aura pas à repasser par l'harmonisation. Jamais bloquant : en cas d'échec, le fichier
    corrigé est livré tel quel. Renvoie (fichier à livrer, phrase pour le rapport)."""
    _zone(a, b)
    if core.cat_of(base) == "anime":
        _avance(1)
        return sortie, "pistes non touchées (anime : géré par Mouflanimexer)"
    if not core.get("unify_remux"):
        _avance(1)
        return sortie, "pistes non harmonisées (harmonisation désactivée dans les réglages)"
    _etape("Harmonisation des pistes (audio FR, sous-titres)")
    out = work / "harmonise.mkv"
    rc, msg = _run(NICE + [str(core.BASE / "media.py"), "--post", "series", str(sortie), str(sortie), str(out)],
                   sortie=out, attendu=os.path.getsize(sortie), journal=True, env=dict(os.environ, MFE_ORIG=str(base)))
    if rc == 3:
        out.unlink(missing_ok=True)
        return sortie, "pistes déjà harmonisées"
    why = ""
    if rc != 0 or not out.exists():
        why = (msg.strip().splitlines() or ["échec"])[-1][:160]
    elif core.meta_video(out) != core.meta_video(sortie):
        why = "étiquettes vidéo (HDR, Dolby Vision) modifiées"
    elif bool(sonde(out).get("dv")) != dv_attendu:
        why = "couche Dolby Vision absente après harmonisation" if dv_attendu else "couche Dolby Vision revenue après harmonisation"
    elif core.video_packets(out) != n_video:
        why = "nombre d'images vidéo différent"
    if why:
        out.unlink(missing_ok=True)
        return sortie, "pistes NON harmonisées (" + why + ") : à repasser dans l'harmonisation"
    sortie.unlink()
    resume = next((l for l in msg.splitlines() if l.startswith("Remux :")), "Remux :")[7:].strip()
    retrait = next((l for l in msg.splitlines() if l.startswith("RETRAIT : ")), "")
    return out, "pistes harmonisées" + (" (" + resume + ")" if resume else "") + (" ; retiré : " + retrait.split(" : ", 2)[-1] if retrait else "")


def _suivre_copie(tmp, total, fini):
    while not fini.is_set():
        try:
            _avance(os.path.getsize(tmp) / total)
        except OSError:
            pass
        fini.wait(1)


def livrer(base, sortie, mode, kind, detail_txt, a=95.0, b=100.0):
    """Copie de test dans MouFlencoder/Tests DV, ou remplacement de la base (original en Corbeille, même mécanisme sûr que l'encodage)."""
    _zone(a, b)
    base = suivre_renommage(base)          # renommage groupé (Sonarr, jusqu à 10 min après la mise au propre) pendant le travail (03/12, For All Mankind S05E05)
    _etape("Livraison : copie sur le NAS")
    _attendre_feu()
    avant, apres = round(os.path.getsize(base) / 2**20), round(os.path.getsize(sortie) / 2**20)
    total = max(1, os.path.getsize(sortie))
    cat = core.cat_of(base) or "films"
    def en_test():
        TESTS.mkdir(parents=True, exist_ok=True)
        nom = Path(base).stem + {"hybrid": " - DV hybride", "gen": " - DV depuis HDR10+", "strip": " - sans DV", "atelier": " - pistes"}.get(kind, " - DV recale") + ".mkv"
        dest = TESTS / nom
        tmp = Path(str(dest) + ".mfe.tmp")
        fini = threading.Event()
        threading.Thread(target=_suivre_copie, args=(tmp, total, fini), daemon=True).start()
        try:
            subprocess.run(["cp", str(sortie), str(tmp)], check=True)
        finally:
            fini.set()
        os.rename(tmp, dest)
        core.reg("DV_TEST", cat, avant, apres, 0, str(dest), detail_txt)
        return {"livre": str(dest), "corbeille": ""}
    if mode == "test":
        return en_test()
    fini = threading.Event()
    threading.Thread(target=_suivre_copie, args=(Path(str(Path(base).with_suffix(".mkv")) + ".mfe.tmp"), total, fini), daemon=True).start()
    try:
        corb = core.replace_original(base, sortie)
    except RuntimeError as e:
        if "refusé par le NAS" not in str(e):
            raise
        # 03/12 : le NAS interdit de remplacer un fichier téléchargé (Provisoire…). Avant, le fichier fabriqué était jeté :
        # il est maintenant rangé dans « Tests DV », et « Déplacer ce fichier… » le met à sa place.
        fini.set()
        _etape("Livraison : remplacement refusé par le NAS, copie rangée dans « Tests DV »")
        lv = en_test()
        lv["repli"] = ("Le NAS refuse de remplacer ce fichier téléchargé : rien n'est perdu, le fichier fabriqué est rangé dans « Tests DV ». "
                       "Touche « 📦 Déplacer ce fichier… » pour le mettre dans le dossier de ton choix.")
        return lv
    finally:
        fini.set()
    core.reg({"hybrid": "DV_HYBRIDE", "gen": "DV_GENERE", "strip": "DV_RETIRE", "atelier": "PISTES"}.get(kind, "DV_CORRIGE"), cat, avant, apres, 0, base, detail_txt, corb)
    try:
        core.emby_modifie(base)
    except Exception:  # noqa: BLE001
        pass
    if core.get("rename_after"):   # comme l'encodeur : « -MouFlo » après chaque remplacement (oubli corrigé le 02/12)
        core.renommer_apres(base, cat, discret=True)
    return {"livre": base, "corbeille": corb}


# ---------------------------------------------------------------- travaux
def _etapes(liste):
    """Vignettes de la page : [(nom, début, fin)] en pourcentage de la barre ; l'état et le % de chacune se déduisent de l'avancement global."""
    ST["etapes"] = [{"n": n, "a": round(a, 1), "b": round(b, 1)} for n, a, b in liste]


def _etapes_fabrication(avant, p):
    """Étapes communes après l'analyse : mêmes parts de barre que dans _fix / _hybrid (q(f) = p + (100 - p) * f)."""
    q = lambda f: p + (100 - p) * f
    _etapes(avant + [("Fabrication", p, q(0.45)), ("Écriture du film (pistes harmonisées)", q(0.45), q(0.72)), ("Vérification", q(0.72), q(0.88)), ("Remplacement" if ST["job"].get("mode") == "replace" else "Copie de test", q(0.88), 100)])


def _etapes_depart(job):
    fab = job.get("mode") in ("test", "replace")
    if job["kind"] == "check" or (job["kind"] == "fix" and not fab):
        _etapes([("Informations", 0, 2), ("Lecture des images", 2, 92), ("Comparaison couche / image", 92, 100)])
    elif job["kind"] == "fix":
        _etapes_fabrication([("Contrôle de la synchro", 0, 39)], 39)
    elif job["kind"] == "deplacer":
        _etapes([("Vérifications", 0, 3), ("Copie sur le NAS", 3, 95), ("Rangement", 95, 100)])
    elif job["kind"] == "atelier":
        if fab:
            _etapes([("Informations", 0, 3), ("Écriture du film (pistes harmonisées)", 3, 45), ("Vérification", 45, 80),
                     ("Remplacement" if job.get("mode") == "replace" else "Copie de test", 80, 100)])
        else:
            _etapes([("Informations", 0, 3), ("Lecture des deux images", 3, 85), ("Synchro et comparaison au son", 85, 100)])
    elif job["kind"] == "strip":
        _etapes([("Informations", 0, 2), ("Retrait de la couche", 2, 40), ("Écriture du film (pistes harmonisées)", 40, 72), ("Vérification", 72, 88),
                 ("Remplacement" if job.get("mode") == "replace" else "Copie de test", 88, 100)])
    elif job["kind"] == "gen":
        if fab:
            _etapes_fabrication([("Couche depuis le HDR10+", 0, 40)], 40)
        else:
            _etapes([("Informations", 0, 2), ("Lecture de l'image", 2, 36), ("HDR10+ et génération", 36, 100)])
    elif not fab:
        _etapes([("Informations", 0, 2), ("Comparaison des couches", 2, 10), ("Fichier de base", 10, 50), ("Fichier Dolby Vision", 50, 90), ("Synchro et couleurs", 90, 100)])
    else:
        _etapes_fabrication([("Analyse des deux fichiers", 0, 44)], 44)


# ---------------------------------------------------------------- preuves indépendantes (29/11)
def _corr(a, b):
    n = len(a)
    if n < 2:
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    sa = sum((x - ma) ** 2 for x in a) ** 0.5
    sb = sum((y - mb) ** 2 for y in b) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else 0.0


def suivi_luminosite(y, rpu, carte=None):
    """Troisième avis, jamais seul juge : la luminosité moyenne annoncée par la couche (L1 avg) suit-elle la luminosité mesurée de l'image ?
    Corrélation pour des décalages de -240 à +240 images. Calibré le 29/11 sur 227 contrôles : un pic net désigne le bon décalage (GoT : +72),
    mais des couches bonnes peuvent donner 0 (réglage moyen constant) ou même négatif → « indéterminé » plutôt qu'un verdict."""
    try:
        avg = [int(l.split(",")[2]) for l in _l1(rpu)]
    except (IndexError, ValueError):
        return {"etat": "indetermine"}
    if carte is not None:
        avg = [avg[i] if i < len(avg) else avg[-1] for i in carte]       # couche remise sur les images de la vidéo
    n = min(len(y), len(avg))
    if n < 3000 or len(set(avg[:n:50])) < 5:
        return {"etat": "indetermine", "raison": "réglage moyen presque constant"}
    idx = list(range(300, n - 300, max(3, n // 15000)))
    rs = {dd: _corr([avg[i] for i in idx], [y[i + dd] for i in idx]) for dd in range(-240, 241, 12)}
    best = max(rs, key=rs.get)
    hors = sorted(r for dd, r in rs.items() if abs(dd - best) >= 48)
    contraste = rs[best] - hors[len(hors) // 2]
    # seuils mesurés sur les 228 contrôles du 29/11 : décalés réparés 0,11 à 0,36 (tous au bon décalage), « ne correspond pas » ≤ 0,033, OK : 90 % au-dessus de 0,05
    etat = "suit" if rs[best] >= 0.15 and contraste >= 0.05 else ("ne_suit_pas" if rs[best] < 0.1 or contraste < 0.035 else "indetermine")
    return {"etat": etat, "r0": round(rs[0], 3), "meilleur": best, "r_meilleur": round(rs[best], 3), "contraste": round(contraste, 3)}


def _h10_extraire(path, dest, libelle, taille=None):
    """HDR10+ d'un fichier HEVC en JSON (lecture rapide, sans décoder l'image). Renvoie dest, ou None si le fichier n'en a pas."""
    _attendre_feu()
    ff = _flux_hevc(path)
    hx = _lancer([HDR10P, "extract", "-o", str(dest) + ".part", "-"], stdin=ff.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ff.stdout.close()
    taille = max(1, taille or os.path.getsize(path))
    while hx.poll() is None:
        try:
            lu = next(int(l.split()[1]) for l in Path(f"/proc/{ff.pid}/io").read_text().splitlines() if l.startswith("rchar:"))
            _etape(f"{libelle} — {min(100, lu * 100 // taille)} % du fichier lu")
        except (OSError, StopIteration, ValueError):
            pass
        time.sleep(1)
    _fin_flux(ff, hx.returncode == 0)
    if hx in ST["procs"]:
        ST["procs"].remove(hx)
    if ST["cancel"]:
        raise Annule("annulé")
    if hx.returncode or not Path(str(dest) + ".part").exists():
        Path(str(dest) + ".part").unlink(missing_ok=True)
        return None
    os.replace(str(dest) + ".part", dest)
    return Path(dest)


def hdr10plus_json(path, s, libelle="HDR10+ du fichier : lecture rapide"):
    """HDR10+ du fichier en JSON, rangé dans le cache de mesurer(). None si le fichier n'en a pas."""
    if not s.get("hdr10plus") or s["codec"] != "hevc":
        return None
    d = CACHE / _cle_cache(path, s)
    d.mkdir(parents=True, exist_ok=True)
    js = d / "hdr10plus.json"
    if js.exists():
        return js
    return _h10_extraire(path, js, libelle, s.get("size"))


def scenes_hdr10plus(js):
    """Débuts de scène du HDR10+ (SceneFrameIndex = 0) et nombre d'images, lus en continu : le JSON fait ~100 Mo, on ne le charge pas en mémoire."""
    pat = re.compile(rb'"SceneFrameIndex":\s*(\d+)')
    debuts, i, reste = [], 0, b""
    with open(js, "rb") as f:
        while True:
            bloc = f.read(1 << 22)
            if not bloc:
                break
            buf, fin = reste + bloc, 0
            for m in pat.finditer(buf):
                if m.end() >= len(buf) - 1:
                    break
                if m.group(1) == b"0" and i > 0:
                    debuts.append(i)
                i += 1
                fin = m.end()
            reste = buf[fin:]
    return debuts, i


def _h10_entrees(js):
    """Entrées « SceneInfo » d'un JSON HDR10+, une par image, lues en continu (le JSON indenté d'un film dépasse 200 Mo)."""
    dec, bloc = json.JSONDecoder(), 1 << 22
    with open(js, encoding="utf-8") as f:
        buf = f.read(bloc)
        while '"SceneInfo"' not in buf:
            more = f.read(bloc)
            if not more:
                return
            buf = buf[-64:] + more
        i = buf.index("[", buf.index('"SceneInfo"')) + 1
        while True:
            if len(buf) - i < (1 << 20):
                buf, i = buf[i:] + f.read(bloc), 0
            while i < len(buf) and buf[i] in " \t\r\n,":
                i += 1
            if i >= len(buf) or buf[i] == "]":
                return
            try:
                obj, j = dec.raw_decode(buf, i)
            except ValueError:
                more = f.read(bloc)
                if not more:
                    raise
                buf, i = buf[i:] + more, 0
                continue
            yield obj
            i = j


def hdr10plus_recale(js, carte, out):
    """HDR10+ de la source remis sur les images de la base, avec la même carte que la couche Dolby Vision.
    Scènes renumérotées (une nouvelle scène dès que l'image vient d'une autre scène de la source). Renvoie le nombre d'images de la source."""
    with open(js, encoding="utf-8") as f:
        m = re.search(r'"HDR10plusProfile":\s*"(\w+)"', f.read(1 << 16))
    scene, corps = [], []
    for e in _h10_entrees(js):
        scene.append(e.pop("SceneId", 0))
        for k in ("SceneFrameIndex", "SequenceFrameIndex"):
            e.pop(k, None)
        corps.append(json.dumps(e, separators=(",", ":"))[1:])
    n_src = len(corps)
    if not n_src or max(carte) >= n_src:
        return n_src
    debuts, nb, sid, debut = [], [], -1, 0
    with open(out, "w", encoding="utf-8") as f:
        f.write('{"JSONInfo":{"HDR10plusProfile":"%s","Version":"1.0"},"SceneInfo":[' % (m.group(1) if m else "B"))
        for j, i in enumerate(carte):
            if j == 0 or scene[i] != scene[carte[j - 1]]:
                sid += 1
                debut = j
                debuts.append(j)
                nb.append(0)
            nb[-1] += 1
            f.write(("," if j else "") + '{"SceneFrameIndex":%d,"SceneId":%d,"SequenceFrameIndex":%d,' % (j - debut, sid, j) + corps[i])
        f.write('],"SceneInfoSummary":{"SceneFirstFrameIndex":%s,"SceneFrameNumbers":%s},"ToolInfo":{"Tool":"MouFlencoder","Version":"1.0"}}'
                % (json.dumps(debuts), json.dumps(nb)))
    return n_src


def _h10_meme(js1, js2):
    """Les deux JSON HDR10+ portent-ils les mêmes réglages, image par image (numéros de scène mis à part) ? Renvoie (images de js1, images de js2, différences)."""
    sans = lambda e: {k: v for k, v in e.items() if k not in ("SceneFrameIndex", "SceneId", "SequenceFrameIndex")}
    n1 = n2 = dif = 0
    for a, b in itertools.zip_longest(_h10_entrees(js1), _h10_entrees(js2)):
        n1 += a is not None
        n2 += b is not None
        dif += a is not None and b is not None and sans(a) != sans(b)
    return n1, n2, dif



def _pile(P, R, d=0, tol=1):
    """Part des positions P (décalées de d) qui tombent à tol image près sur une position de R (triée)."""
    if not P:
        return 0.0
    return sum(1 for p in P if bisect.bisect_right(R, p + d + tol) > bisect.bisect_left(R, p + d - tol)) / len(P)


def planche(path, s, images, out):
    """Preuve à l'œil : pour chaque image n de la liste, l'image n-1 et l'image n côte à côte (une ligne par repère), en une seule image PNG."""
    work = Path(tempfile.mkdtemp(dir=str(WORKDV)))
    try:
        k = 0
        fps = dv._frac(s["fps"]) or 23.976
        for n in images:
            r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{max(0, n - 1) / fps:.4f}", "-i", str(path), "-map", "0:v:0", "-frames:v", "2",
                                       "-vf", "scale=480:-2,format=rgb24", str(work / f"t{k:03d}_%d.png")], capture_output=True, timeout=180)
            if r.returncode == 0 and (work / f"t{k:03d}_2.png").exists():
                os.rename(work / f"t{k:03d}_1.png", work / f"i{2 * k:03d}.png")
                os.rename(work / f"t{k:03d}_2.png", work / f"i{2 * k + 1:03d}.png")
                k += 1
        if not k:
            return False
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-framerate", "1", "-i", str(work / "i%03d.png"), "-vf", f"tile=2x{k}:padding=6:color=0xd03030",
                            "-frames:v", "1", str(out)], capture_output=True, timeout=120)
        return r.returncode == 0 and out.exists()
    finally:
        shutil.rmtree(work, ignore_errors=True)


PLANCHES = core.BASE / "data" / "dv-planches"


def _episode(p):
    """(saison, épisode) d'après le nom du fichier, ou None (film)."""
    m = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", Path(p).name)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _annee(p):
    m = re.search(r"(?<!\d)((?:19|20)\d\d)(?!\d)", Path(p).name)
    return m.group(1) if m else None


def empreinte_couche(scenes, frames):
    """Repères de plan de la couche, compressés, gardés dans le résultat du contrôle : le cache des mesures est effacé
    après 10 jours, l'empreinte reste pour reconnaître plus tard une couche recopiée (05/12)."""
    r = [x for x in scenes if x > 0]
    return {"frames": frames, "reperes": base64.b64encode(zlib.compress(array.array("I", r).tobytes(), 9)).decode()}


def _reperes_empreinte(e):
    a = array.array("I")
    a.frombytes(zlib.decompress(base64.b64decode(e["reperes"])))
    return list(a)


_INDEX = {"ts": 0.0, "liste": []}


def _index_couches():
    """Couches déjà contrôlées : (fichier, verdict, images, repères), dernier contrôle de chaque fichier. Relu au plus
    toutes les 2 minutes (le banc d'essai rejoue des centaines de contrôles d'affilée)."""
    if time.time() - _INDEX["ts"] < 120:
        return _INDEX["liste"]
    par = {}
    for r in core.sql("SELECT base, verdict, result FROM dv_jobs WHERE kind IN ('check','fix') AND status='done' "
                      "AND result IS NOT NULL ORDER BY COALESCE(finished, added), id"):
        try:
            res = json.loads(r["result"])
        except ValueError:
            continue
        cou, emp = res.get("couche") or {}, res.get("empreinte_couche")
        nat = cou.get("nature") or {}
        if nat.get("fixe") or nat.get("coupes_regulieres"):
            continue                                     # couche générée : repères réguliers, pareils partout
        try:
            if emp:
                rep, n = _reperes_empreinte(emp), emp["frames"]
            elif res.get("cache") and (Path(res["cache"]) / "rpu.bin.scenes").exists():
                sc = (Path(res["cache"]) / "rpu.bin.scenes").read_text().split()
                rep, n = [int(x) for x in sc if x.isdigit() and int(x) > 0], cou.get("frames") or 0
            else:
                continue
        except (OSError, ValueError, zlib.error):
            continue
        v = r["verdict"]
        if v == "FAIT":
            v = (res.get("synchro") or {}).get("verdict", v)
        par[r["base"]] = (r["base"], v, n, rep)
    _INDEX.update(ts=time.time(), liste=list(par.values()))
    return _INDEX["liste"]


def _meme_couche(A, nA, B, nB):
    """Même couche, repère pour repère, sur la partie commune (une couche recopiée puis étirée ou coupée à la longueur
    d'un autre épisode garde ses repères aux mêmes images)."""
    n = min(nA, nB)
    if not n or n < 0.5 * max(nA, nB):
        return False
    a, b = {x for x in A if x < n - 24}, {x for x in B if x < n - 24}
    if min(len(a), len(b)) < 100:
        return False
    return len(a & b) >= 0.9 * max(len(a), len(b))


def couche_ailleurs(path, scenes, frames):
    """Couche recopiée d'un autre épisode (05/12, Spider-Noir saison 1 de la team Amen : 16 fichiers pour 2 couches ;
    celle de l'épisode 1, étirée, se retrouve dans les épisodes 3, 4, 5 et 8). On cherche, parmi les couches déjà
    contrôlées, la même couche dans un AUTRE épisode (même saison et épisode = autre version du même épisode, normal).
    Films : seulement entre deux films d'années différentes (un hybride partage sa couche avec sa source)."""
    ep, an = _episode(path), _annee(path)
    S = [x for x in scenes if x > 0]
    autres = []
    for base, v, n, rep in _index_couches():
        if base == path:
            continue
        e2 = _episode(base)
        if ep:
            if not e2 or e2 == ep:
                continue
        elif e2 or not an or not _annee(base) or _annee(base) == an:
            continue
        if _meme_couche(S, frames, rep, n) and os.path.exists(base):
            autres.append({"fichier": base, "verdict": v, "images": n})
    if not autres:
        return None
    nom = lambda f: (f"S{_episode(f)[0]:02d}E{_episode(f)[1]:02d}" if _episode(f) else _titre_nom(Path(f).name))
    prop = next((x for x in autres if x["verdict"] == "OK"), None)
    noms = sorted({nom(x["fichier"]) for x in autres if x is not prop})
    return {"proprietaire": prop and dict(prop, nom=nom(prop["fichier"])), "partage": noms, "ecart": prop and frames - prop["images"]}


def decider(d, s, hp=None, path=None):
    """Verdict d'un contrôle à partir des mesures en cache (d = dossier de mesurer()) — rejouable par le banc d'essai sans relire le film.
    Un verdict négatif (décalée, variable, montage, ne correspond pas) exige deux preuves qui concordent : les repères de plan de la couche ET
    ses changements de réglage (deux informations distinctes de la couche, comparées aux vraies coupes) ; le suivi de luminosité et le HDR10+
    (hp = (débuts de scène, nombre d'images)) viennent en plus. Désaccord → « impossible à conclure », jamais d'action automatique."""
    stats = lire_stats(d)
    ic = info_couche(d / "rpu.bin")
    C = coupes(stats[3])
    n_video = len(stats[0])
    a = aligner(ic["scenes"], C, ic["frames"], n_video)
    nat = nature_couche(d / "rpu.bin", ic)
    res = {"couche": dict({k: v for k, v in ic.items() if k != "scenes"}, nature=nat), "synchro": a, "cache": str(d), "controles": []}
    ctl = res["controles"]
    c = lambda nom, etat, texte: ctl.append({"nom": nom, "etat": etat, "texte": texte})
    v, ph = expliquer(a["verdict"], a["phrase"], s, ic, nat, a, n_video)
    if nat.get("fixe"):
        return v, ph, res
    if not nat.get("coupes_regulieres"):
        res["empreinte_couche"] = empreinte_couche(ic["scenes"], ic["frames"])
    L = _l1(d / "rpu.bin")
    ch = [i for i in range(1, len(L)) if L[i] != L[i - 1]]
    a2 = aligner(ch, C, ic["frames"], n_video) if len(ch) >= 30 else None
    lum = suivi_luminosite(stats[0], d / "rpu.bin")
    res.update(synchro_reglages=a2, luminosite=lum)
    d1 = a["segments"][0]["d"] if a.get("segments") else None
    d2 = a2["segments"][0]["d"] if a2 and a2.get("segments") else None
    meme_long = abs((ic.get("frames") or 0) - n_video) <= 2
    net = lambda t: t.replace(" (autre version du film ?)", "") if meme_long else t        # même longueur : pas « une autre version »
    c("Repères de plan de la couche", "ok" if a["verdict"] == "OK" else "warn", net(a["phrase"]))
    if a2:
        c("Changements de réglage de la couche", "ok" if a2["verdict"] == "OK" else "warn",
          f"{len(ch)} changements de réglage : " + net(a2["phrase"]).replace("des plans de la couche", "de ces changements"))
    if lum["etat"] == "suit":
        c("Suivi de la luminosité", "ok", f"La luminosité annoncée par la couche suit celle de l'image (meilleur accord à {lum['meilleur']:+d} images).")
    elif lum["etat"] == "ne_suit_pas":
        c("Suivi de la luminosité", "warn", "La luminosité annoncée par la couche ne suit pas celle de l'image, quel que soit le décalage.")
    else:
        c("Suivi de la luminosité", "mute", "Indéterminé (ce test ne tranche pas pour cette couche).")
    if hp:
        debuts, n_hp = hp
        sur_coupes, sur_reperes = _pile(debuts, C), _pile(debuts, [x for x in ic["scenes"] if x > 0], d1 or 0)
        res["hdr10plus"] = {"scenes": len(debuts), "images": n_hp, "sur_coupes": round(sur_coupes, 3), "reperes_sur_scenes": round(sur_reperes, 3)}
        c("Scènes HDR10+ du fichier", "ok" if sur_coupes >= 0.6 else "warn",
          f"{len(debuts)} scènes, {sur_coupes * 100:.0f} % sur les vraies coupes" + (" : la détection des coupes est confirmée" if sur_coupes >= 0.6 else " : la détection des coupes est douteuse")
          + f" ; {sur_reperes * 100:.0f} % sur les repères de la couche Dolby Vision.")
    fs = fin_seule(a, a2, ic, n_video, s)
    if fs and v != "OK":
        res["fin_seule"] = fs
        dec = abs(fs["d"]) / fs["fps"]
        c("Fin du film", "ok", f"Seules les {fs['secondes']} dernières secondes (à partir de {fmt_hm(fs['debut'] / fs['fps'])}, {fs['plans']} plans) sont décalées de {dec:.0f} s : "
          "cette version a quelques secondes de plus (ou de moins) juste avant la fin du générique. Sur un générique, sans effet visible.")
        v, ph = "OK", (f"Synchro parfaite sur tout le reste : {fs['pile'] * 100:.0f} % des plans tombent pile sur une vraie coupe. Seule la toute fin ({fs['secondes']} s, "
                       f"probablement le générique) est décalée de {dec:.0f} s : sans effet visible, rien à corriger. Les images de la fin sont dans le rapport pour vérifier.")
    gs = None if fs else generique_seul(a, n_video, s, lum)
    if gs and v != "OK":
        res["generique_seul"] = gs
        c("Générique de fin", "ok", f"Le seul passage décalé ({gs['secondes']} s à partir de {fmt_hm(gs['debut'] / gs['fps'])}) est dans le "
          "générique de fin : ses cartons se ressemblent tous et changent au même rythme, la comparaison des plans s'y trompe. "
          "Sans effet visible, rien à corriger.")
        v, ph = "OK", (f"Synchro parfaite en dehors du générique de fin : {gs['pile'] * 100:.0f} % des plans tombent pile sur une "
                       "vraie coupe. Le générique, fait de cartons presque identiques, ne permet pas de juger : rien à corriger.")
    ds = None if (fs or gs or v == "OK") else decale_sauf_generique(a, a2, n_video, s, lum)
    if ds:
        res["decale_sauf_generique"] = ds
        res["synchro_reperes"] = a
        sens = "EN AVANCE" if ds["d"] > 0 else "EN RETARD"
        ph = (f"La couche est {sens} de {abs(ds['d'])} images ({abs(ds['d']) / ds['fps']:.2f} s) sur tout le film : les changements de réglage, "
              f"les repères de plan et la luminosité le disent tous. Seul un passage de {ds['secondes']} s du générique de fin "
              f"({ds['plans']} plans, à partir de {fmt_hm(ds['debut'] / ds['fps'])}) donne une autre mesure, sans valeur sur des cartons "
              "qui se ressemblent. Réparable par simple décalage de la couche.")
        a = res["synchro"] = dict(a2, phrase=ph)
        c("Générique de fin", "ok", f"Le seul passage qui donne un autre décalage ({ds['secondes']} s, {ds['plans']} plans) est dans le générique "
          f"de fin : le décalage de {abs(ds['d'])} images vaut pour tout le reste ({ds['pile'] * 100:.0f} % des plans pile).")
        v = "DECALE"
    if v == "OK":
        return v, ph, res
    ae = couche_ailleurs(path, ic["scenes"], ic["frames"]) if path and a["verdict"] == "INCOMPATIBLE" else None
    if ae:                                        # deux preuves : couche identique à celle d'un autre épisode + 0 % pile
        res["autre_episode"] = ae
        pr = ae["proprietaire"]
        if pr:
            et = ""
            if ae["ecart"]:
                nb = f"{abs(ae['ecart']):,}".replace(",", " ")
                et = f", {'étirée' if ae['ecart'] > 0 else 'coupée'} de {nb} images pour avoir la longueur de cet épisode"
            txt = (f"La couche est celle de {pr['nom']} (identique repère pour repère{et}), où elle est en synchro "
                   "parfaite.")
            if ae["partage"]:
                txt += " On la retrouve aussi dans : " + ", ".join(ae["partage"]) + "."
        else:
            txt = ("La même couche se trouve aussi dans : " + ", ".join(ae["partage"]) + ". Une couche recopiée d'un "
                   "épisode à l'autre ne peut être juste que pour un seul d'entre eux.")
        c("Couche d'un autre épisode", "bad", txt)
        ph = ("La couche Dolby Vision n'est pas celle de cet épisode : " + txt.replace("La couche est celle", "c'est celle", 1)
              .replace("La même couche", "la même couche", 1) + " Erreur de "
              "fabrication de la release : aucun recalage possible, il faut une autre version ou une nouvelle couche.")
        if hp and res["hdr10plus"]["sur_coupes"] >= 0.6:
            ph += " Le HDR10+ du fichier, lui, suit l'image : une nouvelle couche peut en être générée."
        return "INCOMPATIBLE", ph, res
    if v in ("INCOMPATIBLE", "INCERTAIN") or (a2 or {}).get("verdict") == "INCOMPATIBLE":
        fps_ = dv._frac(s.get("fps") or "24000/1001") or 23.976
        g = glissement(ic["scenes"], C, ic["frames"], n_video, fps_)
        if g:
            res["glissement"] = g
            c("Glissement de la couche", "bad", f"La couche glisse peu à peu par rapport à l'image : {g['debut']:.0f} s d'écart au début, "
              f"{g['fin']:.0f} s à la fin ({g['sur_la_droite']} tranches de 2 min sur {g['tranches']} le confirment).")
            return "INCOMPATIBLE", (f"La couche glisse peu à peu : {abs(g['debut']):.0f} s d'écart au début, {abs(g['fin']):.0f} s à la fin. "
                                    "Elle a été faite pour une version qui défile à une vitesse un peu différente : les réglages de lumière "
                                    "arrivent de plus en plus en retard. Impossible à recaler par simple décalage."), res
    # verdict négatif : il faut une seconde preuve
    if v in ("DECALE",):
        accord = (a2 and a2["verdict"] in ("DECALE", "OK") and d2 is not None and abs(d2 - d1) <= 1) or \
                 (lum["etat"] == "suit" and d1 is not None and abs(lum["meilleur"] - d1) <= 12)
    elif v == "VARIABLE":                                               # réparée automatiquement : preuve stricte
        b = bulle(a, s)
        if b:
            res["bulle"] = b
            return "INCERTAIN", (f"Un passage de {b['secondes']} s (à partir de {fmt_hm(b['debut'] / b['fps'])}) semble décalé de "
                                 f"{b['ecart'] / b['fps']:.0f} s, puis tout redevient calé comme avant. C'est le plus souvent une fausse "
                                 "alerte (plans presque identiques, comme des cartons de générique) : aucune réparation automatique, "
                                 "à vérifier à l'œil sur la planche d'images."), res
        accord = bool(a2 and a2["verdict"] == "VARIABLE")
    elif v == "MONTAGE":                                                # jamais d'action automatique ; une scène en plus sans changement de réglage (générique) laisse les réglages « parfaits »
        accord = bool(a2 and a2["verdict"] in ("MONTAGE", "OK"))
    elif v == "INCOMPATIBLE":
        accord = bool(a2 and a2["verdict"] in ("INCOMPATIBLE", "INCERTAIN")) and lum["etat"] != "suit"
        if accord and hp and res["hdr10plus"]["sur_coupes"] < 0.3:
            accord = False                                               # le HDR10+ ne suit pas nos coupes : c'est notre détection qui est douteuse
        if accord and abs((ic.get("frames") or 0) - n_video) <= 2:
            ph = ("La couche a exactement la longueur du film, mais ni ses repères de plan ni ses changements de réglage ne tombent sur les changements de plan de l'image : "
                  "elle a été mal fabriquée (ou faite pour un autre master), ce n'est pas une autre version du montage.")
            if hp and res["hdr10plus"]["sur_coupes"] >= 0.6:
                ph += " Le HDR10+ du fichier, lui, suit l'image : une nouvelle couche peut en être générée."
    else:
        accord = True
    if not accord:
        res["desaccord"] = True
        avis = ["repères de plan : " + LIBELLES.get(a["verdict"], (a["verdict"],))[0].lower(),
                "changements de réglage : " + (LIBELLES.get(a2["verdict"], (a2["verdict"],))[0].lower() if a2 else "trop peu pour juger"),
                "luminosité : " + {"suit": f"suit l'image (à {lum.get('meilleur', 0):+d} images)", "ne_suit_pas": "ne suit pas l'image"}.get(lum["etat"], "indéterminé")]
        if hp:
            avis.append(f"HDR10+ : {res['hdr10plus']['sur_coupes'] * 100:.0f} % de ses scènes sur nos coupes")
        return "INCERTAIN", ("Les preuves ne concordent pas (" + " ; ".join(avis) + ") : aucune action automatique, à regarder. " + ph), res
    return v, ph, res


def generique_seul(a, n_video, s, lum):
    """Décalage seulement dans le générique de fin (03/12, Emily in Paris S04E07 : cartons des doublages étrangers, tous
    semblables, qui changent toutes les 2 s ; la comparaison des plans les associe au carton voisin → faux « décalage
    variable », et la réparation automatique décalait vraiment la fin). Banc du 03/12 : Emily S04E07, Cobra Kai S06
    (8 épisodes), Rebel Moon, tous décalés uniquement dans le chapitre « Credits ».
    Exige : un chapitre nommé générique dans le dernier quart du film, tout passage décalé à l'intérieur, le reste du film
    à 0 image avec au moins 60 % des plans pile, et une luminosité qui ne contredit pas."""
    segs = (a or {}).get("segments") or []
    gen = (s or {}).get("generique") or []
    if len(segs) < 2 or not gen or segs[0]["d"] != 0 or (lum or {}).get("etat") == "ne_suit_pas":
        return None
    fps = dv._frac(s.get("fps") or "24000/1001") or 23.976
    duree = n_video / fps
    zones = [(g0 * fps - fps, float("inf") if g1 >= duree - 10 else g1 * fps + fps) for g0, g1 in gen if g0 >= 0.75 * duree]
    hors = [x for x in segs if x["d"] != 0]
    if not zones or not all(any(z0 <= x["debut"] and x["fin"] <= z1 for z0, z1 in zones) for x in hors):
        return None
    zero = [x for x in segs if x["d"] == 0]
    tot = sum(x.get("plans", 0) for x in zero) or 1
    pile = sum(x["pile"] * x.get("plans", 0) for x in zero) / tot
    if pile < 0.6:
        return None
    return {"debut": hors[0]["debut"], "secondes": round(sum(x["fin"] - x["debut"] for x in hors) / fps),
            "d": max((x["d"] for x in hors), key=abs), "pile": round(pile, 3), "fps": fps}


def decale_sauf_generique(a, a2, n_video, s, lum):
    """Couche décalée du même nombre d'images sur tout le film, sauf un court passage de la fin (08/12, The Mandalorian S02E08 :
    changements de réglage à +32 images partout, repères de plan à +32 sauf 25 s de générique à +92 sur 10 plans, luminosité à +36 ;
    le contrôle concluait « montage différent » et bloquait une réparation pourtant simple).
    Exige les trois preuves : changements de réglage d'un seul tenant (DECALE, au moins 60 % pile) ; repères de plan au même décalage
    au début, le passage différent dans les 15 derniers % du film, moins de 2 min et moins de 3 % des plans ; luminosité qui suit à 12 images près."""
    segs = (a or {}).get("segments") or []
    s2 = (a2 or {}).get("segments") or []
    if len(segs) < 2 or len(s2) != 1 or a2.get("verdict") != "DECALE" or (a2.get("pile") or 0) < 0.6:
        return None
    dd = s2[0]["d"]
    if not dd or segs[0]["d"] != dd or (lum or {}).get("etat") != "suit" or abs((lum.get("meilleur") or 0) - dd) > 12:
        return None
    hors = [x for x in segs if x["d"] != dd]
    bons = [x for x in segs if x["d"] == dd]
    fps = dv._frac((s or {}).get("fps") or "24000/1001") or 23.976
    plans = sum(x.get("plans", 0) for x in segs) or 1
    if (not hors or min(x["debut"] for x in hors) < 0.85 * n_video or sum(x["fin"] - x["debut"] for x in hors) > 120 * fps
            or sum(x.get("plans", 0) for x in hors) > 0.03 * plans):
        return None
    tot = sum(x.get("plans", 0) for x in bons) or 1
    pile = sum(x["pile"] * x.get("plans", 0) for x in bons) / tot
    if pile < 0.6:
        return None
    return {"d": dd, "debut": hors[0]["debut"], "secondes": round(sum(x["fin"] - x["debut"] for x in hors) / fps),
            "plans": sum(x.get("plans", 0) for x in hors), "pile": round(pile, 3), "fps": fps}


def bulle(a, s):
    """Passage décalé puis retour exact au décalage de départ (03/12) : presque toujours des plans semblables mal associés
    (cartons de générique), pas un vrai montage différent. Banc du 03/12 : 21 cas, aucun vrai ; la seule réparation réussie
    d'un tel cas (La Bataille de Gaulle) ne bougeait qu'une image, d'où la tolérance de 2 images."""
    segs = (a or {}).get("segments") or []
    if len(segs) < 3 or segs[0]["d"] != segs[-1]["d"]:
        return None
    hors = [x for x in segs if x["d"] != segs[0]["d"]]
    ecart = max((x["d"] - segs[0]["d"] for x in hors), key=abs)
    if abs(ecart) <= 2:
        return None
    fps = dv._frac((s or {}).get("fps") or "24000/1001") or 23.976
    return {"debut": hors[0]["debut"], "secondes": round(sum(x["fin"] - x["debut"] for x in hors) / fps), "ecart": abs(ecart), "fps": fps}


def fin_seule(a, a2, ic, n_video, s):
    """Couche parfaite sauf la toute fin (03/12, Alien Earth : « montage différent » ou « impossible à conclure » pour 40 à 75 s de générique).
    Banc du 03/12 (392 contrôles) : 7 cas, tous décalés d'un nombre rond de secondes (6, 10, 12 s) sur la dernière minute seulement : la version
    vidéo a quelques secondes de plus avant la fin du générique. Sans effet visible : rien à corriger.
    Exige : même longueur de couche et de vidéo, tout le reste du film à 0 image de décalage, le morceau final court (moins de 2 min) et pauvre
    en plans (40 au plus), et les changements de réglage de la couche calés sur tout le film (seconde preuve)."""
    segs = (a or {}).get("segments") or []
    if len(segs) < 2 or abs((ic.get("frames") or 0) - n_video) > 2:
        return None
    fps = dv._frac(s.get("fps") or "24000/1001") or 23.976
    der = segs[-1]
    if any(x["d"] != 0 for x in segs[:-1]) or der["d"] == 0 or der["debut"] < n_video - 120 * fps or der.get("plans", 99) > 40:
        return None
    s2 = (a2 or {}).get("segments") or []
    if not a2 or a2.get("verdict") != "OK" or len(s2) != 1 or s2[0]["d"] != 0:
        return None
    tot = sum(x.get("plans", 0) for x in segs[:-1]) or 1
    pile = sum(x["pile"] * x.get("plans", 0) for x in segs[:-1]) / tot
    if pile < 0.6:
        return None
    return {"debut": der["debut"], "secondes": round((n_video - der["debut"]) / fps), "plans": der.get("plans", 0), "d": der["d"], "pile": round(pile, 3), "fps": fps}


def mesure_image(path, sec, W=384, H=216):
    """Une image réduite : part de noir, part de clair, couleur du clair et part de « traits fins » (pixel clair entouré
    de noir à 2 pixels près, à l'horizontale ET à la verticale : les lettres d'un générique)."""
    r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{sec:.3f}", "-i", str(path), "-frames:v", "1",
                               "-vf", f"scale={W}:{H}:flags=area,format=rgb24", "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    b = r.stdout
    if len(b) < W * H * 3:
        return None
    n = W * H
    Y = [0.2126 * b[3 * i] + 0.7152 * b[3 * i + 1] + 0.0722 * b[3 * i + 2] for i in range(n)]
    cl = [i for i in range(n) if Y[i] > 60]
    sat = sum(max(b[3 * i:3 * i + 3]) - min(b[3 * i:3 * i + 3]) for i in cl)
    fin_ = 0
    for i in cl:
        x, y = i % W, i // W
        if any(Y[y * W + x + d] < 24 for d in (-2, -1, 1, 2) if 0 <= x + d < W) and any(Y[(y + d) * W + x] < 24 for d in (-2, -1, 1, 2) if 0 <= y + d < H):
            fin_ += 1
    return {"noir": round(sum(1 for v in Y if v < 24) / n, 3), "clair": round(len(cl) / n, 4),
            "sat": round(sat / len(cl), 1) if cl else 0.0, "fin": round(fin_ / len(cl), 2) if cl else 0.0}


def image_generique(m):
    """Carton de générique : presque tout noir, un peu de texte clair, peu coloré, en traits fins. Étalonné le 03/12 :
    14 passages décalés (Emily, Cobra Kai, Avatar, Astérix, Chief of War, Alien Earth…), tous des génériques : traits fins
    27 à 97 % ; 195 images prises au hasard hors générique (52 sombres) : traits fins 9 % au plus, aucune retenue."""
    return bool(m) and m["noir"] >= 0.85 and 0.001 <= m["clair"] <= 0.06 and m["sat"] <= 30 and m["fin"] >= 0.2


def images_passage(path, s, segs, n_v, out):
    """Images systématiques du passage décalé (03/12, demande : « ça doit être systématique ») : 4 images réparties entre le
    premier et le dernier morceau décalé, en mosaïque, chacune jugée « carton de générique » ou non."""
    d0 = segs[0]["d"]
    hors = [x for x in segs if x["d"] != d0]
    if not hors:
        return None
    fps = dv._frac(s.get("fps") or "24000/1001") or 23.976
    deb, fin = hors[0]["debut"], min(n_v, max(x["fin"] for x in hors))
    ims = [int(deb + (fin - deb) * k / 4) for k in (0.5, 1.5, 2.5, 3.5)]
    ms = [mesure_image(path, x / fps) for x in ims]
    nb = sum(1 for m in ms if image_generique(m))
    vignettes(path, s, ims, out)
    return {"debut": deb, "fin": fin, "images": ims, "mesures": ms, "nb_generique": nb, "generique": nb >= 3,
            "fin_film": deb >= 0.75 * n_v}


def generique_vu(v, a, z):
    """Le passage décalé est le générique de fin, vu sur les images : verdict OK (seulement pour un décalage variable, un
    montage différent ou un contrôle indécis ; le reste du film doit être calé à 0 image, 60 % des plans pile au moins)."""
    segs = (a or {}).get("segments") or []
    if v not in ("VARIABLE", "MONTAGE", "INCERTAIN") or not z or not z["generique"] or not z["fin_film"] or not segs or segs[0]["d"] != 0:
        return False
    zero = [x for x in segs if x["d"] == 0]
    tot = sum(x.get("plans", 0) for x in zero) or 1
    return sum(x["pile"] * x.get("plans", 0) for x in zero) / tot >= 0.6


def vignettes(path, s, images, out):
    """Quelques images isolées en mosaïque 2 colonnes (fin du film décalée : l'utilisateur juge si c'est bien un générique)."""
    work = Path(tempfile.mkdtemp(dir=str(WORKDV)))
    try:
        fps, k = dv._frac(s["fps"]) or 23.976, 0
        for n in images:
            r = subprocess.run(NICE + ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{n / fps:.4f}", "-i", str(path), "-frames:v", "1",
                                       "-vf", "scale=480:-2,format=rgb24", str(work / f"i{k:03d}.png")], capture_output=True, timeout=300)
            if r.returncode == 0 and (work / f"i{k:03d}.png").exists():
                k += 1
        if not k:
            return 0
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-framerate", "1", "-i", str(work / "i%03d.png"), "-vf", f"tile=2x{(k + 1) // 2}:padding=6:color=0x202020",
                            "-frames:v", "1", str(out)], capture_output=True, timeout=120)
        return k if r.returncode == 0 and out.exists() else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _check(job, fin=92):
    base = job["base"]
    _etape("Lecture des informations", 1)
    s = sonde(base)
    res = {"base": {k: v for k, v in s.items() if k != "info"}}
    if not s.get("dv"):
        return "PAS_DE_DV", "Ce fichier n'a pas de couche Dolby Vision.", res
    if s["codec"] != "hevc":
        return "INCERTAIN", (f"Dolby Vision dans un flux {s['codec'].upper()} : ce contrôle ne sait mesurer que le HEVC. "
                             "Ce fichier peut quand même servir de source pour un hybride (sa couche est alors récupérée)."), res
    d = mesurer(base, s, rpu=True, libelle="Contrôle : je relis l'image et j'extrais la couche", p0=2, p1=fin)
    _etape("Comparaison : repères et réglages de la couche face aux changements de plan de l'image", fin + 1)
    v, ph, r2 = decider(d, s, path=base)
    if v not in ("OK", "GENEREE", "PAS_DE_DV") and s.get("hdr10plus"):          # verdict négatif : le HDR10+ du fichier comme preuve de plus
        js = hdr10plus_json(base, s)
        if js:
            v, ph, r2 = decider(d, s, scenes_hdr10plus(js), path=base)
    res.update(r2)
    try:                                                                         # 21/12 : réglages HDR et lumière réelle (pour information)
        lum = lumiere_resume(d, dv._frac(s.get("fps") or "24000/1001") or 23.976)
        if lum:
            res["lumiere"] = {k: x for k, x in lum.items() if k != "courbe"}
            if job.get("id"):
                PLANCHES.mkdir(parents=True, exist_ok=True)
                (PLANCHES / f"{job['id']}-lum.json").write_text(json.dumps(lum["courbe"]))
        res["hdr"] = controles_hdr(info_couche(d / "rpu.bin"), s, lum)
    except Exception:  # noqa: BLE001
        pass
    if v not in ("OK", "GENEREE") and job.get("id"):                                # preuve à l'œil : 3 repères de la couche et 3 vraies coupes
        try:
            _etape("Planche d'images : repères de la couche et vraies coupes", fin + 4)
            C = coupes(lire_stats(d)[3])
            rep = [x for x in (r2["synchro"].get("plans") or info_couche(d / "rpu.bin")["scenes"]) if x > 48]
            rep = [x for x in rep if not C[bisect.bisect_left(C, x - 2):bisect.bisect_right(C, x + 2)]] or rep
            cut = [x for x in C if x > 48]
            pick = lambda L: [L[len(L) * k // 4] for k in (1, 2, 3)] if len(L) >= 3 else L
            if planche(base, s, pick(rep) + pick(cut), PLANCHES / f"{job['id']}.png"):
                res["planche"] = {"reperes": pick(rep), "coupes": pick(cut)}
        except Exception:  # noqa: BLE001
            pass
    segs = (r2.get("synchro") or {}).get("segments") or []
    if job.get("id") and len(segs) >= 2:                                         # passage décalé : toujours des images (03/12)
        try:
            _etape("Images du passage décalé")
            n_v = (r2.get("synchro") or {}).get("n_video") or segs[-1]["fin"]
            z = images_passage(base, s, segs, n_v, PLANCHES / f"{job['id']}-fin.png")
            if z:
                res["fin_images"] = {"debut": z["debut"], "images": z["images"]}
                res["passage"] = z
                if generique_vu(v, r2.get("synchro"), z):
                    fps = dv._frac(s.get("fps") or "24000/1001") or 23.976
                    res.setdefault("controles", []).append({"nom": "Générique de fin", "etat": "ok", "texte":
                        f"Le seul passage décalé (à partir de {fmt_hm(z['debut'] / fps)}) est le générique de fin, reconnu sur les images "
                        "(texte clair sur fond noir) : un générique a trop peu de changements de plan pour juger la synchro. Rien à corriger."})
                    res["generique_vu"] = {"avant": v}
                    v, ph = "OK", ("Synchro parfaite en dehors du générique de fin (reconnu sur les images : texte clair sur fond noir) : "
                                   "rien à corriger.")
        except Exception:  # noqa: BLE001
            pass
    if False:                                                                    # ancien bloc « fin du film », remplacé ci-dessusur juger si c'est un générique (03/12)
        try:
            _etape("Images de la fin du film")
            der, n_v = segs[-1], (r2.get("synchro") or {}).get("n_video") or segs[-1]["fin"]
            ims = [int(der["debut"] + (n_v - der["debut"]) * k / 5) for k in (0.3, 1.5, 2.5, 3.5)]
            if vignettes(base, s, ims, PLANCHES / f"{job['id']}-fin.png"):
                res["fin_images"] = {"debut": der["debut"], "images": ims}
        except Exception:  # noqa: BLE001
            pass
    return v, ph, res


def _fix(job):
    v, ph, res = _check(job, fin=38 if job["mode"] in ("test", "replace") else 92)
    if v == "INCOMPATIBLE" and res.get("glissement") and job["mode"] in ("test", "replace"):    # couche qui glisse (03/12)
        dc = Path(res["cache"])
        ic_, st_ = info_couche(dc / "rpu.bin"), lire_stats(dc)
        fps_ = dv._frac((res.get("base") or {}).get("fps") or "24000/1001") or 23.976
        segs, prev = segments_glissement(ic_["scenes"], coupes(st_[3]), ic_["frames"], len(st_[0]), res["glissement"], fps_)
        if not segs or prev < 0.5:
            return v, f"Réparation impossible : même recalée plan par plan, la couche ne tomberait pas assez sur l'image ({prev * 100:.0f} % des plans).", res
        res["synchro"] = dict(res["synchro"], segments=segs, pile=prev, verdict="GLISSE")
        res["recalage_glissement"] = {"morceaux": len(segs), "pile_prevue": prev}
        v = "GLISSE"
    if v not in ("DECALE", "VARIABLE", "GLISSE") and not (job["force"] and v == "MONTAGE"):
        return v, ("Rien à réparer : " if v in ("OK", "GENEREE") else "Réparation impossible : ") + ph, res
    if job["mode"] not in ("test", "replace"):
        return v, ph, res
    base = job["base"]
    s = sonde(base)
    d = Path(res["cache"])
    stats = lire_stats(d)
    a = res["synchro"]
    carte = construire_carte(a["segments"], a["n_couche"], a["n_video"])
    work = dossier_travail(s["size"])
    try:
        p = ST["pct"]
        q = lambda f: p + (100 - p) * f
        _etapes_fabrication([("Contrôle de la synchro", 0, p)], p)
        _zone(q(0), q(0.04))
        _etape("Fabrication : couche recalée")
        rpu2 = couche_recalee(d / "rpu.bin", carte, work / "rpu_recale.bin")
        vid = preparer_video(base, s, rpu2, work, q(0.04), q(0.45))
        sortie, harmo = finir(base, s, vid, ["--no-video", str(base)], work, q(0.45), q(0.72))     # une seule écriture (03/12)
        res["harmonisation"] = harmo
        ic0 = info_couche(d / "rpu.bin")
        ver = verifier(sortie, base, s, coupes(stats[3]), len(stats[0]), a["pile"], q(0.72), q(0.88), nb_attendu=-1,   # le fichier livré lui-même
                       generique=res.get("decale_sauf_generique"), reglages={k: ic0.get(k) for k in ("cm", "l2", "l8", "l6v")})
        res["verification"] = ver
        if not ver["ok"]:
            return "INCERTAIN", "Fichier fabriqué mais refusé au contrôle, l'original n'est pas touché : " + " ; ".join(ver["problemes"]), res
        res["livraison"] = livrer(base, sortie, job["mode"], "fix", "couche Dolby Vision recalée : " + ph[:200] + " ; " + harmo, q(0.88), 100)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return "FAIT", ("Copie de test prête dans « Tests DV »" if job["mode"] == "test" else "Fichier remplacé, original en Corbeille") + ", " + harmo + " — " + ph, res


def _gen(job):
    """Nouvelle couche Dolby Vision générée depuis le HDR10+ du fichier lui-même (dovi_tool generate, CM v4.0, zone active et étiquettes HDR du fichier).
    Pour une couche mal fabriquée (Les Ensorceleuses 1998, 29/11) quand le HDR10+ suit l'image. Calée par construction (même fichier), contrôlée quand même :
    repères de la couche générée face aux vraies coupes, puis le fichier fabriqué comme une réparation (synchro, image identique au pixel, pistes)."""
    base = job["base"]
    fab = job["mode"] in ("test", "replace")
    _etape("Lecture des informations", 1)
    s = sonde(base)
    res = {"base": {k: v for k, v in s.items() if k != "info"}, "controles": []}
    c = lambda nom, etat, texte: res["controles"].append({"nom": nom, "etat": etat, "texte": texte})
    if s["codec"] != "hevc" or s.get("transfer") != "smpte2084":
        return "GEN_REFUS", "Il faut une vidéo HEVC HDR10.", res
    if not s.get("hdr10plus"):
        return "GEN_REFUS", "Ce fichier n'a pas de HDR10+ : rien à partir de quoi générer une couche.", res
    d = mesurer(base, s, rpu=bool(s.get("dv")), libelle="Lecture de l'image : je repère chaque changement de plan", p0=2, p1=30 if fab else 36)
    stats = lire_stats(d)
    C, n_video = coupes(stats[3]), len(stats[0])
    _zone(30 if fab else 36, 34 if fab else 70)
    js = hdr10plus_json(base, s)
    if not js:
        return "GEN_REFUS", "HDR10+ illisible.", res
    debuts, n_hp = scenes_hdr10plus(js)
    sc = _pile(debuts, C)
    res["hdr10plus"] = {"scenes": len(debuts), "images": n_hp, "sur_coupes": round(sc, 3)}
    if n_hp != n_video:
        c("HDR10+", "bad", f"Le HDR10+ couvre {n_hp} images pour {n_video} images de vidéo.")
        return "GEN_REFUS", "Génération impossible : le HDR10+ ne couvre pas exactement la vidéo.", res
    if sc < 0.6:
        c("HDR10+", "bad", f"Seulement {sc * 100:.0f} % de ses {len(debuts)} scènes tombent sur un vrai changement de plan.")
        return "GEN_REFUS", "Génération déconseillée : le HDR10+ du fichier ne suit pas assez l'image.", res
    c("HDR10+", "ok", f"{len(debuts)} scènes, {sc * 100:.0f} % sur les vrais changements de plan, {n_hp} images (toute la vidéo).")
    _etape("Cadrage de l'image (zone active de la couche)")
    z = cadrage(base, s)
    res["cadrage"] = z
    work = dossier_travail(s["size"]) if fab else Path(tempfile.mkdtemp(dir=str(WORKDV)))
    try:
        cfg = {"cm_version": "V40", "length": n_video,
               "level5": {"active_area_left_offset": z["left"], "active_area_right_offset": z["right"], "active_area_top_offset": z["top"], "active_area_bottom_offset": z["bottom"]},
               "level6": {"max_display_mastering_luminance": int(round(s.get("mast_max") or 1000)), "min_display_mastering_luminance": max(1, int(round((s.get("mast_min") or 0.0001) * 10000))),
                          "max_content_light_level": int(s.get("maxcll") or 0), "max_frame_average_light_level": int(s.get("maxfall") or 0)}}
        (work / "gen.json").write_text(json.dumps(cfg))
        _etape("Génération de la couche depuis le HDR10+")
        rpu = work / "rpu_genere.bin"
        r = subprocess.run([DOVI, "generate", "-j", str(work / "gen.json"), "--hdr10plus-json", str(js), "--hdr10plus-peak-source", "histogram99", "-o", str(rpu)],
                           capture_output=True, text=True, timeout=900)
        if r.returncode or not rpu.exists():
            return "GEN_REFUS", "Génération impossible : " + (r.stderr or r.stdout)[-300:], res
        ic = info_couche(rpu)
        a = aligner(ic["scenes"], C, ic["frames"], n_video)
        if ic["frames"] == n_video:   # 25/12 (Ash 2025) : générée image par image depuis le HDR10+ du fichier, donc calée par construction ;
            p0 = _pile(ic["scenes"], C)  # un « décalage » vu par aligner n'est que du bruit (montage rapide), il reste noté pour info
            a = dict(a, verdict_brut=a["verdict"], verdict="OK", pile=round(p0, 3),
                     phrase=f"Calée par construction sur le HDR10+ du fichier : {p0 * 100:.0f} % des plans pile sur les coupes repérées.")
        res.update(couche=dict({k: v for k, v in ic.items() if k != "scenes"}), synchro=a)
        if ic["frames"] != n_video:
            c("Couche générée", "bad", f"La couche a {ic['frames']} images pour {n_video} images de vidéo.")
            return "GEN_REFUS", f"Génération impossible : la couche a {ic['frames']} images pour {n_video} images de vidéo.", res
        c("Couche générée", "ok", f"Profil {ic['profile']}, {ic['dm']}, {ic['shots']} plans, zone active {ic.get('l5') or 'pleine'}. {a['phrase']}")
        ph = (f"Une couche Dolby Vision peut être générée depuis le HDR10+ du fichier : {ic['shots']} plans, {a['pile'] * 100:.0f} % pile sur les changements de plan. "
              "Elle reprend les réglages scène par scène du HDR10+ (sans les retouches d'étalonneur d'une vraie couche de studio).")
        if not fab:
            return "GEN_OK", ph, res
        ph_fait = (f"Couche Dolby Vision générée depuis le HDR10+ : {ic['shots']} plans, {a['pile'] * 100:.0f} % pile sur les changements de plan "   # 24/12 : au passé une fois faite
                   "(réglages scène par scène du HDR10+, sans les retouches d'étalonneur d'une vraie couche de studio).")
        p = ST["pct"]
        q = lambda f: p + (100 - p) * f
        vid = preparer_video(base, s, rpu, work, q(0.02), q(0.45))
        sortie, harmo = finir(base, s, vid, ["--no-video", str(base)], work, q(0.45), q(0.72))     # une seule écriture (03/12)
        res["harmonisation"] = harmo
        ver = verifier(sortie, base, s, C, n_video, a["pile"], q(0.72), q(0.88), nb_attendu=-1, scenes_attendues=ic["scenes"])
        res["verification"] = ver
        if not ver["ok"]:
            return "GEN_REFUS", "Fichier fabriqué mais refusé au contrôle, l'original n'est pas touché : " + " ; ".join(ver["problemes"]), res
        res["livraison"] = livrer(base, sortie, job["mode"], "gen", "couche Dolby Vision générée depuis le HDR10+ : " + ph[:200] + " ; " + harmo, q(0.88), 100)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return "FAIT", ("Copie de test prête dans « Tests DV »" if job["mode"] == "test" else "Fichier remplacé, original en Corbeille") + ", " + harmo + ". " + ph_fait, res


def comparer_pistes(base, sb, src, ss, segs, n_b=None, n_s=None, son=None):
    """Atelier de pistes : pistes des deux fichiers, recommandations, et recalage de chaque piste audio de l'autre fichier vérifié au son.
    segs = segments de synchro image (aligner) ; un seul segment = décalage constant, seul cas où une piste peut passer d'un fichier à l'autre."""
    fb, fs_ = dv._frac(sb["fps"]) or 23.976, dv._frac(ss["fps"]) or 23.976
    sync = {"ok": False, "ms": 0, "phrase": ""}
    if abs(fb - fs_) > 0.01:
        sync["phrase"] = (f"Cadences différentes ({fb:.3f} et {fs_:.3f} images/s) : le son de l'autre fichier n'a pas la même vitesse, il faudrait le réencoder. "
                          "Pistes de l'autre fichier non proposées.")
    elif son is not None:                     # 08/12 : calage trouvé au son (atelier.calage_son), sans relire l'image
        if son["etat"] == "ok":
            sync.update(ok=True, ms=son["ms"], images=round(son["ms"] * fb / 1000), phrase=son["phrase"])
        else:
            sync["phrase"] = son["phrase"]
    elif not segs:
        sync["phrase"] = "Les deux images ne se correspondent pas : impossible de recaler les pistes."
    elif len(segs) > 1:
        t1 = segs[1]["debut"] / fs_
        sync["phrase"] = (f"Le décalage entre les deux versions change en cours de film (vers {fmt_hm(t1)}) : une scène en plus ou en moins d'un côté. "
                          "Une piste audio ne peut être recalée que d'un bloc : pistes de l'autre fichier non proposées.")
    else:
        d = segs[0]["d"]
        ms = round(d * 1000 / fb)
        sync.update(ok=True, ms=ms, images=d, phrase=("Les deux versions sont calées à l'image près, sans décalage." if d == 0 else
                    f"L'autre version est décalée de {abs(d)} image(s) ({abs(ms) / 1000:.2f} s) : ses pistes seront {'retardées' if ms > 0 else 'avancées'} d'autant."))
    pb, pa = atelier.pistes(base), atelier.pistes(src)
    pb, pa = atelier.recommander(pb, pa, sync["ok"])
    if sync["ok"]:
        ab = [x for x in pb if x["type"] == "audio"]
        aa = [x for x in pa if x["type"] == "audio"]
        # 1) pistes qui ont leur équivalent (même langue) dans la base : comparées directement ; une piste identique au son sert d'ancre
        # 2) les autres suivent le minutage de leur propre fichier : l'ancre le prouve. Sans ancre, comparer deux langues n'est qu'indicatif
        #    (Aoashi, 03/12 : VF contre japonais, 40 à 150 ms d'écart selon le passage alors que les deux japonais tombaient à 0 ms).
        ancre = None
        for k, x in enumerate(aa):
            ref = next((i for i, y in enumerate(ab) if y["groupe"] == x["groupe"]), None)
            if ref is None or not ab:
                continue
            _etape(f"Vérification au son : piste {k + 1}/{len(aa)} de l'autre fichier ({x['variante']})")
            v = atelier.verifier_son(base, ref, src, k, sync["ms"], sb["dur"])
            x["son"], x["ms"] = v, v["ms_corrige"]
            if v["etat"] == "ecart":
                x["bloque"], x["coche"] = v["phrase"], False
            pts = [p_ for p_ in v["points"] if p_["lag_ms"] is not None]
            if v["etat"] == "ok" and len(pts) >= 2 and all(p_["r"] >= 0.8 and abs(p_["lag_ms"] - pts[0]["lag_ms"]) <= 20 for p_ in pts) and (ancre is None or min(p_["r"] for p_ in pts) > ancre[2]):
                ancre = (x, v["ms_corrige"], min(p_["r"] for p_ in pts))
        for k, x in enumerate(aa):
            if "son" in x or not ab:
                continue
            if ancre:
                x["ms"] = ancre[1]
                x["son"] = {"etat": "ok", "ms_corrige": ancre[1], "points": [],
                            "phrase": f"Synchro prouvée par la piste « {ancre[0]['variante']} » commune aux deux versions (identique au son) : cette piste suit le même minutage dans son fichier."}
                continue
            _etape(f"Vérification au son : piste {k + 1}/{len(aa)} de l'autre fichier ({x['variante']}, comparée à une autre langue)")
            v = atelier.verifier_son(base, 0, src, k, sync["ms"], sb["dur"])
            ok = v["etat"] == "ok" and all(abs(p_["lag_ms"]) <= 60 for p_ in v["points"] if p_["lag_ms"] is not None and p_["r"] >= 0.35)
            x["ms"] = sync["ms"]
            x["son"] = dict(v, ms_corrige=sync["ms"], etat="ok" if ok else "incertain",
                            phrase=("Comparée à une autre langue (musique et bruitages) : elle tombe juste." if ok else
                                    "Pas de piste commune pour la vérifier au son (langues différentes) : recalage par l'image seule, écoute la copie de test."))
        for x in pa:
            if x["type"] == "sous-titre":
                x["ms"] = sync["ms"]
    else:
        for x in pa:
            x["bloque"], x["coche"] = sync["phrase"], False
    return {"base": pb, "autre": pa, "sync": sync, "src": src}


def _dans_nas(d):
    r = os.path.realpath(core.NAS_ROOT)
    d = os.path.realpath(d or "")
    if not (d == r or d.startswith(r + os.sep)) or not os.path.isdir(d):
        raise ValueError("dossier introuvable sur le NAS")
    return d


def couche_deja_bonne(base):
    """Couche Dolby Vision contrôlée « synchro parfaite » et fichier inchangé depuis (taille à 2 Mo près)."""
    l = core.sql("SELECT verdict, size FROM dv_last WHERE path IN (?, ?) ORDER BY ts DESC LIMIT 1", (base, _cle_fichier(base)), one=True)
    try:
        return bool(l) and l["verdict"] == "OK" and abs((l["size"] or 0) - round(os.path.getsize(base) / 2**20)) <= 2
    except OSError:
        return False


def lot_apparier(dir_b, dir_a, kind="atelier"):
    ap = atelier.apparier(_dans_nas(dir_b), _dans_nas(dir_a))
    if kind == "hybrid":                    # 05/12 : couche déjà bonne → rien à faire pour cet épisode
        ap["deja_bons"] = [x for x in ap["paires"] if couche_deja_bonne(x["base"])]
        ap["paires"] = [x for x in ap["paires"] if x not in ap["deja_bons"]]
    return ap


def lot_creer(dir_b, dir_a, kind="atelier"):
    """Saison entière (03/12) : épisodes associés par leur numéro, une analyse par paire (dans l'ordre des épisodes).
    kind='hybrid' (05/12) : analyse d'hybride (couche Dolby Vision) + comparaison des pistes ; épisodes à couche déjà bonne écartés."""
    ap = lot_apparier(dir_b, dir_a, kind)
    if not ap["paires"]:
        if ap.get("deja_bons"):
            raise ValueError("tous les épisodes associés ont déjà une couche Dolby Vision en synchro parfaite : rien à faire")
        raise ValueError("aucun épisode n'a pu être associé entre les deux dossiers (numéros SxxExx introuvables ou différents)")
    core.sql("INSERT INTO atelier_lots(base_dir,autre_dir,created,paires,kind,ecartes) VALUES(?,?,?,?,?,?)",
             (_dans_nas(dir_b), _dans_nas(dir_a), time.time(), json.dumps(ap["paires"]), kind, json.dumps(ap.get("deja_bons") or [])))
    lid = core.sql("SELECT MAX(id) m FROM atelier_lots", one=True)["m"]
    n = 0
    for x in reversed(ap["paires"]):              # en tête de file, le premier épisode passe en premier
        if kind == "hybrid":
            n += ajouter("hybrid", x["base"], x["autre"], mode="analyse", front=True, opts={"lot": lid})
        else:
            n += ajouter("atelier", x["base"], x["autre"], mode="analyse", force=True, front=True, opts={"lot": lid})
    return {"id": lid, "n": len(ap["paires"]), "ajoutes": n, "seul_base": ap["seul_base"], "seul_autre": ap["seul_autre"],
            "deja_bons": len(ap.get("deja_bons") or [])}


def _lot(lid):
    r = core.sql("SELECT * FROM atelier_lots WHERE id=?", (int(lid),), one=True)
    if not r:
        raise ValueError("saison introuvable")
    k_ = r.keys()
    return dict(r, paires=json.loads(r["paires"] or "[]"), kind=(r["kind"] if "kind" in k_ else None) or "atelier",
                ecartes=json.loads((r["ecartes"] if "ecartes" in k_ else None) or "[]"))


def lot_etat(lid):
    """Où en est chaque épisode (comparaison, puis fabrication), et les pistes de toute la saison regroupées (une case par langue/variante)."""
    lot = _lot(lid)
    kind, ok_v = lot["kind"], ("HYBRIDE_OK" if lot["kind"] == "hybrid" else "ATELIER_OK")
    eps, groupes, n_ok = [], {}, 0
    champs = "id,mode,status,verdict,summary"
    for x in lot["paires"]:
        an = core.sql(f"SELECT {champs},result FROM dv_jobs WHERE kind=? AND mode='analyse' AND base=? AND src=? ORDER BY id DESC LIMIT 1", (kind, x["base"], x["autre"]), one=True)
        fb = core.sql(f"SELECT {champs} FROM dv_jobs WHERE kind=? AND mode!='analyse' AND base=? AND src=? AND id>? ORDER BY id DESC LIMIT 1",
                      (kind, x["base"], x["autre"], an["id"] if an else 0), one=True)
        e = {"s": x["s"], "e": x["e"], "base": os.path.basename(x["base"]), "autre": os.path.basename(x["autre"]),
             "ana": {k: an[k] for k in ("id", "status", "verdict", "summary")} if an else None, "fab": dict(fb) if fb else None}
        if an and an["status"] == "done" and an["verdict"] == ok_v:
            n_ok += 1
            r_ = json.loads(an["result"] or "{}")
            p = r_.get("pistes") or {}
            e["sync"] = (p.get("sync") or {}).get("phrase", "")
            if kind == "hybrid":
                a_ = r_.get("synchro") or {}
                rec_ = any(s_.get("d") for s_ in a_.get("segments") or [])
                e["dv"] = f"Couche {'recalée' if rec_ else 'calée'} ({(a_.get('pile') or 0) * 100:.0f} % des plans pile)"
                if not p:
                    e["sync"] = r_.get("pistes_erreur") or "pistes non comparées : celles de ta saison seront gardées"
            vus_ = set()
            for cote, liste in (("base", p.get("base") or []), ("autre", p.get("autre") or [])):
                for t_ in liste:
                    if cote + ":" + atelier.cle_groupe(t_) in vus_:     # 2e piste du même groupe dans cet épisode : comptée une fois
                        continue
                    vus_.add(cote + ":" + atelier.cle_groupe(t_))
                    g = groupes.setdefault(cote + ":" + atelier.cle_groupe(t_), {"cote": cote, "cle": atelier.cle_groupe(t_), "type": t_["type"], "variante": t_["variante"],
                                                                              "force": bool(t_.get("force")), "n": 0, "coches": 0, "bloques": 0, "mieux": 0, "formats": Counter(), "avis": Counter()})
                    g["n"] += 1
                    g["coches"] += 1 if t_.get("coche") else 0
                    g["bloques"] += 1 if t_.get("bloque") else 0
                    g["mieux"] += 1 if t_.get("mieux") else 0
                    g["formats"][(t_.get("format") or "") + (" " + t_["canaux"] if t_.get("canaux") else "") + (f" · {t_['kbps']} kb/s" if t_.get("kbps") else "")] += 1
                    if t_.get("avis"):
                        g["avis"][t_["avis"]] += 1
        elif an and an["status"] == "done":
            e["refus"] = an["summary"]
            if an["verdict"] == "HYBRIDE_ATTENTION":
                e["refus"] = "À examiner : réserves à lire dans « Détails » (fabrication à lancer depuis le rapport)"
        eps.append(e)
    gl = []
    for g in groupes.values():
        gl.append({"id": g["cote"] + ":" + g["cle"], "cote": g["cote"], "type": g["type"], "variante": g["variante"], "force": g["force"], "n": g["n"], "bloques": g["bloques"],
                   "mieux": g["mieux"], "coche": g["coches"] * 2 >= max(1, g["n"]), "format": g["formats"].most_common(1)[0][0] if g["formats"] else "",
                   "avis": g["avis"].most_common(1)[0][0] if g["avis"] else ""})
    gl.sort(key=lambda g: (g["cote"] != "base", g["type"] != "audio", g["variante"], g["force"]))
    return {"id": lot["id"], "kind": kind, "base_dir": lot["base_dir"], "autre_dir": lot["autre_dir"], "created": lot["created"], "episodes": eps, "groupes": gl,
            "n_ok": n_ok, "ecartes": [{"s": x["s"], "e": x["e"], "base": os.path.basename(x["base"])} for x in lot["ecartes"]]}


def lot_fabriquer(lid, mode, groupes):
    """Les mêmes cases pour toute la saison : pour chaque épisode comparé avec succès, les pistes de ces groupes ; un travail par épisode."""
    lot, gs = _lot(lid), set(groupes or [])
    kind = lot["kind"]
    faits, sautes = [], []
    for x in reversed(lot["paires"]):
        an = core.sql("SELECT id,status,verdict,result FROM dv_jobs WHERE kind=? AND mode='analyse' AND base=? AND src=? ORDER BY id DESC LIMIT 1", (kind, x["base"], x["autre"]), one=True)
        nom = f"S{x['s']:02d}E{x['e']:02d}" if x["s"] else f"E{x['e']:02d}"
        if not an or an["status"] != "done" or an["verdict"] != ("HYBRIDE_OK" if kind == "hybrid" else "ATELIER_OK"):
            sautes.append(nom + (" : analyse pas réussie (voir « À faire »)" if kind == "hybrid" else " : pas comparé avec succès"))
            continue
        if core.sql("SELECT 1 FROM dv_jobs WHERE kind=? AND mode!='analyse' AND base=? AND src=? AND status IN ('queued','running')", (kind, x["base"], x["autre"]), one=True):
            sautes.append(nom + " : déjà en fabrication")
            continue
        p = json.loads(an["result"] or "{}").get("pistes") or {}
        if kind == "hybrid" and not p:              # pistes pas comparées : la couche seule, pistes de la saison gardée
            if ajouter("hybrid", x["base"], x["autre"], mode=mode, front=True, opts={"lot": lot["id"]}):
                faits.append(nom)
            else:
                sautes.append(nom + " : déjà fait ou déjà en file")
            continue
        ib = [t_["id"] for t_ in p.get("base", []) if "base:" + atelier.cle_groupe(t_) in gs]
        ia = [t_["id"] for t_ in p.get("autre", []) if "autre:" + atelier.cle_groupe(t_) in gs and not t_.get("bloque")]
        audio = any(t_["type"] == "audio" for t_ in p.get("base", []) if t_["id"] in ib) or any(t_["type"] == "audio" for t_ in p.get("autre", []) if t_["id"] in ia)
        if not audio:
            sautes.append(nom + " : aucune piste audio parmi les cases cochées")
            continue
        o_ = {"analyse": an["id"], "lot": lot["id"], "pistes": {"base": ib, "autre": {"ids": ia}}}
        if kind == "hybrid":
            if not ajouter("hybrid", x["base"], x["autre"], mode=mode, front=True, opts=o_):
                sautes.append(nom + " : déjà fait ou déjà en file")
                continue
        else:
            ajouter("atelier", x["base"], x["autre"], mode=mode, force=True, front=True, opts=o_)
        faits.append(nom)
    return {"ajoutes": len(faits), "sautes": list(reversed(sautes))}


def lots_recents(n=10, kind="atelier"):
    out = []
    for r in core.sql("SELECT id, base_dir, autre_dir, created, paires FROM atelier_lots WHERE COALESCE(kind,'atelier')=? ORDER BY id DESC LIMIT ?", (kind, n)):
        out.append({"id": r["id"], "base": os.path.basename(r["base_dir"]), "autre": os.path.basename(r["autre_dir"]), "created": r["created"],
                    "n": len(json.loads(r["paires"] or "[]")), "serie": os.path.basename(os.path.dirname(r["base_dir"])) if os.path.basename(r["base_dir"]).lower().startswith(("s", "saison", "season")) else os.path.basename(r["base_dir"])})
    return out


def pistes_hybride(jid):
    """Pistes proposées après l'analyse d'un hybride (Atelier intégré à l'hybride) : calculées une fois, gardées à côté des planches."""
    f = PLANCHES / f"{jid}.pistes.json"
    if f.exists():
        try:
            return json.loads(f.read_text())
        except ValueError:
            pass
    j = core.sql("SELECT * FROM dv_jobs WHERE id=? AND kind='hybrid' AND status='done'", (jid,), one=True)
    if not j:
        return {"erreur": "analyse d'hybride introuvable"}
    r = json.loads(j["result"] or "{}")
    a = r.get("synchro") or {}
    segs = a.get("segments") if a.get("verdict") not in ("INCOMPATIBLE", "INCERTAIN", None) else []
    out = comparer_pistes(j["base"], sonde(j["base"]), j["src"], sonde(j["src"]), segs)
    out["tailles"] = [os.path.getsize(j["base"]), os.path.getsize(j["src"])]
    try:
        PLANCHES.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out))
    except OSError:
        pass
    return out


def _pistes_choisies(opts, base, src):
    """Pistes cochées pour un hybride (opts du travail), validées contre la comparaison gardée ; None = comme avant (toutes les pistes de la base)."""
    ch = (opts or {}).get("pistes")
    if not ch or not opts.get("analyse"):
        return None
    cmp_ = pistes_hybride(int(opts["analyse"]))
    if cmp_.get("erreur") or cmp_.get("src") != src or cmp_.get("tailles") != [os.path.getsize(base), os.path.getsize(src)]:
        raise RuntimeError("le choix des pistes ne correspond plus aux fichiers (changés depuis l'analyse) : relance l'analyse")
    ok_autre = {str(x["id"]): x for x in cmp_["autre"] if not x.get("bloque")}
    ids_a = [int(i) for i in (ch.get("autre") or {}).get("ids", []) if str(i) in ok_autre]
    p = {"base": [int(i) for i in ch.get("base", [])], "autre": {"path": src, "ids": ids_a, "ms": {str(i): ok_autre[str(i)].get("ms", 0) for i in ids_a}}}
    if not any(x["type"] == "audio" for x in cmp_["base"] if x["id"] in p["base"]) and not any(ok_autre[str(i)]["type"] == "audio" for i in ids_a):
        raise RuntimeError("aucune piste audio cochée")
    return p


def _atelier(job):
    """Atelier de pistes. Analyse : les deux images sont lues (mesures gardées en cache, reprises de l'hybride s'il a déjà tourné), calées
    l'une sur l'autre, puis chaque piste est décrite, notée et vérifiée au son. Fabrication : les pistes cochées (opts) sont assemblées sans
    toucher à l'image du fichier de base, puis même chemin sûr que les réparations (vérification de l'image, harmonisation, Corbeille)."""
    base, src = job["base"], job["src"]
    opts = json.loads(job.get("opts") or "{}")
    fab = job["mode"] in ("test", "replace")
    _etape("Lecture des informations", 1)
    sb, ss = sonde(base), sonde(src)
    res = {"base": {k: v for k, v in sb.items() if k != "info"}, "source": {k: v for k, v in ss.items() if k != "info"}, "controles": []}
    c = lambda nom, etat, texte: res["controles"].append({"nom": nom, "etat": etat, "texte": texte})
    if not fab:
        # 08/12 (demande de l'utilisateur) : plus de relecture complète des deux images. Durées trop différentes : refus immédiat ;
        # sinon calage au son sur trois passages, puis chaque piste affinée au son (comparer_pistes)
        ecart = abs((sb.get("dur") or 0) - (ss.get("dur") or 0))
        mn = lambda x: f"{(x.get('dur') or 0) / 60:.0f} min"
        if ecart > 60:
            c("Durées", "bad", f"Ton fichier dure {mn(sb)}, l'autre {mn(ss)} : {ecart / 60:.0f} min d'écart.")
            return "ATELIER_REFUS", (f"Montages différents ({mn(sb)} contre {mn(ss)}, {ecart / 60:.0f} min d'écart, par exemple une version longue) : "
                                     "une piste ne peut passer d'un fichier à l'autre que d'un bloc, il faudrait la recouper scène par scène. "
                                     "Pistes de l'autre fichier non proposées."), res
        _etape("Calage des deux fichiers au son (trois passages du film)", 10)
        pb0, pa0 = atelier.pistes(base), atelier.pistes(src)
        ref = atelier.paire_reference(pb0, pa0)
        if not ref:
            return "ATELIER_REFUS", "Un des deux fichiers n'a aucune piste audio.", res
        a = atelier.calage_son(base, ref[0], sb.get("dur") or 0, src, ref[1], ss.get("dur") or 0)
        res["synchro_son"] = a
        _zone(40, 100)
        cmp_ = comparer_pistes(base, sb, src, ss, [], son=a)
        res["pistes"] = cmp_
        c("Synchro", "ok" if cmp_["sync"]["ok"] else "bad", cmp_["sync"]["phrase"] or a.get("phrase", ""))
        mieux = [x for x in cmp_["autre"] if x.get("mieux") and not x.get("bloque")]
        if cmp_["sync"]["ok"]:
            c("Pistes", "ok", (f"{len(mieux)} piste(s) de l'autre fichier sont meilleures que les tiennes : précochées." if mieux else
                              "Aucune piste de l'autre fichier n'est meilleure que les tiennes.") + " Coche ce que tu veux garder, puis fabrique.")
        return ("ATELIER_OK" if cmp_["sync"]["ok"] else "ATELIER_REFUS"), (
            ("Pistes comparées et recalées : " + (f"{len(mieux)} amélioration(s) possible(s)." if mieux else "rien de mieux dans l'autre fichier, mais tu peux ajouter des pistes."))
            if cmp_["sync"]["ok"] else "Les pistes de l'autre fichier ne peuvent pas être recalées : " + cmp_["sync"]["phrase"]), res
    # ---- fabrication
    an = core.sql("SELECT result FROM dv_jobs WHERE id=? AND kind='atelier' AND base=? AND src=? AND status='done'", (int(opts.get("analyse") or 0), base, src), one=True)
    ra = json.loads((an and an["result"]) or "{}")
    if not ra.get("pistes"):
        return "ATELIER_REFUS", "Analyse introuvable : relance l'analyse de la paire.", res
    for k, s_ in (("base", sb), ("source", ss)):
        if (ra.get(k) or {}).get("size") != s_["size"]:
            return "ATELIER_REFUS", "Un des fichiers a changé depuis l'analyse : relance-la.", res
    pistes = opts.get("pistes") or {}
    ok_autre = {str(x["id"]): x for x in ra["pistes"]["autre"] if not x.get("bloque")}
    ids_a = [int(i) for i in (pistes.get("autre") or {}).get("ids", []) if str(i) in ok_autre]
    pistes = {"base": [int(i) for i in pistes.get("base", [])], "autre": {"path": src, "ids": ids_a, "ms": {str(i): ok_autre[str(i)].get("ms", 0) for i in ids_a}}}
    tous = ra["pistes"]["base"] + [ok_autre[str(i)] for i in ids_a]
    choisis = [x for x in ra["pistes"]["base"] if x["id"] in pistes["base"]] + [ok_autre[str(i)] for i in ids_a]
    if not any(x["type"] == "audio" for x in choisis):
        return "ATELIER_REFUS", "Aucune piste audio cochée : rien n'a été fabriqué.", res
    del tous
    work = dossier_travail(sb["size"])
    try:
        # une seule écriture (03/12) : pistes cochées sans la vidéo, puis le film écrit une fois avec l'harmonisation
        sortie, harmo = finir(base, sb, video_de(base), args_pistes(base, pistes, video=False), work, 3, 45, dv_attendu=bool(sb.get("dv")))
        res["harmonisation"] = harmo
        pb_ = image_identique(base, sortie, sb["dur"], 45, 76)
        _zone(76, 80)
        _etape("Vérification du fichier fabriqué")
        s_out = sonde(sortie)
        if s_out["dur"] > sb["dur"] + 2:
            c("Durée", "warn", f"Une piste de l'autre fichier dure plus longtemps que l'image ({s_out['dur']:.0f} s pour {sb['dur']:.0f} s) : sans gêne, la fin est silencieuse.")
        res["verification"] = {"ok": not pb_, "problemes": pb_, "taille": s_out["size"]}
        if pb_:
            return "ATELIER_REFUS", "Fichier fabriqué mais refusé au contrôle, l'original n'est pas touché : " + " ; ".join(pb_), res
        txt = ", ".join(f"{x['variante']} {x.get('format', '')}".strip() for x in choisis if x in [ok_autre[str(i)] for i in ids_a])
        res["livraison"] = livrer(base, sortie, job["mode"], "atelier", ("pistes ajoutées : " + txt if txt else "pistes retirées seulement") + " ; " + harmo, 80, 100)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return "FAIT", ("Copie de test prête dans « Tests DV »" if job["mode"] == "test" else "Fichier remplacé, original dans la Corbeille (restaurable)") + \
        (f" ; pistes de l'autre fichier : {txt}" if txt else "") + " ; " + harmo + ".", res


def _deplacer(job):
    """Déplacer un fichier dans le dossier choisi (03/12, demande de l'utilisateur : « une option pour moi-même dans l'appli »).
    Avec opts["remplacer"] : le film déjà présent est remplacé par le chemin sûr habituel (original en Corbeille, restaurable, date gardée,
    renommage et Emby prévenus), puis la source est retirée. Sans : simple déplacement dans le dossier (refusé si le nom existe déjà)."""
    src = job["base"]
    opts = json.loads(job.get("opts") or "{}")
    dossier = _dans_nas(opts.get("dossier") or "")
    cible = opts.get("remplacer")
    res = {"controles": [], "source": src, "dossier": dossier}
    _etape("Vérifications", 1)
    if not os.path.isfile(src):
        return "DEPLACE_REFUS", "Le fichier à déplacer n'existe plus.", res
    taille = os.path.getsize(src)
    cat = core.cat_of(os.path.join(dossier, "x.mkv")) or "films"
    if cible:
        if os.path.dirname(os.path.realpath(cible)) != dossier or not os.path.isfile(cible):
            return "DEPLACE_REFUS", "Le fichier à remplacer n'est plus dans ce dossier.", res
        if os.path.realpath(cible) == os.path.realpath(src):
            return "DEPLACE_REFUS", "C'est le même fichier.", res
        _zone(3, 95)
        _etape("Copie sur le NAS, à côté du film remplacé")
        fini = threading.Event()
        threading.Thread(target=_suivre_copie, args=(Path(str(Path(cible).with_suffix(".mkv")) + ".mfe.tmp"), max(1, taille), fini), daemon=True).start()
        try:
            corb = core.replace_original(cible, src)
        finally:
            fini.set()
        _zone(95, 100)
        _etape("Rangement : Emby, renommage, retrait de la source")
        core.reg("DEPLACE", cat, round(os.path.getsize(cible) / 2**20) if os.path.exists(cible) else 0, round(taille / 2**20), 0, cible,
                 f"remplacé par {os.path.basename(src)} (déplacé depuis {os.path.dirname(src)})", corb)
        try:
            core.emby_modifie(cible)
        except Exception:  # noqa: BLE001
            pass
        if core.get("rename_after"):
            core.renommer_apres(cible, cat, discret=True)
        l = core.sql("SELECT verdict, summary FROM dv_last WHERE path=?", (src,), one=True)
        if l:      # la couche contrôlée voyage avec le fichier
            core.sql("INSERT INTO dv_last(path,job,verdict,summary,size,ts) VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET verdict=excluded.verdict,"
                     "summary=excluded.summary,size=excluded.size,ts=excluded.ts", (cible, job["id"], l["verdict"], l["summary"], round(taille / 2**20), time.time()))
        reste = ""
        try:
            os.unlink(src)
        except OSError as e:
            reste = f" Le fichier d'origine n'a pas pu être retiré ({e.strerror}) : il est resté dans {os.path.dirname(src)}."
        res["livraison"] = {"livre": cible, "corbeille": corb}
        return "FAIT", f"« {os.path.basename(cible)} » remplacé ; l'ancien est dans la Corbeille (restaurable).{reste}", res
    dest = os.path.join(dossier, os.path.basename(src))
    if os.path.exists(dest):
        return "DEPLACE_REFUS", "Un fichier du même nom existe déjà dans ce dossier.", res
    _zone(3, 95)
    _etape("Déplacement")
    try:
        os.rename(src, dest)                          # même partage : instantané
    except OSError:
        tmp = dest + ".mfe.tmp"
        fini = threading.Event()
        threading.Thread(target=_suivre_copie, args=(Path(tmp), max(1, taille), fini), daemon=True).start()
        try:
            subprocess.run(["cp", src, tmp], check=True)
            if os.path.getsize(tmp) != taille:
                raise RuntimeError("copie incomplète")
            os.rename(tmp, dest)
        finally:
            fini.set()
            if os.path.exists(tmp):
                os.unlink(tmp)
        try:
            os.unlink(src)
        except OSError:
            pass
    _zone(95, 100)
    core.reg("DEPLACE", cat, 0, round(taille / 2**20), 0, dest, f"déplacé depuis {os.path.dirname(src)}")
    try:
        core.emby_modifie(dest)
    except Exception:  # noqa: BLE001
        pass
    res["livraison"] = {"livre": dest, "corbeille": ""}
    return "FAIT", f"Déplacé dans « {os.path.basename(dossier)} ».", res


def _strip(job):
    """Couche Dolby Vision retirée (03/12, demande de l'utilisateur) : quand la couche ne va pas avec l'image (autre version du film, couche mal
    fabriquée) et que rien ne peut la réparer (Transformers QTZ, Rambo Last Blood), le fichier redevient un HDR10 propre : la télé ne change plus
    la luminosité au mauvais moment. Seule la couche part : l'image est vérifiée identique au paquet près, le HDR10+ éventuel reste.
    Profil 8.1 seulement : son image est un HDR10 complet, la couche n'est qu'un supplément (en profil 5, l'image sans couche aurait de fausses couleurs)."""
    base = job["base"]
    _etape("Lecture des informations", 1)
    s = sonde(base)
    res = {"base": {k: v for k, v in s.items() if k != "info"}, "controles": []}
    c = lambda nom, etat, texte: res["controles"].append({"nom": nom, "etat": etat, "texte": texte})
    if not s.get("dv"):
        return "RETRAIT_REFUS", "Ce fichier n'a pas de couche Dolby Vision.", res
    if s["codec"] != "hevc" or s.get("transfer") != "smpte2084":
        return "RETRAIT_REFUS", "Sans sa couche, l'image doit rester un HDR10 lisible (HEVC, PQ) : ce n'est pas le cas ici.", res
    if s["dv"] != 8 or s.get("dv_compat") != 1:
        return "RETRAIT_REFUS", (f"Profil {s['dv']}.{s.get('dv_compat')} : seul le profil 8.1 (image HDR10 complète + couche) peut perdre sa couche "
                                 "sans abîmer l'image."), res
    if job["mode"] not in ("test", "replace"):
        return "RETRAIT_REFUS", "Retrait : copie de test ou remplacement seulement.", res
    c("Image de base", "ok", "Profil 8.1 : l'image est un HDR10 complet, la couche Dolby Vision n'est qu'un supplément."
      + (" Le HDR10+ du fichier est gardé." if s.get("hdr10plus") else ""))
    work = dossier_travail(s["size"])
    try:
        vid = preparer_video(base, s, None, work, 2, 40)
        sortie, harmo = finir(base, s, vid, ["--no-video", str(base)], work, 40, 72, dv_attendu=False)    # une seule écriture (03/12)
        res["harmonisation"] = harmo
        pb = image_identique(base, sortie, s["dur"], 72, 86)
        _zone(80, 82)
        _etape("Vérification du fichier fabriqué")
        s_out = sonde(sortie)
        if s_out.get("dv"):
            pb.append("la couche Dolby Vision est toujours là")
        if s_out.get("transfer") != "smpte2084":
            pb.append("le fichier fabriqué n'est plus en HDR10")
        if s.get("hdr10plus") and not s_out.get("hdr10plus"):
            pb.append("le HDR10+ a disparu")
        if abs(s_out["dur"] - s["dur"]) > 0.5:
            pb.append(f"durée différente ({s_out['dur']:.1f} s au lieu de {s['dur']:.1f} s)")
        res["verification"] = {"ok": not pb, "problemes": pb, "taille": s_out["size"]}
        if pb:
            return "RETRAIT_REFUS", "Fichier fabriqué mais refusé au contrôle, l'original n'est pas touché : " + " ; ".join(pb), res
        c("Fichier fabriqué", "ok", "Image identique à l'original, HDR10 intact" + (", HDR10+ gardé" if s.get("hdr10plus") else "") + ", même durée, plus de couche Dolby Vision.")
        res["livraison"] = livrer(base, sortie, job["mode"], "strip", "couche Dolby Vision retirée (ne correspondait pas à l'image), HDR10 gardé ; " + harmo, 88, 100)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return "FAIT", ("Copie de test sans Dolby Vision prête dans « Tests DV »" if job["mode"] == "test"
                    else "Couche Dolby Vision retirée : le fichier est maintenant en HDR10, original dans la Corbeille de MouFlencoder (restaurable).") + " " + harmo + ".", res


def frise(jid):
    """Preuve à l'œil, version lisible (03/12 : « je ne vois pas ce que je dois voir ») : quelques secondes du film sur deux lignes, les vrais
    changements de plan de l'image en haut, les changements de réglage de la couche en bas. Une bonne couche : les traits tombent ensemble.
    Calculé depuis les mesures déjà en cache (aucune relecture du film), puis gardé à côté de la planche."""
    f = PLANCHES / f"{jid}.frise.json"
    if f.exists():
        try:
            return json.loads(f.read_text())
        except ValueError:
            pass
    j = core.sql("SELECT result FROM dv_jobs WHERE id=?", (jid,), one=True)
    r = json.loads((j and j["result"]) or "{}")
    d = Path(r.get("cache") or "/nulle-part")
    if not (d / "stats.bin").exists() or not (d / "rpu.bin").exists():
        return {"ok": False, "raison": "Mesures effacées (gardées 10 jours) : « Recontrôler » le fichier pour revoir la frise."}
    st = lire_stats(d)
    C, n = coupes(st[3]), len(st[0])
    L = _l1(d / "rpu.bin")
    ch = [i for i in range(1, len(L)) if L[i] != L[i - 1]]
    R, quoi = [x for k, x in enumerate(ch) if k == 0 or x - ch[k - 1] > 2], "reglages"     # un fondu (réglage qui glisse image par image) = un seul trait
    if len(R) < 30:                       # couche presque fixe : ses repères de plan à la place
        R, quoi = [x for x in info_couche(d / "rpu.bin")["scenes"] if x > 0], "reperes"
    fps = dv._frac((r.get("base") or {}).get("fps") or "24000/1001") or 23.976
    W = int(round(fps * 12))
    sur = lambda P, Q: [bisect.bisect_right(Q, p + 1) > bisect.bisect_left(Q, p - 1) for p in P]
    fen = []
    marge = int(n * 0.03)                 # ni logos du début, ni générique de fin
    for k in range(3):
        a0, a1 = marge + (n - 2 * marge) * k // 3, marge + (n - 2 * marge) * (k + 1) // 3 - W
        best, bd = -1, a0
        for x in range(a0, max(a0, a1) + 1, max(1, W // 4)):
            nc = bisect.bisect_left(C, x + W) - bisect.bisect_left(C, x)
            nr = bisect.bisect_left(R, x + W) - bisect.bisect_left(R, x)
            nb = 3 * min(nc, nr) + nc               # des traits sur les deux lignes : sinon rien à comparer
            if nb > best:
                best, bd = nb, x
        cs = C[bisect.bisect_left(C, bd):bisect.bisect_left(C, bd + W)]
        rs = R[bisect.bisect_left(R, bd):bisect.bisect_left(R, bd + W)]
        okr = sur(rs, C)
        fen.append({"debut": bd, "fin": bd + W, "coupes": [x - bd for x in cs], "couche": [[x - bd, o] for x, o in zip(rs, okr)],
                    "pile": sum(okr), "n": len(rs)})
    pl = (r.get("planche") or {}).get("reperes") or []
    out = {"ok": True, "fps": fps, "quoi": quoi, "fenetres": fen, "pile": round(_pile(R, C), 3), "n_couche": len(R),
           "planche": [{"n": p, "ok": bool(C[bisect.bisect_left(C, p - 2):bisect.bisect_right(C, p + 2)])} for p in pl],
           "nb_lignes": len(pl) + len((r.get("planche") or {}).get("coupes") or [])}
    try:
        PLANCHES.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out))
    except OSError:
        pass
    return out


INFOS_SEULES = {"Ta couche actuelle", "Cadrage", "Nombre d'images"}   # renseignent, ne font pas une réserve : la synchro et les couleurs tranchent


def inspecter_paire(base, sb, src, ss, nib, nis, nb_lu, ns_lu, a, res, c):
    """Deux vérifications de plus après la synchro d'un hybride (03/12, Transformers QTZ / D4RK) :
    1) minutage en double : le conteneur annonce plus d'images qu'on n'en lit (QTZ : 208 804 pour 206 370) → l'hybride tasserait la vidéo ;
    2) même encodage : images décodées identiques à trois endroits → inutile de fabriquer un hybride, il vaut mieux garder la source (image identique,
       sa couche déjà calée) et y reprendre les pistes du fichier de base avec l'Atelier. Le rapport le propose (res["inverser"])."""
    dbl_b = nib - nb_lu if nib and nb_lu and nib - nb_lu > 2 else 0
    dbl_s = nis - ns_lu if nis and ns_lu and nis - ns_lu > 2 else 0
    if dbl_b:
        c("Minutage de ta base", "bad", f"Ton fichier annonce {nib:,} images pour {nb_lu:,} réellement lisibles ({dbl_b:,} en double) : ".replace(",", "\u202f")
          + "les lecteurs les ignorent, mais un hybride tasserait la vidéo et décalerait le son. Il ne peut pas être fabriqué sur ce fichier.")
    if dbl_s:
        c("Minutage de la source", "warn", f"La source annonce {dbl_s:,} images en double dans son minutage.".replace(",", "\u202f"))
    segs = (a or {}).get("segments") or []
    if len(segs) != 1 or sb.get("w") != ss.get("w") or sb.get("h") != ss.get("h") or abs((dv._frac(sb["fps"]) or 0) - (dv._frac(ss["fps"]) or 0)) > 0.001:
        return
    _etape("Même encodage ? Je compare l'image décodée des deux fichiers à trois endroits")
    dec = segs[0]["d"] / (dv._frac(sb["fps"]) or 23.976)       # image n de la base = image n - d de la source
    dur = min(sb["dur"], ss["dur"])
    pareil = 0
    for f in (0.1, 0.5, 0.9):
        t = dur * f
        e1, _ = _empreintes(base, t, 24)
        e2, _ = _empreintes(src, max(0.0, t - dec), 24)
        pareil += 1 if _memes_images(e1, e2) else 0
    res["meme_image"] = pareil == 3
    if pareil < 3:
        return
    if a.get("verdict") in ("OK", "DECALE") and not dbl_s:
        res["inverser"] = {"base": src, "autre": base}
        c("Conseil", "ok", "Même image que ton fichier, au pixel près (même encodage), et la source a sa couche Dolby Vision bien calée"
          + (" et un minutage propre" if dbl_b else "") + " : inutile de fabriquer un hybride. Garde plutôt la source et reprends-y tes pistes (VO, VF, sous-titres, coréen) avec l'Atelier.")
    else:
        c("Même encodage", "ok", "Même image que ton fichier, au pixel près.")


def _hybrid(job):
    base, src = job["base"], job["src"]
    _etape("Lecture des informations", 1)
    sb, ss = sonde(base), sonde(src)
    res = {"base": {k: v for k, v in sb.items() if k != "info"}, "source": {k: v for k, v in ss.items() if k != "info"}, "controles": []}
    p5 = ss.get("dv") == 5 and ss.get("codec") == "hevc"
    if p5:
        ss = dict(ss, p5_en_81=True)                      # couche extraite et convertie en 8.1 (05/12, Spider-Noir N&B)
    ctl = res["controles"]

    def c(nom, etat, texte):
        ctl.append({"nom": nom, "etat": etat, "texte": texte})
    refus = False
    if not ss.get("dv"):
        c("Couche Dolby Vision", "bad", "Le fichier source n'a pas de couche Dolby Vision."); refus = True
    elif (ss["dv"] == 5 and not p5) or (ss["dv"] == 10 and ss.get("dv_compat") in (0, None)):
        c("Couche Dolby Vision", "bad", f"Profil {ss['dv']} : ses couleurs (IPT) ne sont pas compatibles avec une image HDR10. Hybride impossible."); refus = True
    elif ss.get("dv_compat") in (2, 4):
        c("Couche Dolby Vision", "bad", f"Profil {ss['dv']}.{ss['dv_compat']} : prévu pour une image {'SDR' if ss['dv_compat'] == 2 else 'HLG'}, pas pour du HDR10."); refus = True
    else:
        txt = {7: "Profil 7 (Blu-ray complet) : converti en 8.1, la couche d'amélioration FEL/MEL est abandonnée (sans effet sur la Shield).",
               8: "Profil 8.1 : utilisable directement.",
               5: "Profil 5 : la couche est convertie en 8.1 (dovi_tool, mode 3). L'image de la source, en couleurs Dolby (IPT), ne sert qu'à caler les plans.",
               10: "Profil 10.1 (AV1) : la couche est récupérée et convertie en 8.1."}.get(ss["dv"], f"Profil {ss['dv']}")
        c("Couche Dolby Vision", "ok", txt)
    if sb["codec"] != "hevc":
        c("Fichier de base", "bad", f"La base est en {sb['codec']} : une couche Dolby Vision ne peut être injectée que dans du HEVC."); refus = True
    elif sb["transfer"] != "smpte2084":
        c("Fichier de base", "bad", "La base n'est pas en HDR10 (PQ) : la couche est prévue pour une image HDR10."); refus = True
    else:
        c("Fichier de base", "ok", f"HEVC HDR10 {sb['w']}×{sb['h']}" + (" — sa couche Dolby Vision actuelle sera remplacée." if sb.get("dv") else "."))
    if abs(dv._frac(sb["fps"]) - dv._frac(ss["fps"])) > 0.01:
        c("Cadence", "bad", f"Cadences différentes ({sb['fps']} contre {ss['fps']}) : les images ne peuvent pas correspondre une à une."); refus = True
    else:
        c("Cadence", "ok", f"Même cadence ({dv._frac(sb['fps']):.3f} images/s).")
    if sb.get("mast_max") and ss.get("mast_max"):
        if abs(sb["mast_max"] - ss["mast_max"]) > 50 or (sb.get("red_x") and ss.get("red_x") and abs(sb["red_x"] - ss["red_x"]) > 0.01):
            c("Étiquettes HDR", "warn", f"Écrans d'étalonnage différents (base {sb['mast_max']:.0f} nits, source {ss['mast_max']:.0f} nits) : souvent un autre master. Le contrôle des couleurs tranchera.")
        else:
            c("Étiquettes HDR", "ok", f"Même écran d'étalonnage ({sb['mast_max']:.0f} nits)" + (f", même luminosité maximale ({sb['maxcll']} / {sb['maxfall']} nits)." if sb.get("maxcll") and sb.get("maxcll") == ss.get("maxcll") else "."))
    h10_ajout = bool(ss.get("hdr10plus") and not sb.get("hdr10plus") and ss["codec"] == "hevc")
    if sb.get("hdr10plus"):
        c("HDR10+", "ok", "Ta base a déjà du HDR10+ : il est conservé.")
    elif h10_ajout:
        c("HDR10+", "ok", "La source a aussi du HDR10+ : il sera repris et recalé comme la couche Dolby Vision, pour les écrans sans Dolby Vision.")
    ST["pre"] = {"phrase": "", "controles": ctl}             # visible dans la page dès maintenant, complété au fil de l'analyse
    if refus:
        ST["pre"]["phrase"] = "Hybride impossible."
        return "HYBRIDE_REFUS", "Hybride impossible : " + next(x["texte"] for x in ctl if x["etat"] == "bad"), res
    fab = job["mode"] in ("test", "replace")
    # adaptations prévues, sans lire les films : nombre d'images, cadrage, couche actuelle de la base
    _etape("Lecture des informations : nombre d'images et cadrage des deux fichiers", 1)
    nib, nis = images_reelles(base), images_reelles(src)
    if nib and nis:
        dif = nib - nis
        if dif == 0:
            c("Nombre d'images", "ok", f"Même nombre d'images ({nib:,}).".replace(",", "\u202f"))
        else:
            sec = abs(dif) / (dv._frac(sb["fps"]) or 23.976)
            c("Nombre d'images", "ok" if sec < 60 else "warn",
              f"{'Ta base' if dif > 0 else 'La source'} a {abs(dif):,} image(s) de plus ".replace(",", "\u202f")
              + f"({sec:.1f} s) : la couche sera recalée (logo, générique ou scène de longueur différente)." + (" Un tel écart laisse penser à une autre version du film." if sec >= 60 else ""))
    z = cadrage(base, sb)
    zs = cadrage(src, ss)
    res["cadrage"], res["cadrage_source"] = z, zs
    if z.get("mesure") and zs.get("mesure"):
        ab = (sb["w"] - z["left"] - z["right"]) / max(1, sb["h"] - z["top"] - z["bottom"])
        as_ = (ss["w"] - zs["left"] - zs["right"]) / max(1, ss["h"] - zs["top"] - zs["bottom"])
        if abs(ab - as_) <= 0.03:
            c("Cadrage", "ok", f"Même image utile (format {ab:.2f}:1). Base : {z['phrase']} ; source : {zs['phrase']}. La zone active de la couche sera réglée sur ta base.")
        else:
            c("Cadrage", "warn", f"Formats d'image différents : base {ab:.2f}:1 ({z['phrase']}), source {as_:.2f}:1 ({zs['phrase']}). "
                                 "Ta version montre plus ou moins d'image : la couche reste utilisable si l'étalonnage est le même (vérifié plus loin).")
    sans_mf = _cle_fichier(base)                                   # contrôle enregistré avant le renommage « -MouFlo »
    last = core.sql("SELECT verdict, summary, ts FROM dv_last WHERE path IN (?, ?) ORDER BY ts DESC LIMIT 1", (base, sans_mf), one=True) if sb.get("dv") else None
    if not sb.get("dv"):
        c("Ta couche actuelle", "ok", "Ton film n'a pas de Dolby Vision : l'hybride l'ajoute.")
    elif last:
        bon = last["verdict"] == "OK"
        c("Ta couche actuelle", "ok" if bon else "warn",
          f"Contrôlée le {time.strftime('%d/%m', time.localtime(last['ts']))} : {last['summary']}" + ("" if bon else " → un hybride a un intérêt."))
    else:
        c("Ta couche actuelle", "warn", "Jamais contrôlée : elle sera comparée à celle de la source juste après.")
    ST["pre"]["phrase"] = "Possible sur le papier. Reste à vérifier : les couches, la synchro image par image et les couleurs."
    # comparaison des couches avant la longue relecture : même couche déjà bien calée = hybride inutile
    zc = (2, 6) if fab else (2, 10)
    _zone(zc[0], (zc[0] + zc[1]) / 2)
    rs_ = extraire_couche(src, ss, "Couche Dolby Vision de la source : extraction rapide, sans décoder l'image")
    if rs_:
        ics = info_couche(rs_)
        nats = nature_couche(rs_, ics)
        if nats.get("fixe"):
            t = (f"La couche de la source est générée automatiquement et presque fixe ({nats['l1_changements']} changement(s) de réglage sur tout le fichier) : "
                 "elle ne suit pas les scènes, il n'y a rien d'utile à transférer.")
            c("Intérêt de l'hybride", "bad", t)
            ST["pre"]["phrase"] = "Hybride inutile."
            return "HYBRIDE_REFUS", "Hybride inutile : " + t, res
        if sb.get("dv") and sb["codec"] == "hevc":
            _zone((zc[0] + zc[1]) / 2, zc[1])
            rb_ = extraire_couche(base, sb, "Couche Dolby Vision de ta base : extraction rapide, pour la comparer")
            icb = info_couche(rb_)
            natb = nature_couche(rb_, icb)
            cmp_ = comparer_couches(rb_, icb, natb, rs_, ics, nats)
            res["comparaison_couches"] = cmp_
            if cmp_["meme"] and last and last["verdict"] == "OK" and h10_ajout:
                c("Intérêt de l'hybride", "ok", f"Même couche que celle de ton film ({cmp_['recouvrement'] * 100:.0f} % des réglages identiques), déjà bien calée : "
                                               "l'hybride sert à ajouter le HDR10+ de la source.")
            elif cmp_["meme"] and last and last["verdict"] == "OK":
                t = (f"C'est la même couche que celle de ton film ({cmp_['recouvrement'] * 100:.0f} % des réglages identiques), et elle y est déjà bien calée : "
                     "l'hybride n'apporterait rien.")
                c("Intérêt de l'hybride", "bad", t)
                ST["pre"]["phrase"] = "Hybride inutile : même couche."
                return "HYBRIDE_REFUS", "Hybride inutile : " + t, res
            elif cmp_["meme"]:
                c("Intérêt de l'hybride", "ok", f"Même couche que celle de ton film ({cmp_['recouvrement'] * 100:.0f} % des réglages identiques), mais la tienne "
                                               + ("n'est pas bien calée" if last else "n'a jamais été contrôlée") + " : l'hybride revient à la recaler sur ton image.")
            elif (cmp_["recouvrement"] or 0) >= 0.85 and (ics.get("shots") or 0) > 3 * max(1, icb.get("shots") or 0):
                c("Intérêt de l'hybride", "ok", f"Presque la même couche que la tienne ({cmp_['recouvrement'] * 100:.0f} % des réglages identiques), mais la tienne a perdu "
                                               f"ses repères de changement de plan ({icb.get('shots')} contre {ics.get('shots')}) : la télé lisse alors les réglages à travers les coupes "
                                               "au lieu de changer net. L'hybride rétablit ces repères.")
            else:
                d_ = "; ".join(cmp_["differences"]) or "réglages différents"
                c("Intérêt de l'hybride", "ok", f"Couche différente de la tienne ({(cmp_['recouvrement'] or 0) * 100:.0f} % des réglages en commun) : {d_}.")
        try:                                             # 21/12 : réglages de la couche de la source et L6 face au HDR10 de la base
            f6, tr = l6_du_fichier(sb), texte_trims(ics)
            c("Réglages de la couche", "ok", f"CM v{ics.get('cm') or '?'}, " + (tr if tr else "sans trims (la télé adapte seule)")
              + " : conservés tels quels dans l'hybride.")
            if f6 and ics.get("l6v") and not meme_l6(ics["l6v"], f6):
                c("L6 face au HDR10", "ok", f"Le L6 de la couche ({texte_l6(ics['l6v'])}) sera aligné sur le HDR10 de ta base ({texte_l6(f6)}).")
            elif f6:
                c("L6 face au HDR10", "ok", f"Le L6 de la couche est déjà celui du HDR10 de ta base ({texte_l6(f6)}).")
            else:
                c("L6 face au HDR10", "mute", "Ta base n'a pas d'étiquettes MaxCLL/MaxFALL HDR10 : le L6 de la source est gardé.")
        except Exception:  # noqa: BLE001
            pass
        ST["pre"]["phrase"] = "Hybride utile sur le papier. Reste à vérifier la synchro image par image et les couleurs (relecture complète des deux films)."
    _zone(zc[1], zc[1])
    p0b, p1b, p1s = (6, 24, 44) if fab else (10, 50, 90)
    db_ = mesurer(base, sb, rpu=False, libelle="Fichier de base (1/2) : je relis l'image pour repérer chaque changement de plan", p0=p0b, p1=p1b)
    ds_ = mesurer(src, ss, rpu=True, libelle="Fichier Dolby Vision (2/2) : je relis l'image pour caler la couche sur les changements de plan", p0=p1b, p1=p1s)
    _etape("Comparaison : je cale les changements de plan des deux films, puis je compare les couleurs")
    tb, ts = lire_stats(db_), lire_stats(ds_)
    ic = info_couche(ds_ / "rpu.bin")
    nat = nature_couche(ds_ / "rpu.bin", ic)
    if nat.get("fixe"):
        res.update(couche=dict({k: v for k, v in ic.items() if k != "scenes"}, nature=nat), cache_base=str(db_), cache_src=str(ds_))
        t = (f"La couche de la source est générée automatiquement et presque fixe ({nat['l1_changements']} changement(s) de réglage sur tout le fichier) : "
             "elle ne suit pas les scènes, il n'y a rien d'utile à transférer.")
        c("Couche Dolby Vision", "bad", t)
        return "HYBRIDE_REFUS", "Hybride inutile : " + t, res
    C = coupes(tb[3])
    a = aligner(ic["scenes"], C, ic["frames"], len(tb[0]))
    res.update(couche=dict({k: v for k, v in ic.items() if k != "scenes"}, nature=nat), synchro=a, cache_base=str(db_), cache_src=str(ds_))
    if a["verdict"] in ("INCOMPATIBLE", "INCERTAIN"):
        c("Synchro", "bad", a["phrase"])
        return "HYBRIDE_REFUS", "Hybride impossible : " + a["phrase"], res
    carte = construire_carte(a["segments"], a["n_couche"], a["n_video"])
    fin = len(ts[0]) - 1 - carte[-1]
    if a["verdict"] == "MONTAGE":
        c("Synchro", "bad", a["phrase"])
    else:
        t = phrase_decalage(a["segments"][0]["d"]) + "."
        if len(a["segments"]) > 1:
            t += f" Puis le décalage change {len(a['segments']) - 1} fois (images en plus ou en moins dans l'une des versions) : chaque morceau est recalé."
        if fin > 0:
            t += f" La source a {fin} image(s) de plus à la fin (logo, générique) : ignorées."
        t += f" {a['pile'] * 100:.0f} % des plans tombent pile."
        c("Synchro", "ok", t)
    inspecter_paire(base, sb, src, ss, nib, nis, len(tb[0]), len(ts[0]), a, res, c)
    _zone(ST["pct"], (ST["pct"] + 100) / 2 if not fab else ST["pct"] + 1)
    if p5:
        # image de la source en couleurs Dolby (IPT) : impossible à comparer à un HDR10. On vérifie à la place que la
        # luminosité annoncée par la couche suit l'image de la base (test jamais seul juge : sinon réserve, pas refus)
        _etape("Luminosité : la couche convertie suit-elle l'image de ta base ?")
        lum = suivi_luminosite(tb[0], ds_ / "rpu.bin", carte)
        res["couleurs"] = dict(lum, verdict="LUMINOSITE", methode="profil 5")
        if lum["etat"] == "suit" and abs(lum.get("meilleur", 99)) <= 12:
            c("Couleurs et luminosité", "ok", "Source en profil 5 : ses couleurs ne se comparent pas à un HDR10. La luminosité annoncée "
                                              f"par la couche suit bien l'image de ta base (accord {lum['r_meilleur']:.2f}, à {lum['meilleur']:+d} images).")
        else:
            c("Couleurs et luminosité", "warn", "Source en profil 5 : ses couleurs ne se comparent pas à un HDR10, et le suivi de la "
                                                "luminosité ne permet pas de confirmer que la couche va avec ton image"
              + (f" (meilleur accord à {lum['meilleur']:+d} images)." if lum.get("meilleur") is not None else ".")
              + " Regarde la copie de test sur la télé avant de la garder.")
    else:
        _etape("Couleurs : je compare 40 images alignées des deux films, sur l'image utile (sans bandes noires)")
        col = comparer_couleurs_images(base, sb, z, src, ss, zs, carte) or comparer_couleurs(ts, tb, carte, zs, z)
        res["couleurs"] = col
        c("Couleurs et luminosité", {"IDENTIQUE": "ok", "PROCHE": "warn", "DIFFERENT": "bad", "INCERTAIN": "warn"}[col["verdict"]], col["phrase"])
    l5 = ic.get("l5", "")
    c("Zone active", "ok", f"Base : {z['phrase']}. Zone active de la couche source : {l5 or 'non précisée'} → réglée sur le cadrage de la base.")
    mauvais = [x for x in ctl if x["etat"] == "bad"]
    reserves = [x for x in ctl if x["etat"] == "warn" and x["nom"] not in INFOS_SEULES]
    verdict = "HYBRIDE_REFUS" if mauvais else ("HYBRIDE_ATTENTION" if reserves else "HYBRIDE_OK")
    phrase = {"HYBRIDE_OK": "Tout correspond : l'hybride peut être fabriqué.",
              "HYBRIDE_ATTENTION": "Hybride possible, mais à vérifier : " + " ".join(x["texte"] for x in reserves),
              "HYBRIDE_REFUS": "Hybride déconseillé : " + " ".join(x["texte"] for x in mauvais)}[verdict]
    if job["mode"] == "analyse" and verdict != "HYBRIDE_REFUS" and json.loads(job.get("opts") or "{}").get("lot"):
        try:                                     # saison d'hybrides (05/12) : meilleures pistes, d'un coup pour toute la saison
            _etape("Pistes : je compare l'audio et les sous-titres des deux versions")
            segs_ = a.get("segments") if a.get("verdict") not in ("INCOMPATIBLE", "INCERTAIN", None) else []
            cmp_ = comparer_pistes(base, sb, src, ss, segs_)
            res["pistes"] = cmp_
            PLANCHES.mkdir(parents=True, exist_ok=True)
            (PLANCHES / f"{job['id']}.pistes.json").write_text(json.dumps(dict(cmp_, tailles=[os.path.getsize(base), os.path.getsize(src)])))
        except Exception as e:  # noqa: BLE001
            res["pistes_erreur"] = "pistes non comparées (" + str(e)[:120] + ") : celles de ta saison seront gardées"
    if job["mode"] not in ("test", "replace"):
        return verdict, phrase, res
    if verdict == "HYBRIDE_REFUS" and not job["force"]:
        return verdict, phrase + " Rien n'a été fabriqué.", res
    if verdict == "HYBRIDE_ATTENTION" and not job["force"]:
        return verdict, phrase + " Rien n'a été fabriqué (confirmez les réserves pour fabriquer quand même).", res
    work = dossier_travail(sb["size"])
    try:
        p = ST["pct"]
        q = lambda f: p + (100 - p) * f
        _etapes_fabrication([("Analyse des deux fichiers", 0, p)], p)
        _zone(q(0), q(0.04))
        _etape("Fabrication : couche recalée")
        ic_src = info_couche(ds_ / "rpu.bin")
        l6_base = l6_du_fichier(sb) if ic_src.get("l6v") else None     # 21/12 : L6 aligné sur le HDR10 de la base (comme les hybrides des teams)
        rpu2 = couche_recalee(ds_ / "rpu.bin", carte, work / "rpu_hybride.bin", zone=z, l6=l6_base)
        reg_att = {"cm": ic_src.get("cm"), "l2": ic_src.get("l2"), "l8": ic_src.get("l8"), "l6v": l6_base or ic_src.get("l6v")}
        pch = _pistes_choisies(json.loads(job.get("opts") or "{}"), base, src)      # Atelier de pistes intégré (03/12) : None = pistes de la base
        nb_att = nb_pistes_attendu(base, pch) if pch else None
        if pch:
            res["pistes_choisies"] = pch
        note, h10j = {}, None
        if h10_ajout:
            _zone(q(0.02), q(0.06))
            js = hdr10plus_json(src, ss, "Fabrication : HDR10+ de la source, lecture rapide")
            n_h10 = hdr10plus_recale(js, carte, work / "hdr10p.json") if js else 0
            if not js:
                note["hdr10p"] = "HDR10+ de la source illisible"
            elif n_h10 != ic["frames"]:
                note["hdr10p"] = f"le HDR10+ de la source couvre {n_h10} images pour {ic['frames']} images de couche"
            else:
                h10j = work / "hdr10p.json"
        pargs = args_pistes(base, pch) if pch else ["--no-video", str(base)]
        vid = preparer_video(base, sb, rpu2, work, q(0.06), q(0.45), hdr10p=h10j, note=note)
        if note.get("hdr10p"):
            h10j = None
        sortie, harmo = finir(base, sb, vid, pargs, work, q(0.45), q(0.72))      # une seule écriture (03/12)
        ver = verifier(sortie, base, sb, C, len(tb[0]), a["pile"], q(0.72), q(0.88), h10_attendu=h10j, nb_attendu=-1, reglages=reg_att)
        if ver["ok"] and h10j and not (ver.get("hdr10p") or {}).get("ok"):
            # le HDR10+ ne doit jamais coûter le Dolby Vision : on refait le fichier sans lui
            note["hdr10p"] = "refusé à la vérification (" + ver["hdr10p"]["texte"] + ")"
            h10j = None
            Path(sortie).unlink(missing_ok=True)
            vid = preparer_video(base, sb, rpu2, work, q(0.06), q(0.45))
            sortie, harmo = finir(base, sb, vid, pargs, work, q(0.45), q(0.72))
            ver = verifier(sortie, base, sb, C, len(tb[0]), a["pile"], q(0.72), q(0.88), nb_attendu=-1, reglages=reg_att)
        res["verification"] = ver
        if not ver["ok"]:
            return "HYBRIDE_REFUS", "Fichier fabriqué mais refusé au contrôle, rien n'est remplacé : " + " ; ".join(ver["problemes"]), res
        h10_txt = ""
        if h10_ajout:
            h10_txt = "HDR10+ repris de la source" if h10j else "HDR10+ non repris : " + note.get("hdr10p", "raison inconnue")
            c("HDR10+ (fichier fabriqué)", "ok" if h10j else "warn", ver["hdr10p"]["texte"] + "." if h10j else h10_txt + ". Le Dolby Vision, lui, est en place.")
            res["hdr10p_fabrique"] = {"repris": bool(h10j), "texte": h10_txt}
        res["harmonisation"] = harmo
        res["livraison"] = livrer(base, sortie, job["mode"], "hybrid", f"couche DV de {os.path.basename(src)} : " + phrase[:160] + (" ; " + h10_txt if h10_txt else "") + " ; " + harmo, q(0.88), 100)
    finally:
        if json.loads(job.get("opts") or "{}").get("garder_refus") and not res.get("livraison") and "sortie" in locals() and Path(sortie).exists():
            ex = work.parent / f"examen-{job['id']}.mkv"           # fichier refusé gardé pour examen (03/12, Transformers) : même disque, aucun recopiage
            os.replace(sortie, ex)
            res["examen"] = str(ex)
        shutil.rmtree(work, ignore_errors=True)
    return "FAIT", ("Copie de test prête dans « Tests DV »" if job["mode"] == "test" else "Fichier remplacé, original en Corbeille") + ", " + (h10_txt + ", " if h10_txt else "") + harmo + ". " + {
        "HYBRIDE_OK": "Tous les contrôles étaient bons.",      # 24/12 : plus « l'hybride peut être fabriqué » une fois qu'il l'est
        "HYBRIDE_ATTENTION": "Fabriqué malgré les réserves acceptées : " + " ".join(x["texte"] for x in reserves),
        "HYBRIDE_REFUS": "Fabriqué en passant outre le refus : " + " ".join(x["texte"] for x in mauvais)}[verdict], res


SANS_REPARATION = {"OK", "GENEREE", "INCERTAIN", "MONTAGE", "INCOMPATIBLE"}   # les décalés sont mis au propre pendant leur réparation


def deja_au_propre(path):
    """Le marqueur de MouFlencoder est posé : pistes déjà mises au propre."""
    r = subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    try:
        return any(a.get("file_name") == "mouflanimexer_processed.marker" for a in json.loads(r.stdout).get("attachments", []))
    except ValueError:
        return True


def au_propre_apres_controle(path, verdict):
    """Contrôle terminé sans réparation à venir : mise au propre des pistes tout de suite (en tête de file), sinon elle n'arriverait que bien plus tard.
    Renvoie True si le fichier a été ajouté."""
    if verdict not in SANS_REPARATION or not core.get("unify_remux") or not os.path.exists(path):
        return False
    cat = core.cat_of(path)
    if cat not in ("series", "films") or deja_au_propre(path):
        return False
    return bool(core.enqueue([path], kind="remux", series=os.path.basename(os.path.dirname(path)), cat=cat, front=True))


def images_reelles(path):
    """Nombre d'images de la vidéo écrit dans le fichier (statistiques de mkvmerge) ; 0 si absent."""
    r = subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    try:
        v = next(t for t in json.loads(r.stdout)["tracks"] if t["type"] == "video")
        return int(v["properties"].get("tag_number_of_frames") or 0)
    except (ValueError, KeyError, StopIteration):
        return 0


def reparer_apres_controle(path, verdict, res):
    """Contrôle « réparable » : réparation tout de suite (remplacement, en tête de file). Pas d'automatisme si le nombre d'images mesuré
    diffère du nombre réel (mesure douteuse, cas Street Fighter du 28/11) : l'utilisateur décide. Renvoie True si la réparation est ajoutée."""
    if verdict not in ("DECALE", "VARIABLE") or not os.path.exists(path):
        return False
    nv = ((res or {}).get("synchro") or {}).get("n_video")
    reel = images_reelles(path)
    if reel and nv and reel != nv:
        return False
    if deja_fait("fix", path):
        return False
    return bool(ajouter("fix", path, mode="replace", front=True))


def suivre_renommage(p):
    """Le fichier a pu être renommé depuis l'ajout à la file (« -MouFlo » ajouté après la mise au propre des pistes) : on le retrouve."""
    if not p or os.path.exists(p):
        return p
    q = Path(p)
    cands = [q.with_name(q.stem + "-MouFlo" + q.suffix)]
    if q.stem.endswith("]"):                                       # team entre crochets : « [QTZ] » devient « [QTZ-MouFlo] »
        cands.append(q.with_name(q.stem[:-1] + "-MouFlo]" + q.suffix))
    if q.stem.endswith(("-MouFlo", "-MouFlo]")):
        cands.append(Path(_cle_fichier(p)))
    return next((str(c) for c in cands if c.exists()), p)


def run(job):
    nb, ns = suivre_renommage(job["base"]), suivre_renommage(job.get("src"))
    if (nb, ns) != (job["base"], job.get("src")):
        core.sql("UPDATE dv_jobs SET base=?, src=? WHERE id=?", (nb, ns, job["id"]))
        job.update(base=nb, src=ns)
    manque = [p for p in (job["base"], job.get("src")) if p and not os.path.exists(p)]
    if manque:
        core.sql("UPDATE dv_jobs SET status='error', started=?, finished=?, summary=? WHERE id=?",
                 (time.time(), time.time(), "Fichier introuvable (renommé ou déplacé depuis l'ajout à la file) : " + os.path.basename(manque[0]), job["id"]))
        return
    if not job.get("force"):
        why = deja_fait(job["kind"], job["base"], job.get("src"), job.get("mode", "analyse"))
        if why:
            core.sql("UPDATE dv_jobs SET status='skipped', started=?, finished=?, summary=? WHERE id=?", (time.time(), time.time(), "Rien à faire : " + why, job["id"]))
            return
    ST.update(job=job, step="Démarrage", pct=0, cancel=False, blocked="", pre=None, fige="")
    _etapes_depart(job)
    PLAGE.update(a=0.0, b=100.0)
    core.sql("UPDATE dv_jobs SET status='running', started=? WHERE id=?", (time.time(), job["id"]))
    stop = threading.Event()
    threading.Thread(target=_garde, args=(stop,), daemon=True).start()
    try:
        fn = {"check": _check, "fix": _fix, "hybrid": _hybrid, "gen": _gen, "strip": _strip, "atelier": _atelier, "deplacer": _deplacer}[job["kind"]]
        verdict, summary, res = fn(job)
        if isinstance(res, dict) and (res.get("livraison") or {}).get("repli"):
            summary = res["livraison"]["repli"]
            job = dict(job, mode="test")
            core.sql("UPDATE dv_jobs SET mode='test' WHERE id=?", (job["id"],))
        core.sql("UPDATE dv_jobs SET status='done', finished=?, verdict=?, summary=?, result=? WHERE id=?",
                 (time.time(), verdict, summary, json.dumps(res, default=str), job["id"]))
        if job["kind"] == "check" or (job["kind"] == "fix" and (verdict != "FAIT" or job["mode"] == "replace")) or (job["kind"] in ("gen", "strip", "hybrid") and verdict == "FAIT" and job["mode"] == "replace"):   # hybride remplacé (03/12) : sa couche est vérifiée calée   # copie de test : le fichier en place n'a pas changé
            sz = round(os.path.getsize(job["base"]) / 2**20) if os.path.exists(job["base"]) else 0
            v2 = ("PAS_DE_DV" if job["kind"] == "strip" else "OK") if verdict == "FAIT" else verdict
            core.sql("INSERT INTO dv_last(path,job,verdict,summary,size,ts) VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET job=excluded.job,verdict=excluded.verdict,summary=excluded.summary,size=excluded.size,ts=excluded.ts",
                     (job["base"], job["id"], v2, summary, sz, time.time()))
        if job["kind"] == "atelier" and verdict == "FAIT" and job["mode"] == "replace" and os.path.exists(job["base"]):
            core.sql("UPDATE dv_last SET size=? WHERE path=?", (round(os.path.getsize(job["base"]) / 2**20), job["base"]))   # même image, même couche : le contrôle reste valable
        if job["kind"] == "check":
            try:
                au_propre_apres_controle(job["base"], verdict)
                reparer_apres_controle(job["base"], verdict, res)
            except Exception:  # noqa: BLE001
                pass
        if verdict == "FAIT":
            core.tg("done", f"✨ <b>Dolby Vision</b> : {core.notify.esc(os.path.basename(job['base']))[:80]}\n{core.notify.esc(summary)[:300]}")
    except Exception as e:  # noqa: BLE001
        _tuer()
        if ST["fige"]:
            core.sql("UPDATE dv_jobs SET status='error', finished=?, summary=? WHERE id=?", (time.time(), ST["fige"], job["id"]))
        elif isinstance(e, Annule):
            core.sql("UPDATE dv_jobs SET status='cancelled', finished=?, summary='annulé' WHERE id=?", (time.time(), job["id"]))
        else:
            core.sql("UPDATE dv_jobs SET status='error', finished=?, summary=? WHERE id=?", (time.time(), str(e)[:500], job["id"]))
    finally:
        stop.set()
        ST.update(job=None, step="", pct=0, cancel=False, blocked="", etapes=[], pre=None, fige="")


def boucle():
    while True:
        try:
            rows = core.sql("SELECT * FROM dv_jobs WHERE status='queued' ORDER BY CASE WHEN kind IN ('atelier','deplacer') THEN 0 ELSE 1 END, "
                            "prio DESC, id LIMIT 300")
            try:   # réparations de films en vérification des sous-titres coréens (koauto) : on passe aux suivantes
                tenus = core.HOLD_DV(rows) if getattr(core, "HOLD_DV", None) else set()
            except Exception:  # noqa: BLE001
                tenus = set()
            r = next((x for x in rows if x["base"] not in tenus), None)
            if not r:
                core.WANT["dv"] = False
                ST["attente"] = f"{len(rows)} réparation(s) en attente de la vérification des sous-titres coréens" if rows else ""
                time.sleep(3)
                continue
            leger = r["kind"] in LEGERS
            ok, why = core.allowed_now("dv_paused", kind="remux" if leger else "encode")    # pause du module ; Tempo (sauf Atelier et déplacements), Emby, chaleur
            if not ok:
                core.WANT["dv"] = False                 # en pause : l'encodage n'a pas à lui laisser la place
                ST["attente"] = why
                time.sleep(5)
                continue
            sans_place = leger and r["mode"] == "analyse"        # analyse de l'Atelier : quelques extraits de son, à côté d'un encodage
            if not sans_place and not core.slot_take("dv"):       # jamais en même temps qu'un encodage : chacun son tour
                ST["attente"] = "un encodage est en cours : le contrôle passe juste après"
                time.sleep(3)
                continue
            ST["attente"] = ""
            try:
                run(dict(r))
            finally:
                if not sans_place:
                    core.slot_free("dv")
        except Exception:  # noqa: BLE001
            time.sleep(10)


def nettoyer_cache(jours=10):
    lim = time.time() - jours * 86400
    for d in CACHE.glob("*"):
        try:
            if d.stat().st_mtime < lim:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    for d in list(WORKDV.glob("fab-*")) + list(WORKDV.glob("verif-*")) + list((core.MFE_DIR / ".travail-dv").glob("fab-*")):
        shutil.rmtree(d, ignore_errors=True)


def demarrer():
    init_db()
    core.sql("UPDATE dv_jobs SET status='queued' WHERE status NOT IN ('queued','done','error','cancelled','skipped')")   # en cours ou mis de côté (held8 du 29/11) : de retour en file
    CACHE.mkdir(parents=True, exist_ok=True)
    nettoyer_cache()
    threading.Thread(target=boucle, daemon=True).start()


def annuler():
    if ST["job"]:
        ST["cancel"] = True
        _tuer()
        return True
    return False
