# NLLB-200 600M (CTranslate2, int8)

Modèle par défaut de `trad/traduire.py` : contrôle de tout le texte coréen dans le module « Coréen ».
Non versionné (environ 600 Mo). Conversion depuis Hugging Face, dans un environnement à part :

```bash
python3 -m venv trad/venv-nllb
trad/venv-nllb/bin/pip install ctranslate2 transformers torch sentencepiece
cd trad && venv-nllb/bin/ct2-transformers-converter --model facebook/nllb-200-distilled-600M \
  --output_dir modeles/nllb600/model --quantization int8 \
  --copy_files tokenizer.json sentencepiece.bpe.model special_tokens_map.json tokenizer_config.json
```

À l'usage, `trad/venv` n'a besoin que de `ctranslate2` et `sentencepiece`.
Modèle sous licence CC-BY-NC 4.0 (Meta) : usage non commercial.
