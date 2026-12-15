# NLLB-200 1.3B (CTranslate2, int8)

Modèle des exemples traduits montrés à l'écran de vérification du module « Coréen » (`coreen.TRAD_EX`) :
français nettement plus juste que le 600M, pour environ 1,3 Go. Facultatif : sans lui, le 600M est utilisé.
Même conversion que `../nllb600/README.md`, avec un modèle NLLB-200 1.3B (par exemple `facebook/nllb-200-distilled-1.3B`)
et `--output_dir modeles/nllb13/model`. Fichiers attendus dans `model/` : `model.bin`, `config.json`,
`shared_vocabulary.json`, `sentencepiece.bpe.model`.
