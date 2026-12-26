"""Nom de film qui suit les pistes (04/12/2026, demande de l'utilisateur) : après une harmonisation, la langue (VF2/VFF/VFQ…)
et le bloc audio (AC3 5.1, TrueHD 7.1…) du nom de la release sont corrigés SUR PLACE d'après les pistes réelles ; le reste du nom
ne bouge pas. Nom trop biscornu pour être compris sûrement (langues et codecs mélangés, deux blocs audio…) : on n'y touche pas."""
import json
import re
import subprocess

# ---------------------------------------------------------------- pistes réelles
def _codec(s):
    c, p = s.get("codec_name", ""), (s.get("profile") or "")
    if c == "truehd":
        return "truehd", "TrueHD Atmos" if "Atmos" in p else "TrueHD"
    if c == "eac3":
        return "eac3", "DDP Atmos" if "Atmos" in p else "DDP"
    if c == "ac3":
        return "ac3", "AC3"
    if c == "dts":
        return "dts", "DTS-X" if "DTS:X" in p else "DTS-HD MA" if "MA" in p else "DTS-HD HRA" if "HRA" in p or "High Res" in p else "DTS"
    return c, {"aac": "AAC", "flac": "FLAC", "opus": "OPUS", "mp3": "MP3", "pcm_s16le": "PCM", "pcm_s24le": "PCM"}.get(c, c.upper())


def _canaux(n):
    return {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}.get(n or 0, "")


def pistes(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                          "stream=codec_name,profile,channels:stream_tags=language,title", "-of", "json", path],
                         capture_output=True, text=True, timeout=120).stdout
    res = []
    for s in json.loads(out or "{}").get("streams", []):
        t = s.get("tags") or {}
        fam, lib = _codec(s)
        titre = t.get("title") or ""
        lang = (t.get("language") or "").lower()
        vfq = bool(_VFQ.search(titre)) and not re.search(r"\bVFF\b|\bVFI\b|truefrench", titre, re.I)
        res.append({"fam": fam, "lib": lib, "ch": _canaux(s.get("channels")), "lang": lang, "titre": titre, "vfq": vfq,
                    "var": "VFQ" if vfq else None})
    return res


# ---------------------------------------------------------------- langue
# Seul cas sûr : l'harmonisation retire les VFQ (media.py), elle ne retitre pas les pistes. Un nom « VF2 » ou « VFQ » sans plus
# aucune piste québécoise devient « VFF » (« VFI » si toutes les pistes françaises le disent). Les titres d'origine ne servent
# jamais à changer un VFF en VFI ou l'inverse (Rambo : pistes « VFi » d'origine, dont une EAC3 titrée « DTS-HD MA »).
_VAR_NOM = re.compile(r"(?<![A-Za-z0-9])(VF2|VFQ)(?![A-Za-z0-9])", re.I)
_VFQ = re.compile(r"\bVFQ\b|qu[ée]b[ée]c|(?i:canad)|\bCA\b", re.I)


def corriger_langue(stem, ps):
    ms = list(_VAR_NOM.finditer(stem))
    if not ms:
        return stem, ""
    if len(ms) > 1:
        return stem, "langue : plusieurs mentions dans le nom"
    fr = [p for p in ps if p["lang"] in ("fre", "fra", "fr")]
    if not fr or any(p["vfq"] for p in fr):
        return stem, ""                                 # une VFQ est toujours là : « VF2 » / « VFQ » reste juste
    voulu = "VFI" if all(re.search(r"\bVFI\b", p["titre"], re.I) for p in fr) else "VFF"
    m = ms[0]
    return stem[:m.start()] + voulu + stem[m.end():], f"langue {m.group(1)} → {voulu} (plus de piste québécoise)"


# ---------------------------------------------------------------- bloc audio
_B = r"(?<![A-Za-z0-9])"
_CODEC = (r"E-?AC-?3|AC-?3|DDP|DD\+|DD(?=[ ._-]?[0-9]\.[0-9])|TrueHD|THD|"
          r"DTS(?:[-_ .:]?(?:HD|X|ES))?(?:[-_ .]?(?:MA|HRA|HDRA|HD-HRA|RE))?|HDRA|AAC|FLAC|OPUS|LPCM|PCM")
