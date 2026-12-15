#!/usr/bin/env python3
"""Traitement d'un fichier pour Tdarr : filtre, encodage GPU hevc_vaapi, remux (séries/films), marqueur, contrôles.
Usage : tdarr_media.py <fichier> <dossier_sortie>   |   tdarr_media.py --post <profil> <original> <encodé> <sortie>
Jamais de remplacement : la sortie est écrite dans <dossier_sortie> seulement si tous les contrôles passent.
Variables de test : TDARR_PROFIL (anime|series), TDARR_MIN_AGE (minutes), TDARR_CAP_MB."""
import json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

os.environ.update(LC_ALL="C.UTF-8", LANG="C.UTF-8")
MODE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("--post", "--estimate") else ""
POST = MODE == "--post"
if MODE == "--estimate":   # --estimate <profil> <fichier> : estime le gain par 3 extraits de 40 s
    EST_PROFIL = sys.argv[2]; SRC = Path(sys.argv[3])
elif POST:   # --post <profil> <original> <fichier_encodé_par_Tdarr> <fichier_sortie>
    POST_PROFIL = sys.argv[2]; SRC = Path(sys.argv[3]); ENC_IN = Path(sys.argv[4]); OUTFILE = Path(sys.argv[5])
else:
    SRC = Path(sys.argv[1]); OUTDIR = Path(sys.argv[2])
REMUX = POST and str(ENC_IN) == str(SRC)   # remux seul : la vidéo n'est pas réencodée, l'original sert d'entrée
HERE = Path(__file__).resolve().parent
FONT = HERE / "fonts" / "trebucbd_0.ttf"
MARKER = HERE / "marker.txt"
MARKER_NAME = "mouflanimexer_processed.marker"
FR = {"fre", "fra", "fr"}; EN = {"eng", "en"}
STYLE = ("Style: Default,Trebuchet MS,18,&H00FFFFFF,&H0000FFFF,&H00000000,&H00000000,"
         "-1,0,0,0,100,100,0,0,1,0.53,0.8,2,20,20,20,1")
sys.path.insert(0, str(HERE))
import coreen
import hdr_st
ORIG = Path(os.environ.get("MFE_ORIG") or str(SRC))
# Une seule écriture (03/12) : le module Dolby Vision / Atelier passe un fichier SANS vidéo (audio, sous-titres, chapitres) et dit où prendre
# la vidéo ({"args": arguments mkvmerge de l'entrée vidéo, "tid": numéro de la piste vidéo dans cette entrée, "octets": taille de la vidéo}).
# Elle est ajoutée au remux final : le film n'est écrit qu'une fois. Sans MFE_VIDEO, rien ne change.
VIDEO_EXT = json.loads(os.environ["MFE_VIDEO"]) if os.environ.get("MFE_VIDEO") else None
PROFILS = {"anime": dict(qp=24, cap=550), "series": dict(qp=26, cap=900), "films": dict(qp=26, cap=900)}
NICE = ["nice", "-n", "19", "ionice", "-c3"]


def log(m): print(m, flush=True)
def skip(m): log("SKIP : " + m); sys.exit(0)
def fail(m): log("ECHEC : " + m); sys.exit(1)


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return r


def js(cmd):
    r = run(cmd)
    if r.returncode not in (0, 1):
        fail(f"{cmd[0]} code {r.returncode} : {r.stderr[:300]}")
    return json.loads(r.stdout)


def probe(p):
    return js(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)])


def mkvinfo(p):
    return js(["mkvmerge", "-J", str(p)])
def duree_pistes(info, exclus=()):
    """Durée de la piste la plus longue (étiquette DURATION), pistes exclues mises à part ; None si inconnue."""
    d = []
    for t in info.get("tracks", []):
        v = t["properties"].get("tag_duration")
        if t["id"] in exclus or not v:
            continue
        try:
            h, m, s = v.split(":"); d.append(int(h) * 3600 + int(m) * 60 + float(s))
        except ValueError:
            return None
    return max(d) if d else None


def has_marker(info):
    return any(a.get("file_name") == MARKER_NAME for a in info.get("attachments", []))


# ---------- pistes audio retirées : VFQ et audiodescription (règle de l'utilisateur, 27/11) ----------
# « certain » : le nom de la piste le dit ; « doute » : seule une étiquette (fr-CA, case malvoyants) le dit -> l'original part en Corbeille.
# Les doublons VO / VFF de qualités différentes (releases QTZ) ne sont jamais touchés.
VFF_RX = re.compile(r"\bVFF\b|\bVFI\b|\bVF\b|\bVOF\b|truefrench|france", re.I)
VFQ_RX = re.compile(r"\bVFQ\b|qu[ée]b[ée]c|qu[ée]becois|qu[ée]b[ée]cois", re.I)
AD_RX = re.compile(r"(?i:audio[ -]?descri|description audio|\bdescriptive\b)|\bAD\b")   # « AD » seul, en majuscules


def pistes_a_retirer(info):
    """[(piste, motif, certain)]. Jamais toutes les pistes audio ; si la seule VF est concernée, elle reste."""
    audio = [t for t in info.get("tracks", []) if t["type"] == "audio"]
    out = []
    for t in audio:
        pp = t["properties"]; nm = pp.get("track_name") or ""; lg = pp.get("language", "und"); ietf = (pp.get("language_ietf") or "").lower()
        if AD_RX.search(nm):
            out.append((t, "audiodescription", True))
        elif pp.get("flag_visual_impaired"):
            out.append((t, "audiodescription (case « malvoyants » seulement)", False))
        elif lg in FR and VFQ_RX.search(nm):
            out.append((t, "VFQ", not VFF_RX.search(nm)))
        elif lg in FR and re.search(r"(?i:canad)|\bCA\b", nm) and not VFF_RX.search(nm):
            out.append((t, "VFQ", True))                                  # « French (Canadien) », « Français (Canada) », « French CA »
        elif lg in FR and ietf == "fr-ca" and not VFF_RX.search(nm):
            out.append((t, "VFQ (étiquette fr-CA seulement)", False))
    ids = {t["id"] for t, _, _ in out}
    if len(ids) >= len(audio):
        return []
    fr = [t for t in audio if t["properties"].get("language") in FR]
    if fr and all(t["id"] in ids for t in fr):
        garde = next((t for t, m, _ in out if t in fr and m.startswith("VFQ")), fr[0])
        out = [x for x in out if x[0] is not garde]
    return out


