"""Traitement automatique des nouveaux fichiers (15/12/2026, demande de l'utilisateur ; plan du pense-bête du 26/11).
Toutes les 30 min, la médiathèque est relue dans Emby (une requête, ~12 s). Chaque fichier jamais vu est traité
avec les mêmes règles que la page Médiathèque :
  - épisode de série : encodé s'il dépasse le plafond (l'encodage harmonise au passage), sinon harmonisé (remux seul) ;
    rien s'il est déjà traité ;
  - film : harmonisé seulement, JAMAIS réencodé ; le coréen automatique (koauto) le vérifie avant son tour ;
  - animes : laissés à Mouflanimexer (jusqu'à son intégration dans MouFlencoder).
Avant toute mise en file : fichier stable (âge minimum des réglages) et contrôle d'intégrité (integrite.py, lecture seule) ;
un fichier abîmé n'est pas traité et Telegram prévient.
Au premier passage, tout ce qui existe est noté « connu » : seuls les fichiers apparus ensuite sont traités.
Une catégorie éteinte : ses nouveaux fichiers sont notés « connu » sans rien faire (on ne rattrape pas en rallumant)."""
import os, threading, time

import core, integrite, notify

PERIODE = 30 * 60
ACTIONS = ("encodage", "harmonisation")


def _init():
    core.sql("CREATE TABLE IF NOT EXISTS auto_vus(path TEXT PRIMARY KEY, ts REAL, cat TEXT, action TEXT, detail TEXT)")


def _vus():
    return {r["path"] for r in core.sql("SELECT path FROM auto_vus")}


def _noter(p, cat, action, detail=""):
    core.sql("INSERT OR REPLACE INTO auto_vus(path,ts,cat,action,detail) VALUES(?,?,?,?,?)", (p, time.time(), cat, action, detail[:300]))


def _fichiers():
    """[(épisode ou film tel que la Médiathèque le voit, nom de la série, min_gain de la série)] pour séries et films."""
    out = []
    for cat in ("series", "films"):
        for s in core.library_for(cat)["series"]:
            for se in s["seasons"]:
                for x in se["eps"]:
                    out.append((dict(x, c=cat), s["n"], s["min"]))
    return out


def decider(x):
    """(action, détail) : « encodage », « harmonisation » ou « rien »."""
    nom = os.path.basename(x["p"])
    if x["c"] == "series" and x["why"] == "":
        return "encodage", "au-dessus du plafond"
    if x["hx"] if x["c"] == "films" else x["rx"]:
        return "harmonisation", x["why"] or "film"
    return "rien", x["why"] or ("déjà harmonisé (MouFlo dans le nom)" if "MouFlo" in nom else "rien à faire")


def tour():
    """Un passage : relit Emby, puis traite les fichiers jamais vus. Renvoie le bilan du passage."""
    _init()
    if core.STATE.get("lib_refreshing"):
        return {"etat": "médiathèque déjà en cours de lecture"}
    core.build_library()
    vus = _vus()
    fichiers = _fichiers()
    animes = [f for f in core.load_library()["items"] if f["c"] == "anime" and f["p"] not in vus]
    if not vus:      # tout premier passage : l'existant est connu, rien n'est lancé
        for x, _, _ in fichiers:
            _noter(x["p"], x["c"], "initial")
        for f in animes:
            _noter(f["p"], "anime", "initial")
        core.put("auto_dernier", time.time())
        return {"etat": "initial", "connus": len(fichiers) + len(animes)}
    bilan = {"encodage": 0, "harmonisation": 0, "rien": 0, "abime": 0, "attente": 0}
    for f in animes:
        _noter(f["p"], "anime", "anime", "laissé à Mouflanimexer")
    min_age = (core.get("min_age_min") or 0) * 60
    for x, serie, min_gain in fichiers:
        p = x["p"]
        if p in vus:
            continue
        if not core.get("auto_" + x["c"]):
            _noter(p, x["c"], "eteint", "traitement automatique éteint pour cette catégorie")
            continue
        if x["why"] == "Dans la file":
            _noter(p, x["c"], "rien", "déjà dans la file")
            bilan["rien"] += 1
            continue
        action, detail = decider(x)
        if action == "rien":
            _noter(p, x["c"], "rien", detail)
            bilan["rien"] += 1
            continue
        try:
            age = time.time() - os.path.getmtime(p)
        except OSError:
            continue                     # renommé ou déplacé depuis la lecture d'Emby : on le reverra sous son nouveau nom
        if age < min_age:
            bilan["attente"] += 1        # téléchargement peut-être pas fini : revu au prochain passage
            continue
        r = integrite.controler(p)
        if not r["ok"]:
            _noter(p, x["c"], "abime", " ; ".join(r["raisons"]))
            bilan["abime"] += 1
            if core.get("tg_on"):
                notify.alert(f"🩹 <b>Fichier abîmé</b> (nouveau fichier, pas traité) : {notify.esc(os.path.basename(p))}\n"
                             + notify.esc(" ; ".join(r["raisons"])), key="abime-" + p, gap=86400)
            continue
        if action == "encodage":
            core.enqueue([p], kind="encode", series=serie, cat=x["c"], min_gain=min_gain, front=True, src=None)
        else:
            core.enqueue([p], kind="remux", series=serie, cat=x["c"], front=True)
        _noter(p, x["c"], action, detail)
        bilan[action] += 1
    core.put("auto_dernier", time.time())
    return bilan


def resume_24h():
    """Ligne du bilan Telegram quotidien (vide s'il ne s'est rien passé)."""
    try:
        rows = core.sql("SELECT action, COUNT(*) n FROM auto_vus WHERE ts>? GROUP BY action", (time.time() - 86400,))
    except Exception:  # noqa: BLE001  (table pas encore créée)
        return ""
    n = {r["action"]: r["n"] for r in rows}
    if not any(n.get(k) for k in (*ACTIONS, "abime")):
        return ""
    return (f"\n🆕 Nouveaux fichiers : {n.get('encodage', 0)} mis en encodage, {n.get('harmonisation', 0)} en harmonisation"
            + (f", <b>{n['abime']} abîmé(s)</b>" if n.get("abime") else ""))


def _boucle():
    time.sleep(300)          # laisse le service démarrer et la file reprendre
    while True:      # tourne même éteint : les fichiers arrivés entre-temps sont notés, pas rattrapés au rallumage
        try:
            core.STATE["auto"] = tour()
        except Exception as e:  # noqa: BLE001
            core.STATE["auto"] = {"etat": f"erreur : {e}"}
        time.sleep(PERIODE)


def demarrer():
    _init()
    threading.Thread(target=_boucle, daemon=True).start()
