# Historique

## 1.61 — 27 décembre 2026

- Sous-titres français / anglais : les films qui n'en ont **aucun** (ni texte ni image) sont maintenant cherchés aussi. Sans référence dans le fichier, le sous-titre est calé sur la voix du film (débuts des paroles, puis la part du temps des répliques qui tombe sur des paroles) ; il est toujours « à vérifier » : la page montre des images du film avec la réplique incrustée. Les films qui n'ont pas encore de coréen passent d'abord.
- Coréen : un film renommé par la 1.60 (langue ou codecs corrigés dans le nom) était perdu par le suivi de l'intégration, et sa fiche retombait en « prêt » ou « refusé » alors que la piste était intégrée ; le film est maintenant retrouvé par le registre (ancien nom → nouveau nom).
- Coréen : compteurs de la page corrigés (« Terminés 0 », « En cours » gonflé par les sous-titres de réserve des films déjà servis).

## 1.60 — 26 décembre 2026

- Nom des films : après une conversion HDR10+ → Dolby Vision, le nom indique « DV » (par exemple `DV.HDR10Plus`). Les codecs audio du nom suivent les vraies pistes, la VF d'abord ; la team d'origine est toujours gardée. En cas de nom ambigu (bloc collé, langue voisine, canaux écrits avant le codec), le nom n'est pas touché.
- Renommage : les fichiers annexes (.nfo, images) suivent le film ; les identifiants TMDb/IMDb et l'état de lecture de chaque utilisateur Emby sont notés avant puis remis sur le nouvel élément si besoin.
- Registre : le chemin est mis à jour après renommage pour les travaux Dolby Vision et Pistes aussi.

## 1.59 — 25 décembre 2026

- HDR10+ → Dolby Vision : faux refus « décalage » corrigé.
- Coréen : les lots continus ne se bloquent plus sur les fiches jugées inutiles.

## 1.58 — 24 décembre 2026

- Dolby Vision : le compte rendu d'un hybride ou d'une couche générée depuis le HDR10+, une fois le fichier fabriqué, ne dit plus « l'hybride peut être fabriqué » / « une couche peut être générée » : il dit ce qui a été fait et vérifié.

## 1.57 — 24 décembre 2026

- Dolby Vision : nouvel outil **« HDR10+ → Dolby Vision »**. Emby marque « HDR 10 » les HDR10 simples comme les HDR10+ : MouFlencoder lit une seule image de chaque fichier HDR10 (une fois, gardée tant que le fichier ne change pas) pour repérer ceux qui ont du HDR10+. Pour chacun, un seul bouton : analyser, copie de test, puis remplacer (couche générée depuis le HDR10+, avec tous les contrôles) ; les épisodes d'une série sont regroupés, avec un bouton pour toute la série.
- Recherche de versions : la Corbeille et « Remplaces » de MouFlencoder sont fouillées aussi. Sous la recherche de « Contrôler », un bloc **« Toutes les versions en stock »** liste chaque version trouvée (médiathèque, téléchargements, poubelles, Corbeille) avec son type (Dolby Vision, HDR10+, HDR10) et deux boutons pour la mettre dans l'hybride.
- Hybride : refus de remplacer un fichier de base rangé dans la Corbeille (copie de test seulement).

## 1.56 — 21 décembre 2026

- **17/12** — Pistes : une piste sans perte (TrueHD, DTS-HD MA) passe toujours devant une piste compressée de la même langue ; à note proche, le nombre de canaux et l'Atmos départagent (1.55).
- **21/12** — Dolby Vision : **réglages de la couche et lumière réelle de l'image** (voir [docs/DOLBY-VISION.md](docs/DOLBY-VISION.md), partie 12) :
  - version CM, trims (L2/L8) et L6 comparés aux étiquettes HDR10 du fichier, à chaque contrôle ;
  - lumière de l'image mesurée en nits (une image par seconde) pendant la relecture du contrôle, sans lecture de plus, avec sa courbe dans la page ;
  - graphiques L1, L2 et HDR10+ (`dovi_tool plot`, `hdr10plus_tool plot`) ;
  - hybrides : L6 aligné sur le HDR10 de la base ; version CM, trims et L6 vérifiés dans le fichier fabriqué.

## 1.54 — 15 décembre 2026

Du 5 au 15 décembre : Dolby Vision plus fin, sous-titres (coréen, PGS, HDR) et traitement automatique. Détail DV dans [docs/DOLBY-VISION.md](docs/DOLBY-VISION.md).

- **05/12** — Dolby Vision :
  - **couche d'un autre épisode** reconnue (repères de plan identiques à une couche déjà contrôlée) : « couche à refaire » au lieu d'un faux glissement (1.23) ;
  - **source en profil 5** pour un hybride : couche convertie en 8.1, suivi de luminosité à la place du contrôle des couleurs ; outil pour juger une source sur un téléchargement partiel (1.24) ;
  - **hybride d'une saison entière**, avec choix des meilleures pistes pour toute la saison (1.25).
