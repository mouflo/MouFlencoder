"""Films sans sous-titre coréen (08/12/2026, demande de l'utilisateur : « un sous-titre pour l'ensemble de mes films »).
La liste vient d'Emby (une requête, aucune lecture sur le NAS) : films sans piste coréenne, sauf ceux qui ont déjà l'audio
coréen et ceux mis de côté (« Pas besoin »). Chaque film porte son état : jamais cherché, recherche en cours, en validation,
cherché sans résultat. Des lots cherchent les premiers films jamais cherchés (les plus récents d'abord), une recherche à la fois,
jour et nuit (09/12 : avant, un seul lot la nuit) ; le lot suivant attend que les trouvailles soient presque toutes validées ;
une recherche lancée à la main passe toujours devant (ses analyses d'abord, voir komod.boucle)."""
import json
import os
import time

import core
import kosites

KOR = ("kor", "ko", "korean")
LOT_DEFAUT = 30
_INIT = {"ok": False}
_CACHE = {"t": 0.0, "items": None}


def _init():
    if _INIT["ok"]:
        return
    core.sql("CREATE TABLE IF NOT EXISTS ko_afaire(path TEXT PRIMARY KEY, etat TEXT, detail TEXT, ts REAL)")
    if not any(r["name"] == "lot" for r in core.sql("PRAGMA table_info(ko_rech)")):
        core.sql("ALTER TABLE ko_rech ADD COLUMN lot INTEGER DEFAULT 0")
    _INIT["ok"] = True


def lot_nuit():
    v = core.get("ko_lot_nuit")
    return LOT_DEFAUT if v is None else int(v)


def _emby():
    """Films d'Emby avec leurs pistes ; gardés 60 s (la page se rafraîchit souvent)."""
    if _CACHE["items"] is not None and time.time() - _CACHE["t"] < 60:
        return _CACHE["items"]
    r = core.emby_get("/Items?IncludeItemTypes=Movie&Recursive=true&Fields=MediaStreams,Path,DateCreated,ProductionYear"
                      "&EnableImages=false&EnableUserData=false", 60)
    out = []
    for x in r.get("Items", []):
        p = x.get("Path") or ""
        if not p.startswith(core.NAS_ROOT):
            continue
        st = x.get("MediaStreams") or []
        lg = lambda s: (s.get("Language") or "").lower()
        out.append({"path": p, "titre": x.get("Name") or os.path.basename(os.path.dirname(p)),
                    "annee": x.get("ProductionYear"), "ajout": x.get("DateCreated") or "",
                    "q": "4K" if "/Films 4k/" in p else "HD",
                    "ko": any(s.get("Type") == "Subtitle" and lg(s) in KOR for s in st),
                    "audio_ko": any(s.get("Type") == "Audio" and lg(s) in KOR for s in st)})
    _CACHE.update(t=time.time(), items=out)
    return out


def oublier_cache():
    _CACHE["items"] = None


