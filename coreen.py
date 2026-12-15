"""Sous-titres coréens externes (règles de l'utilisateur du 28 et du 29/11/2026).
Un sous-titre coréen posé à côté d'un film (même nom ; .srt, .ass/.ssa, ou MKV de sous-titres renommé) est intégré au MKV en une piste ASS,
jamais par défaut, après un contrôle de synchro contre une piste texte du film (recalé si besoin, laissé de côté si la mesure est douteuse) ;
le fichier externe est supprimé seulement après le remplacement du film, une fois la piste retrouvée dans le fichier livré."""
import bisect
import hashlib
import html
import shutil
import time
import json
import os
import re
import statistics
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

LANGS = {"kor", "ko"}
FONT = Path(__file__).resolve().parent / "fonts" / "NanumGothicBold.ttf"     # Trebuchet n'a pas les caractères coréens
FONT_NAME = "NanumGothic"
EXTS = (".srt", ".ass", ".ssa", ".smi")
MKV_MAGIC = b"\x1aE\xdf\xa3"


def lire(p):
    b = Path(p).read_bytes()
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", errors="replace")


def texte_srt(p):
    """Texte SRT d'un sous-titre externe : .srt lu tel quel ; .ass/.ssa ou conteneur Matroska renommé en .srt (The Odyssey, 29/11) converti par ffmpeg."""
    p = Path(p)
    with open(p, "rb") as f:
        tete = f.read(4)
    if tete != MKV_MAGIC and p.suffix.lower() == ".srt":
        return lire(p)
    if tete != MKV_MAGIC and (p.suffix.lower() == ".smi" or re.match(r"\s*<sami", lire(p)[:200], re.I)):
        return smi_srt(lire(p))
    with tempfile.TemporaryDirectory(dir="/var/tmp") as d:
        out = Path(d) / "x.srt"
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(p), "-map", "0:s:0", "-c:s", "srt", str(out)], capture_output=True)
        # ffmpeg recopie la police du style ASS en balises <font face=…> : elles imposeraient Trebuchet (carrés à la place du hangul)
        return styles_gardes(out.read_text(encoding="utf-8", errors="replace")) if r.returncode == 0 and out.exists() else ""


def styles_gardes(t):
    """Garde les couleurs, le gras, l'italique et le souligné (convertis en styles ASS par ffmpeg) ; retire le reste. Le nom de police
    est retiré (il imposerait une police sans hangul : des carrés) et la taille aussi (relative au lecteur, fausse en 384x288)."""
    out, pile = [], []
    for m in re.finditer(r"<(/?)([a-zA-Z]+)([^>]*)>|[^<]+|<", t):
        if not m.group(2):
            out.append(m.group(0))
            continue
        fin, nom, attrs = m.group(1), m.group(2).lower(), m.group(3)
        nom = {"strong": "b", "em": "i"}.get(nom, nom)
        if nom in ("b", "i", "u"):
            out.append(f"<{fin}{nom}>")
        elif nom == "font" and not fin:
            c = re.search(r"(?i)color\s*=\s*[\"']?(#?[\w]+)", attrs)
            pile.append(bool(c))
            if c:
                out.append(f'<font color="{c.group(1)}">')
        elif nom == "font" and fin:
            if pile and pile.pop():
                out.append("</font>")
    return "".join(out)


def _ts(ms):
    h, r = divmod(int(ms), 3600000)
    m, r = divmod(r, 60000)
    return f"{h:02}:{m:02}:{r // 1000:02},{r % 1000:03}"


def smi_srt(txt):
    """SAMI (.smi, le format le plus courant sur les sites coréens) → texte SRT. Un fichier peut contenir plusieurs langues (classes
    KRCC, ENCC…) : on garde la classe la plus coréenne. Une réplique dure jusqu'au <SYNC> suivant (souvent un &nbsp; qui l'efface)."""
    morceaux = re.split(r"(?i)<sync\s+start\s*=\s*[\"']?(\d+)[^>]*>", txt)
    par = {}
    for t, c in zip(morceaux[1::2], morceaux[2::2]):
        c = re.split(r"(?i)</body>", c)[0]
        ps = re.findall(r"(?is)<p\b([^>]*)>(.*?)(?=<p\b|$)", c) or [("", c)]
        for attrs, corps in ps:
            m = re.search(r"(?i)class\s*=\s*[\"']?([\w-]+)", attrs)
            corps = re.sub(r"(?i)<br\s*/?>", "\n", corps)
            corps = styles_gardes(corps)
            corps = re.sub(r"&(?!#?\w+;)", "&amp;", corps)      # html.unescape ne doit pas toucher aux balises gardées
            corps = html.unescape(corps).replace("\xa0", " ")
            lignes = [x.strip() for x in corps.splitlines() if x.strip()]
            par.setdefault((m.group(1) if m else "").upper(), []).append((int(t), "\n".join(lignes)))
    if not par:
        return ""
    def hangul(v):
        return sum(1 for _, x in v for ch in x if "가" <= ch <= "힣")
    cl = max(par.values(), key=hangul)
    cl.sort(key=lambda e: e[0])
    out = []
    for k, (t, x) in enumerate(cl):
        if not x:
            continue
        fin = next((u for u, _ in cl[k + 1:] if u > t), t + 4000)
        out.append(f"{len(out) + 1}\n{_ts(t)} --> {_ts(fin)}\n{x}")
    return "\n\n".join(out) + "\n"


CACHE = Path(__file__).resolve().parent / "data" / "ko" / "cache"


