#!/usr/bin/env python3
"""Contrôle de l'image d'un fichier mis au propre, dans un processus à part (pour pouvoir le geler pendant une pause) :
controle_image.py <original> <fichier_produit>  -> affiche la liste des problèmes en JSON (vide = image intacte)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core
import dvmod

src, out = sys.argv[1], sys.argv[2]
try:
    dur = float(core.ffprobe(src).get("format", {}).get("duration") or 0)
    pb = dvmod.image_identique(src, out, dur)
except Exception as e:  # noqa: BLE001
    pb = ["contrôle de l'image impossible : " + str(e)[:120]]
print(json.dumps(pb, ensure_ascii=False))