def liste():
    """{total, avec, items} : films sans coréen, dans l'ordre où les faire."""
    _init()
    films = _emby()
    dos = lambda p: os.path.dirname(p or "")     # un remux renomme le fichier (« -MouFlo »), pas le dossier
    cote = {dos(r["path"]): dict(r) for r in core.sql("SELECT * FROM ko_afaire")}
    fiches = {}
    for r in core.sql("SELECT film, statut FROM ko WHERE film IS NOT NULL AND statut IN "
                      "('a_analyser','analyse','choisir','pret','refuse','reserve','integration')"):
        fiches.setdefault(dos(r["film"]), set()).add(r["statut"])
    rech = {}
    for r in core.sql("SELECT id, film, etat, ts, fini, lot, journal FROM ko_rech ORDER BY id"):
        rech[dos(r["film"])] = dict(r)          # la dernière recherche de chaque film
    auto = {dos(r["path"]): dict(r) for r in core.sql("SELECT path, etat, detail, maj FROM ko_auto WHERE etat='rien'")}
    items, de_cote = [], []
    for f in films:
        if f["ko"] or f["audio_ko"]:
            continue
        d = dos(f["path"])
        c = cote.get(d)
        if c and c["etat"] == "pas_besoin":
            de_cote.append({"path": f["path"], "titre": f["titre"], "annee": f["annee"]})
            continue
        x = dict(f, rid=None)
        rr, st = rech.get(d), fiches.get(d)
        if rr and rr["etat"] == "en_cours":
            x.update(etat="cherche", rid=rr["id"], lot=bool(rr["lot"]))
        elif st:
            x.update(etat="integration" if "integration" in st else "analyse" if st & {"a_analyser", "analyse"} else "valider")
        elif c and c["etat"] == "relance":      # 09/12 : « Pas bon » : nouvelle recherche au prochain tour
            x.update(etat="relance")
        elif rr and rr["etat"] == "quota":      # 09/12 : des fichiers restent à essayer quand le quota reviendra
            sq = (json.loads(rr["journal"] or "{}").get("quota") or [])
            x.update(etat="reprise", quand=rr["fini"] or rr["ts"],
                     detail="d'autres sous-titres à essayer quand le quota " + (("d'" if sq[0][0] in "AEIOUaeiou" else "de ") + " et ".join(sq) if sq else "des sites")
                     + " reviendra : reprise automatique après 1h du matin")
        elif rr:
            x.update(etat="rien", quand=rr["fini"] or rr["ts"],
                     detail="aucun sous-titre coréen sur les sites" if rr["etat"] == "rien"
                     else "recherche interrompue" if rr["etat"] == "erreur" else "fichiers trouvés mais écartés")
        elif c and c["etat"] == "sans_imdb":
            x.update(etat="rien", quand=c["ts"], detail=c["detail"])
        elif d in auto:
            x.update(etat="rien", quand=auto[d]["maj"], detail=auto[d]["detail"] or "rien trouvé")
        else:
            x.update(etat="jamais")
        items.append(x)
    rang = {"cherche": 0, "relance": 0, "analyse": 1, "valider": 1, "integration": 1, "jamais": 2, "reprise": 3, "rien": 4}
    items.sort(key=lambda x: x["titre"].lower())
    items.sort(key=lambda x: x["annee"] or 0, reverse=True)   # récents d'abord (plus de sous-titres en ligne) ; la date
    # d'ajout d'Emby ne sert pas : un remux renomme le fichier et Emby le date du jour
    items.sort(key=lambda x: rang[x["etat"]])
    return {"total": len(films), "avec": sum(1 for f in films if f["ko"]), "vo_ko": sum(1 for f in films if f["audio_ko"] and not f["ko"]),
            "items": items, "de_cote": de_cote, "lot": etat_lot()}


STOCK_MAX = 10     # lot suivant quand il reste moins de 10 sous-titres à valider : les recherches suivent le rythme des validations


def _a_valider():
    """25/12 : fiches réellement à valider, même règle que la page (st.js) : prêtes sauf avis « inutile » (le film a
    déjà une bonne piste coréenne, la page la range dans les finis), et refusées avec un doute à lever. Avant, les 11
    fiches « inutile » comptaient dans le stock et bloquaient le lot suivant depuis le 23/12."""
    n = 0
    for r in core.sql("SELECT statut, analyse FROM ko WHERE statut IN ('pret','refuse')"):
        try:
            a = json.loads(r["analyse"] or "{}") or {}
        except ValueError:
            a = {}
        n += (r["statut"] == "pret" and a.get("avis") != "inutile") or (r["statut"] == "refuse" and bool(a.get("doute")))
    return n
def etat_lot():
    """09/12 (« tant qu'on a du quota, autant relancer d'autres lots ») : où en est le lot.
    cours = films du lot encore à lancer ; suivant = lot fini, le suivant part au prochain tour ; attente = trop de
    sous-titres à valider ; quota = tous les sites ont atteint leur quota du jour ; pause ; arrete (taille 0) ; sans_cle."""
    n = lot_nuit()
    fait = core.sql("SELECT COUNT(*) n FROM ko_rech WHERE lot=1 AND ts>=?", (core.get("ko_lot_debut") or 0,), one=True)["n"]
    stock = _a_valider()
    actifs = [s for s in kosites.SITES if s.actif()]
    ok, why = core.allowed_now("paused", kind="remux")    # pause manuelle, chaleur : comme les remux
    if n <= 0:
        e = "arrete"
    elif not actifs:
        e = "sans_cle"
    elif all(kosites.epuise(s) for s in actifs):
        e = "quota"
    elif not ok:
        e = "pause"
    elif fait < n:
        e = "cours"
    elif stock >= STOCK_MAX:
        e = "attente"
    else:
        e = "suivant"
    return {"n": n, "fait": min(fait, n),"etat": e, "stock": stock, "seuil": STOCK_MAX, "raison": why}