def _dossier_cache(film):
    st = os.stat(film)
    return CACHE / hashlib.sha1(f"{film}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]


def cache_en_passant(film):
    """Pour un traitement qui lit déjà tout le MKV avec mkvextract (contrôle Dolby Vision) : arguments « id:fichier » à ajouter pour
    extraire au passage les sous-titres texte dans le cache, et la fonction à appeler une fois la lecture réussie. Le module Coréen
    n'aura alors plus besoin de relire le film (02/12). ([], None) si tout est déjà en cache ou s'il n'y a rien à prendre."""
    try:
        r = subprocess.run(["mkvmerge", "-J", str(film)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
        subs = [t for t in json.loads(r.stdout)["tracks"] if t["type"] == "subtitles" and t["codec"].startswith(("SubRip", "SubStation"))]
        d = _dossier_cache(film)
    except (OSError, ValueError, KeyError):
        return [], None
    manque = [t for t in subs if not (d / f"{t['id']}.srt").exists()]
    if not manque:
        return [], None
    tmp = Path(tempfile.mkdtemp(dir="/var/tmp", prefix="kopassant"))
    args = [f"{t['id']}:{tmp}/{t['id']}.{'srt' if t['codec'].startswith('SubRip') else 'ass'}" for t in manque]

    def fin(ok=True):
        try:
            if ok:
                d.mkdir(parents=True, exist_ok=True)
                for f in tmp.iterdir():
                    if f.suffix == ".srt":
                        shutil.move(str(f), str(d / f.name))
                    else:   # ASS : en texte SRT comme pistes_texte (ffmpeg, fichier local de quelques centaines de Ko)
                        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(f), "-c:s", "srt", str(d / (f.stem + ".srt"))],
                                       capture_output=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return args, fin


def pistes_texte(film, pistes):
    """{id: texte SRT} des pistes de sous-titres demandées (pistes = [(id mkvmerge, rang parmi les sous-titres)]). Lues en une seule
    fois puis gardées dans data/ko/cache (clé : chemin, taille, date) : un même film n'est relu que s'il a changé. Les sous-titres
    sont éparpillés dans tout le MKV : sans ça, chaque candidat et le contrôle du remux relisaient 30 à 60 Go (02/12)."""
    d = _dossier_cache(film)
    manque = [(i, k) for i, k in pistes if not (d / f"{i}.srt").exists()]
    if manque:
        tmp = Path(tempfile.mkdtemp(dir="/var/tmp", prefix="kocache"))
        try:
            cmd = ["nice", "-n", "19", "ionice", "-c3", "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(film)]
            for i, k in manque:
                cmd += ["-map", f"0:s:{k}", "-c:s", "srt", str(tmp / f"{i}.srt")]
            rc = subprocess.run(cmd, capture_output=True, text=True)
            if rc.returncode != 0:
                raise RuntimeError("lecture des sous-titres du film impossible : " + rc.stderr.strip()[-200:])
            d.mkdir(parents=True, exist_ok=True)
            for f in tmp.glob("*.srt"):
                shutil.move(str(f), str(d / f.name))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:   # ménage : textes de plus de 30 jours (quelques centaines de Ko par film)
            for x in CACHE.iterdir():
                if time.time() - x.stat().st_mtime > 30 * 86400:
                    shutil.rmtree(x, ignore_errors=True)
        except OSError:
            pass
    return {i: (d / f"{i}.srt").read_text(encoding="utf-8", errors="replace") for i, _ in pistes if (d / f"{i}.srt").exists()}


def est_coreen(texte):
    texte = re.sub(r"<[^>]*>|\{[^}]*\}", "", texte)            # balises <i>, <font …>, {\an8}… : pas des lettres du texte
    lettres = sum(1 for c in texte if c.isalpha())
    hangul = sum(1 for c in texte if "가" <= c <= "힣" or "ᄀ" <= c <= "ᇿ" or "㄰" <= c <= "㆏")
    return texte.count("-->") >= 10 and lettres > 0 and hangul / lettres >= 0.5


def srt_coreen(video):
    """Le sous-titre coréen à côté de la vidéo (« Film.srt », « Film.kor.srt », « Film.kor.ass »…), ou None."""
    v = Path(video)
    try:
        racines = {v.stem, v.stem[:-len("-MouFlo")] if v.stem.endswith("-MouFlo") else v.stem}   # après le renommage « -MouFlo », le .srt garde l'ancien nom
        cands = sorted(p for p in v.parent.iterdir() if p.suffix.lower() in EXTS and any(p.name.startswith(r) for r in racines))
    except OSError:
        return None
    for p in cands:
        try:
            if est_coreen(texte_srt(p)):
                return p
        except OSError:
            continue
    return None


def repliques(p):
    return lignes_ass(lire(p)) if est_ass(p) else texte_srt(p).count("-->")


# ---------- ASS d'origine gardé (02/12, demande de l'utilisateur, à la manière de Mouflanimexer) ----------
def est_ass(p):
    """Vrai pour un fichier .ass/.ssa texte (pas un MKV renommé) : on garde alors le fichier d'origine pour la piste finale."""
    p = Path(p)
    try:
        with open(p, "rb") as f:
            if f.read(4) == MKV_MAGIC:
                return False
    except OSError:
        return False
    return p.suffix.lower() in (".ass", ".ssa") and "[events]" in lire(p).lower()


def lignes_ass(txt):
    return sum(1 for l in txt.splitlines() if l.startswith("Dialogue:"))


CHAMPS_V4P = ["name", "fontname", "fontsize", "primarycolour", "secondarycolour", "outlinecolour", "backcolour", "bold", "italic",
              "underline", "strikeout", "scalex", "scaley", "spacing", "angle", "borderstyle", "outline", "shadow", "alignment",
              "marginl", "marginr", "marginv", "encoding"]
NOMS_REPLIQUES = ("default", "dialogue", "dialog", "main", "italique", "italic", "tirets")
TA = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[.,](\d{1,3})")


def _n(x):
    t = f"{x:.2f}".rstrip("0").rstrip(".")
    return t if t not in ("", "-0") else "0"


def ass_maison(txt, style, v=1.0, d=0.0, morceaux=None, hauteur_video=1080):
    """L'ASS d'origine avec tout le travail de l'auteur (positions, panneaux, chansons, couleurs, effets, mouvements, changements de
    style en cours de ligne) ; seuls les styles des répliques ordinaires (Default, Dialogue, Italique… ou le plus utilisé) prennent le
    style maison (style : ligne « Style: » de media.py, définie sur une feuille 384x288), converti à l'échelle de la feuille du fichier
    au lieu de recalculer ses positions. La police devient NanumGothic partout (sinon des carrés à la place du hangul). Horaires
    recalés si besoin (t -> t * v + d, par morceaux)."""
    lignes = txt.lstrip("\ufeff").splitlines()
    px = py = None
    sbs = ""
    sec = ""
    for l in lignes:
        st = l.strip()
        if st.startswith("["):
            sec = st.lower()
        elif sec == "[script info]":
            k, _, val = st.partition(":")
            k = k.strip().lower()
            try:
                if k == "playresx":
                    px = int(float(val)) or None
                elif k == "playresy":
                    py = int(float(val)) or None
            except ValueError:
                pass
            if k == "scaledborderandshadow":
                sbs = val.strip().lower()
    if not px and not py:          # mêmes règles que libass (ce que le lecteur affiche réellement)
        px, py = 384, 288
    elif not py:
        py = 1024 if px == 1280 else round(px * 3 / 4)
    elif not px:
        px = 1280 if py == 1024 else round(py * 4 / 3)
    ky, kx = py / 288, px / 384
    maison = dict(zip(CHAMPS_V4P, style.split(":", 1)[1].strip().split(",")))
    # le style le plus utilisé par les lignes de texte (pas les dessins) = les répliques
    compte = Counter()
    fmt_ev = None
    sec = ""
    for l in lignes:
        st = l.strip()
        if st.startswith("["):
            sec, fmt_ev = st.lower(), None
        elif sec == "[events]" and st.lower().startswith("format:"):
            fmt_ev = [f.strip().lower() for f in st.split(":", 1)[1].split(",")]
        elif sec == "[events]" and fmt_ev and l.startswith("Dialogue:"):
            row = dict(zip(fmt_ev, l.split(":", 1)[1].split(",", len(fmt_ev) - 1)))
            if not re.search(r"\\p[1-9]", row.get("text", "")):
                compte[row.get("style", "").strip()] += 1
    principal = compte.most_common(1)[0][0] if compte else ""
    pas_echelle = sbs != "yes"     # contours d'origine en pixels de l'écran : convertis, car on passe en « yes »
    out, sec, fmt_st, fmt_ev, vu = [], "", None, None, set()
    for l in lignes:
        st = l.strip()
        if st.startswith("["):
            if sec == "[script info]":
                ajout = [x for k, x in (("playresx", f"PlayResX: {px}"), ("playresy", f"PlayResY: {py}"),
                                        ("scaledborderandshadow", "ScaledBorderAndShadow: yes")) if k not in vu]
                vide = 0
                while out and not out[-1].strip():
                    out.pop()
                    vide += 1
                out += ajout + [""] * vide
            sec, fmt_st, fmt_ev = st.lower(), None, None
            if sec == "[fonts]":       # polices jointes au fichier : plus utilisées (NanumGothic partout)
                continue
            out.append(l)
            continue
        if sec == "[fonts]":
            continue
        if sec == "[script info]":
            k = st.split(":", 1)[0].strip().lower()
            if k in ("playresx", "playresy", "scaledborderandshadow"):
                vu.add(k)
                l = {"playresx": f"PlayResX: {px}", "playresy": f"PlayResY: {py}", "scaledborderandshadow": "ScaledBorderAndShadow: yes"}[k]
        elif sec in ("[v4+ styles]", "[v4 styles]"):
            if st.lower().startswith("format:"):
                fmt_st = [f.strip().lower() for f in st.split(":", 1)[1].split(",")]
            elif fmt_st and l.startswith("Style:"):
                val = [x.strip() for x in l.split(":", 1)[1].split(",", len(fmt_st) - 1)]
                if len(val) == len(fmt_st):
                    r = dict(zip(fmt_st, val))
                    nom = r.get("name", "")
                    replique = nom == principal or any(m in nom.lower() for m in NOMS_REPLIQUES)
                    if replique:
                        ital = r.get("italic", "0") not in ("0", "") or "ital" in nom.lower()
                        for k in fmt_st:
                            if k in maison and k != "name":
                                r[k] = maison[k]
                        r["fontsize"] = _n(float(maison["fontsize"]) * ky)
                        r["outline"] = _n(float(maison["outline"]) * ky)
                        r["shadow"] = _n(float(maison["shadow"]) * ky)
                        r["marginl"], r["marginr"] = _n(float(maison["marginl"]) * kx), _n(float(maison["marginr"]) * kx)
                        r["marginv"] = _n(float(maison["marginv"]) * ky)
                        if "italic" in r:
                            r["italic"] = "-1" if ital else "0"
                    elif pas_echelle:
                        for k in ("outline", "shadow"):
                            try:
                                r[k] = _n(float(r[k]) * py / hauteur_video)
                            except (KeyError, ValueError):
                                pass
                    r["fontname"] = FONT_NAME
                    l = "Style: " + ",".join(r[k] for k in fmt_st)
        elif sec == "[events]":
            if st.lower().startswith("format:"):
                fmt_ev = [f.strip().lower() for f in st.split(":", 1)[1].split(",")]
            elif fmt_ev and l.startswith(("Dialogue:", "Comment:")):
                tete, corps = l.split(":", 1)
                val = corps.split(",", len(fmt_ev) - 1)
                if len(val) == len(fmt_ev):
                    r = dict(zip(fmt_ev, val))
                    if v != 1.0 or d or morceaux:
                        for k in ("start", "end"):
                            m = TA.search(r.get(k, ""))
                            if m:
                                t0 = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")) / 1000
                                dd = _decalage(morceaux, t0) if morceaux else d
                                cs = max(0, round((t0 * v + dd) * 100))
                                r[k] = (" " if r[k].startswith(" ") else "") + f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"
                    r["text"] = re.sub(r"\\fn[^\\}]*", "", r.get("text", ""))     # police imposée en ligne : NanumGothic à la place
                    l = tete + ":" + ",".join(r[k] for k in fmt_ev)
        out.append(l)
    return "\n".join(out) + "\n"


# ---------- contrôle de synchro (règle du 29/11) ----------
T = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")
VITESSES = {"identique": 1.0, "23,976 -> 24": 1001 / 1000, "24 -> 23,976": 1000 / 1001, "25 -> 24": 25 / 24, "24 -> 25": 24 / 25,
            "25 -> 23,976": 25 * 1.001 / 24, "23,976 -> 25": 24 / (25 * 1.001)}


def _sec(m):
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")[:3]) / 1000


def debuts(txt):
    return sorted(_sec(T.search(l)) for l in txt.splitlines() if "-->" in l and T.search(l))


def _decalage(morceaux, x):
    """morceaux = [(début en secondes dans le coréen d'origine, décalage)], triés : décalage du morceau qui contient x."""
    d = morceaux[0][1]
    for debut, dd in morceaux:
        if x >= debut:
            d = dd
    return d


def _ecarts(ref, cib, v, d, fen=1.0, morceaux=None):
    """Pour chaque réplique cible (corrigée), écart signé avec le début de référence le plus proche (dans la fenêtre)."""
    out = []
    for x in cib:
        y = x * v + (_decalage(morceaux, x) if morceaux else d)
        i = bisect.bisect_left(ref, y - fen)
        c = [r - y for r in ref[i:i + 8] if abs(r - y) <= fen]
        out.append(min(c, key=abs) if c else None)
    return out


def _fiabilite(e, n):
    """(pile, pire tranche, étendue des décalages médians par tranche) d'une liste d'écarts."""
    tr, piles = [], []
    for i in range(10):
        tranche = e[i * len(e) // 10:(i + 1) * len(e) // 10]
        part = [x for x in tranche if x is not None and abs(x) <= 0.5]
        piles.append(sum(1 for x in tranche if x is not None and abs(x) <= 0.3) / max(1, len(tranche)))
        if len(part) >= 10:
            tr.append(statistics.median(part))
    pile = sum(1 for x in e if x is not None and abs(x) <= 0.3) / max(1, n)
    return pile, min(piles), ((max(tr) - min(tr)) if tr else 9.0)


def _morceaux(ref, cib, v):
    """Coréen tiré d'une version du film où une scène est plus longue ou plus courte : un décalage par morceau.
    Décalage dominant par fenêtres de 40 répliques, morceaux d'au moins 30 répliques, 4 au plus ; coupure au plus grand silence du coréen
    entre la dernière réplique calée sur l'ancien décalage et la première calée sur le nouveau. [] si rien de net."""
    W, vus = 40, []
    for s in range(0, len(cib) - W + 1, 20):
        c = Counter()
        for x in cib[s:s + W]:
            y = x * v
            for j in range(bisect.bisect_left(ref, y - 300), bisect.bisect_right(ref, y + 300)):
                c[round((ref[j] - y) / 0.08)] += 1
        k = max(c, key=lambda k: c[k - 1] + c[k] + c[k + 1]) if c else 0
        if c and c[k - 1] + c[k] + c[k + 1] >= W // 2:
            d = k * 0.08
            if not vus or abs(vus[-1] - d) > 0.3:
                vus.append(d)
    if not 2 <= len(vus) <= 4:
        return []
    # chaque réplique : le décalage (parmi ceux trouvés) qui la cale à 0,3 s près
    lab = []
    for x in cib:
        ok = [i for i, d in enumerate(vus) if (e := _ecarts(ref, [x], v, d, 0.3)[0]) is not None]
        lab.append(ok[0] if len(ok) == 1 else None)
    cal = [(i, l) for i, l in enumerate(lab) if l is not None]
    morceaux, prec = [], None
    for i, l in cal:
        if prec is None:
            morceaux.append([0.0, l, i])
        elif l != prec[1]:
            gaps = [(cib[j + 1] - cib[j], j + 1) for j in range(prec[0], i)]
            morceaux.append([cib[max(gaps)[1]], l, i])
        prec = (i, l)
    # on fusionne les morceaux trop courts (moins de 30 répliques calées) : du bruit, pas une coupe
    compte = Counter()
    for debut_i, (a, b) in enumerate(zip(morceaux, morceaux[1:] + [[9e9, None, len(cib)]])):
        compte[debut_i] = sum(1 for i, l in cal if a[0] <= cib[i] < b[0] and l == a[1])
    morceaux = [m for k, m in enumerate(morceaux) if compte[k] >= 30]
    nets = []
    for m in morceaux:
        if not nets or nets[-1][1] != m[1]:
            nets.append(m)
    if len(nets) < 2:
        return []
    out = []
    for k, m in enumerate(nets):            # affinage : décalage médian des répliques calées du morceau
        fin = nets[k + 1][0] if k + 1 < len(nets) else 9e9
        e = [x for x in _ecarts(ref, [c for c in cib if m[0] <= c < fin], v, vus[m[1]], 0.5) if x is not None]
        out.append((0.0 if k == 0 else m[0], round(vus[m[1]] + (statistics.median(e) if e else 0), 3)))
    return out


def mesurer_synchro(ref_txt, ko_txt, ref_debuts=None):
    """Meilleure correction (vitesse, décalage) du coréen pour coller à la référence, et sa fiabilité :
    pile = part des répliques à 0,3 s ou moins d'un début de référence après correction ; ecart = étendue des décalages médians sur 10 tranches."""
    ref, cib = (sorted(ref_debuts) if ref_debuts is not None else debuts(ref_txt)), debuts(ko_txt)
    if len(ref) < 50 or len(cib) < 50:
        return {"verdict": "DOUTEUX", "phrase": f"trop peu de répliques pour mesurer ({len(ref)} / {len(cib)})"}
    res = []
    for nom, v in VITESSES.items():
        c = Counter()
        for x in cib:
            y = x * v
            for j in range(bisect.bisect_left(ref, y - 120), bisect.bisect_right(ref, y + 120)):
                c[round((ref[j] - y) / 0.04)] += 1
        k = max(c, key=lambda k: c[k - 1] + c[k] + c[k + 1])
        res.append((c[k - 1] + c[k] + c[k + 1], nom, v, k * 0.04))
    _, nom, v, d = max(res)
    e = [x for x in _ecarts(ref, cib, v, d, 0.5) if x is not None]
    d += statistics.median(e) if e else 0                     # affinage : décalage médian réplique par réplique
    pile, pire, ecart = _fiabilite(_ecarts(ref, cib, v, d, 1.0), len(cib))
    # une tranche qui décroche = coréen d'une autre version du film (Resident Evil 2026 : bon jusqu'à 48 min, 24,7 s de plus après)
    m = {"vitesse": nom, "v": v, "d": round(d, 3), "pile": round(pile, 3), "ecart": round(ecart, 3), "pire_tranche": round(pire, 3), "morceaux": None}
    if pile < 0.7 or pire < 0.5 or ecart > 0.3:
        mx = _morceaux(ref, cib, v)
        if mx:
            p2, pi2, ec2 = _fiabilite(_ecarts(ref, cib, v, 0, 1.0, mx), len(cib))
            if p2 >= 0.7 and pi2 >= 0.5 and ec2 <= 0.3:
                txt = ", ".join(f"{d2:+.2f} s dès {deb / 60:.1f} min" for deb, d2 in mx)
                m.update(verdict="RECALE", morceaux=mx, pile=round(p2, 3), pire_tranche=round(pi2, 3), ecart=round(ec2, 3),
                         phrase=f"recalé par morceaux (scène de longueur différente) : vitesse {nom}, {txt} ({p2 * 100:.0f} % pile, pire tranche {pi2 * 100:.0f} %)")
                return m
        m.update(verdict="DOUTEUX", phrase=f"synchro douteuse (vitesse {nom}, décalage {d:+.2f} s, {pile * 100:.0f} % pile, "
                                           f"pire tranche {pire * 100:.0f} %, tranches à {ecart:.2f} s d'écart)")
    elif v != 1.0 or abs(d) >= 0.1:
        m.update(verdict="RECALE", phrase=f"recalé : vitesse {nom}, décalage {d:+.2f} s ({pile * 100:.0f} % pile après correction)")
    else:
        m.update(verdict="OK", phrase=f"synchro bonne (décalage {d:+.2f} s, {pile * 100:.0f} % pile)")
    return m


def recaler(txt, v, d, morceaux=None):
    """Applique t -> t * v + d à tous les horaires d'un texte SRT (jamais sous zéro) ; avec morceaux, le décalage du morceau où commence la réplique."""
    out = []
    for l in txt.splitlines():
        if "-->" in l and T.search(l):
            dd = _decalage(morceaux, _sec(T.search(l))) if morceaux else d

            def f(m):
                ms = max(0, round((_sec(m) * v + dd) * 1000))
                return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
            l = T.sub(f, l)
        out.append(l)
    return "\n".join(out) + "\n"


import math

V4_FORMAT = ["name", "fontname", "fontsize", "primarycolour", "secondarycolour", "outlinecolour", "backcolour", "bold", "italic",
             "underline", "strikeout", "scalex", "scaley", "spacing", "angle", "borderstyle", "outline", "shadow", "alignment",
             "marginl", "marginr", "marginv", "encoding"]
_AN = re.compile(r"\\an([1-9])")
_POS = re.compile(r"\\(?:pos|move)\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)")
_FS = re.compile(r"\\fs([\d.]+)")


def _cs(t):
    """Temps ASS h:mm:ss.cc en centièmes."""
    try:
        h, m, s = t.strip().split(":")
        return round((int(h) * 3600 + int(m) * 60 + float(s)) * 100)
    except ValueError:
        return None


def _champs(l, fmt):
    return dict(zip(fmt, l.split(":", 1)[1].lstrip().split(",", len(fmt) - 1)))


def _evenements_ass(txt):
    """[(début, fin, texte)] des lignes Dialogue d'un ASS, balises retirées (retours à la ligne gardés)."""
    sec, fmt, out = "", None, []
    for l in txt.splitlines():
        s = l.strip()
        if s.startswith("["):
            sec = s.lower()
            continue
        if sec != "[events]":
            continue
        if s.startswith("Format:"):
            fmt = [x.strip().lower() for x in s[7:].split(",")]
        elif s.startswith("Dialogue:") and fmt:
            d = _champs(s, fmt)
            t = re.sub(r"\{[^}]*\}", "", d.get("text", "")).strip()
            if t.replace("\\N", "").replace("\\n", "").strip():
                out.append((d.get("start", "").strip(), d.get("end", "").strip(), t))
    return out


def _bas_du_haut(d, styles, ry, rx=384):
    """Ligne coréenne placée dans la moitié haute de l'écran : ordonnée de son bord bas (sinon None)."""
    st = styles.get(d.get("style", "").strip().lstrip("*"), styles.get("Default", {}))
    texte = d.get("text", "")
    m = _AN.search(texte)
    an = int(m.group(1)) if m else int(st.get("alignment", 2) or 2)
    m = _FS.search(texte)
    fs = float(m.group(1)) if m else float(st.get("fontsize", 18) or 18)
    larg = max(1.0, rx - float(st.get("marginl", 20) or 20) - float(st.get("marginr", 20) or 20))
    nl = sum(max(1, math.ceil(sum(fs if ord(c) > 0x1100 else fs * 0.55 for c in seg) / larg))   # retour à la ligne automatique
             for seg in re.sub(r"\{[^}]*\}", "", texte).split("\\N"))
    h = nl * fs * 1.25
    p = _POS.search(texte)
    if p:
        y = float(p.group(2))
        haut, bas = {7: (y, y + h), 8: (y, y + h), 9: (y, y + h), 4: (y - h / 2, y + h / 2), 5: (y - h / 2, y + h / 2),
                     6: (y - h / 2, y + h / 2)}.get(an, (y - h, y))
        return bas if haut < ry / 2 else None
    if an in (7, 8, 9):
        try:
            mv = int(d.get("marginv", "0") or 0) or int(st.get("marginv", 0) or 0)
        except ValueError:
            mv = int(st.get("marginv", 0) or 0)
        return mv + h
    return None


def sans_doublons(srt):
    """Retire les répliques en double exact (mêmes horaires, même texte) : ffmpeg n'en garde qu'une en ASS, et le contrôle
    « répliques SRT / lignes ASS » refusait le remux (Y a-t-il un flic pour sauver la reine : 18 doubles). Renvoie (srt, retirées)."""
    vus, out, n = set(), [], 0
    for b in re.split(r"\n\s*\n", srt.strip()):
        l = b.strip().split("\n")
        i = next((k for k, x in enumerate(l) if "-->" in x), None)
        if i is None:
            out.append(b)
            continue
        cle = (l[i].strip(), "\n".join(x.strip() for x in l[i + 1:]).strip())
        if cle in vus:
            n += 1
            continue
        vus.add(cle)
        out.append(b.strip())
    return "\n\n".join(out) + "\n", n


def couper_fin(ass_txt, duree):
    """Répliques d'un ASS qui dépassent la fin du film (crédit du traducteur de 40 s posé sur la dernière image) : la fin est
    ramenée à la fin du film, celles qui commencent après sont retirées ; sinon mkvmerge allonge le fichier et le contrôle de
    durée refuse le remux. Renvoie (texte, raccourcies, retirées)."""
    lim = int(duree * 100) - 5      # centièmes, un peu avant la dernière image
    t = lambda x: (lambda h, m, r: (int(h) * 3600 + int(m) * 60) * 100 + round(float(r) * 100))(*x.split(":"))
    s = lambda c: f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"
    out, n_c, n_r = [], 0, 0
    for l in ass_txt.split("\n"):
        if l.startswith("Dialogue:"):
            p = l.split(",", 9)
            try:
                d, f = t(p[1]), t(p[2])
            except (ValueError, IndexError):
                out.append(l)
                continue
            if d >= lim - 50:       # commence dans la dernière demi-seconde ou après : rien à voir
                n_r += 1
                continue
            if f > lim:
                p[2] = s(lim)
                l = ",".join(p)
                n_c += 1
        out.append(l)
    return "\n".join(out), n_c, n_r


def ajouter_force_fr(ko_txt, force_txt, style):
    """Ajoute à une piste coréenne ASS les forcés français, en haut de l'écran, au style maison (règle du 07/12 : un spectateur regarde
    en coréen, les passages non doublés de la VF restent traduits pour l'utilisateur). Si une ligne coréenne occupe déjà le haut
    au même moment, le forcé passe juste en dessous. Renvoie (texte, lignes ajoutées)."""
    ev = _evenements_ass(force_txt)
    if not ev or "Style: ForceFR," in ko_txt:
        return ko_txt, 0
    lignes = ko_txt.splitlines()
    ry = next((l.split(":", 1)[1].strip() for l in lignes if l.startswith("PlayResY:")), "288")
    ry = int(ry) if ry.isdigit() and int(ry) > 0 else 288
    rx = next((l.split(":", 1)[1].strip() for l in lignes if l.startswith("PlayResX:")), "")
    rx = int(rx) if rx.isdigit() and int(rx) > 0 else round(ry * 4 / 3)
    k = ry / 288
    st = dict(zip(V4_FORMAT, style.split(":", 1)[1].strip().split(",")))
    st.update(name="ForceFR", alignment="8")
    for c in ("fontsize", "outline", "shadow"):
        st[c] = f"{float(st[c]) * k:g}"
    for c in ("marginl", "marginr", "marginv"):
        st[c] = str(round(int(st[c]) * k))
    sec, out, fmt_st, fmt_ev, mis = "", [], None, None, False
    styles, hauts = {}, []
    for l in lignes:
        s = l.strip()
        if s.startswith("["):
            if sec in ("[v4+ styles]", "[v4 styles]") and fmt_st and not mis:
                if sec == "[v4 styles]":
                    st["alignment"] = "6"   # SSA : 6 = en haut au centre
                out.append("Style: " + ",".join(st.get(f, "0") for f in fmt_st))
                mis = True
            sec = s.lower()
        elif s.startswith("Format:") and sec in ("[v4+ styles]", "[v4 styles]"):
            fmt_st = [x.strip().lower() for x in s[7:].split(",")]
        elif s.startswith("Style:") and fmt_st:
            d = _champs(s, fmt_st)
            if sec == "[v4 styles]":   # SSA : 5, 6, 7 = en haut
                d["alignment"] = {5: 7, 6: 8, 7: 9}.get(int(d.get("alignment", 2) or 2), 2)
            styles[d.get("name", "").strip()] = d
        elif s.startswith("Format:") and sec == "[events]":
            fmt_ev = [x.strip().lower() for x in s[7:].split(",")]
        elif s.startswith("Dialogue:") and fmt_ev:
            d = _champs(s, fmt_ev)
            b = _bas_du_haut(d, styles, ry, rx)
            a, z = _cs(d.get("start", "")), _cs(d.get("end", ""))
            if b is not None and a is not None and z is not None:
                hauts.append((a, z, b))
        out.append(l)
    if not mis or not fmt_ev:
        return ko_txt, 0
    base = int(st["marginv"])
    for a, b, t in ev:
        a_cs, b_cs = _cs(a), _cs(b)
        bas = max((h for x, y, h in hauts if a_cs is not None and b_cs is not None and x < b_cs and a_cs < y), default=None)
        mv = "0" if bas is None or bas + 2 * k < base else str(min(round(bas + 2 * k), ry // 2))   # sous la ligne coréenne du haut
        v = {"layer": "0", "start": a, "end": b, "style": "ForceFR", "name": "", "marginl": "0", "marginr": "0",
             "marginv": mv, "effect": "", "text": t}
        out.append("Dialogue: " + ",".join(v.get(f, "") for f in fmt_ev))
    return "\n".join(out) + "\n", len(ev)



def pistes_coreennes(mkv):
    """Pistes de sous-titres coréennes d'un MKV : [(codec, nombre d'entrées)]."""
    r = subprocess.run(["mkvmerge", "-J", str(mkv)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    try:
        tr = json.loads(r.stdout)["tracks"]
    except (ValueError, KeyError):
        return []
    return [(t["codec"], int(t["properties"].get("tag_number_of_frames") or 0)) for t in tr
            if t["type"] == "subtitles" and (t["properties"].get("language") in LANGS or (t["properties"].get("language_ietf") or "").startswith("ko"))]


def marge_forces(mkv):
    """09/12 : répliques que la fusion « Coréen + forcés FR » a pu ajouter : lignes de la piste française forcée ou par
    défaut (c'est d'elles que media.py tire les forcés). Remplace une marge fixe de 400, trop juste pour La bataille de
    Gaulle - J'écris ton nom (446 forcés : intégré mais déclaré en erreur). 400 reste le minimum."""
    r = subprocess.run(["mkvmerge", "-J", str(mkv)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    try:
        tr = json.loads(r.stdout)["tracks"]
    except (ValueError, KeyError):
        return 400
    return max([400] + [int(t["properties"].get("tag_number_of_frames") or 0) for t in tr if t["type"] == "subtitles"
                        and t["properties"].get("language") in ("fre", "fra", "fr")
                        and (t["properties"].get("forced_track") or t["properties"].get("default_track"))])


def ranger_apres_remplacement(orig, livre):
    """Après le remplacement d'un film : si le sous-titre coréen externe est bien dans le fichier livré (piste au même nombre de répliques), on le supprime.
    Renvoie une phrase pour le journal, ou ""."""
    s = srt_coreen(orig)
    if not s:
        return ""
    n = repliques(s)
    # depuis le 29/11 seule l'ASS est intégrée ; une piste SRT (passages d'avant) compte aussi
    ok = [x for x in pistes_coreennes(livre) if x[0].startswith(("SubRip", "SubStation")) and -max(2, n * 0.02) <= x[1] - n <= max(2, n * 0.02) + marge_forces(livre)]   # + forcés FR (07/12, 09/12)
    if not ok:
        return f"sous-titres coréens externes gardés : pas retrouvés dans le fichier livré ({s.name})"
    os.unlink(s)
    for r in _racines(orig):   # remplacement demandé par le module « Coréen » : fait, le drapeau part aussi
        Path(orig).with_name(r + DRAPEAU).unlink(missing_ok=True)
        Path(orig).with_name(r + FORCE).unlink(missing_ok=True)
        Path(orig).with_name(r + TEL_QUEL).unlink(missing_ok=True)
    return f"sous-titres coréens intégrés ({ok[0][0].split('/')[0]}, {n} répliques), fichier externe supprimé : {s.name}"
# ---------- module « Coréen » de la page (02/12) : un sous-titre déposé est analysé avant toute intégration ----------
EN, FR = {"eng", "en"}, {"fre", "fra", "fr"}
SDH_RX = re.compile(r"(?i:\bSDH\b|malentend|sourds|hearing|\bcc\b)|\bHI\b")   # même motif que media.py
DRAPEAU = ".kor-remplacer"   # posé à côté du film par le module : les anciennes pistes coréennes sont remplacées au prochain remux
def references(tracks):
    """Pistes texte du film qui servent à mesurer la synchro d'un coréen, la meilleure d'abord : anglais complet, puis français,
    puis le reste ; jamais un forcé ni un coréen. Même choix pour l'analyse de la page et pour l'intégration (media.py)."""
    lang = lambda t: t["properties"].get("language", "und")
    nom = lambda t: t["properties"].get("track_name") or ""
    force = lambda t: bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", nom(t), re.I))
    sdh = lambda t: not force(t) and bool(SDH_RX.search(nom(t)))
    refs = [t for t in tracks if t["type"] == "subtitles" and t["codec"].startswith(("SubRip", "SubStation")) and not force(t)
            and lang(t) not in LANGS]
    refs.sort(key=lambda t: (lang(t) not in EN, sdh(t), lang(t) not in FR, -int(t["properties"].get("tag_number_of_frames") or 0)))
    return refs
def _racines(video):
    v = Path(video)
    return {v.stem, re.sub(r"-MouFlo(?=\]?$)", "", v.stem)}
def drapeau(video):
    """Chemin du drapeau « remplacer les pistes coréennes » d'un film (le nom sans « -MouFlo »)."""
    v = Path(video)
    return v.with_name(re.sub(r"-MouFlo(?=\]?$)", "", v.stem) + DRAPEAU)
TEL_QUEL = ".kor-tel-quel"   # 07/12 : piste déjà intégrée et réglée à l'œil, ressortie du film pour y ajouter les forcés FR : pas de nouvelle mesure de synchro


def tel_quel_demande(video):
    v = Path(video)
    return any(v.with_name(r + TEL_QUEL).exists() for r in _racines(video))


def remplacement_demande(video):
    v = Path(video)
    return any(v.with_name(r + DRAPEAU).exists() for r in _racines(video))
def _fin(txt):
    """Heure de fin de la dernière réplique (en secondes)."""
    f = [_sec(list(T.finditer(l))[-1]) for l in txt.splitlines() if "-->" in l and T.search(l)]
    return max(f) if f else 0.0
def _ligne_a(cs, a, b):
    """Répliques d'une piste qui chevauchent [a, b] (à 0,3 s près)."""
    return " / ".join(x for d, f, x in cs if d < b + 0.3 and f > a - 0.3 and x)[:300]
def exemples(ko_txt, trad, pistes, n=8):
    """n moments répartis sur le film : réplique coréenne (telle qu'intégrée), traduction, et répliques du film au même moment."""
    ko = cues(ko_txt)
    idx = [i for i, (_, _, x) in enumerate(ko) if len(x) >= 2]
    out = []
    for k in range(n):
        if not idx:
            break
        i = idx[min(len(idx) - 1, int(len(idx) * (k + 0.5) / n))]
        a, b, x = ko[i]
        e = {"t": round(a, 2), "fin": round(b, 2), "ko": x, "trad": (trad[i]["fr"] if trad else "")}
        for nom, cs in pistes.items():
            e[nom] = _ligne_a(cs, a, b)
        out.append(e)
    t2 = traduire([e["ko"] for e in out], TRAD_EX) if out else None   # exemples lus par l'utilisateur : le modèle plus juste
    for e, t in zip(out, t2 or []):
        e["trad"] = t["fr"]
    return out
def analyser(ko_path, film, travail):
    """Rapport (lecture seule) d'un sous-titre coréen pour un film, sans rien modifier. Verdict « OK » / « RECALE » (intégrable,
    recalé si besoin) ou un refus (« PAS_COREEN », « SANS_REFERENCE », « DOUTEUX », « INCOMPLET », « TEXTE_DECALE ») ; exemples à montrer
    (image, répliques du film, coréen et sa traduction) ; avis sur les pistes coréennes déjà dans le film. travail : dossier temporaire vide."""
    out = {"film": str(film), "fichier": str(ko_path)}
    txt = texte_srt(ko_path)
    n = txt.count("-->")
    out["repliques"] = n
    if est_ass(ko_path):
        out["lignes_ass"] = lignes_ass(lire(ko_path))   # l'ASS d'origine est gardé : c'est ce nombre qu'on retrouve dans le film
    if not est_coreen(txt):
        out.update(verdict="PAS_COREEN", phrase="ce fichier n'est pas un sous-titre coréen lisible (moins de 10 répliques, ou pas en hangul)")
        return out
    r = subprocess.run(["mkvmerge", "-J", str(film)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
    info = json.loads(r.stdout)
    tracks = info.get("tracks", [])
    out["duree_film"] = round(int(info.get("container", {}).get("properties", {}).get("duration") or 0) / 1e9, 1)
    subs = [t for t in tracks if t["type"] == "subtitles"]
    refs = references(tracks)
    anciens = [t for t in subs if t["properties"].get("language") in LANGS]
    if not refs:   # 05/12 : sous-titres du film seulement en image (PGS) → leurs temps servent de référence (sans OCR)
        pg = references_pgs(tracks)
        deb = (temps_pgs(film).get(pg[0]["id"]) or []) if pg else []
        if len(deb) < 50:
            # 08/12 : « doute » = l'utilisateur peut vérifier lui-même dans Emby puis intégrer (Bagarre 2026, aucun sous-titre)
            out["doute"] = True
            out.update(verdict="SANS_REFERENCE", phrase="le film n'a aucune piste de sous-titres (ni texte, ni image) pour vérifier la synchro : rien n'est intégré")
            return out
        return analyser_pgs(out, txt, n, subs, pg[0], deb, anciens)
    ref = refs[0]
    lang = lambda t: t["properties"].get("language")
    nom = lambda t: (t["properties"].get("track_name") or lang(t) or "?") + f" ({lang(t)})"
    out["reference"] = nom(ref)
    # pistes à lire : la référence, la meilleure française et la meilleure anglaise (pour les exemples), les anciennes coréennes en texte
    fr = next((t for t in refs if lang(t) in FR and not re.search(r"(?i)canad|qu[ée]b|\bCA\b", t["properties"].get("track_name") or "")),
              next((t for t in refs if lang(t) in FR), None))
    en = next((t for t in refs if lang(t) in EN), None)
    a_lire = {ref["id"]: ref}
    for t in [fr, en] + [t for t in anciens if t["codec"].startswith(("SubRip", "SubStation"))]:
        if t:
            a_lire[t["id"]] = t
    lu = pistes_texte(film, [(t["id"], subs.index(t)) for t in a_lire.values()])   # une seule lecture du film, gardée pour les suivants
    if ref["id"] not in lu:
        raise RuntimeError("lecture des sous-titres du film impossible")
    ref_txt = lu[ref["id"]]
    pistes_ex = {}
    if fr and fr["id"] in lu:
        pistes_ex["fr"] = cues(lu[fr["id"]])
    if en and en["id"] in lu:
        pistes_ex["en"] = cues(lu[en["id"]])
    m = mesurer_synchro(ref_txt, txt)
    out["synchro"] = m
    out.update(verdict=m["verdict"], phrase=m["phrase"])
    ko_c = recaler(txt, m["v"], m["d"], m.get("morceaux")) if m.get("v") and (m["verdict"] != "OK") else txt   # tel qu'il serait intégré
    trad = traduire([x for _, _, x in cues(ko_c)])
    if m["verdict"] in ("OK", "RECALE"):
        dr, fr_, dk, fk = min(debuts(ref_txt) or [0]), _fin(ref_txt), min(debuts(ko_c) or [0]), _fin(ko_c)
        couv = (min(fk, fr_) - max(dk, dr)) / max(1.0, fr_ - dr)
        out["couverture"] = round(couv, 3)
        if couv < 0.85:
            out.update(verdict="INCOMPLET", phrase=f"le coréen ne couvre que {couv * 100:.0f} % du film (de {dk / 60:.0f} à {fk / 60:.0f} min, "
                                                    f"la référence va de {dr / 60:.0f} à {fr_ / 60:.0f} min) : rien n'est intégré")
        else:
            c = controle_contenu(ref_txt, lang(ref), ko_c, trad)
            out["contenu"] = c
            if c["verdict"] == "TEXTE_DECALE":
                out.update(verdict="TEXTE_DECALE", phrase=c["phrase"])
    out["exemples"] = exemples(ko_c, trad, pistes_ex)
    out["doute"] = out["verdict"] in ("DOUTEUX", "INCOMPLET", "TEXTE_DECALE")
    # pistes coréennes déjà dans le film : mesurées (horaires et texte) contre la même référence
    ex = []
    for t in anciens:
        d = {"id": t["id"], "codec": t["codec"].split("/")[0], "nom": t["properties"].get("track_name") or "",
             "repliques": int(t["properties"].get("tag_number_of_frames") or 0)}
        if t["id"] in lu:
            et = lu[t["id"]]
            d["repliques"] = et.count("-->") or d["repliques"]
            mm = mesurer_synchro(ref_txt, et)
            d.update(verdict=mm["verdict"], phrase=mm["phrase"])
            if mm["verdict"] == "OK":
                cc = controle_contenu(ref_txt, lang(ref), et)
                if cc["verdict"] == "TEXTE_DECALE":
                    d.update(verdict="TEXTE_DECALE", phrase=cc["phrase"])
                elif cc["verdict"] == "OK":
                    d["phrase"] += " ; " + cc["phrase"]
        else:
            d.update(verdict="NON_MESURE", phrase="piste en image (PGS) : synchro non mesurable")
        ex.append(d)
    out["anciennes"] = ex
    if out["verdict"] not in ("OK", "RECALE"):
        out["avis"] = "refus"
    elif not ex:
        out["avis"] = "integrer"
    elif any(d.get("verdict") == "OK" and d["repliques"] >= 0.95 * n for d in ex):
        out["avis"] = "inutile"      # une piste coréenne en place est déjà bonne (horaires et texte) et aussi complète
    else:
        out["avis"] = "remplacer"
    return out
# ---------- contrôle du contenu (02/12) : la synchro ne compare que les horaires ----------
# Scream (1996) : un .kor.srt aux horaires recopiés à la milliseconde sur la piste anglaise, mais au texte décalé (« Billy was released »
# affiché sur « Qui ? ») : 99 % pile en synchro, faux pour le spectateur. Le coréen est traduit hors ligne (trad/traduire.py, modèles
# Argos) puis comparé, mot à mot, aux répliques du film au même moment. Calibration du 02/12 : texte aligné 0,42 (La Femme de ménage),
# texte décalé 0,03 = bruit de fond (Scream).
TRAD = (Path(__file__).resolve().parent / "trad" / "venv" / "bin" / "python", Path(__file__).resolve().parent / "trad" / "traduire.py")
FORCE = ".kor-force"     # posé par le module quand l'utilisateur a vérifié les exemples et confirme malgré un doute
_VIDE = {"en": set("i you he she it we they me him her us them my your his its our their a an the is are was were be been am do does did to "
                   "of in on at for with and or but not no yes so that this what who why how where when there here just oh okay ok well all "
                   "have has had will would can could should get got go going know".split()),
         "fr": set("je tu il elle on nous vous ils elles me te se le la les un une des du de d l à au aux et ou mais ne pas plus que qui quoi "
                   "est es suis sont était être a as ai avons avez ont avait ça ce cet cette c qu y en dans sur pour par avec sans oui non "
                   "bien très tout tous mon ma mes ton ta tes son sa ses notre votre leur moi toi lui eux fait faire va vais".split())}
def cues(txt):
    """[(début, fin, texte sans balises)] d'un texte SRT."""
    out = []
    for b in re.split(r"\r?\n\s*\r?\n", txt.strip()):
        l = b.splitlines()
        i = next((k for k, x in enumerate(l) if "-->" in x), None)
        if i is None:
            continue
        m = list(T.finditer(l[i]))
        if len(m) >= 2:
            out.append((_sec(m[0]), _sec(m[1]), " ".join(re.sub(r"<[^>]+>|\{[^}]*\}", "", x) for x in l[i + 1:]).replace("\\N", " ").strip()))
    return out
TRAD_EX = "nllb13"   # NLLB 1.3B : exemples à l'écran (essai Toy Story 5 du 07/12 : nettement plus juste que le 600M, 3.3B sans gain)


def traduire(lignes, modele=None):
    """[{en, fr}] (traduction approximative hors ligne), ou None si le traducteur n'est pas installé ou échoue.
    modele : sous-dossier de trad/modeles (par défaut le 600M, rapide, pour tout le texte)."""
    if not (TRAD[0].exists() and TRAD[1].exists()):
        return None
    if modele and not (TRAD[1].parent / "modeles" / modele / "model" / "model.bin").exists():
        return None
    # 09/12 : un remux gelé par la pause (core.lancer_garde, SIGSTOP) gèle aussi la traduction ; avec un délai en temps réel,
    # la levée de la pause la déclarait trop longue (Back in Action, Balle perdue 3). Seul le temps où elle tourne compte :
    # chaque tour d'attente ajoute au plus 5 s, un trou plus long est un gel.
    import threading
    cmd = [str(TRAD[0]), str(TRAD[1])] + ([modele] if modele else [])
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    sortie = {}
    th = threading.Thread(target=lambda: sortie.update(o=p.communicate(json.dumps(lignes))[0]), daemon=True)
    th.start()
    actif, avant = 0.0, time.monotonic()
    while th.is_alive():
        th.join(1)
        maintenant = time.monotonic()
        actif += min(maintenant - avant, 5.0)
        avant = maintenant
        if actif > 1800:
            p.kill()
            th.join(10)
            raise subprocess.TimeoutExpired(cmd, 1800)
    try:
        t = json.loads(sortie.get("o") or "")
        return t if len(t) == len(lignes) else None
    except ValueError:
        return None
def _mots(s, lang):
    return {w for w in re.findall(r"[a-zà-ÿ']+", s.lower().replace("’", "'")) if len(w) > 2 and w not in _VIDE[lang]}
def controle_contenu(ref_txt, ref_lang, ko_txt, trad=None):
    """Le texte coréen (déjà recalé) dit-il la même chose que la référence au même moment ?
    {verdict: OK / TEXTE_DECALE / NON_MESURE, score, bruit, tranches, phrase} ; trad : traductions déjà faites (même ordre que cues(ko_txt))."""
    lang = "en" if ref_lang in EN else "fr" if ref_lang in FR else None
    ko, ref = cues(ko_txt), cues(ref_txt)
    if not lang or len(ref) < 50 or len(ko) < 50:
        return {"verdict": "NON_MESURE", "phrase": "contenu non vérifiable (référence ni anglaise ni française)"}
    trad = trad or traduire([t for _, _, t in ko])
    if not trad:
        return {"verdict": "NON_MESURE", "phrase": "contenu non vérifié : traducteur indisponible"}
    deb = [a for a, _, _ in ref]
    mref = [_mots(t, lang) for _, _, t in ref]
    def autour(j):   # la réplique de référence et ses voisines (découpages différents d'une langue à l'autre)
        return set().union(*(mref[x] for x in (j - 1, j, j + 1) if 0 <= x < len(ref)))
    par_k, n_k = Counter(), Counter()
    tr_s, tr_n = [0.0] * 5, [0] * 5
    for i, ((a, _, _), x) in enumerate(zip(ko, trad)):
        mk = _mots(x[lang], lang)
        if len(mk) < 2:
            continue
        p = bisect.bisect_left(deb, a)
        j = min((q for q in (p - 1, p) if 0 <= q < len(ref)), key=lambda q: abs(deb[q] - a))
        for k in (0, -30, -20, -12, 12, 20, 30):     # 0 : aligné ; loin : bruit de fond de la comparaison
            if 0 <= j + k < len(ref):
                s = len(mk & autour(j + k)) / len(mk)
                par_k[k] += s
                n_k[k] += 1
                if k == 0:
                    q = min(4, i * 5 // len(ko))
                    tr_s[q] += s
                    tr_n[q] += 1
    if not n_k[0]:
        return {"verdict": "NON_MESURE", "phrase": "contenu non vérifiable (traduction vide)"}
    score = par_k[0] / n_k[0]
    bruit = statistics.median(par_k[k] / n_k[k] for k in n_k if k)
    tranches = [round(s / n, 3) if n else None for s, n in zip(tr_s, tr_n)]
    ok = score >= 0.15 and score >= 3 * max(bruit, 0.02) and all(t is None or t >= 0.10 for t in tranches)
    m = {"score": round(score, 3), "bruit": round(bruit, 3), "tranches": tranches, "verdict": "OK" if ok else "TEXTE_DECALE"}
    m["phrase"] = (f"texte conforme : les répliques traduites ressemblent à {score * 100:.0f} % à celles du film au même moment (bruit {bruit * 100:.0f} %)"
                   if ok else f"le texte coréen ne correspond pas aux répliques du film au même moment : {score * 100:.0f} % de ressemblance, "
                              f"pas plus que le hasard ({bruit * 100:.0f} %) ; tranches du film : " + ", ".join(f"{t * 100:.0f} %" for t in tranches if t is not None))
    return m
# ---------- référence en image (PGS), 05/12 : temps des sous-titres du film, jamais d'OCR ----------
# Naked Gun (1988) : 4 pistes PGS, aucune en texte. Les instants d'apparition des images de sous-titres sont exacts ; ils servent à caler
# le coréen (et les SRT téléchargés par pgsmod.py). Le texte ne peut pas être comparé : l'utilisateur confirme sur les exemples (image
# du film avec le sous-titre en image incrusté, coréen et sa traduction).
TONEMAP = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"


def references_pgs(tracks):
    """Pistes PGS du film utilisables comme référence de temps : anglais complet d'abord, puis français ; jamais un forcé."""
    lang = lambda t: t["properties"].get("language", "und")
    nom = lambda t: t["properties"].get("track_name") or ""
    force = lambda t: bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", nom(t), re.I))
    refs = [t for t in tracks if t["type"] == "subtitles" and t["codec"].startswith("HDMV PGS") and not force(t) and lang(t) not in LANGS]
    refs.sort(key=lambda t: (lang(t) not in EN, bool(SDH_RX.search(nom(t))), lang(t) not in FR, -int(t["properties"].get("tag_number_of_frames") or 0)))
    return refs


def temps_pgs(film):
    """{id mkvmerge: [instants d'apparition]} de toutes les pistes PGS : une lecture du film (ffprobe, en arrière-plan), gardée dans le
    même cache que les pistes texte (clé : chemin, taille, date). Les paquets d'effacement, minuscules, sont écartés."""
    d = _dossier_cache(film)
    f = d / "pgs.json"
    if f.exists():
        try:
            return {int(k): v for k, v in json.loads(f.read_text()).items()}
        except ValueError:
            pass
    info = json.loads(subprocess.run(["mkvmerge", "-J", str(film)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8")).stdout)
    ids = [t["id"] for t in info.get("tracks", []) if t["type"] == "subtitles" and t["codec"].startswith("HDMV PGS")]
    if not ids:
        return {}
    o = subprocess.run(["nice", "-n", "19", "ionice", "-c3", "ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                        "packet=stream_index,pts_time,size", "-of", "csv=p=0", str(film)], capture_output=True, text=True, timeout=3600).stdout
    out = {i: [] for i in ids}
    for l in o.splitlines():
        p = l.split(",")
        try:
            i, t, s = int(p[0]), float(p[1]), int(p[2])
        except (ValueError, IndexError):
            continue
        if i in out and s > 200:
            out[i].append(round(t, 3))
    for i in out:
        out[i].sort()
    d.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def image_pgs(film, t, k, dest, hdr):
    """Image du film à l'instant t, avec le sous-titre en image (rang k parmi les sous-titres) incrusté, en 640 px."""
    a = max(0.0, t - 1.5)
    fc = f"[0:v]{TONEMAP if hdr else 'format=yuv420p'}[v];[0:s:{k}][v]scale2ref[s][v2];[v2][s]overlay=format=auto,scale=640:-2"
    rc = subprocess.run(["nice", "-n", "19", "ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{a:.2f}", "-i", str(film), "-ss", f"{t - a:.2f}",
                         "-frames:v", "1", "-filter_complex", fc, "-q:v", "4", str(dest)], capture_output=True, timeout=300)
    return rc.returncode == 0 and Path(dest).exists() and Path(dest).stat().st_size > 0


def analyser_pgs(out, txt, n, subs, ref, deb, anciens):
    """Analyse d'un coréen contre les temps d'une piste PGS : synchro mesurée et recalée, couverture ; toujours « à confirmer »
    (le texte ne se compare pas), avec des exemples dont l'image montre le sous-titre en image du film au même moment."""
    lang = ref["properties"].get("language")
    nom = (ref["properties"].get("track_name") or lang or "?") + f" ({lang})"
    out["reference"] = nom + " — en image (PGS) : seuls ses temps servent"
    out["pgs"] = {"id": ref["id"], "k": subs.index(ref)}
    m = mesurer_synchro(None, txt, deb)
    out["synchro"] = m
    ko_c = recaler(txt, m["v"], m["d"], m.get("morceaux")) if m.get("v") and m["verdict"] != "OK" else txt
    trad = traduire([x for _, _, x in cues(ko_c)])
    dk, fk = min(debuts(ko_c) or [0]), _fin(ko_c)
    couv = (min(fk, deb[-1]) - max(dk, deb[0])) / max(1.0, deb[-1] - deb[0])
    out["couverture"] = round(couv, 3)
    regulier = m.get("v") and m.get("ecart", 9) <= 0.3
    if regulier and couv < 0.85:
        out.update(verdict="INCOMPLET", phrase=f"le coréen ne couvre que {couv * 100:.0f} % du film : rien n'est intégré")
    elif regulier:
        out.update(verdict="DOUTEUX", phrase=f"calé sur les temps des sous-titres en image du film ({nom}) : vitesse {m.get('vitesse')}, "
                                             f"décalage {m.get('d', 0):+.2f} s, régulier sur tout le film ({m.get('pile', 0) * 100:.0f} % des répliques pile). "
                                             "Le texte ne peut pas être comparé automatiquement : regarde les exemples, puis confirme.")
    else:
        out.update(verdict="DOUTEUX", phrase=m["phrase"] + " — référence en image (PGS)")
    ex = exemples(ko_c, trad, {})
    for e in ex:
        i = bisect.bisect_left(deb, e["t"] - 1.5)
        proche = [x for x in deb[i:i + 6] if abs(x - e["t"]) <= 1.5]
        if proche:
            e["t_img"] = min(proche, key=lambda x: abs(x - e["t"]))
            e["pgs_k"] = out["pgs"]["k"]
    out["exemples"] = ex
    out["doute"] = True
    out["anciennes"] = [{"id": t["id"], "codec": t["codec"].split("/")[0], "nom": t["properties"].get("track_name") or "",
                         "repliques": int(t["properties"].get("tag_number_of_frames") or 0), "verdict": "NON_MESURE",
                         "phrase": "piste coréenne déjà dans le film (non mesurée : référence en image)"} for t in anciens]
    out["avis"] = "refus"
    return out


def drapeau_force(video):
    """Chemin du drapeau « doute levé par l'utilisateur » d'un film (le nom sans « -MouFlo »)."""
    v = Path(video)
    return v.with_name(re.sub(r"-MouFlo(?=\]?$)", "", v.stem) + FORCE)
def force_demande(video):
    v = Path(video)
    return any(v.with_name(r + FORCE).exists() for r in _racines(video))
