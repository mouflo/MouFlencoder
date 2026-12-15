"""Sous-titres des fichiers HDR / Dolby Vision ramenés à 64 % du blanc (15/12/2026, décision de l'utilisateur).
Un blanc pur s'affiche au maximum de la télé en HDR et éblouit (LG C5). QTZ « tonemape » ses PGS pour le HDR :
mesuré sur Wind River, Vice-versa 2 et Terminator 2, le texte est à 62-67 % du blanc (Y 152-162), contre 100 %
(Y 235) sur un Blu-ray SDR. On fait pareil : couleurs ASS × 0,64, palette PGS ramenée au même niveau.
Le marqueur MARQUEUR_NOM, joint au MKV, dit que les pistes du fichier sont déjà réglées (rattrapage)."""
import collections, re

FACTEUR = 0.64
MARQUEUR_NOM = "mouflencoder_sous_titres_hdr.marker"
MARQUEUR_TXT = "Sous-titres ramenés à 64 % du blanc pour le HDR (MouFlencoder, réglage QTZ)\n"
REPERE = "; MouFlencoder : couleurs à 64 % pour le HDR"
DEJA_SOMBRE = 0.70      # PGS dont le texte est déjà sous 70 % du blanc (QTZ, UHD officiel) : on n'y touche pas

_C = re.compile(r"&H([0-9A-Fa-f]{1,8})")
_TAG = re.compile(r"(\\[1-4]?c)&H([0-9A-Fa-f]{1,6})&?")


def marque(info):
    """info = mkvmerge -J : le fichier a déjà ses sous-titres réglés pour le HDR."""
    return any(a.get("file_name") == MARQUEUR_NOM for a in info.get("attachments", []))


def _bgr(v, f):
    """&HAABBGGRR (ou &HBBGGRR) : B, G, R multipliés, transparence gardée."""
    v = v.rjust(8, "0") if len(v) > 6 else v.rjust(6, "0")
    a, bgr = (v[:-6], v[-6:])
    x = "".join(f"{round(int(bgr[i:i + 2], 16) * f):02X}" for i in (0, 2, 4))
    return a + x


def assombrir_ass(txt, f=FACTEUR):
    """(texte, fait) : couleurs des styles et balises \\c, \\1c-\\4c multipliées par f ; rien si déjà fait."""
    if REPERE in txt:
        return txt, False
    out, fmt, sec = [], None, ""
    for l in txt.splitlines():
        s = l.strip()
        if s.startswith("["):
            sec = s.lower()
        if sec in ("[v4+ styles]", "[v4 styles]") and s.lower().startswith("format:"):
            fmt = [x.strip().lower() for x in s.split(":", 1)[1].split(",")]
        elif fmt and s.startswith("Style:"):
            k, v = l.split(":", 1)
            ch = v.split(",")
            for i, nom in enumerate(fmt):
                if "colour" in nom and i < len(ch):
                    c = ch[i].strip()
                    if c.lstrip("-").isdigit():     # SSA (V4 Styles) : couleur en décimal
                        c = "&H" + f"{int(c) & 0xFFFFFFFF:08X}"
                    ch[i] = _C.sub(lambda m: "&H" + _bgr(m.group(1), f), c)
            l = k + ":" + ",".join(ch)
        elif s.startswith("Dialogue:") and "\\" in l:
            l = _TAG.sub(lambda m: f"{m.group(1)}&H{_bgr(m.group(2), f)}&", l)
        out.append(l)
        if s.lower() == "[script info]":
            out.append(REPERE)
    return "\n".join(out) + "\n", True


# ---------------------------------------------------------------- PGS (.sup)
def _segments(d):
    i = 0
    while i + 13 <= len(d) and d[i:i + 2] == b"PG":
        n = int.from_bytes(d[i + 11:i + 13], "big")
        yield i, d[i + 10], i + 13, n
        i += 13 + n


def _rle(buf, compte):
    i = 0
    while i < len(buf):
        b = buf[i]; i += 1
        if b:
            compte[b] += 1; continue
        fl = buf[i]; i += 1
        if not fl:
            continue
        n = fl & 0x3F
        if fl & 0x40:
            n = (n << 8) | buf[i]; i += 1
        c = 0
        if fl & 0x80:
            c = buf[i]; i += 1
        compte[c] += n


def niveau_pgs(d):
    """Luminosité du texte (0-1 du blanc) : la couleur opaque claire la plus utilisée dans les images (le contour est sombre)."""
    pal, usage, ods = {}, collections.Counter(), bytearray()
    for _, t, p0, n in _segments(d):
        p = d[p0:p0 + n]
        if t == 0x14:
            for k in range(2, len(p) - 4, 5):
                pal[p[k]] = (p[k + 1], p[k + 4])        # Y, opacité
        elif t == 0x15 and len(p) >= 4:
            seq = p[3]
            ods = bytearray(p[11:]) if seq & 0x80 else ods + p[4:]
            if seq & 0x40:
                c = collections.Counter(); _rle(bytes(ods), c)
                for i, nb in c.items():
                    if i in pal and pal[i][1] > 200 and pal[i][0] > 60:
                        usage[pal[i][0]] += nb
    if not usage:
        return None
    return (max(usage, key=usage.get) - 16) / 219


def assombrir_sup(d, f=FACTEUR):
    """(octets, niveau avant, fait) : palettes ramenées pour que le texte soit à f du blanc ; rien si déjà sous DEJA_SOMBRE."""
    niv = niveau_pgs(d)
    if niv is None or niv <= DEJA_SOMBRE:
        return d, niv, False
    k = min(1.0, f / niv)          # un texte à 92 % (Blu-ray européen) descend à 64 %, pas à 59 %
    b = bytearray(d)
    for _, t, p0, n in _segments(d):
        if t != 0x14:
            continue
        for j in range(p0 + 2, p0 + n - 4, 5):
            y, cr, cb = b[j + 1], b[j + 2], b[j + 3]
            b[j + 1] = max(16, min(235, round(16 + (y - 16) * k)))
            b[j + 2] = max(16, min(240, round(128 + (cr - 128) * k)))
            b[j + 3] = max(16, min(240, round(128 + (cb - 128) * k)))
    return bytes(b), niv, True