_TOK = re.compile(r"(?:" + _B + r"(?P<c>" + _CODEC + r")(?![A-Za-z])|(?<![0-9])(?P<n>[1-7][ ._][01])(?![0-9])|"
                  + _B + r"(?P<a>Atmos|Hi-Res|MA)(?![A-Za-z]))", re.I)
_FAM = [(re.compile(r"^E-?AC-?3$|^DDP$|^DD\+$", re.I), "eac3"), (re.compile(r"^AC-?3$|^DD$", re.I), "ac3"),
        (re.compile(r"^TrueHD$|^THD$", re.I), "truehd"), (re.compile(r"^DTS|^HDRA$", re.I), "dts"),
        (re.compile(r"^AAC$", re.I), "aac"), (re.compile(r"^FLAC$", re.I), "flac"), (re.compile(r"^OPUS$", re.I), "opus"),
        (re.compile(r"PCM$", re.I), "pcm_s24le")]


def _fam(tok):
    return next((f for rx, f in _FAM if rx.search(tok)), None)


def blocs_audio(stem):
    """Suites de mots audio (codecs, canaux, Atmos) collées par des séparateurs ; seules celles qui contiennent un codec comptent."""
    blocs, cur = [], None
    for m in _TOK.finditer(stem):
        if cur and re.fullmatch(r"[ ._\-+]*", stem[cur["fin"]:m.start()]):
            cur["fin"] = m.end()
            cur["toks"].append(m)
        else:
            if cur:
                blocs.append(cur)
            cur = {"deb": m.start(), "fin": m.end(), "toks": [m]}
    if cur:
        blocs.append(cur)
    out = []
    for b in blocs:
        while b["toks"] and b["toks"][-1].group("a") and b["toks"][-1].group("a").upper() == "MA":  # « MA » final seul : pas de l'audio
            b["toks"].pop()
        if any(t.group("c") for t in b["toks"]):
            b["fin"] = b["toks"][-1].end()
            out.append(b)
    return out


def _fr(p):
    return p["lang"] in ("fre", "fra", "fr")


_COMM = re.compile(r"comment", re.I)
_LANGUE = re.compile(r"VO|VOST\w*|VOF|VF[FIQ2]?|ENG?|FR|TRUEFRENCH", re.I)   # mot de langue collé au bloc audio : écriture par langue


def _a_nommer(ps):
    """Pistes qui comptent pour le nom : les commentaires n'y figurent pas (26/12)."""
    return [p for p in ps if not _COMM.search(p["titre"])]


def bloc_voulu(ps, sep, vf_dabord=True):
    """Codecs du nom : la VF d'abord, puis la VO (demande de l'utilisateur, 04/12) ; un même codec/canaux n'est écrit qu'une fois."""
    ps = _a_nommer(ps)
    if vf_dabord:
        ps = [p for p in ps if _fr(p)] + [p for p in ps if not _fr(p)]
    vus, morceaux = set(), []
    for p in ps:
        k = (p["lib"], p["ch"])
        if k in vus:
            continue
        vus.add(k)
        morceaux.append(sep.join(x for x in (p["lib"].replace(" ", sep), p["ch"]) if x))
    return sep.join(morceaux)


def corriger_audio(stem, ps):
    if not _a_nommer(ps):
        return stem, "audio : aucune piste"
    bs = blocs_audio(stem)
    if not bs:
        return stem, ""                                 # pas de codec dans le nom : rien à corriger
    if len(bs) > 1:
        return stem, "audio : codecs éparpillés dans le nom (" + " | ".join(stem[b["deb"]:b["fin"]] for b in bs) + ")"
    b = bs[0]
    txt = stem[b["deb"]:b["fin"]]
    if re.match(r"[A-Za-z0-9]", stem[b["fin"]:b["fin"] + 1]):
        return stem, f"audio : bloc « {txt} » collé au mot suivant"
    voisins = re.findall(r"[A-Za-z0-9]+", stem[:b["deb"]])[-1:] + re.findall(r"[A-Za-z0-9]+", stem[b["fin"]:])[:1]
    if any(_LANGUE.fullmatch(w) for w in voisins):
        return stem, f"audio : bloc « {txt} » rangé par langue dans le nom"
    if b["toks"][0].group("n"):
        return stem, f"audio : canaux écrits avant le codec (« {txt} »), écriture par langue"
    seps = re.findall(r"[ _]|(?<![0-9])\.|\.(?![0-9])", txt)
    sep = max(set(seps), key=seps.count) if seps else (" " if stem.count(" ") >= stem.count(".") else ".")
    nouveau = bloc_voulu(ps, sep)
    gn, gv = _groupes_nom(b), _groupes_voulus(ps)
    if len(gn) == len(gv) and all(f1 == f2 and (c1 is None or c1 == c2) for (f1, c1), (f2, c2) in zip(gn, gv)):
        return stem, ""                                 # mêmes codecs, mêmes canaux, VF d'abord : l'écriture d'origine est gardée
    # 26/12 (demande de l'utilisateur) : le bloc suit les pistes réelles, celle en français d'abord, même s'il était
    # seulement incomplet (avant : on ne touchait qu'à un codec faux).
    return stem[:b["deb"]] + nouveau + stem[b["fin"]:], f"audio « {txt} » → « {nouveau} »"


