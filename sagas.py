"""Gardien des sagas Emby (03/12/2026, demande de l'utilisateur).
Emby range un film dans une saga par sa fiche. Quand le fichier change de nom (upgrade Radarr, « -MouFlo » de l'harmonisation…),
Emby efface l'ancienne fiche, en crée une nouvelle, et le film sort de toutes ses sagas faites à la main (Infinity Saga a perdu
17 films fin novembre). Aucun réglage d'Emby n'empêche ça.
Toutes les 30 minutes, le gardien note qui est dans quelle saga, par identifiant TMDb (ou IMDb). Un film qui sort d'une saga :
- sa fiche existe toujours → c'est l'utilisateur qui l'a retiré : le gardien l'oublie ;
- une nouvelle fiche du même film existe → nouveau fichier : il la remet dans la saga (même dossier en priorité) ;
- plus aucune fiche → upgrade en cours : il attend, 14 jours au plus.
Une saga effacée par Emby parce que tous ses films ont changé de fiche est recréée ; une saga dont les films existent toujours
a été supprimée par l'utilisateur : elle est oubliée. Lecture seule tant qu'il n'y a rien à réparer (quelques requêtes à Emby)."""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

import core

INTERVALLE = 1800
OUBLI = 14 * 86400
ETAT = {"dernier": 0, "msg": "", "repares": 0}
_INIT = {"ok": False}


def _init():
    if _INIT["ok"]:
        return
    core.sql("""CREATE TABLE IF NOT EXISTS sagas_membres(saga TEXT, saga_nom TEXT, cle TEXT, item TEXT, nom TEXT, path TEXT,
                vu REAL, absent REAL, PRIMARY KEY(saga, cle))""")
    _INIT["ok"] = True


def _api(path, methode="GET", **q):
    c = core.emby_cfg()
    if not c:
        raise RuntimeError("Emby non configuré")
    url = c[0] + path + ("?" + urllib.parse.urlencode(q) if q else "")
    req = urllib.request.Request(url, method=methode, data=b"" if methode == "POST" else None, headers={"X-Emby-Token": c[1]})
    with urllib.request.urlopen(req, timeout=120) as r:
        t = r.read()
    return json.loads(t) if t.strip() else {}


def cle(item):
    p = item.get("ProviderIds") or {}
    return f"tmdb:{p['Tmdb']}" if p.get("Tmdb") else (f"imdb:{p['Imdb']}" if p.get("Imdb") else None)


def _choisir(cands, ancien_path):
    """Nouvelle fiche à remettre : celle du même dossier que l'ancienne, sinon la plus récente (jamais toutes les versions HD/4K)."""
    meme = [f for f in cands if ancien_path and os.path.dirname(f.get("Path") or "") == os.path.dirname(ancien_path)]
    return (meme or sorted(cands, key=lambda f: int(f["Id"])))[-1]


def _noter(path, texte):
    try:
        core.reg("SAGA", "films", 0, 0, 0, path or "", texte)
    except Exception:  # noqa: BLE001
        pass