# ---------- sous-titres gardés : français de France, VO, coréen (règle de l'utilisateur, 28/11) ----------
LATIN = {"eng", "spa", "ita", "ger", "deu", "por", "dut", "nld", "swe", "dan", "nor", "fin", "pol", "cze", "ces", "rum", "ron", "hun", "cat", "tur"}  # lisibles avec Trebuchet
KOR = {"kor", "ko"}


def langues_vo(info, retires=()):
    """Langues des pistes audio d'origine (non françaises) qui restent ; anglais si on ne sait pas."""
    lv = {t["properties"].get("language", "und") for t in info.get("tracks", []) if t["type"] == "audio" and t["id"] not in retires}
    lv = {x for x in lv if x not in FR and x not in ("und", "mul", "zxx")}
    if not lv:
        return {"eng"}
    subs = {t["properties"].get("language") for t in info.get("tracks", []) if t["type"] == "subtitles"}
    if not lv & subs:
        lv = lv | {"eng"}   # pas de sous-titres dans la langue d'origine : on garde l'anglais (décision du 28/11)
    return lv


def canadien(t):
    """(est canadien, certain) pour un sous-titre français."""
    pp = t["properties"]; nm = pp.get("track_name") or ""; ietf = (pp.get("language_ietf") or "").lower()
    if VFF_RX.search(nm):
        return False, True
    if VFQ_RX.search(nm) or re.search(r"(?i:canad)|\bCA\b", nm):
        return True, True
    if ietf == "fr-ca":
        return True, False
    return False, True


SDH_RX = re.compile(r"(?i:\bSDH\b|malentend|sourds|hearing|\bcc\b)|\bHI\b")
FORMAT_RX = re.compile(r"\s*[\(\[]\s*(?:SRT|SubRip|PGS|SUP|ASS|SSA|VobSub|WebVTT|VTT)\s*[\)\]]|\s*[-–:]\s*(?:SRT|SubRip|PGS|SUP|ASS|SSA|VobSub|WebVTT|VTT)\b", re.I)


def nom_sans_format(nm):
    """« Français Forcés (SRT) » -> « Français Forcés » : la mention de format d'origine ne doit pas rester sur l'ASS."""
    return re.sub(r"\s{2,}", " ", FORMAT_RX.sub("", nm or "")).strip()


def est_force(t):
    return bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", t["properties"].get("track_name") or "", re.I))


def est_sdh(t):
    """Par le nom seulement : le drapeau malentendants est souvent posé à tort (« English », « Complets » vus le 29/11)."""
    return not est_force(t) and bool(SDH_RX.search(t["properties"].get("track_name") or ""))


def est_pgs(t):
    return t["codec"].startswith("HDMV PGS")


def webvtt_doublons(info):
    """WebVTT qui doublent exactement un SRT (même langue, même nombre de répliques) : retirés partout.
    Remux : par sous_titres_a_retirer() ; encodage : déjà écartés par core.webvtt_doublons (ffmpeg ne sait pas les recopier),
    le contrôle final en tient compte. Un WebVTT sans SRT équivalent est gardé."""
    subs = [t for t in info.get("tracks", []) if t["type"] == "subtitles"]
    cle = lambda t: (t["properties"].get("language"), t["properties"].get("tag_number_of_frames"))
    srt = {cle(t) for t in subs if t["codec"].startswith("SubRip") and cle(t)[1]}
    return [t for t in subs if t["properties"].get("codec_id") == "S_TEXT/WEBVTT" and cle(t) in srt]


def sous_titres_a_retirer(info, retires_audio=()):
    """[(piste, motif, certain)] : tout sauf français de France, VO et coréen ; SDH quand un complet normal existe dans la même langue ;
    PGS (images), sauf un PGS français sans sous-titre texte français du même genre (forcé / complet). Jamais le dernier sous-titre français."""
    subs = [t for t in info.get("tracks", []) if t["type"] == "subtitles"]
    vo = langues_vo(info, retires_audio)
    out = [(t, "WebVTT en double du SRT", True) for t in webvtt_doublons(info)]
    vtt = {t["id"] for t, _, _ in out}
    for t in subs:
        if t["id"] in vtt:
            continue
        lg = t["properties"].get("language", "und")
        if lg in FR:
            ca, sur = canadien(t)
            if ca:
                out.append((t, "sous-titre canadien" + ("" if sur else " (étiquette fr-CA seulement)"), sur))
        elif lg in ("und", "mul", "zxx") or lg in vo or lg in KOR:
            continue
        else:
            out.append((t, f"sous-titre {lg}", True))
    # 05/12 (règle de l'utilisateur, Avatar 2025) : pas de forcé français de France en texte, mais un forcé VFQ en texte → on garde
    # le VFQ (un PGS demanderait de l'OCR, peu fiable ; pour des forcés, l'accent ne gêne pas). Le PGS forcé part alors (règle PGS).
    pris = {x[0]["id"] for x in out}
    vfq = None
    fr_txt_f = [x for x in subs if x["properties"].get("language", "und") in FR and est_force(x) and not est_pgs(x) and x["id"] not in vtt]
    if fr_txt_f and all(x["id"] in pris for x in fr_txt_f):
        vfq = sorted(fr_txt_f, key=lambda x: (not x["codec"].startswith("SubStation"), x["id"]))[0]   # l'ASS, sinon le SRT
        out = [x for x in out if x[0] is not vfq]
    # règles du 29/11 : SDH puis PGS
    lg = lambda t: t["properties"].get("language", "und")
    meme = lambda a, b: (lg(a) in FR and lg(b) in FR) or lg(a) == lg(b)
    nb = lambda t: int(t["properties"].get("tag_number_of_frames") or t["properties"].get("num_index_entries") or 0)
    # 05/12 : un forcé pas signalé (ni drapeau, ni « forc » dans le nom) se reconnaît à sa taille : < 300, et 5 fois moins qu'une piste
    # de même langue (Venom 3 : « PGS French » 18 paquets contre 2 138) ; sans ça, il partait comme un complet doublé par un texte
    fz = lambda t: est_force(t) or (0 < nb(t) < 300 and any(x is not t and meme(t, x) and nb(x) > 5 * nb(t) for x in subs))
    retire = {t["id"] for t, _, _ in out}
    reste = lambda: [t for t in subs if t["id"] not in retire]
    for t in reste():   # un texte SDH ne part que pour un complet normal en texte ; un PGS SDH part pour n'importe quel complet normal
        if est_sdh(t) and any(x is not t and meme(t, x) and not fz(x) and not est_sdh(x) and (est_pgs(t) or not est_pgs(x)) for x in reste()):
            out.append((t, "sous-titre SDH (malentendants)", True)); retire.add(t["id"])
    for t in reste():
        garde = lg(t) in FR and not any(lg(x) in FR and not est_pgs(x) and fz(x) == fz(t) for x in reste())
        if est_pgs(t) and not garde:
            out.append((t, "sous-titre PGS (image)", True)); retire.add(t["id"])
    if any(lg(x) in KOR and x["codec"].startswith("SubStation") for x in reste()):   # coréen : l'ASS seule (décision du 29/11)
        for t in reste():
            if lg(t) in KOR and t["codec"].startswith("SubRip"):
                out.append((t, "sous-titre coréen en SRT (l'ASS suffit)", True)); retire.add(t["id"])
    fr = [t for t in subs if t["properties"].get("language") in FR]
    reste_fr = [t for t in fr if not any(t is x for x, _, _ in out)]
    if fr and all(t is vfq for t in reste_fr):      # que du canadien (le forcé VFQ gardé ci-dessus ne compte pas) : on garde tout
        out = [x for x in out if x[0] not in fr]          # que du canadien : on le garde plutôt que rien
    return out