def _groupes_nom(b):
    """Codecs du bloc du nom, dans l'ordre : [(famille, canaux ou None)] ; les canaux suivent leur codec."""
    gs = []
    for t in b["toks"]:
        if t.group("c"):
            gs.append([_fam(t.group("c")), None])
        elif t.group("n") and gs and gs[-1][1] is None:
            gs[-1][1] = re.sub(r"[ ._]", ".", t.group("n"))
    return [tuple(g) for g in gs]


def _groupes_voulus(ps):
    """Mêmes groupes que bloc_voulu() écrirait, en [(famille, canaux)]."""
    ps = _a_nommer(ps)
    ps = [p for p in ps if _fr(p)] + [p for p in ps if not _fr(p)]
    vus, gs = set(), []
    for p in ps:
        if (p["lib"], p["ch"]) not in vus:
            vus.add((p["lib"], p["ch"]))
            gs.append((p["fam"], p["ch"] or None))
    return gs


# ---------------------------------------------------------------- Dolby Vision / HDR10+
# 26/12 (demande de l'utilisateur) : une couche Dolby Vision fabriquée (depuis le HDR10+, hybride) doit se voir dans le nom.
_DV_NOM = re.compile(r"(?:(?<![A-Za-z0-9])|(?<=hybri))(?:DV\d*|DoVi|DOLBY[ ._-]?VISION)(?![A-Za-z])", re.I)
_HDR_NOM = re.compile(r"(?<![A-Za-z0-9])(?:HDR10Plus|HDR10\+|HDR10P|HDR10|HDR)(?![A-Za-z0-9+])", re.I)
_RESO = re.compile(r"(?<![A-Za-z0-9])(?:2160p|1080p|720p)(?![A-Za-z0-9])", re.I)


def corriger_video(stem, v):
    """v : type de la vidéo ({"dv": profil ou None, "hp": HDR10+}). Ajoute « DV » (et « HDR10Plus ») s'ils manquent au nom."""
    if not v or not v.get("dv") or _DV_NOM.search(stem):
        return stem, ""
    sep = " " if stem.count(" ") > stem.count(".") else "."
    hs = list(_HDR_NOM.finditer(stem))
    if len(hs) > 1:
        return stem, "vidéo : plusieurs mentions HDR dans le nom"
    if hs:
        m = hs[0]
        voulu = "DV" + sep + ("HDR10Plus" if v.get("hp") else m.group(0))
        return stem[:m.start()] + voulu + stem[m.end():], f"vidéo « {m.group(0)} » → « {voulu} »"
    rs = list(_RESO.finditer(stem))
    if len(rs) != 1:
        return stem, "vidéo : ni HDR ni définition dans le nom pour y placer « DV »"
    voulu = "DV" + sep + "HDR10Plus" + sep if v.get("hp") else "DV" + sep
    return stem[:rs[0].start()] + voulu + stem[rs[0].start():], f"vidéo : « {voulu.strip(sep)} » ajouté"


def nom_suivant_pistes(nom, ps, video=None):
    """Renvoie (nouveau nom, [ce qui a changé], [raisons de ne pas toucher]). video : type_video() du fichier, ou None."""
    stem, ext = (nom.rsplit(".", 1) + [""])[:2]
    faits, refus = [], []
    for f in (corriger_langue, corriger_audio, lambda s, _p: corriger_video(s, video)):
        stem2, msg = f(stem, ps)
        if stem2 != stem:
            faits.append(msg)
        elif msg:
            refus.append(msg)
        stem = stem2
    return stem + ("." + ext if ext else ""), faits, refus