def tour():
    """Appelé par la boucle du module Coréen : lance la recherche suivante du lot, une à la fois, seulement quand
    rien d'autre ne cherche ni n'analyse (chaque analyse relit un film sur le NAS)."""
    _init()
    L = etat_lot()
    if L["etat"] in ("sans_cle", "pause"):
        return
    if (core.sql("SELECT 1 FROM ko_rech WHERE etat='en_cours' LIMIT 1", one=True)
            or core.sql("SELECT 1 FROM ko WHERE statut IN ('a_analyser','analyse') LIMIT 1", one=True)
            or core.sql("SELECT 1 FROM ko_auto WHERE etat='cherche' LIMIT 1", one=True)):
        return
    items = liste()["items"]
    # 09/12 : d'abord les relances de « Pas bon » (toujours), puis les recherches coupées par le quota d'un jour passé
    # (hors lot : elles ne comptent pas dans les N films ; arrêtées seulement si la taille du lot est 0)
    jour = time.gmtime()[:3]
    prio = [x for x in items if x["etat"] == "relance"]
    if L["etat"] not in ("arrete", "quota"):
        prio += [x for x in items if x["etat"] == "reprise" and time.gmtime(x.get("quand") or 0)[:3] != jour]
    for x in prio:
        if not os.path.isfile(x["path"]):
            oublier_cache()
            return
        try:
            kosites.lancer(x["path"])
        except kosites.Erreur as e:
            core.sql("INSERT OR REPLACE INTO ko_afaire(path,etat,detail,ts) VALUES(?,?,?,?)",
                     (x["path"], "sans_imdb", str(e)[:160], time.time()))
            continue
        return
    if L["etat"] not in ("cours", "suivant"):
        return
    for x in items:
        if x["etat"] != "jamais":
            continue
        if not os.path.isfile(x["path"]):
            oublier_cache()             # renommé depuis la dernière lecture d'Emby : on reprendra au prochain tour
            return
        if not kosites.identite(x["path"])["imdb"]:
            core.sql("INSERT OR REPLACE INTO ko_afaire(path,etat,detail,ts) VALUES(?,?,?,?)",
                     (x["path"], "sans_imdb", "pas de numéro IMDb dans le .nfo : recherche impossible", time.time()))
            continue
        try:
            rid = kosites.lancer(x["path"])
        except kosites.Erreur as e:
            core.sql("INSERT OR REPLACE INTO ko_afaire(path,etat,detail,ts) VALUES(?,?,?,?)",
                     (x["path"], "sans_imdb", str(e)[:160], time.time()))
            continue
        core.sql("UPDATE ko_rech SET lot=1 WHERE id=?", (rid,))
        if L["etat"] == "suivant":    # premier film d'un nouveau lot
            core.put("ko_lot_debut", core.sql("SELECT ts FROM ko_rech WHERE id=?", (rid,), one=True)["ts"])
        return


def init_app(app):
    from flask import jsonify, request
    _init()      # la colonne ko_rech.lot sert au tri des analyses dans komod.boucle

    @app.get("/api/ko/afaire")
    def ko_afaire():
        try:
            return jsonify(liste())
        except Exception as e:  # noqa: BLE001
            return jsonify(error=f"Emby ne répond pas : {str(e)[:120]}"), 502

    @app.post("/api/ko/afaire/besoin")
    def ko_afaire_besoin():
        _init()
        d = request.get_json(force=True) or {}
        p = d.get("path") or ""
        if not p.startswith(core.NAS_ROOT):
            return jsonify(error="film inconnu"), 400
        if d.get("besoin"):
            core.sql("DELETE FROM ko_afaire WHERE path=?", (p,))
        else:
            core.sql("INSERT OR REPLACE INTO ko_afaire(path,etat,detail,ts) VALUES(?,?,?,?)", (p, "pas_besoin", None, time.time()))
        return jsonify(ok=True)

    @app.post("/api/ko/afaire/lot")
    def ko_afaire_lot():
        n = int((request.get_json(force=True) or {}).get("n") or 0)
        core.put("ko_lot_nuit", max(0, min(100, n)))
        return jsonify(ok=True, n=lot_nuit())