# ---------- estimation du gain (mode --estimate) ----------
if MODE == "--estimate":
    qp = PROFILS[EST_PROFIL]["qp"]; seg = 40
    dur = float(probe(SRC)["format"]["duration"]); tot = SRC.stat().st_size
    tmpd = Path(tempfile.mkdtemp(prefix="tdarr_est_", dir="/var/tmp"))
    try:
        cp_b = enc_b = 0
        for i, frac in enumerate((0.2, 0.5, 0.8)):
            ss = f"{dur * frac:.0f}"; a = tmpd / f"c{i}.mkv"; b = tmpd / f"e{i}.mkv"
            run(NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-ss", ss, "-t", str(seg), "-i", str(SRC), "-map", "0:v:0", "-an", "-sn", "-c", "copy", str(a)])
            run(NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-init_hw_device", "vaapi=va:/dev/dri/renderD128", "-filter_hw_device", "va",
                        "-ss", ss, "-t", str(seg), "-i", str(SRC), "-map", "0:v:0", "-an", "-sn", "-vf", "format=p010,hwupload", "-c:v", "hevc_vaapi",
                        "-low_power", "1", "-profile:v", "main10", "-rc_mode", "CQP", "-qp", str(qp), str(b)])
            if a.exists() and b.exists(): cp_b += a.stat().st_size; enc_b += b.stat().st_size
        if cp_b == 0 or enc_b == 0: fail("estimation impossible")
        ratio = enc_b / cp_b
        vid = min(cp_b / (3 * seg) * dur, tot)
        new = tot - vid + vid * ratio
        print(json.dumps({"gain": round(1 - new / tot, 3), "ratio_video": round(ratio, 3), "orig_mb": round(tot / 2**20), "est_mb": round(new / 2**20)}))
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
    sys.exit(0)

# ---------- profil ----------
p = str(SRC)
profil = POST_PROFIL if POST else os.environ.get("TDARR_PROFIL") or ("anime" if "/Manga/" in p else "series" if re.search(r"/(Series|Films|Movies)/", p) else "anime")
cfg = dict(PROFILS[profil])
if os.environ.get("TDARR_CAP_MB"): cfg["cap"] = int(os.environ["TDARR_CAP_MB"])
min_age = float(os.environ.get("TDARR_MIN_AGE", "15"))
log(f"Fichier : {SRC.name}\nProfil : {profil} (qp {cfg['qp']}, plafond {cfg['cap']} Mo)")

# ---------- filtres ----------
st = SRC.stat()
pr = probe(SRC); mi = mkvinfo(SRC)
dur0 = float(pr["format"]["duration"])
KO = coreen.srt_coreen(ORIG) if profil != "anime" else None
REMPLACE_KO = bool(KO) and coreen.remplacement_demande(ORIG)
TEL_QUEL_KO = bool(KO) and coreen.tel_quel_demande(ORIG)   # piste du film ressortie pour les forcés FR (07/12) : synchro déjà réglée   # demandé depuis le module « Coréen » de la page
if KO and coreen.pistes_coreennes(SRC) and not REMPLACE_KO:
    KO = None   # déjà intégrés : pas de doublon
if KO:
    log(f"Sous-titres coréens externes trouvés : {KO.name} ({coreen.repliques(KO)} répliques)")
