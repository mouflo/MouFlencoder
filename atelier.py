"""Atelier de pistes (03/12/2026, demande de l'utilisateur : « un petit module tout-en-un qui permet de cocher les pistes à conserver de l'un à
l'autre, un peu comme MKVToolNix, avec des informations qui disent si la piste est vraiment de meilleure qualité ou pas, pourquoi, le débit »).
Ici : lecture des pistes de deux fichiers d'un même film, note de qualité expliquée en mots simples, recommandations, et vérification au son
du recalage d'une piste venue de l'autre fichier. La fabrication (même chemin sûr que l'hybride) est dans dvmod._atelier."""
import json
import os
import subprocess

LANGUES = {"fre": "Français", "fra": "Français", "eng": "Anglais", "jpn": "Japonais", "kor": "Coréen", "spa": "Espagnol", "ger": "Allemand",
           "deu": "Allemand", "ita": "Italien", "por": "Portugais", "rus": "Russe", "chi": "Chinois", "zho": "Chinois", "ara": "Arabe", "hin": "Hindi",
           "dut": "Néerlandais", "nld": "Néerlandais", "pol": "Polonais", "tur": "Turc", "swe": "Suédois", "dan": "Danois", "nor": "Norvégien",
           "fin": "Finnois", "tha": "Thaï", "und": "Langue inconnue"}

# Efficacité d'un débit selon le format, comparée à l'AC3 (Dolby Digital) : un DD+ à 448 kb/s vaut à peu près un AC3 à 640 kb/s.
EFFICACITE = {"ac3": 1.0, "eac3": 1.5, "dts": 0.7, "aac": 1.7, "opus": 2.2, "vorbis": 1.6, "mp3": 0.9, "mp2": 0.6}
SANS_PERTE = ("truehd", "flac", "mlp", "alac") + tuple("pcm_" + x for x in ("s16le", "s24le", "s32le", "s16be", "s24be", "bluray", "dvd"))


def _ffprobe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=index,codec_type,codec_name,profile,channels,channel_layout,sample_rate,bits_per_raw_sample,bit_rate:"
                        "stream_tags=language,title,BPS,BPS-eng,DURATION:stream_disposition=default,forced,comment,hearing_impaired",
                        "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout or "{}").get("streams", [])


def _mkv_ids(path):
    """Numéros de piste de mkvmerge (ceux qu'attend --audio-tracks), dans l'ordre des flux de ffprobe."""
    r = subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"), timeout=120)
    try:
        return [(t["id"], t["type"], t.get("properties", {})) for t in json.loads(r.stdout)["tracks"]]
    except (ValueError, KeyError):
        return []


def variante(lang, titre, ietf=""):
    """VFF, VFQ, VFI… : deux pistes ne se comparent que dans la même variante (une VFQ ne remplace pas une VFF)."""
    t = (titre or "").lower()
    if any(m in t for m in ("comment", "commentaire")):
        return "com-" + (lang or "und"), "Commentaire"
    if lang in ("fre", "fra"):
        if "vfq" in t or "québ" in t or "canad" in t or (ietf or "").lower() == "fr-ca":
            return "fre-ca", "VFQ (québécoise)"
        if "vfi" in t:
            return "fre-vfi", "VFI (internationale)"
        return "fre", "VFF" if ("vff" in t or "truefrench" in t or "france" in t) else "VF"
    return lang or "und", LANGUES.get(lang or "und", (lang or "und").upper())


def _canaux(ch, layout):
    return {1: "mono", 2: "stéréo", 6: "5.1", 7: "6.1", 8: "7.1"}.get(ch or 0, f"{ch} canaux" if ch else "?")


