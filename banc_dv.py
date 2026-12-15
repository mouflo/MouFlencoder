"""Banc d'essai du module Dolby Vision (lecture seule) : rejoue la décision d'un dvmod.py (par défaut celui de /opt/mouflencoder) sur TOUS les
contrôles déjà mesurés (cache : statistiques d'image + couche), sans relire un seul film, et compare au verdict enregistré.
À lancer après CHAQUE modification de la décision ; chaque verdict qui change doit être expliqué avant la mise en service.
Usage : banc_dv.py [module.py] [sortie.json]"""
import importlib.util, json, sqlite3, sys, time
from collections import Counter
from pathlib import Path

sys.path.insert(0, "/opt/mouflencoder")
mod = sys.argv[1] if len(sys.argv) > 1 else "/opt/mouflencoder/dvmod.py"
spec = importlib.util.spec_from_file_location("dvmod_banc", mod)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

c = sqlite3.connect("file:/opt/mouflencoder/data/mouflencoder.db?mode=ro", uri=True)
vus, lignes, t0 = set(), [], time.time()
for jid, verdict, base, result in c.execute("select id, verdict, base, result from dv_jobs where kind in ('check','fix') and status='done' and result is not null order by id desc").fetchall():   # tout lire d'abord : un curseur ouvert pendant le rejeu bloquait la base (03/12)
    res = json.loads(result)
    d = res.get("cache")
    if not d or d in vus or not (Path(d) / "rpu.bin").exists() or not (Path(d) / "stats.bin").exists() or not res.get("base"):
        continue
    vus.add(d)
    if verdict == "FAIT":
        verdict = (res.get("synchro") or {}).get("verdict", verdict)       # réparation : le verdict du contrôle fait avant
    try:
        s = dict(res["base"])
        if "generique" not in s and Path(base).exists():
            import subprocess
            o = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", base], capture_output=True, text=True, timeout=60).stdout
            s["generique"] = m.chapitres_generique(json.loads(o or "{}").get("chapters"))
        v, ph, r2 = m.decider(Path(d), s, path=base)
    except Exception as e:  # noqa: BLE001
        v, ph, r2 = "ERREUR", str(e)[:200], {}
    lignes.append({"id": jid, "avant": verdict, "apres": v, "fichier": Path(base).name, "phrase": ph[:300],
                   "reglages": (r2.get("synchro_reglages") or {}).get("verdict"), "lum": (r2.get("luminosite") or {}).get("etat")})
print(f"{len(lignes)} contrôles rejoués en {time.time() - t0:.0f} s")
print("verdicts avant -> après :", dict(Counter((l["avant"], l["apres"]) for l in lignes)))
for l in lignes:
    if l["avant"] != l["apres"]:
        print(f"  CHANGE #{l['id']} {l['avant']} -> {l['apres']} | réglages {l['reglages']} | luminosité {l['lum']} | {l['fichier'][:70]}\n      {l['phrase'][:260]}")
if len(sys.argv) > 2:
    json.dump(lignes, open(sys.argv[2], "w"), ensure_ascii=False)
