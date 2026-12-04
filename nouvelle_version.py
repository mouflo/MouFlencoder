#!/usr/bin/env python3
"""Numéro de version de MouFlencoder (03/12/2026, demande de l'utilisateur : voir d'un coup d'œil s'il a la dernière version).
À lancer à CHAQUE mise en service, avant le redémarrage : 1.1 → 1.2, avec la date et l'heure. La page l'affiche en bas du menu
et propose « Recharger » quand une nouvelle version est installée pendant qu'elle est ouverte."""
import time
from pathlib import Path

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
f = Path(__file__).resolve().parent / "VERSION"
num = (f.read_text().split("·")[0].strip() if f.exists() else "1.0") or "1.0"
maj = num.split(".")
try:
    num = f"{maj[0]}.{int(maj[1]) + 1}"
except (IndexError, ValueError):
    num = "1.1"
t = time.localtime()
f.write_text(f"{num} · {t.tm_mday} {MOIS[t.tm_mon - 1]} {t.tm_year}, {t.tm_hour:02d}:{t.tm_min:02d}\n")
print(f.read_text().strip())