def decrire_audio(s):
    """Format en mots simples, note de qualité et explication."""
    c, prof = (s.get("codec_name") or "").lower(), (s.get("profile") or "")
    ch = int(s.get("channels") or 0)
    tags = s.get("tags") or {}
    br = 0
    for k in ("BPS", "BPS-eng"):
        try:
            br = br or int(tags.get(k) or 0)
        except ValueError:
            pass
    try:
        br = br or int(s.get("bit_rate") or 0)
    except ValueError:
        pass
    kb = round(br / 1000)
    atmos = "atmos" in prof.lower() or "atmos" in (tags.get("title") or "").lower()
    dtsx = "dts:x" in prof.lower() or "dts-x" in (tags.get("title") or "").lower()
    if c in SANS_PERTE or (c == "dts" and "MA" in prof):
        nom = {"truehd": "Dolby TrueHD", "flac": "FLAC", "mlp": "MLP", "alac": "ALAC"}.get(c, "DTS-HD Master Audio" if c == "dts" else "PCM")
        sans = True
        score = 1000 + ch * 10 + (40 if (atmos or dtsx) else 0)
        niveau, expl = "Sans perte", "son identique à celui du disque, rien n'est compressé avec perte : le meilleur possible"
    else:
        sans = False
        nom = {"ac3": "Dolby Digital (AC3)", "eac3": "Dolby Digital Plus (DD+)", "aac": "AAC", "opus": "Opus", "vorbis": "Vorbis", "mp3": "MP3", "mp2": "MP2"}.get(c, c.upper())
        f = EFFICACITE.get(c, 1.0)
        if c == "dts":
            nom = "DTS-HD HRA" if "HRA" in prof else ("DTS-ES" if "ES" in prof else "DTS")
            f = 0.8 if "HRA" in prof else 0.7
        if c == "aac" and "HE" in prof:
            f = 2.2
        eff = kb * f
        base6 = eff if ch >= 6 else eff * 2.5          # un stéréo demande moins de débit qu'un 5.1
        niveau = "Très bonne" if base6 >= 900 else "Bonne" if base6 >= 600 else "Moyenne" if base6 >= 380 else "Faible"
        score = min(eff, 950) + ch * 10 + (40 if atmos else 0)
        if not kb:
            niveau, score = "Débit inconnu", 300 + ch * 10
        expl = (f"compressé avec perte ; {kb} kb/s" + (f" en {nom.split(' (')[0]}, l'équivalent d'environ {round(eff)} kb/s en AC3" if f != 1.0 and kb else "")) if kb else "débit non indiqué dans le fichier"
    if atmos:
        nom += " Atmos"
    if dtsx:
        nom += " DTS:X"
    return {"format": nom, "canaux": _canaux(ch, s.get("channel_layout")), "ch": ch, "kbps": kb, "sans_perte": sans, "atmos": atmos or dtsx,
            "niveau": niveau, "score": round(score), "explication": expl, "hz": int(s.get("sample_rate") or 0),
            "bits": int(s.get("bits_per_raw_sample") or 0)}


def pistes(path):
    """Pistes audio et sous-titres d'un fichier, avec leur numéro mkvmerge, leur variante de langue et (audio) leur note."""
    ff, ids = _ffprobe(path), _mkv_ids(path)
    out = []
    for i, s in enumerate(ff):
        t = s.get("codec_type")
        if t not in ("audio", "subtitle") or i >= len(ids):
            continue
        mid, mtype, props = ids[i]
        tags, disp = s.get("tags") or {}, s.get("disposition") or {}
        lang = (tags.get("language") or props.get("language") or "und").lower()
        titre = tags.get("title") or props.get("track_name") or ""
        cle, lib = variante(lang, titre, props.get("language_ietf"))
        x = {"id": mid, "type": "audio" if t == "audio" else "sous-titre", "lang": lang, "langue": LANGUES.get(lang, lang.upper()), "titre": titre,
             "groupe": cle, "variante": lib, "defaut": bool(disp.get("default")), "force": bool(disp.get("forced")) or "forc" in titre.lower()}
        if t == "audio":
            x.update(decrire_audio(s))
        else:
            x["format"] = {"ass": "ASS", "ssa": "SSA", "subrip": "SRT", "hdmv_pgs_subtitle": "PGS (image)", "dvd_subtitle": "VobSub (image)",
                           "webvtt": "WebVTT", "mov_text": "Texte MP4"}.get((s.get("codec_name") or "").lower(), (s.get("codec_name") or "?").upper())
        out.append(x)
    return out


def _rang(x):
    """Ordre de tri des pistes audio : le sans perte d'abord, puis la note."""
    return (x.get("sans_perte", False), x.get("score", 0))


def _comparer(x, b):
    """1 si la piste x est meilleure que b, -1 si moins bonne, 0 si équivalente.
    Le sans perte bat toujours le compressé avec perte ; sinon il faut 15 % d'écart de note ; à note proche,
    plus de canaux ou l'Atmos / DTS:X départagent (une 7.1 n'est jamais « équivalente » à une 5.1)."""
    if x.get("sans_perte") != b.get("sans_perte"):
        return 1 if x.get("sans_perte") else -1
    if x["score"] > b["score"] * 1.15:
        return 1
    if b["score"] > x["score"] * 1.15:
        return -1
    kx = (x.get("ch", 0), "Atmos" in x.get("format", "") or "DTS:X" in x.get("format", ""))
    kb = (b.get("ch", 0), "Atmos" in b.get("format", "") or "DTS:X" in b.get("format", ""))
    return (kx > kb) - (kx < kb)