# 15/12 : HDR / Dolby Vision : sous-titres ramenés à 64 % du blanc (réglage QTZ, hdr_st.py). Les nouvelles ASS le sont
# toujours ; les pistes déjà dans le fichier (ASS, PGS) une seule fois, notée par le marqueur hdr_st.MARQUEUR_NOM.
# Le module Dolby Vision (MFE_VIDEO) ne traite que des films Dolby Vision.
_v = next((s for s in pr["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), {})
HDR = bool(VIDEO_EXT) or _v.get("color_transfer") in ("smpte2084", "arib-std-b67") or any(
    "dovi" in (x.get("side_data_type") or "").lower() for x in _v.get("side_data_list") or [])
HDR_A_FAIRE = HDR and not hdr_st.marque(mi)


def pgs_externes(video):
    """SRT validés dans le module « Sous-titres en image » (pgsmod.py, 05/12) : posés à côté du film avec le drapeau .pgs-valide."""
    v = Path(video)
    for r in {v.stem, re.sub(r"-MouFlo(?=\]?$)", "", v.stem)}:
        f = v.with_name(r + ".pgs-valide")
        if f.exists():
            try:
                l = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                return []
            return [dict(x, chemin=str(v.with_name(x["fichier"]))) for x in l if v.with_name(x["fichier"]).exists()]
    return []


PGS_EXT = pgs_externes(ORIG) if profil != "anime" else []
if PGS_EXT:
    log("Sous-titres validés à intégrer (module Sous-titres en image) : " + ", ".join(f"{x['nom']} ({x['fichier']})" for x in PGS_EXT))
if REMUX and has_marker(mi) and not HDR_A_FAIRE and not pistes_a_retirer(mi) and not KO and not PGS_EXT and not sous_titres_a_retirer(mi, {t["id"] for t, _, _ in pistes_a_retirer(mi)}):   # marqueur posé : seul un retrait de VFQ / AD justifie un nouveau passage
    log("DEJA : le marqueur est déjà posé, pistes déjà harmonisées"); sys.exit(3)
if not POST:
    if (time.time() - st.st_mtime) < min_age * 60:
        skip(f"modifié depuis moins de {min_age:g} min")
    if st.st_size <= cfg["cap"] * 1024 * 1024:
        skip(f"déjà sous {cfg['cap']} Mo ({st.st_size // 2**20} Mo)")
    vid = [s for s in pr["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
    if not vid: skip("aucune piste vidéo")
    v0 = vid[0]
    if v0.get("codec_name") == "hevc" and has_marker(mi): skip("déjà en H.265 avec le marqueur")
    if v0.get("color_transfer") in ("smpte2084", "arib-std-b67") or "side_data_list" in v0:
        skip("HDR / Dolby Vision non géré")
    if int(v0.get("height", 0)) > 1100: skip("définition supérieure à 1080p non gérée")
    if v0.get("field_order") not in (None, "progressive", "unknown"): skip("vidéo entrelacée")

def styliser(ass, police=None):
    """Style maison : 384x288, Trebuchet 18 gras (ou une police qui a les caractères voulus), contour fin."""
    out = []; info_sec = False; got = set()
    for l in ass.read_text(encoding="utf-8").splitlines():
        if l.startswith("[Script Info]"): info_sec = True
        elif l.startswith("[") and info_sec:
            for k, v in (("PlayResX", "384"), ("PlayResY", "288"), ("ScaledBorderAndShadow", "yes")):
                if k not in got: out.append(f"{k}: {v}")
            info_sec = False
        for k, v in (("PlayResX", "384"), ("PlayResY", "288"), ("ScaledBorderAndShadow", "yes")):
            if l.startswith(k + ":"): l = f"{k}: {v}"; got.add(k)
        if l.startswith("Style: Default,"): l = STYLE.replace("Trebuchet MS", police) if police else STYLE
        out.append(l)
    ass.write_text("\n".join(out) + "\n", encoding="utf-8")
    return out


work = Path(tempfile.mkdtemp(prefix="tdarr_media_", dir="/var/tmp"))
try:
    # ---------- encodage GPU ----------
    if POST:
        enc = ENC_IN
    else:
        enc = work / "enc.mkv"; t0 = time.time()
        cmd = NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-init_hw_device", "vaapi=va:/dev/dri/renderD128",
                      "-filter_hw_device", "va", "-i", str(SRC), "-map", "0", "-map", "-0:d", "-map_metadata", "0", "-map_chapters", "0",
                      "-c", "copy", "-c:v:0", "hevc_vaapi", "-filter:v:0", "format=p010,hwupload", "-low_power", "1",
                      "-profile:v:0", "main10", "-rc_mode", "CQP", "-qp", str(cfg["qp"]), str(enc)]
        r = run(cmd)
        if r.returncode != 0 or not enc.exists(): fail("encodage ffmpeg : " + r.stderr[-400:])
        log(f"Encodage GPU terminé en {time.time() - t0:.0f} s : {enc.stat().st_size // 2**20} Mo")

    final = enc
    retrait = []
    # ---------- remux séries/films ----------
    if profil == "series":
        ei = mkvinfo(enc); tracks = ei["tracks"]
        audio = [t for t in tracks if t["type"] == "audio"]
        subs = [t for t in tracks if t["type"] == "subtitles"]
        lang = lambda t: t["properties"].get("language", "und")
        name = lambda t: t["properties"].get("track_name") or ""
        is_forced = lambda t: bool(t["properties"].get("forced_track")) or bool(re.search(r"forc", name(t), re.I))
        retrait = pistes_a_retirer(ei)
        ret_ids = {t["id"] for t, _, _ in retrait}
        # SRT validés (pgsmod, 05/12) : pistes « virtuelles » du film pour les règles (le PGS du même genre part, défaut, ordre)
        ext_t = [{"id": -1 - i, "type": "subtitles", "codec": "SubRip/SRT", "ext": x["chemin"],
                  "properties": {"language": x["lang"], "track_name": x["nom"], "forced_track": bool(x["force"])}} for i, x in enumerate(PGS_EXT)]
        ret_sub = [x for x in sous_titres_a_retirer(dict(ei, tracks=ei["tracks"] + ext_t), ret_ids) if x[0]["id"] >= 0]
        sub_ids = {t["id"] for t, _, _ in ret_sub}
        if retrait or ret_sub:
            audio = [t for t in audio if t["id"] not in ret_ids]
            tous = retrait + ret_sub
            log("RETRAIT : " + ("doute" if any(not c for _, _, c in tous) else "certain") + " : "
                + " ; ".join(f"piste {t['id']} « {name(t) or lang(t)} » ({m}{'' if c else ', à vérifier'})" for t, m, c in tous))
        gardes = [t for t in subs if t["id"] not in sub_ids]
        vo = langues_vo(ei, ret_ids)
        fr_audio = [t for t in audio if lang(t) in FR]
        conv = [] if has_marker(ei) else [t for t in gardes if t["codec"].startswith("SubRip") and (lang(t) in FR or lang(t) in (vo & LATIN) or lang(t) in (vo & KOR))]   # marqueur présent : les ASS existent déjà
        # conversion SRT -> ASS
        ass_files = []
        ko_police = False
        for t in conv:
            ass = work / f"s{t['id']}.ass"
            if run(NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(enc), "-map", f"0:s:{subs.index(t)}",
                           "-c:s", "ass", "-f", "ass", str(ass)]).returncode != 0:
                fail(f"conversion ASS piste {t['id']}")
            out = styliser(ass, coreen.FONT_NAME if lang(t) in KOR else None)
            if lang(t) in KOR:
                ko_police = True
            srt = work / f"s{t['id']}.srt"
            run(["mkvextract", str(enc), "tracks", f"{t['id']}:{srt}"])
            cues = srt.read_text(encoding="utf-8-sig", errors="replace").count("-->") if srt.exists() else 0
            ndlg = sum(1 for l in out if l.startswith("Dialogue:"))
            if cues > 0 and ndlg == 0:
                fail(f"ASS vide pour la piste {t['id']} ({cues} répliques dans le SRT)")
            log(f"  piste {t['id']} ({lang(t)}{' forcé' if is_forced(t) else ''}) : {cues} répliques SRT -> {ndlg} lignes ASS")
            ass_files.append((t, ass))
        for t in ext_t:   # SRT validés : même conversion que les SRT du film
            ass = work / f"x{-t['id']}.ass"
            if run(NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-sub_charenc", "UTF-8", "-i", t["ext"], "-c:s", "ass", "-f", "ass", str(ass)]).returncode != 0:
                fail(f"conversion ASS du sous-titre validé {Path(t['ext']).name}")
            out = styliser(ass)
            cues = Path(t["ext"]).read_text(encoding="utf-8", errors="replace").count("-->")
            ndlg = sum(1 for l in out if l.startswith("Dialogue:"))
            if cues > 0 and ndlg == 0:
                fail(f"ASS vide pour le sous-titre validé {Path(t['ext']).name}")
            log(f"  sous-titre validé {Path(t['ext']).name} ({lang(t)}{' forcé' if is_forced(t) else ''}) : {cues} répliques SRT -> {ndlg} lignes ASS")
            ass_files.append((t, ass))
        ko_conv = [t for t, _ in ass_files if lang(t) in KOR]   # SRT coréen du fichier converti : l'ASS seule reste (décision du 29/11)
        if ko_conv:
            ret_sub = ret_sub + [(t, "sous-titre coréen en SRT (l'ASS suffit)", True) for t in ko_conv]
            sub_ids |= {t["id"] for t in ko_conv}
            gardes = [t for t in gardes if t["id"] not in sub_ids]
            log("  coréen : SRT d'origine retiré après conversion, l'ASS seule reste (pistes " + ", ".join(str(t["id"]) for t in ko_conv) + ")")
        ko_pistes = []
        ko_doute = False
        ko_cal = None   # recalage appliqué (v, d, morceaux) : repris tel quel sur un ASS d'origine
        if KO and TEL_QUEL_KO:
            ko_txt = coreen.texte_srt(KO)
            log("  coréen : piste déjà intégrée et réglée, reprise telle quelle pour y ajouter les forcés FR (pas de nouvelle mesure)")
        elif KO:   # contrôle de synchro du coréen externe contre une piste texte du film, avant toute intégration (règle du 29/11)
            ko_txt = coreen.texte_srt(KO)
            refs = coreen.references(subs)   # anglais complet d'abord : même choix que l'analyse du module « Coréen »
            m = None
            if refs:
                rf = work / "ref.srt"
                try:   # déjà lue par l'analyse du module Coréen si le film n'a pas changé : pas de nouvelle lecture du fichier entier
                    rf.write_text(coreen.pistes_texte(str(enc), [(refs[0]["id"], subs.index(refs[0]))])[refs[0]["id"]], encoding="utf-8")
                except (RuntimeError, KeyError, OSError):
                    pass
                if rf.exists() and rf.stat().st_size:
                    m = coreen.mesurer_synchro(rf.read_text(encoding="utf-8", errors="replace"), ko_txt)
            m = m or {"verdict": "DOUTEUX", "phrase": "aucune piste texte du film pour comparer"}
            log(f"  coréen : contrôle de synchro contre « {(name(refs[0]) or lang(refs[0])) if refs else '-'} » : {m['phrase']}")
            force_ko = coreen.force_demande(ORIG)   # doute levé dans le module « Coréen » : l'utilisateur a vérifié les exemples
            if m["verdict"] == "RECALE" or (m["verdict"] == "DOUTEUX" and force_ko and m.get("v")):
                ko_txt = coreen.recaler(ko_txt, m["v"], m["d"], m.get("morceaux"))
                ko_cal = (m["v"], m["d"], m.get("morceaux"))
            if m["verdict"] in ("OK", "RECALE"):   # les horaires ne suffisent pas : le texte doit dire la même chose au même moment (02/12)
                c = coreen.controle_contenu(rf.read_text(encoding="utf-8", errors="replace"), lang(refs[0]), ko_txt)
                log(f"  coréen : contrôle du texte : {c['phrase']}")
                if c["verdict"] == "TEXTE_DECALE":
                    m = dict(m, verdict="DOUTEUX", phrase=c["phrase"])
            if m["verdict"] == "DOUTEUX" and force_ko:
                log("  coréen : doute levé par l'utilisateur (exemples vérifiés dans la page MouFlencoder) : intégré quand même")
            elif m["verdict"] == "DOUTEUX":   # pas d'intégration ; une copie à l'abri, le renommage Radarr peut faire disparaître le fichier externe
                garde = Path(os.environ.get("MFE_NAS_ROOT", "/mnt/media"), "MouFlencoder", "Coreen-a-verifier")
                try:
                    garde.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(KO, garde / KO.name)
                except OSError:
                    pass
                log(f"  coréen NON intégré : {m['phrase']} ; copie gardée dans {garde}")
                KO, ko_doute = None, True
        if KO and coreen.est_ass(KO):   # ASS d'origine gardé (02/12) : positions, panneaux, effets ; les répliques prennent le style maison
            ko_ass = work / "ko.ass"
            src_ass = coreen.lire(KO)
            ko_ass.write_text(coreen.ass_maison(src_ass, STYLE, *(ko_cal or ())), encoding="utf-8")
            n_ko, d_ko = coreen.lignes_ass(src_ass), coreen.lignes_ass(ko_ass.read_text(encoding="utf-8"))
            if not d_ko or d_ko != n_ko:
                fail(f"sous-titres coréens : {n_ko} lignes dans l'ASS d'origine mais {d_ko} après mise au style")
            ko_pistes = [(ko_ass, "Coréen (ASS)")]
            log(f"  coréen (ASS externe gardé tel quel, style maison sur les répliques, police {coreen.FONT_NAME}) : {d_ko} lignes"
                + (", recalé" if ko_cal else "") + ", non par défaut")
        elif KO:
            ko_srt = work / "ko.srt"
            ko_txt, n_dbl = coreen.sans_doublons(ko_txt)
            if n_dbl:
                log(f"  coréen : {n_dbl} réplique(s) en double exact retirée(s) (mêmes horaires, même texte)")
            ko_srt.write_text(ko_txt, encoding="utf-8")
            ko_ass = work / "ko.ass"
            if run(NICE + ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(ko_srt), "-c:s", "ass", "-f", "ass", str(ko_ass)]).returncode != 0:
                fail("conversion ASS des sous-titres coréens")
            n_ko = ko_srt.read_text(encoding="utf-8").count("-->")
            d_ko = sum(1 for l in styliser(ko_ass, coreen.FONT_NAME) if l.startswith("Dialogue:"))
            if not d_ko or abs(d_ko - n_ko) > max(2, n_ko * 0.02):
                fail(f"sous-titres coréens : {n_ko} répliques SRT mais {d_ko} lignes ASS")
            ko_pistes = [(ko_ass, "Coréen (ASS)")]   # ASS seule (décision du 29/11)
            log(f"  coréen (fichier externe) : {n_ko} répliques SRT -> {d_ko} lignes ASS (police {coreen.FONT_NAME}), piste ASS seule, non par défaut")
        if KO and REMPLACE_KO:   # la nouvelle piste est validée (synchro) : les anciennes pistes coréennes partent, conversions comprises
            anciens = [x for x in subs if lang(x) in KOR and x["id"] not in sub_ids]
            ass_files = [a for a in ass_files if lang(a[0]) not in KOR]
            ret_sub = ret_sub + [(x, "ancienne piste coréenne (remplacée depuis le module Coréen)", True) for x in anciens]
            sub_ids |= {x["id"] for x in anciens}
            gardes = [x for x in gardes if x["id"] not in sub_ids]
            log("  coréen : remplacement demandé, ancienne(s) piste(s) retirée(s) : " + (", ".join(f"{x['id']} « {name(x) or x['codec']} »" for x in anciens) or "aucune"))
        # tri : forcé FR, FR complet, EN
        ass_files.sort(key=lambda x: (lang(x[0]) not in FR, canadien(x[0])[0], not is_forced(x[0]), x[0]["id"]))
        forced_fr_ass = next((a for a in ass_files if lang(a[0]) in FR and is_forced(a[0]) and not canadien(a[0])[0]), None) \
            or next((a for a in ass_files if lang(a[0]) in FR and is_forced(a[0])), None)
        # fichier déjà harmonisé (pas de nouvelle ASS) : le défaut va au forcé français de France existant, de préférence en ASS
        # 05/12 : aussi quand de nouvelles ASS sont faites sans forcé parmi elles (Avatar 2025 : forcés en PGS seulement → aucun défaut)
        defaut_exist = None
        if forced_fr_ass is None:
            nbf = lambda t: int(t["properties"].get("tag_number_of_frames") or 0)
            fr_forces = [t for t in gardes if lang(t) in FR and (is_forced(t) or (0 < nbf(t) < 300 and any(
                x is not t and lang(x) in FR and nbf(x) > 5 * nbf(t) for x in subs)))]       # forcé non signalé (05/12)
            fr_forces.sort(key=lambda t: (canadien(t)[0], est_pgs(t), not t["codec"].startswith("SubStation"), t["id"]))
            defaut_exist = fr_forces[0] if fr_forces else None
        # 07/12 (règle de l'utilisateur) : la piste coréenne porte aussi les forcés français, en haut de l'écran ; le forcé garde sa piste
        ko_fusion = set()
        ko_cibles = [a for t, a in ass_files if lang(t) in KOR]
        if ko_pistes or ko_cibles:
            force_txt = ""
            if forced_fr_ass is not None:
                force_txt = forced_fr_ass[1].read_text(encoding="utf-8", errors="replace")
            elif defaut_exist is not None and defaut_exist["codec"].startswith(("SubStation", "SubRip")):
                fx = work / f"force{defaut_exist['id']}.{'ass' if defaut_exist['codec'].startswith('SubStation') else 'srt'}"
                run(["mkvextract", str(enc), "tracks", f"{defaut_exist['id']}:{fx}"])
                if fx.suffix == ".srt" and fx.exists():
                    fa = fx.with_suffix(".ass")
                    if run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(fx), "-c:s", "ass", "-f", "ass", str(fa)]).returncode == 0:
                        fx = fa
                if fx.suffix == ".ass" and fx.exists():
                    force_txt = fx.read_text(encoding="utf-8-sig", errors="replace")
            for f in ([p for p, _ in ko_pistes] + ko_cibles) if force_txt else []:
                txt, n = coreen.ajouter_force_fr(f.read_text(encoding="utf-8"), force_txt, STYLE)
                if n:
                    f.write_text(txt, encoding="utf-8")
                    ko_fusion.add(str(f))
                    log(f"  coréen : {n} forcés français ajoutés en haut de l'écran (le forcé garde sa piste)")
            ko_pistes = [(p, "Coréen + forcés FR (ASS)" if str(p) in ko_fusion else nm) for p, nm in ko_pistes]
        for f, _ in ko_pistes:   # 08/12 : réplique au-delà de la fin du film (crédit du traducteur, Deadpool : +37 s) : coupée à la fin
            txt, n_c, n_r = coreen.couper_fin(f.read_text(encoding="utf-8"), dur0)
            if n_c or n_r:
                f.write_text(txt, encoding="utf-8")
                log(f"  coréen : {n_c} réplique(s) raccourcie(s) et {n_r} retirée(s), elles dépassaient la fin du film ({dur0:.1f} s)")
        hdr_rempl = []      # 15/12 : (piste du fichier, copie réglée pour le HDR) : la copie prend sa place
        if HDR:
            for f in [a for _, a in ass_files] + [p for p, _ in ko_pistes]:
                txt, fait = hdr_st.assombrir_ass(f.read_text(encoding="utf-8", errors="replace"))
                if fait:
                    f.write_text(txt, encoding="utf-8")
            cibles = [t for t in gardes if t["codec"].startswith("SubStation") or est_pgs(t)] if HDR_A_FAIRE else []
            if cibles:
                ext_h = {t["id"]: work / f"h{t['id']}.{'ass' if t['codec'].startswith('SubStation') else 'sup'}" for t in cibles}
                run(NICE + ["mkvextract", str(enc), "tracks"] + [f"{i}:{x}" for i, x in ext_h.items()])
                bilan = []
                for t in cibles:
                    x = ext_h[t["id"]]
                    if not x.exists() or not x.stat().st_size:
                        fail(f"extraction de la piste {t['id']} pour le réglage HDR des sous-titres")
                    if x.suffix == ".ass":
                        txt, fait = hdr_st.assombrir_ass(x.read_text(encoding="utf-8-sig", errors="replace"))
                        if fait:
                            x.write_text(txt, encoding="utf-8")
                        bilan.append(f"{t['id']} ASS " + ("à 64 %" if fait else "déjà réglée"))
                    else:
                        d, niv, fait = hdr_st.assombrir_sup(x.read_bytes())
                        if fait:
                            x.write_bytes(d)
                        bilan.append(f"{t['id']} PGS " + (f"{round(niv * 100)} % -> 64 %" if fait else
                                                          f"laissé ({'déjà à ' + str(round(niv * 100)) + ' %' if niv else 'aucune image lue'})"))
                    if fait:
                        hdr_rempl.append((t, x))
                log("  HDR : sous-titres du fichier ramenés à 64 % du blanc : " + " ; ".join(bilan))
            if ass_files or ko_pistes:
                log(f"  HDR : nouvelles pistes ASS à 64 % du blanc ({len(ass_files) + len(ko_pistes)})")
        mux = ["mkvmerge", "-o", str(work / "final.mkv")]
        if (ass_files or ko_fusion) and FONT.exists() and not any(a.get("file_name", "").lower().startswith("trebucbd") for a in ei.get("attachments", [])):
            mux += ["--attachment-name", "trebucbd.ttf", "--attachment-mime-type", "font/ttf", "--attach-file", str(FONT)]
        if (ko_pistes or ko_police) and coreen.FONT.exists() and not any(a.get("file_name", "").lower().startswith("nanumgothic") for a in ei.get("attachments", [])):
            mux += ["--attachment-name", coreen.FONT.name, "--attachment-mime-type", "font/ttf", "--attach-file", str(coreen.FONT)]
        if not has_marker(ei):
            mux += ["--attachment-name", MARKER_NAME, "--attachment-mime-type", "text/plain", "--attach-file", str(MARKER)]
        if HDR and not hdr_st.marque(ei):
            mh = work / hdr_st.MARQUEUR_NOM
            mh.write_text(hdr_st.MARQUEUR_TXT, encoding="utf-8")
            mux += ["--attachment-name", hdr_st.MARQUEUR_NOM, "--attachment-mime-type", "text/plain", "--attach-file", str(mh)]
        # drapeaux des pistes d'origine
        if fr_audio:
            for t in audio: mux += ["--default-track-flag", f"{t['id']}:{'yes' if t is fr_audio[0] else 'no'}"]
        if ass_files:
            for t in gardes: mux += ["--default-track-flag", f"{t['id']}:{'yes' if t is defaut_exist else 'no'}"]
        elif ret_sub or defaut_exist:
            for t in gardes: mux += ["--default-track-flag", f"{t['id']}:{'yes' if t is defaut_exist else 'no'}"]
        for t in gardes:   # ASS d'un passage précédent nommées « … (SRT) (ASS) » : on remet le nom au propre
            if t["codec"].startswith("SubStation") and name(t) and (nom_sans_format(name(t)) or "Complets") + " (ASS)" != name(t):
                mux += ["--track-name", f"{t['id']}:{(nom_sans_format(name(t)) or 'Complets') + ' (ASS)'}"]
        if retrait:
            mux += ["--audio-tracks", "!" + ",".join(str(t["id"]) for t, _, _ in retrait)]
        if ret_sub or hdr_rempl:
            mux += ["--subtitle-tracks", "!" + ",".join(str(t["id"]) for t in [x[0] for x in ret_sub] + [x[0] for x in hdr_rempl])]
        mux.append(str(enc))
        for t, ass in ass_files:
            isf = is_forced(t); dflt = forced_fr_ass is not None and t is forced_fr_ass[0]
            nm = (nom_sans_format(name(t)) or ("Forcés" if isf else "Complets")) + " (ASS)"
            if str(ass) in ko_fusion:
                nm = "Coréen + forcés FR (ASS)"
            mux += ["--language", f"0:{lang(t)}", "--track-name", f"0:{nm}", "--default-track-flag", f"0:{'yes' if dflt else 'no'}",
                    "--forced-display-flag", f"0:{'yes' if isf else 'no'}", str(ass)]
        for f, nm in ko_pistes:
            mux += ["--language", "0:kor", "--track-name", f"0:{nm}", "--default-track-flag", "0:no", "--forced-display-flag", "0:no", "--sub-charset", "0:UTF-8", str(f)]
        for t in ext_t:   # le SRT validé lui-même, gardé à côté de son ASS comme pour les pistes du film
            mux += ["--language", f"0:{lang(t)}", "--track-name", f"0:{name(t)}", "--default-track-flag", "0:no",
                    "--forced-display-flag", f"0:{'yes' if is_forced(t) else 'no'}", "--sub-charset", "0:UTF-8", t["ext"]]
        pos_h = {}
        for t, x in hdr_rempl:   # copie réglée pour le HDR : mêmes langue, nom (remis au propre comme plus haut) et drapeaux
            nm = name(t)
            if t["codec"].startswith("SubStation") and nm:
                nm = (nom_sans_format(nm) or "Complets") + " (ASS)"
            dflt = (t is defaut_exist) if (ass_files or ret_sub or defaut_exist is not None) else bool(t["properties"].get("default_track"))
            pos_h[t["id"]] = f"{1 + len(ass_files) + len(ko_pistes) + len(ext_t) + len(pos_h)}:0"
            mux += ["--language", f"0:{lang(t)}", "--track-name", f"0:{nm}", "--default-track-flag", f"0:{'yes' if dflt else 'no'}",
                    "--forced-display-flag", f"0:{'yes' if t['properties'].get('forced_track') else 'no'}",
                    "--hearing-impaired-flag", f"0:{'yes' if t['properties'].get('flag_hearing_impaired') else 'no'}"]
            if x.suffix == ".ass":
                mux += ["--sub-charset", "0:UTF-8"]
            mux.append(str(x))
        order = [f"0:{t['id']}" for t in tracks if t["type"] == "video"]
        if VIDEO_EXT:   # entrée vidéo à part, en dernier dans la commande, en premier dans le fichier
            mux += list(VIDEO_EXT["args"])
            order = [f"{1 + len(ass_files) + len(ko_pistes) + len(ext_t) + len(hdr_rempl)}:{VIDEO_EXT['tid']}"] + order
        aud = fr_audio + [t for t in audio if t not in fr_audio] if fr_audio else audio
        order += [f"0:{t['id']}" for t in aud]
        order += [f"{i + 1}:0" for i in range(len(ass_files))]
        order += [pos_h.get(t["id"], f"0:{t['id']}") for t in tracks if t["type"] not in ("video", "audio") and t["id"] not in sub_ids]
        order += [f"{len(ass_files) + len(ko_pistes) + i + 1}:0" for i in range(len(ext_t))]
        order += [f"{len(ass_files) + i + 1}:0" for i in range(len(ko_pistes))]
        mux += ["--track-order", ",".join(order)]
        r = run(mux)
        if r.returncode not in (0, 1): fail("mkvmerge : " + (r.stdout + r.stderr)[-400:])
        final = work / "final.mkv"
        log(f"Remux : {len(ass_files)} piste(s) ASS ajoutée(s), audio FR par défaut : {'oui' if fr_audio else 'non (ordre inchangé)'}, "
            f"sous-titre forcé FR par défaut : {'oui' if (forced_fr_ass or defaut_exist is not None) else 'non'}" + (f", {len(retrait)} piste(s) audio retirée(s) (VFQ / audiodescription)" if retrait else "")
            + (", sous-titres coréens ajoutés (ASS)" if ko_pistes else "")
            + (", coréen NON intégré (synchro ou texte douteux, copie dans MouFlencoder/Coreen-a-verifier)" if ko_doute else "")
            + (f", {len(ret_sub)} sous-titre(s) retiré(s) (gardés : français de France, VO, coréen)" if ret_sub else "")
            )
    else:
        if not has_marker(mkvinfo(enc)):
            r = run(["mkvpropedit", str(enc), "--attachment-name", MARKER_NAME, "--attachment-mime-type", "text/plain",
                     "--add-attachment", str(MARKER)])
            if r.returncode != 0: fail("marqueur : " + r.stdout[-300:])

    # ---------- contrôles ----------
    pf = probe(final); fi = mkvinfo(final)
    cnt = lambda i, ty: sum(1 for t in i["tracks"] if t["type"] == ty)
    dur1 = float(pf["format"]["duration"])
    ecart_ret = 0.0   # pistes retirées plus longues que le reste (VFQ, audiodescription, sous-titre) : le fichier raccourcit d'autant
    if profil == "series":
        ids_ret = {t["id"] for t, _, _ in retrait} | {t["id"] for t, _, _ in ret_sub}
        da, db = duree_pistes(ei), duree_pistes(ei, ids_ret)
        if ids_ret and da and db:
            ecart_ret = da - db
    if abs(dur0 - ecart_ret - dur1) > 1.5:
        fail(f"durée différente ({dur0:.1f} s -> {dur1:.1f} s" + (f", dont {ecart_ret:.1f} s dus aux pistes retirées" if ecart_ret > 0.05 else "") + ")")
    if ecart_ret > 1.5: log(f"Durée : {dur0:.1f} s -> {dur1:.1f} s, écart dû aux pistes retirées (plus longues que le reste)")
    if cnt(fi, "video") != cnt(mi, "video") + (1 if VIDEO_EXT else 0) or cnt(fi, "audio") != cnt(mi, "audio") - len(retrait): fail("nombre de pistes vidéo/audio différent")
    n_ret_sub = len(ret_sub) if profil == "series" else 0
    n_vtt = 0 if REMUX else len(webvtt_doublons(mi))   # encodage : écartés par ffmpeg avant media.py (remux : déjà dans ret_sub)
    if cnt(fi, "subtitles") < cnt(mi, "subtitles") - n_ret_sub - n_vtt: fail("des sous-titres ont disparu")
    if not has_marker(fi): fail("marqueur absent")
    if KO and profil == "series" and not any(c.startswith("SubStation") for c, _ in coreen.pistes_coreennes(final)): fail("sous-titres coréens absents du fichier final")
    if REMUX and (retrait or (profil == "series" and ret_sub)):   # pistes retirées : toutes les autres sont là (mêmes codecs, langues, noms), taille = original moins les pistes retirées
        ret_ids = {t["id"] for t, _, _ in retrait} | {t["id"] for t, _, _ in (ret_sub if profil == "series" else [])}
        nom_sig = lambda t: nom_sans_format(t["properties"].get("track_name")) if t["codec"].startswith("SubStation") else t["properties"].get("track_name") or ""   # ASS renommées au passage
        sig = lambda i, sauf=(): sorted((t["type"], t["codec"], t["properties"].get("language"), nom_sig(t)) for t in i["tracks"] if t["id"] not in sauf)
        avant, apres = sig(mi, ret_ids), sig(fi)
        manque = [x for x in avant if x not in apres or apres.remove(x)]
        if manque: fail("pistes manquantes après le retrait : " + str(manque)[:200])
        rb = sum(int(t["properties"].get("tag_number_of_bytes") or 0) for t in mi["tracks"] if t["id"] in ret_ids)
        ratio = final.stat().st_size / max(1, st.st_size + (VIDEO_EXT or {}).get("octets", 0) - rb)
        if rb and not 0.97 <= ratio <= 1.03: fail(f"taille de sortie inattendue après retrait ({ratio * 100:.1f} % de l'attendu)")
        if not rb and final.stat().st_size < (st.st_size + (VIDEO_EXT or {}).get("octets", 0)) * 0.5: fail("taille de sortie inattendue après retrait")
    elif REMUX:   # remux seul : même taille à quelques pour cent près (pistes ASS, police, marqueur) ; un TS, MP4 ou AVI change de conteneur
        ratio = final.stat().st_size / (st.st_size + (VIDEO_EXT or {}).get("octets", 0))
        lo, hi = (0.97, 1.03) if SRC.suffix.lower() == ".mkv" else (0.70, 1.08)
        if not lo <= ratio <= hi:
            # un MKV écrit par ffmpeg (Lavf) a souvent 3 à 8 % d'enveloppe en plus : mkvmerge la retire sans rien perdre.
            # On l'accepte seulement si chaque piste d'origine se retrouve avec exactement le même nombre de paquets.
            pq = lambda p: sorted((x["codec_type"], x.get("codec_name", "?"), x.get("nb_read_packets")) for x in js(["ffprobe", "-v", "error", "-count_packets", "-show_entries", "stream=codec_type,codec_name,nb_read_packets", "-of", "json", str(p)])["streams"])
            avant, apres = pq(SRC), pq(final)
            manque = [x for x in avant if x not in apres or apres.remove(x)]
            if manque or SRC.suffix.lower() != ".mkv" or ratio < 0.85: fail(f"taille de sortie inattendue ({ratio * 100:.1f} % de l'original)")
            log(f"taille {ratio * 100:.1f} % de l'original, mais toutes les pistes ont le même nombre de paquets : enveloppe MKV allégée")
    elif final.stat().st_size >= st.st_size: fail("fichier de sortie plus gros que l'original")
    if POST:
        OUTFILE.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(final), str(OUTFILE))
        dest = OUTFILE
    else:
        OUTDIR.mkdir(parents=True, exist_ok=True)
        dest = OUTDIR / SRC.name
        shutil.move(str(final), str(dest))
    log(f"OK : {st.st_size // 2**20} Mo -> {dest.stat().st_size // 2**20} Mo (-{100 - dest.stat().st_size * 100 // st.st_size} %) | pistes sous-titres {cnt(mi, 'subtitles')} -> {cnt(fi, 'subtitles')}")
    log(f"Sortie : {dest}")
finally:
    shutil.rmtree(work, ignore_errors=True)
