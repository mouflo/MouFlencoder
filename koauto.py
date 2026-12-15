"""Sous-titres coréens automatiques (02/12/2026, décision de l'utilisateur).
Quand l'interrupteur « ko_auto » est allumé, chaque film de la file d'attente (encodage ou harmonisation), de la file Dolby Vision
(réparations), ou contrôlé en Dolby Vision depuis l'allumage, sans piste coréenne, est vérifié AVANT son tour : recherche sur les sites (SubDL et SubSource d'abord, OpenSubtitles en secours pour ménager son quota),
analyse habituelle de chaque fichier (synchro, texte, couverture). Un fichier sûr est posé à côté du film : le remux prévu de toute
façon l'intègre, en un seul passage. Pas sûr (fichiers trouvés mais aucun ne passe les contrôles) : le film est retenu entièrement
(ni encodage ni remux), une alerte Telegram part, et l'utilisateur décide dans l'onglet Coréen. Rien trouvé : le film passe normalement.
Pendant la vérification, l'encodeur traite les autres fichiers de la file : rien ne tourne à vide."""
import json
import os
import time

import core
import coreen
import kosites

ETATS_RETENUS = ("cherche", "attente")
DELAI_MAX = 3 * 3600          # recherche + analyses plus longues que ça : quelque chose coince, le film attend l'utilisateur
_INIT = {"ok": False}


def _init():
    if _INIT["ok"]:
        return
    core.sql("""CREATE TABLE IF NOT EXISTS ko_auto(path TEXT PRIMARY KEY, ts REAL, etat TEXT, rech INTEGER, kid INTEGER, job INTEGER,
                detail TEXT, maj REAL)""")
    _INIT["ok"] = True


def actif():
    return bool(core.get("ko_auto"))


def etat(path):
    _init()
    r = core.sql("SELECT etat FROM ko_auto WHERE path=?", (path,), one=True)
    return r["etat"] if r else None


def marquer(path, et, detail=None, **champs):
    _init()
    now = time.time()
    core.sql("INSERT INTO ko_auto(path,ts,etat,detail,maj) VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET etat=excluded.etat, "
             "detail=excluded.detail, maj=excluded.maj", (path, now, et, detail, now))
    for k, v in champs.items():
        if k in ("rech", "kid", "job"):
            core.sql(f"UPDATE ko_auto SET {k}=? WHERE path=?", (v, path))


ATTENTE_MAX = 30 * 60   # vérification plus longue : le film passe, le coréen viendra ensuite par un remux (07/12)


def _tenus(paths, rows=None):
    et = {r["path"]: (r["etat"], r["ts"]) for r in core.sql("SELECT path, etat, ts FROM ko_auto")}
    now = time.time()
    cherche = {p for p in paths if et.get(p, (None, 0))[0] == "cherche" and now - (et[p][1] or 0) < ATTENTE_MAX}
    tenus = cherche | {p for p in paths if p not in et}
    if rows is not None and len(tenus) >= len(rows):   # tout serait retenu : l'encodeur ne tourne jamais à vide
        tenus = cherche
    return tenus


def retenus(rows):
    """Films de la file à ne pas encore traiter (appelé par la boucle de l'encodeur) : pas encore vérifiés, en cours de vérification,
    ou en attente de la décision de l'utilisateur."""
    if not actif():
        return set()
    _init()
    films = [x["path"] for x in rows if x["cat"] == "films"]
    if not films:
        return set()
    return _tenus(films, rows)


def retenus_dv(rows):
    """Réparations Dolby Vision (mode « replace ») à ne pas lancer encore : film pas encore vérifié, en vérification, ou en attente."""
    if not actif():
        return set()
    _init()
    films = [x["base"] for x in rows if x["mode"] == "replace" and core.cat_of(x["base"]) == "films"]
    if not films:
        return set()
    return _tenus(films)


def _nom(p):
    return os.path.basename(os.path.dirname(p))


def _alerte(path, raison):
    try:
        import notify
        if core.get("tg_on"):
            notify.alert(f"🇰🇷 <b>Coréen à vérifier</b> : {_nom(path)}\n{raison}\nLe film attend ta décision (ni encodage ni remux) : "
                         "MouFlencoder > Coréen.", key="ko-" + path, gap=3600)
    except Exception:  # noqa: BLE001
        pass


def _raisons(items):
    out = []
    for x in items:
        a = json.loads(x["analyse"] or "{}")
        out.append((a.get("phrase") or x["detail"] or x["statut"])[:120])
    return out


