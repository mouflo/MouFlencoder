"""Traduction coréen -> français, hors ligne, avec NLLB-200 600M (CTranslate2, CPU).
Sert seulement à l'écran de vérification du module « Coréen » : à lancer avec /opt/mouflencoder/trad/venv/bin/python.
Entrée (stdin) : liste JSON de répliques coréennes ; sortie (stdout) : liste JSON {"en": …, "fr": …} dans le même ordre.
"""
import json
import re
import sys
from pathlib import Path

import ctranslate2
import sentencepiece

# modèle : nllb600 par défaut (contrôle de tout le texte) ; nllb13 pour les exemples montrés à l'utilisateur (07/12 : français plus juste)
M = Path(__file__).resolve().parent / "modeles" / (sys.argv[1] if len(sys.argv) > 1 else "nllb600") / "model"
SRC = "kor_Hang"
CIBLES = {"fr": "fra_Latn", "en": "eng_Latn"}
REPETE = re.compile(r"(\b.{4,}?)(?:[\s,.]+\1){2,}", re.I)   # boucles de mots produites par le modèle


def charger():
    tr = ctranslate2.Translator(str(M), device="cpu", inter_threads=1, intra_threads=4)
    sp = sentencepiece.SentencePieceProcessor(model_file=str(M / "sentencepiece.bpe.model"))
    return tr, sp


def traduire_lignes(tr, sp, textes, cible):
    out = []
    for i in range(0, len(textes), 32):
        lot = textes[i:i + 32]
        sources = [[SRC] + sp.encode(t, out_type=str)[:120] + ["</s>"] for t in lot]
        res = tr.translate_batch(
            sources,
            target_prefix=[[cible]] * len(lot),
            beam_size=4 if len(textes) <= 50 else 2,   # peu de lignes (exemples) : recherche plus large
            max_batch_size=32,
            max_decoding_length=max(24, 3 * max(len(t) for t in sources)),
            repetition_penalty=1.2,
        )
        out += [REPETE.sub(r"\1…", sp.decode(r.hypotheses[0][1:]).replace("▁", " ").strip()) for r in res]
    return out


def main():
    lignes = [" ".join(str(x).split()) for x in json.load(sys.stdin)]
    tr, sp = charger()
    textes = [l or "." for l in lignes]
    fr = traduire_lignes(tr, sp, textes, CIBLES["fr"])
    en = traduire_lignes(tr, sp, textes, CIBLES["en"])
    json.dump([{"en": e, "fr": f} for e, f in zip(en, fr)], sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