- **05/12** — Sous-titres en image (PGS) : SRT français, anglais et forcé cherchés en ligne, calés sur les temps des PGS, posés à côté du film pour réglage à l'œil, puis intégrés. Règle des forcés VFQ.
- **07/12** — Coréen : forcés français en haut de la piste coréenne. Traduction de contrôle par NLLB-200 (600M pour le contrôle, 1.3B pour les exemples). Page « Sous-titres » : un film à valider à la fois.
- **08/12** — L'Atelier devient la page **Pistes** : calage au son sur trois passages (quelques secondes au lieu d'une relecture complète de l'image), refus immédiat si les durées diffèrent de plus d'une minute. Liste des films sans coréen (une requête Emby).
- **09/12** — Dolby Vision : couche **décalée partout sauf le générique** reconnue (trois preuves) et réparée ; le contrôle final tolère ce même passage. Coréen : lots de recherche en continu, jour et nuit.
- **15/12** :
  - faux « piste introuvable » après un remux coréen : nouvelles tentatives pendant 10 min avant l'erreur (1.52) ;
  - **sous-titres HDR / Dolby Vision à 64 % du blanc** (ASS et PGS, une seule fois par fichier, réglage QTZ) (1.53) ;
  - **traitement automatique des nouveaux fichiers** : épisodes encodés ou harmonisés, films harmonisés, contrôle des fichiers abîmés avant tout traitement, ligne dans le bilan Telegram (1.54).

## 1.22 — 4 décembre 2026

Trois semaines de travail sur le **Dolby Vision**, plus plusieurs modules nouveaux. Le détail technique du DV est dans [docs/DOLBY-VISION.md](docs/DOLBY-VISION.md).

- **26/11 → 29/11** — Module Dolby Vision :
  - contrôle de chaque couche contre les vraies coupes de l'image ;
  - verdicts OK / DECALE / VARIABLE / MONTAGE / INCOMPATIBLE / INCERTAIN / GENEREE ;
  - réparation par carte image → image ;
  - hybride entre deux releases, avec HDR10+ recalé ;
  - AV1 profil 10 ;
  - file propre qui partage la place avec l'encodage.
- **28/11** — Extraction par `mkvextract`, au lieu de `hevc_mp4toannexb` qui recopiait un mauvais PPS. Vérification de **l'image décodée au pixel** (framemd5 sur 3 passages) avant tout remplacement. `-fps_mode passthrough` sur les cadences arrondies.
- **29/11** — Deux preuves exigées pour un verdict négatif : repères de plan, plus réglages L1, plus suivi de luminosité et scènes HDR10+. Génération d'une couche depuis le HDR10+. Images de preuve.
- **30/11** — Horodatages d'origine conservés : `timestamps_v2`, puis `--timestamps`, puis `mkvpropedit default-duration`. Gardien anti-gel. Le dernier contrôle suit les renommages.
- **02/12** — Module Coréen : recherche, synchro et intégration des sous-titres coréens, avec écran de vérification et traduction de contrôle.
- **03/12** :
  - écriture unique (vidéo, couche et pistes en un seul remux) ;
  - Atelier de pistes ;
  - détection des minutages en double ;
  - gardien des sagas Emby ;
  - reconnaissance des génériques (chapitres et images) et des « bulles » ;
  - reconnaissance du glissement ;
  - **refonte de la page DV** (À faire / En cours / Terminé, un conseil et un seul bouton par fichier) ;
  - **relecture des RPU image par image** quand `dovi_tool extract-rpu` en perd (MKV aux horodatages abîmés), avec contrôle CRC32 de chaque RPU ;
  - numéro de version affiché.
- **04/12** — Le nom des films suit les pistes après harmonisation (« VF2 » → « VFF », bloc audio corrigé, VF d'abord). Les recontrôles passent automatiquement en tête de file.

## 1.0.0 — novembre 2026

Première version publique, après trois semaines en production sur une médiathèque de 51 To.

- **07/11** — Naissance : remplace Tdarr. Encodage `hevc_vaapi` 10 bits, file, registre, Corbeille, règles Tempo, garde thermique, interface web, première connexion depuis la page.
- **07/11** — Décodage GPU quand la source le permet : temps processeur divisé par 15, puce passée de ~90 à ~60 °C.
- **09/11** — Audit de 439 remplacements (0 problème) ; B-frames ; contrôle du nombre d'images ; alertes Telegram ; renommage Sonarr/Radarr.
- **10/11** — Abandon du qp fixe : **taille visée** par épisode (375 Mo / 22 min) + plafond de qualité `qp_max`.
- **13/11** — Repli `-reinit_filter 0` pour les sources dont la colorimétrie change en cours de flux.
- **14/11** — Saut automatique des sources sans gain possible (x265 léger, audio lourd) ; définition et état « traité » dans la Médiathèque.
- **16/11** — Application installable (PWA) ; tris multiples ; voie de décodage mixte GPU/processeur (un épisode : 20 min → 6 min).
- **17/11** — **Harmonisation des pistes sans réencodage** (HDR10 et Dolby Vision conservés) ; vraie pause qui gèle ffmpeg ; conversion M4V/MP4/TS/AVI en MKV avec contrôle strict des images.
- **18/11** — Médiathèque en cartes sur téléphone ; boutons « Ajouter » et « Harmoniser » par série et par saison.
- **19/11** — Calcul du qp avec l'audio propre à chaque fichier (erreur moyenne −3,25 → −0,78 qp) ; 2e essai automatique si la sortie est trop grosse.
- **20/11** — Envois groupés vers Sonarr et Emby pendant les gros lots.