def _avancer(r, poser):
    """Une vérification en cours : la recherche, puis les analyses. poser(kid, job) pose le fichier sûr à côté du film."""
    path = r["path"]
    rech = core.sql("SELECT * FROM ko_rech WHERE id=?", (r["rech"],), one=True) if r["rech"] else None
    if time.time() - (r["ts"] or 0) > DELAI_MAX:
        marquer(path, "attente", "vérification trop longue (plus de 3 h) : à regarder")
        _alerte(path, "La vérification a pris plus de 3 heures.")
        return
    if not rech or rech["etat"] == "en_cours":
        return
    items = [dict(x) for x in core.sql("SELECT * FROM ko WHERE groupe=? AND statut!='oublie'", (rech["id"],))]
    if not items:
        marquer(path, "rien", "quota du jour des sites atteint : la recherche reprendra (onglet « À faire »)" if rech["etat"] == "quota" else
                "aucun sous-titre coréen trouvé sur les sites" if rech["etat"] != "erreur" else
                "sites injoignables : film traité sans coréen")
        return
    bon = next((x for x in items if x["statut"] == "pret"), None)
    if bon:
        q = core.sql("SELECT id FROM queue WHERE path=? AND status='queued'", (path,), one=True)
        rep = core.sql("SELECT id FROM dv_jobs WHERE base=? AND status='queued' AND mode='replace'", (path,), one=True)
        try:
            if q:
                poser(bon["id"], q["id"])
                quoi = "le remux prévu l'intègre"
            elif rep:
                poser(bon["id"], None, True)
                quoi = "la réparation Dolby Vision prévue l'intègre"
            else:   # contrôle Dolby Vision sans réparation, film déjà harmonisé : un remux, seulement pour ce sous-titre sûr
                core.enqueue([path], kind="remux", series=_nom(path), cat="films")
                q = core.sql("SELECT MAX(id) id FROM queue WHERE path=? AND status='queued'", (path,), one=True)
                poser(bon["id"], q["id"])
                quoi = "remux ajouté à la file pour l'intégrer (sans réencodage)"
            marquer(path, "pose", f"sous-titre sûr posé à côté du film ({bon['nom']}) : {quoi}", kid=bon["id"], job=q["id"] if q else None)
            core.reg("SOUS_TITRES", "films", 0, 0, 0, path, f"coréen automatique : {bon['nom']} ({(bon['source'] or '').split(':')[0]}) posé, "
                     "intégré au prochain passage")
        except Exception as e:  # noqa: BLE001
            marquer(path, "attente", "pose impossible : " + str(e)[:160])
            _alerte(path, "Un sous-titre sûr a été trouvé mais n'a pas pu être posé : " + str(e)[:160])
        return
    if any(x["statut"] in ("a_analyser", "analyse", "choisir") for x in items):
        return
    raisons = _raisons(items)
    marquer(path, "attente", f"{len(items)} sous-titre(s) trouvé(s), aucun sûr : " + " · ".join(raisons[:3]), kid=items[0]["id"])
    _alerte(path, f"{len(items)} sous-titre(s) coréen(s) trouvé(s), aucun n'a passé tous les contrôles.")


def tour(poser):
    """Appelé régulièrement par la boucle du module Coréen."""
    if not actif():
        return
    _init()
    for r in core.sql("SELECT * FROM ko_auto WHERE etat='cherche'"):
        _avancer(dict(r), poser)
    if core.sql("SELECT 1 FROM ko_auto WHERE etat='cherche'", one=True):
        return              # une vérification à la fois : chaque analyse lit un film entier
    if not core.get("ko_auto_depuis"):
        core.put("ko_auto_depuis", time.time())
    depuis = core.get("ko_auto_depuis")
    # films à vérifier : file de l'encodeur, réparations Dolby Vision en attente, puis films contrôlés en Dolby Vision depuis l'allumage
    rows = [x["path"] for x in core.sql("SELECT path FROM queue WHERE status='queued' AND cat='films' ORDER BY prio DESC, id LIMIT 300")]
    rows += [x["base"] for x in core.sql("SELECT base FROM dv_jobs WHERE status='queued' AND mode='replace' ORDER BY prio DESC, id LIMIT 300")]
    rows += [x["base"] for x in core.sql("SELECT base FROM dv_jobs WHERE kind='check' AND status='done' AND finished>? ORDER BY finished", (depuis,))]
    connus = {x["path"] for x in core.sql("SELECT path FROM ko_auto")}
    for p in dict.fromkeys(rows):
        if core.cat_of(p) != "films" or p in connus:
            continue
        if not os.path.isfile(p):
            continue
        if coreen.pistes_coreennes(p) or coreen.srt_coreen(p):
            marquer(p, "rien", "déjà une piste ou un fichier coréen")
            continue
        ident = kosites.identite(p)
        if not ident["imdb"]:
            marquer(p, "rien", "pas de numéro IMDb dans le .nfo : recherche impossible")
            continue
        try:
            rid = kosites.lancer(p, auto=True)
        except kosites.Erreur as e:
            marquer(p, "rien", str(e)[:160])
            continue
        marquer(p, "cherche", "recherche sur les sites puis analyse", rech=rid)
        return


def liste():
    _init()
    out = []
    for r in core.sql("SELECT * FROM ko_auto WHERE etat IN ('cherche','attente') OR maj>? ORDER BY maj DESC LIMIT 60", (time.time() - 86400,)):
        d = dict(r)
        d["film"] = _nom(d["path"])
        out.append(d)
    return out


def init_app(app):
    from flask import jsonify, request

    @app.post("/api/ko/auto/liberer")
    def ko_auto_liberer():
        p = (request.get_json(force=True) or {}).get("path", "")
        if etat(p) not in ETATS_RETENUS:
            return jsonify(error="ce film n'est pas en attente"), 400
        marquer(p, "libre", "traité sans sous-titre coréen (choix de l'utilisateur)")
        return jsonify(ok=True)

    @app.post("/api/ko/auto/relancer")
    def ko_auto_relancer():
        p = (request.get_json(force=True) or {}).get("path", "")
        if etat(p) not in ("attente", "rien", "libre"):
            return jsonify(error="impossible pour ce film"), 400
        core.sql("DELETE FROM ko_auto WHERE path=?", (p,))      # revérifié au prochain tour (s'il est toujours dans la file)
        return jsonify(ok=True)