def recommander(pb, pa, synchro_ok):
    """Cases précochées et phrases d'explication. pb = pistes de la base, pa = pistes de l'autre fichier.
    Règle : on garde tout ce qui est dans la base ; une piste audio de l'autre fichier est cochée si elle est nettement meilleure (+15 %) que la
    meilleure de la même variante dans la base, et la piste moins bonne de la base est alors décochée. Une variante absente de la base est
    signalée, jamais cochée d'office (la harmonisation pourrait la retirer selon tes réglages). Sous-titres de l'autre fichier : signalés seulement."""
    for x in pb:
        x["coche"], x["avis"] = True, ""
    for x in pa:
        x["coche"], x["avis"] = False, ""
    meilleur_b = {}
    for x in pb:
        if x["type"] == "audio" and not x["groupe"].startswith("com-") and (x["groupe"] not in meilleur_b or _rang(x) > _rang(meilleur_b[x["groupe"]])):
            meilleur_b[x["groupe"]] = x
    vus = set()
    for x in sorted([p for p in pa if p["type"] == "audio"], key=lambda p: _rang(p), reverse=True):
        g = x["groupe"]
        if g.startswith("com-"):
            x["avis"] = "Piste de commentaire."
            continue
        b = meilleur_b.get(g)
        if not b:
            x["avis"] = f"{x['variante']} absente de ton fichier : à cocher si tu la veux."
            continue
        if g in vus:
            x["avis"] = "Une meilleure piste de la même langue est déjà proposée."
            continue
        vus.add(g)
        if _comparer(x, b) > 0:
            x["avis"] = f"Meilleure que celle de ton fichier ({b['format']} {b['canaux']}{', ' + str(b['kbps']) + ' kb/s' if b['kbps'] else ''}) : {x['explication']}."
            if synchro_ok:
                x["coche"], b["coche"] = True, False
                b["avis"] = "Remplacée par une meilleure piste de l'autre fichier (recoche-la pour garder les deux)."
            x["mieux"] = True
        elif _comparer(x, b) < 0:
            x["avis"] = f"Moins bonne que celle de ton fichier ({b['format']} {b['canaux']}) : inutile."
        else:
            x["avis"] = f"Équivalente à celle de ton fichier ({b['format']} {b['canaux']}{', ' + str(b['kbps']) + ' kb/s' if b['kbps'] else ''}) : on garde la tienne."
    langs_b = {(x["lang"], x["force"]) for x in pb if x["type"] == "sous-titre"}
    kor_vu = False
    for x in pa:
        if x["type"] == "sous-titre":
            if (x["lang"], x["force"]) in langs_b:
                x["avis"] = "Déjà dans ton fichier."
            elif x["lang"] == "kor" and not kor_vu:         # règle de l'utilisateur : le coréen est toujours gardé
                x["avis"], kor_vu = "Coréen absent de ton fichier : coché d'office (tu gardes toujours le coréen).", True
                x["coche"] = synchro_ok
            else:
                x["avis"] = f"{x['langue']}{' (forcés)' if x['force'] else ''} absent de ton fichier : à cocher si tu le veux."
    for x in pb:
        if x["type"] == "audio" and not x["avis"]:
            g = [p for p in pa if p["type"] == "audio" and p["groupe"] == x["groupe"]]
            x["avis"] = "La meilleure de sa langue." if all(_comparer(p, x) <= 0 for p in g) else ""
    return pb, pa


# ---------------------------------------------------------------- vérification au son
def _enveloppe(path, idx_audio, debut, duree=30.0):
    """Énergie du son toutes les 10 ms (mono, 8 kHz), décodée sur « duree » secondes à partir de « debut »."""
    r = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, debut):.3f}", "-t", f"{duree:.3f}", "-i", str(path),
                        "-map", f"0:a:{idx_audio}", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=300)
    b = r.stdout
    n = len(b) // 2
    if n < 8000:
        return []
    import array
    a = array.array("h")
    a.frombytes(b[: n * 2])
    env = []
    for i in range(0, n - 80, 80):
        s = 0
        for v in a[i:i + 80]:
            s += v * v
        env.append((s / 80) ** 0.5)
    m = sum(env) / len(env)
    return [v - m for v in env]


def _correl(x, y, lag):
    """Corrélation de x[i] et y[i + lag]."""
    sx = sy = sxx = syy = sxy = 0.0
    n = 0
    for i in range(len(x)):
        j = i + lag
        if 0 <= j < len(y):
            a, b = x[i], y[j]
            sx += a; sy += b; sxx += a * a; syy += b * b; sxy += a * b
            n += 1
    if n < 100:
        return 0.0
    vx, vy = sxx - sx * sx / n, syy - sy * sy / n
    return (sxy - sx * sy / n) / ((vx * vy) ** 0.5) if vx > 0 and vy > 0 else 0.0


