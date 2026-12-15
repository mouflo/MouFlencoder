#!/usr/bin/env python3
"""Contrôle rapide d'intégrité d'un fichier vidéo, en LECTURE SEULE (le fichier n'est jamais modifié).

Repère les deux défauts typiques d'un téléchargement raté :
  1. des trous remplis de zéros (morceaux jamais reçus) : on lit 64 morceaux de 64 Ko répartis dans tout le fichier ;
     un morceau nul à plus de 98 % compte comme « zone nulle » ; 2 zones ou plus = abîmé ;
  2. un fichier coupé : l'en-tête annonce une durée, mais la vidéo s'arrête bien avant
     (on cherche la dernière image dans les 30 dernières secondes annoncées).
Coût : environ 4 Mo lus et 2 appels ffprobe, soit 1 à 15 s par fichier sur le NAS. Pas de décodage, pas de chauffe.

Validé le 26/11/2026 sur 4 vrais fichiers abîmés (tous repérés) et sur des fichiers sains de la médiathèque.
Ne voit PAS : quelques images corrompues sans zone nulle (seul un décodage complet les verrait).

Utilisation en module :   r = integrite.controler(chemin)  ->  r["ok"] (bool), r["raisons"] (liste de phrases)
Utilisation en ligne de commande :   python3 integrite.py fichier.mkv [...]   (code de sortie 1 si un fichier est abîmé)
"""
import json
import os
import subprocess
import sys
import time

MORCEAUX = 64            # points de mesure répartis dans le fichier
TAILLE_MORCEAU = 65536   # 64 Ko
SEUIL_NUL = 0.98         # un morceau nul à plus de 98 % = zone nulle
ZONES_MAX = 1            # au-delà (2 et plus) : abîmé
FENETRE_FIN = 30         # on cherche la dernière image dans les 30 dernières secondes annoncées


def _ffprobe(args, timeout):
    r = subprocess.run(["ffprobe", "-v", "error"] + args, capture_output=True, text=True, timeout=timeout)
    return r.stdout


def controler(chemin, timeout=120):
    """Renvoie {"ok", "raisons", "zones_nulles", "duree", "derniere_image", "secondes"}.
    ok=False seulement sur un défaut avéré ; une erreur d'outil (ffprobe absent, délai dépassé) donne ok=True avec "incertain"
    pour ne jamais bloquer un traitement à cause du contrôle lui-même."""
    t0 = time.time()
    res = {"ok": True, "raisons": [], "zones_nulles": 0, "duree": 0.0, "derniere_image": 0.0, "secondes": 0.0, "incertain": ""}
    if not os.path.isfile(chemin):
        res.update(ok=False, raisons=["fichier introuvable"])
        return res
    try:
        taille = os.path.getsize(chemin)
        if taille < MORCEAUX * TAILLE_MORCEAU:
            res["raisons"].append(f"fichier minuscule ({taille} octets)")
        else:
            with open(chemin, "rb") as f:
                for i in range(MORCEAUX):
                    f.seek(int(taille * (i + 0.5) / MORCEAUX))
                    bloc = f.read(TAILLE_MORCEAU)
                    if bloc and bloc.count(0) > SEUIL_NUL * len(bloc):
                        res["zones_nulles"] += 1
            if res["zones_nulles"] > ZONES_MAX:
                res["raisons"].append(f"{res['zones_nulles']}/{MORCEAUX} zones remplies de zéros (morceaux jamais téléchargés)")

        js = json.loads(_ffprobe(["-show_entries", "format=duration:stream=codec_type:stream_tags=DURATION", "-of", "json", chemin], timeout) or "{}")
        duree = float(js.get("format", {}).get("duration") or 0)
        video = next((s for s in js.get("streams", []) if s.get("codec_type") == "video"), None)
        # L'audio ou les sous-titres durent parfois plus longtemps que la vidéo (générique, fichier HDTV) : la durée du
        # fichier est alors plus longue que la vidéo sans que rien ne manque. On compare donc à la durée propre de la piste
        # vidéo quand le MKV l'indique (étiquette DURATION) ; un fichier coupé garde, lui, la durée complète annoncée.
        tag = (video or {}).get("tags", {}).get("DURATION", "")
        try:
            h, mi, se = tag.split(":")
            duree = min(duree, int(h) * 3600 + int(mi) * 60 + float(se)) if duree else int(h) * 3600 + int(mi) * 60 + float(se)
        except ValueError:
            pass
        res["duree"] = round(duree, 1)
        if not video:
            res["raisons"].append("aucune piste vidéo lisible")
        elif duree > 0:
            debut = max(duree - FENETRE_FIN, 0)
            sortie = _ffprobe(["-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                               "-read_intervals", f"{debut}%", chemin], timeout)
            fin = 0.0
            for x in sortie.split():
                try:
                    fin = max(fin, float(x.strip(",")))
                except ValueError:
                    pass
            res["derniere_image"] = round(fin, 1)
            if fin < duree - max(20, 0.02 * duree):
                m = lambda s: f"{int(s // 60)} min {int(s % 60):02d}"
                res["raisons"].append(f"fichier coupé : la vidéo s'arrête vers {m(fin)} pour {m(duree)} annoncées")
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        res["incertain"] = f"contrôle impossible ({type(e).__name__})"
    except OSError as e:
        res["raisons"].append(f"fichier illisible ({e.strerror or type(e).__name__})")
    res["ok"] = not res["raisons"]
    res["secondes"] = round(time.time() - t0, 1)
    return res


if __name__ == "__main__":
    mauvais = 0
    for p in sys.argv[1:]:
        r = controler(p)
        mauvais += not r["ok"]
        etat = "ABÎMÉ" if not r["ok"] else ("INCERTAIN" if r["incertain"] else "OK")
        print(f"{etat:9} {os.path.basename(p)}  ({r['secondes']} s)" + "".join(f"\n          - {x}" for x in r["raisons"] + ([r["incertain"]] if r["incertain"] else [])))
    sys.exit(1 if mauvais else 0)