def tour():
    _init()
    now = time.time()
    films = _api("/Items", IncludeItemTypes="Movie,Series", Recursive="true", Fields="ProviderIds,Path")["Items"]
    n_avant = int(core.get("sagas_nb_films") or 0)
    if not films or (n_avant and len(films) < n_avant * 0.8):
        ETAT["msg"] = f"bibliothèque Emby incomplète ({len(films)} fiches) : tour sauté (scan en cours ?)"
        return
    core.put("sagas_nb_films", len(films))
    par_id = {f["Id"]: f for f in films}
    par_cle = {}
    for f in films:
        k = cle(f)
        if k:
            par_cle.setdefault(k, []).append(f)
    sagas = {b["Id"]: b["Name"] for b in _api("/Items", IncludeItemTypes="BoxSet", Recursive="true")["Items"]}
    connus = {}
    for r in core.sql("SELECT * FROM sagas_membres"):
        connus.setdefault(r["saga"], []).append(dict(r))
    repares = 0
    # sagas disparues : recréées seulement si tous leurs films ont changé de fiche
    for sid, rows in list(connus.items()):
        if sid in sagas:
            continue
        if any(r["item"] in par_id for r in rows):
            core.sql("DELETE FROM sagas_membres WHERE saga=?", (sid,))        # supprimée par l'utilisateur
            continue
        ids = []
        for r in rows:
            cands = [f for f in par_cle.get(r["cle"], []) if f["Id"] not in ids]
            if cands:
                ids.append(_choisir(cands, r["path"])["Id"])
        if not ids:
            if all(now - (r["absent"] or now) > OUBLI for r in rows):
                core.sql("DELETE FROM sagas_membres WHERE saga=?", (sid,))
            else:
                core.sql("UPDATE sagas_membres SET absent=COALESCE(absent, ?) WHERE saga=?", (now, sid))
            continue
        nom = rows[0]["saga_nom"]
        nouv = str(_api("/Collections", "POST", Name=nom, Ids=",".join(ids)).get("Id") or "")
        core.sql("DELETE FROM sagas_membres WHERE saga=?", (sid,))
        if nouv:
            sagas[nouv] = nom
        repares += len(ids)
        _noter(par_id[ids[0]].get("Path"), f"saga « {nom} » recréée par le gardien (Emby l'avait effacée) : {len(ids)} film(s)")
    # chaque saga : films sortis à cause d'un nouveau fichier
    for sid, nom in sagas.items():
        membres = _api("/Items", ParentId=sid, Recursive="false", Fields="ProviderIds,Path")["Items"]
        dedans = {m["Id"] for m in membres}
        cles_dedans = {cle(m) for m in membres}
        ajout = []
        for r in connus.get(sid, []):
            if r["cle"] in cles_dedans:
                continue
            if r["item"] in par_id:                                            # retiré par l'utilisateur
                core.sql("DELETE FROM sagas_membres WHERE saga=? AND cle=?", (sid, r["cle"]))
                continue
            cands = [f for f in par_cle.get(r["cle"], []) if f["Id"] not in dedans]
            if cands:
                f = _choisir(cands, r["path"])
                ajout.append(f)
                dedans.add(f["Id"])
                membres.append(f)
            elif r["absent"] and now - r["absent"] > OUBLI:
                core.sql("DELETE FROM sagas_membres WHERE saga=? AND cle=?", (sid, r["cle"]))
            elif not r["absent"]:
                core.sql("UPDATE sagas_membres SET absent=? WHERE saga=? AND cle=?", (now, sid, r["cle"]))
        if ajout:
            _api(f"/Collections/{sid}/Items", "POST", Ids=",".join(f["Id"] for f in ajout))
            repares += len(ajout)
            for f in ajout:
                _noter(f.get("Path"), f"remis dans la saga « {nom} » (nouveau fichier : Emby l'en avait sorti)")
        for m in membres:
            k = cle(m)
            if k:
                core.sql("""INSERT INTO sagas_membres(saga,saga_nom,cle,item,nom,path,vu,absent) VALUES(?,?,?,?,?,?,?,NULL)
                            ON CONFLICT(saga,cle) DO UPDATE SET saga_nom=excluded.saga_nom, item=excluded.item, nom=excluded.nom,
                            path=excluded.path, vu=excluded.vu, absent=NULL""", (sid, nom, k, m["Id"], m.get("Name"), m.get("Path"), now))
    ETAT.update(dernier=now, repares=ETAT["repares"] + repares,
                msg=f"{len(sagas)} sagas surveillées" + (f", {repares} film(s) remis" if repares else ""))


def _boucle():
    time.sleep(120)
    while True:
        try:
            tour()
        except Exception as e:  # noqa: BLE001
            ETAT["msg"] = "erreur : " + str(e)[:200]
        time.sleep(INTERVALLE)


def init_app(app):
    from flask import jsonify

    @app.get("/api/sagas")
    def sagas_etat():
        _init()
        n = core.sql("SELECT COUNT(DISTINCT saga) AS s, COUNT(*) AS f FROM sagas_membres", one=True)
        return jsonify(dict(ETAT, sagas=n["s"], films=n["f"]))

    threading.Thread(target=_boucle, daemon=True).start()