def _par_100ms(env):
    """Enveloppe à 10 ms ramenée à 100 ms (somme de 10 valeurs) : pour chercher un décalage de plusieurs secondes sans calcul trop long."""
    return [sum(env[i:i + 10]) for i in range(0, len(env) - 9, 10)]


def paire_reference(pb, pa):
    """Pistes audio (rang parmi les pistes audio de chaque fichier) qui servent à caler les deux fichiers au son : la même variante de langue
    des deux côtés, la version originale (anglais) d'abord ; à défaut les premières pistes (musique et bruitages se ressemblent quand même)."""
    ab = [x for x in pb if x["type"] == "audio"]
    aa = [x for x in pa if x["type"] == "audio"]
    if not ab or not aa:
        return None
    paires = [(i, k) for i, x in enumerate(ab) for k, y in enumerate(aa) if x["groupe"] == y["groupe"] and not x["groupe"].startswith("com-")]
    paires.sort(key=lambda p: (ab[p[0]]["lang"] != "eng", p[0], p[1]))
    return paires[0] if paires else (0, 0)


def calage_son(base, idx_base, dur_base, autre, idx_autre, dur_autre, fenetre=10.0):
    """Décalage entre deux fichiers d'un même film, trouvé au son (08/12, demande de l'utilisateur : ne plus relire toute l'image pour
    reprendre des pistes). Trois passages de 30 s (20, 50, 80 % du film), cherchés à ±fenetre s dans l'autre fichier, à 100 ms près ;
    verifier_son affine ensuite chaque piste à 10 ms près. Le même décalage aux trois endroits = même montage ; sinon une scène en plus ou
    en moins d'un côté, et une piste ne peut pas passer d'un bloc.
    Renvoie {"etat": "ok" | "montage" | "incertain", "ms": décalage (ms > 0 : les pistes de l'autre fichier sont retardées), "points": [...], "phrase"}."""
    pts = []
    n_b = round(30.0 / 0.1)
    for f in (0.2, 0.5, 0.8):
        t = dur_base * f
        eb = _par_100ms(_enveloppe(base, idx_base, t, 30.0))
        debut = max(0.0, t - fenetre)
        ea = _par_100ms(_enveloppe(autre, idx_autre, debut, 30.0 + 2 * fenetre))
        if len(eb) < n_b * 0.9 or len(ea) < len(eb):
            pts.append({"t": round(t), "ms": None, "r": 0.0})
            continue
        best, lag = -2.0, 0
        for l in range(0, len(ea) - len(eb) + 1):
            r = _correl(eb, ea, l)
            if r > best:
                best, lag = r, l
        t_autre = debut + lag * 0.1                           # le même son, dans l'autre fichier
        pts.append({"t": round(t), "ms": round((t - t_autre) * 1000), "r": round(best, 2)})
    bons = [p for p in pts if p["ms"] is not None and p["r"] >= 0.4]
    if len(bons) < 2:
        return {"etat": "incertain", "ms": 0, "points": pts,
                "phrase": "Le son des deux fichiers ne se ressemble pas assez pour les caler (langues et mixages trop différents) : pistes de l'autre fichier non proposées."}
    ms = sorted(p["ms"] for p in bons)
    if ms[-1] - ms[0] > 300:
        return {"etat": "montage", "ms": 0, "points": pts,
                "phrase": "Le décalage change en cours de film (" + ", ".join(f"{p['ms'] / 1000:+.1f} s à {p['t'] // 60} min" for p in bons)
                          + ") : une scène en plus ou en moins d'un côté. Une piste ne peut passer que d'un bloc : pistes de l'autre fichier non proposées."}
    med = ms[len(ms) // 2]
    return {"etat": "ok", "ms": med, "points": pts,
            "phrase": ("Les deux fichiers sont calés, sans décalage." if abs(med) < 100 else
                       f"L'autre fichier est décalé de {abs(med) / 1000:.1f} s : ses pistes seront {'retardées' if med > 0 else 'avancées'} d'autant.")
                      + f" Trouvé au son sur {len(bons)} passages, puis affiné piste par piste."}


def verifier_son(base, idx_base, autre, idx_autre, ms, duree_base):
    """La piste de l'autre fichier, recalée de « ms », tombe-t-elle sur le son du fichier de base ? Trois passages de 30 s (25, 50, 75 % du film) ;
    on cherche le meilleur accord à ±1,5 s près. Même dans deux langues différentes, musique, bruitages et silences se ressemblent.
    Renvoie {"etat": "ok" | "ecart" | "incertain", "ms_corrige": décalage fin conseillé, "points": [...]}."""
    pts = []
    for f in (0.25, 0.5, 0.75):
        t = duree_base * f
        eb = _enveloppe(base, idx_base, t)
        ea = _enveloppe(autre, idx_autre, t - ms / 1000.0)      # le même instant, dans l'autre fichier
        if not eb or not ea:
            pts.append({"t": round(t), "lag_ms": None, "r": 0.0})
            continue
        best, lag = -2.0, 0
        for l in range(-150, 151, 2):
            r = _correl(eb, ea, l)
            if r > best:
                best, lag = r, l
        for l in (lag - 1, lag + 1):
            r = _correl(eb, ea, l)
            if r > best:
                best, lag = r, l
        pts.append({"t": round(t), "lag_ms": lag * 10, "r": round(best, 2)})
    bons = [p for p in pts if p["lag_ms"] is not None and p["r"] >= 0.35]
    if len(bons) < 2:
        return {"etat": "incertain", "ms_corrige": ms, "points": pts,
                "phrase": "Vérification au son impossible à conclure (passages trop calmes ou trop différents) : le recalage repose sur l'image seule."}
    lags = sorted(p["lag_ms"] for p in bons)
    med = lags[len(lags) // 2]
    if max(lags) - min(lags) > 80:
        return {"etat": "ecart", "ms_corrige": ms, "points": pts,
                "phrase": f"Le son ne tombe pas au même endroit selon le passage ({', '.join(str(l) + ' ms' for l in lags)}) : la synchro dérive, piste déconseillée."}
    # lag > 0 : l'autre piste arrive plus tard qu'elle ne devrait → on l'avance d'autant
    corr = ms if abs(med) <= 20 else ms - med          # 10 ms près : sous 20 ms, on ne touche à rien
    if abs(med) <= 40:
        return {"etat": "ok", "ms_corrige": corr, "points": pts, "phrase": f"Confirmé au son sur {len(bons)} passages (écart {med:+d} ms, imperceptible)."}
    return {"etat": "ok", "ms_corrige": corr, "points": pts,
            "phrase": f"Confirmé au son sur {len(bons)} passages, avec un petit écart propre à la piste ({med:+d} ms) : il est corrigé aussi."}


# ---------------------------------------------------------------- saison entière (03/12)
import re

_EP = (re.compile(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,4})"), re.compile(r"(?<![\dx])(\d{1,2})x(\d{2,3})(?![\dp])"), re.compile(r"(?:^|[ ._\-\[])(?:[Ee]p?|Episode ?)(\d{1,4})(?:[ ._\-\]v]|$)"),
       re.compile(r" - (\d{2,4})(?:[ ._\[(v]|$)"))


def numero(nom):
    """(saison, épisode) lu dans un nom de fichier ; saison 0 quand le nom ne donne que l'épisode (animes « - 01 »)."""
    for k, rx in enumerate(_EP):
        m = rx.search(nom)
        if m:
            return (int(m.group(1)), int(m.group(2))) if k < 2 else (0, int(m.group(1)))
    return None


def apparier(dir_b, dir_a, exts=(".mkv", ".mp4", ".m2ts", ".ts")):
    """Épisodes des deux dossiers associés par leur numéro (SxxExx). Si un seul des deux noms donne la saison, on compare l'épisode seul."""
    def lister(d):
        out = {}
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(exts) and not f.startswith(".") and not f.endswith(".mfe.tmp"):
                n = numero(f)
                if n:
                    out.setdefault(n, os.path.join(d, f))
        return out
    b, a = lister(dir_b), lister(dir_a)
    if b and a and not (set(b) & set(a)):                      # « S01E05 » d'un côté, « - 05 » de l'autre : l'épisode seul
        b = {(0, e): p for (s, e), p in b.items()}
        a = {(0, e): p for (s, e), p in a.items()}
    paires = [{"s": k[0], "e": k[1], "base": b[k], "autre": a[k]} for k in sorted(set(b) & set(a))]
    return {"paires": paires, "seul_base": [os.path.basename(b[k]) for k in sorted(set(b) - set(a))],
            "seul_autre": [os.path.basename(a[k]) for k in sorted(set(a) - set(b))]}


def cle_groupe(x):
    """Une même piste d'un épisode à l'autre : type, langue/variante, forcés ou non."""
    return f"{x['type']}|{x['groupe']}|{1 if x.get('force') else 0}"
