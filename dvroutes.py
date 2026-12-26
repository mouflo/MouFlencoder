"""Routes web du module Dolby Vision (protégées par la même connexion que le reste de MouFlencoder)."""
import os
import threading

from flask import jsonify, request, send_file

import core
import dvmod
import hdr10p


def init_app(app):
    @app.get("/api/dv/state")
    def dv_state():
        try:
            n = max(100, min(20000, int(request.args.get("n", 400))))
        except ValueError:
            n = 400
        return jsonify(dvmod.etat_page(n))

    @app.get("/api/dv/library")
    def dv_library():
        return jsonify(dvmod.bibliotheque())

    @app.get("/api/dv/history")
    def dv_history():
        return jsonify(dvmod.historique())

    @app.post("/api/dv/forget")
    def dv_forget():
        return jsonify(ok=True, n=dvmod.oublier((request.get_json(force=True) or {}).get("ids") or []))

    @app.get("/api/dv/search")
    def dv_search():
        return jsonify(dvmod.rechercher(request.args.get("q", ""), k=request.args.get("k")))

    @app.post("/api/dv/types")
    def dv_types():
        """Type (Dolby Vision, HDR10+, HDR10) des versions trouvées par la recherche : une image lue par fichier pas encore connu (24/12)."""
        return jsonify(hdr10p.types((request.get_json(force=True) or {}).get("paths") or []))
    @app.get("/api/dv/h10")
    def dv_h10():
        """Fichiers HDR10 de la médiathèque, avec ceux qui ont du HDR10+ en tête (onglet « HDR10+ → DV », 24/12)."""
        return jsonify(hdr10p.liste())
    @app.post("/api/dv/h10/scan")
    def dv_h10_scan():
        threading.Thread(target=hdr10p.balayer, daemon=True).start()
        return jsonify(ok=True)
    @app.post("/api/dv/h10/lot")
    def dv_h10_lot():
        """Couche depuis le HDR10+ pour plusieurs fichiers (toute une série) : analyse, copie de test ou remplacement."""
        d = request.get_json(force=True) or {}
        mode = d.get("mode")
        if mode not in ("analyse", "test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if mode == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        n = ign = 0
        for p in (d.get("paths") or [])[:1000]:
            try:
                k = dvmod.ajouter("gen", p, mode=mode, force=True)
                n += k
                ign += 1 - k
            except ValueError:
                ign += 1
        return jsonify(added=n, skipped=ign)
    @app.get("/api/dv/parcourir")
    def dv_parcourir():
        try:
            return jsonify(dvmod.parcourir(request.args.get("dir", "")))
        except (ValueError, OSError) as e:
            return jsonify(error=str(e)[:200]), 400

    @app.get("/api/dv/probe")
    def dv_probe():
        p = request.args.get("path", "")
        if not p.startswith(core.NAS_ROOT) or not os.path.isfile(p):
            return jsonify(error="fichier introuvable sur le NAS"), 400
        try:
            s = dvmod.sonde(p)
        except Exception as e:  # noqa: BLE001
            return jsonify(error="lecture impossible : " + str(e)[:200]), 400
        return jsonify(dict({k: v for k, v in s.items() if k != "info"}, file=os.path.basename(p), path=p))

    @app.get("/api/dv/job/<int:jid>")
    def dv_job(jid):
        d = dvmod.detail(jid)
        return (jsonify(d), 200) if d else (jsonify(error="introuvable"), 404)

    @app.post("/api/dv/check")
    def dv_check():
        d = request.get_json(force=True) or {}
        paths, force, front = d.get("paths") or [], bool(d.get("force")), bool(d.get("front"))
        n = ign = 0
        for p in paths[:3000]:
            try:
                k = dvmod.ajouter("check", p, force=force, front=front)
                n += k
                ign += 1 - k
            except ValueError:
                ign += 1
        return jsonify(added=n, skipped=ign)

    @app.post("/api/dv/fix")
    def dv_fix():
        d = request.get_json(force=True) or {}
        if d.get("mode") not in ("test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if d["mode"] == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        try:
            why = "" if d.get("force") else dvmod.deja_fait("fix", d.get("path", ""))
            if why:
                return jsonify(error="Rien à faire : " + why), 400
            return jsonify(added=dvmod.ajouter("fix", d.get("path", ""), mode=d["mode"], force=bool(d.get("force")), front=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/dv/deplacer")
    def dv_deplacer():
        """Déplacer un fichier dans un dossier choisi, en remplaçant éventuellement le film qui s'y trouve (03/12)."""
        d = request.get_json(force=True) or {}
        if d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        try:
            dossier = dvmod._dans_nas(d.get("dossier", ""))
            return jsonify(added=dvmod.ajouter("deplacer", d.get("src", ""), mode="replace", force=True, front=True,
                                               opts={"dossier": dossier, "remplacer": d.get("remplacer") or None}))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/dv/valider")
    def dv_valider():
        """« C'est bon, classer » : l'utilisateur a regardé, le fichier est bon (03/12)."""
        try:
            return jsonify(ok=dvmod.valider(str((request.get_json(force=True) or {}).get("cle") or "")))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/dv/relancer")
    def dv_relancer():
        d = request.get_json(force=True) or {}
        if d.get("mode") not in (None, "test", "replace", "analyse"):
            return jsonify(error="mode inconnu"), 400
        try:
            return jsonify(added=dvmod.relancer(int(d.get("id") or 0), d.get("mode")))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/dv/cote")
    def dv_cote():
        d = request.get_json(force=True) or {}
        if not d.get("cle"):
            return jsonify(error="fichier manquant"), 400
        return jsonify(ok=dvmod.mettre_de_cote(str(d["cle"]), bool(d.get("on", True))))

    @app.post("/api/atelier/analyse")
    def atelier_analyse():
        """Atelier de pistes (03/12) : compare les pistes de deux fichiers d'un même film et vérifie qu'on peut les recaler."""
        d = request.get_json(force=True) or {}
        if not d.get("base") or d.get("base") == d.get("src"):
            return jsonify(error="choisissez deux fichiers différents"), 400
        try:
            return jsonify(added=dvmod.ajouter("atelier", d["base"], d.get("src", ""), mode="analyse", force=True, front=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/atelier/fabriquer")
    def atelier_fabriquer():
        d = request.get_json(force=True) or {}
        if d.get("mode") not in ("test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if d["mode"] == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        j = core.sql("SELECT base, src FROM dv_jobs WHERE id=? AND kind='atelier' AND mode='analyse' AND status='done'", (int(d.get("job") or 0),), one=True)
        if not j:
            return jsonify(error="analyse introuvable"), 400
        try:
            return jsonify(added=dvmod.ajouter("atelier", j["base"], j["src"], mode=d["mode"], force=True, front=True,
                                               opts={"analyse": int(d["job"]), "pistes": d.get("pistes") or {}}))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/atelier/apparier")
    def atelier_apparier():
        try:
            return jsonify(dvmod.lot_apparier(request.args.get("b", ""), request.args.get("a", ""), "hybrid" if request.args.get("kind") == "hybrid" else "atelier"))
        except (ValueError, OSError) as e:
            return jsonify(error=str(e)[:200]), 400

    @app.post("/api/atelier/lot")
    def atelier_lot():
        """Saison entière : une comparaison de pistes par épisode associé (03/12)."""
        d = request.get_json(force=True) or {}
        if not d.get("base_dir") or d.get("base_dir") == d.get("autre_dir"):
            return jsonify(error="choisissez deux dossiers différents"), 400
        try:
            return jsonify(dvmod.lot_creer(d["base_dir"], d.get("autre_dir", ""), "hybrid" if d.get("kind") == "hybrid" else "atelier"))
        except (ValueError, OSError) as e:
            return jsonify(error=str(e)[:200]), 400

    @app.get("/api/atelier/lot/<int:lid>")
    def atelier_lot_etat(lid):
        try:
            return jsonify(dvmod.lot_etat(lid))
        except ValueError as e:
            return jsonify(error=str(e)), 404

    @app.post("/api/atelier/lot/<int:lid>/fabriquer")
    def atelier_lot_fabriquer(lid):
        d = request.get_json(force=True) or {}
        if d.get("mode") not in ("test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if d["mode"] == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        try:
            return jsonify(dvmod.lot_fabriquer(lid, d["mode"], d.get("groupes") or []))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/atelier/lots")
    def atelier_lots():
        return jsonify(dvmod.lots_recents(kind="hybrid" if request.args.get("kind") == "hybrid" else "atelier"))

    @app.get("/api/atelier/hybride/<int:jid>")
    def atelier_hybride(jid):
        try:
            return jsonify(dvmod.pistes_hybride(jid))
        except Exception as e:  # noqa: BLE001
            return jsonify(erreur="comparaison impossible : " + str(e)[:200])

    @app.post("/api/dv/strip")
    def dv_strip():
        """Couche Dolby Vision retirée : le fichier redevient un HDR10 (couche qui ne correspond pas à l'image et qu'on ne peut pas réparer, 03/12)."""
        d = request.get_json(force=True) or {}
        if d.get("mode") not in ("test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if d["mode"] == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        try:
            return jsonify(added=dvmod.ajouter("strip", d.get("path", ""), mode=d["mode"], force=True, front=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/dv/frise/<int:jid>")
    def dv_frise(jid):
        try:
            return jsonify(dvmod.frise(jid))
        except Exception as e:  # noqa: BLE001
            return jsonify(ok=False, raison="frise impossible : " + str(e)[:200])

    @app.post("/api/dv/gen")
    def dv_gen():
        """Couche Dolby Vision générée depuis le HDR10+ du fichier (couche mal fabriquée, 29/11)."""
        d = request.get_json(force=True) or {}
        if d.get("mode") not in ("analyse", "test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if d["mode"] == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        try:
            return jsonify(added=dvmod.ajouter("gen", d.get("path", ""), mode=d["mode"], force=True, front=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/dv/planche/<int:jid>")
    def dv_planche(jid):
        f = dvmod.PLANCHES / (f"{jid}-fin.png" if request.args.get("fin") else f"{jid}.png")
        return send_file(f, mimetype="image/png", max_age=3600) if f.exists() else (jsonify(error="pas de planche"), 404)

    @app.get("/api/dv/graphe/<int:jid>/<nom>")
    def dv_graphe(jid, nom):
        """Graphique d'un travail (21/12) : PNG de dovi_tool / hdr10plus_tool, ou courbe de lumière en JSON (nom = lum)."""
        if nom == "lum":
            c = dvmod.lumiere_courbe(jid)
            return jsonify(courbe=c) if c else (jsonify(error="pas de mesure de lumière"), 404)
        try:
            f = dvmod.graphe(jid, nom)
        except Exception as e:  # noqa: BLE001
            return jsonify(error="graphique impossible : " + str(e)[:200]), 500
        return send_file(f, mimetype="image/png", max_age=3600) if f else (jsonify(error="graphique indisponible"), 404)

    @app.post("/api/dv/fix_many")
    def dv_fix_many():
        """Réparation en lot (toute une série) : remplacement direct, chaque fichier contrôlé avant d'être remplacé."""
        d = request.get_json(force=True) or {}
        if d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        n = ign = 0
        for p in (d.get("paths") or [])[:3000]:
            try:
                if dvmod.deja_fait("fix", p):
                    ign += 1
                    continue
                k = dvmod.ajouter("fix", p, mode="replace")
                n += k
                ign += 1 - k
            except ValueError:
                ign += 1
        return jsonify(added=n, skipped=ign)

    @app.post("/api/dv/hybrid")
    def dv_hybrid():
        d = request.get_json(force=True) or {}
        mode = d.get("mode", "analyse")
        if mode not in ("analyse", "test", "replace"):
            return jsonify(error="mode inconnu"), 400
        if mode == "replace" and d.get("confirm") is not True:
            return jsonify(error="confirmation requise"), 400
        if d.get("base") == d.get("src"):
            return jsonify(error="choisissez deux fichiers différents"), 400
        if mode == "replace" and str(d.get("base", "")).startswith(str(core.MFE_DIR) + "/"):
            return jsonify(error="Le fichier de base est dans la Corbeille (ou Remplaces) de MouFlencoder : fais une copie de test, puis range-la avec « Déplacer »."), 400
        try:
            why = dvmod.deja_fait("hybrid", d.get("base", ""), d.get("src", ""), mode)
            if why:
                return jsonify(error="Rien à faire : " + why), 400
            opts = {"analyse": int(d["analyse"]), "pistes": d["pistes"]} if d.get("pistes") and d.get("analyse") and mode != "analyse" else None
            return jsonify(added=dvmod.ajouter("hybrid", d.get("base", ""), d.get("src", ""), mode=mode, force=bool(d.get("force")), front=True, opts=opts))
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.post("/api/dv/pause")
    def dv_pause():
        core.put("dv_paused", bool((request.get_json(force=True) or {}).get("paused")))
        return jsonify(paused=bool(core.get("dv_paused")))

    @app.post("/api/dv/cancel")
    def dv_cancel():
        return jsonify(ok=dvmod.annuler())

    @app.post("/api/dv/move")
    def dv_move():
        return jsonify(ok=True, moved=dvmod.deplacer(request.get_json(force=True) or {}))

    @app.post("/api/dv/remove")
    def dv_remove():
        jid = int((request.get_json(force=True) or {}).get("id", 0))
        core.sql("DELETE FROM dv_jobs WHERE id=? AND status!='running'", (jid,))
        return jsonify(ok=True)

    @app.post("/api/dv/clear")
    def dv_clear():
        core.sql("DELETE FROM dv_jobs WHERE status IN ('done','error','cancelled','skipped')")
        return jsonify(ok=True)
