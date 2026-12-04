"""Traduction approximative coréen -> français, hors ligne (modèles Argos Translate : coréen -> anglais -> français, moteur CTranslate2).
Sert seulement à l'écran de vérification du module « Coréen » : à lancer avec /opt/mouflencoder/trad/venv/bin/python.
Entrée (stdin) : liste JSON de répliques coréennes ; sortie (stdout) : liste JSON {"en": …, "fr": …} dans le même ordre."""
import json
import re
import sys
from pathlib import Path

import ctranslate2
import sentencepiece

M = Path(__file__).resolve().parent / "modeles"


def charger(nom):
    return ctranslate2.Translator(str(M / nom / "model"), device="cpu", inter_threads=1, intra_threads=4), \
        sentencepiece.SentencePieceProcessor(model_file=str(M / nom / "sentencepiece.model"))


REPETE = re.compile(r"(\b.{4,}?)(?:[\s,.]+\1){2,}", re.I)   # « je ne suis pas sûr de ne pas être sûr de… » : le modèle boucle


def passe(modele, textes):
    """Par paquets de 32 répliques (tout d'un coup : plus de 8 Go de mémoire), réponse limitée à 3 fois la longueur de la réplique."""
    tr, sp = modele
    out = []
    for i in range(0, len(textes), 32):
        toks = [sp.encode(t, out_type=str)[:120] for t in textes[i:i + 32]]
        res = tr.translate_batch(toks, beam_size=2, max_batch_size=32, max_decoding_length=max(24, 3 * max(len(x) for x in toks)),
                                 repetition_penalty=1.2)
        out += [REPETE.sub(r"\1…", sp.decode(r.hypotheses[0]).replace("▁", " ").strip()) for r in res]
    return out


def main():
    lignes = [" ".join(str(x).split()) for x in json.load(sys.stdin)]
    en = passe(charger("ko_en"), [l or "." for l in lignes])
    fr = passe(charger("en_fr"), [e or "." for e in en])
    json.dump([{"en": e, "fr": f} for e, f in zip(en, fr)], sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
