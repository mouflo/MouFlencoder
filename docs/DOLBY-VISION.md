# Dolby Vision : les cas qui posaient problème et comment MouFlencoder les traite

Ce document résume un mois de travail (fin novembre à mi-décembre 2026) sur une médiathèque d'environ 1 300 films et épisodes en Dolby Vision. Il s'adresse à quelqu'un qui connaît déjà le sujet : RPU, profils, L1/L2/L5/L6, `dovi_tool`.

**Le point de départ.** Beaucoup de releases sont des hybrides : la vidéo d'un encodage (souvent un Blu-ray UHD en HDR10), plus la couche Dolby Vision d'une autre source (en général un WEB-DL). Si la couche est décalée de quelques images, l'image « pompe » à chaque changement de plan : la luminosité prévue pour le plan suivant arrive trop tôt, ou trop tard. On ne dispose jamais de la source d'origine. Tout doit donc être déduit du fichier lui-même.

---

## 1. Le principe du contrôle : comparer la couche à l'image

Une couche Dolby Vision bien faite marque chaque changement de plan : `scene_refresh_flag`, et un nouveau bloc L1 (min, moyenne et max de luminance). L'image, elle, a ses vraies coupes de plan, qu'on peut mesurer. Le contrôle compare les deux.

1. **Extraction de la couche** : une RPU par image, d'où on tire les repères de plan et la courbe L1.
2. **Mesure de l'image** : décodage de toutes les images au GPU (VAAPI), réduites en luminance 64×36. On en déduit la liste des vraies coupes.
3. **Recalage** : pour chaque décalage de −300 à +300 images, on compte les repères de la couche qui tombent pile sur une vraie coupe. Le décalage qui gagne donne le verdict.
   - Convention : décalage = image vidéo − image couche.
   - Le score s'exprime en « % des plans pile ».
   - Un bon fichier se situe entre 70 et 98 %. Les films très sombres ou en plan-séquence sont plus bas.
4. **Second avis par la luminosité** : la moyenne L1 de la couche doit suivre la luminosité réellement mesurée.
   - Corrélation ≥ 0,15 avec un pic net : la couche suit.
   - Une couche d'un autre montage tombe à ≤ 0,03.
   - Ce n'est jamais le seul juge.

Pour un épisode 4K, le contrôle prend environ 3 minutes, dont 90 % pour le décodage. Tous les fichiers sont contrôlés, jamais un échantillon : une saison sort sur plusieurs mois, et un bon épisode ne garantit pas les autres.

### Les verdicts

| Verdict | Sens | Suite |
|---|---|---|
| **OK** | Couche calée, même montage | rien |
| **DECALE** | Décalage constant de N images | réparation automatique |
| **VARIABLE** | Décalage qui change par morceaux (montage d'une autre version, pubs coupées) | réparation par morceaux |
| **MONTAGE** | Durées différentes (version longue contre version cinéma) | accepté si les réglages L1 collent, sinon refusé |
| **INCOMPATIBLE** | La couche ne correspond pas à cette vidéo | retrait de la couche ou génération |
| **INCERTAIN** | Les preuves se contredisent | décision humaine, avec images à l'appui |
| **GENEREE** | Couche « fabriquée » : L1 presque fixe, repères réguliers | pas fausse, mais sans intérêt comme source d'hybride |

**Un verdict négatif exige deux preuves qui concordent** : les repères de plan ET les changements de réglage L1, alignés sur leurs propres positions. S'il y a du HDR10+ dans le fichier, ses scènes servent de troisième témoin. En cas de désaccord, le verdict est INCERTAIN et rien n'est fait automatiquement. `decider()` se rejoue depuis le cache des mesures, ce qui permet de tester toute nouvelle règle sur tous les fichiers déjà mesurés (banc d'essai) avant de la mettre en service.

---

## 2. Mesurer juste avant de juger

Une bonne partie des « couches décalées » venaient en fait de la mesure. Chaque piège ci-dessous a produit de faux verdicts avant d'être corrigé.

### 2.1 ffmpeg ajoutait une image (cadences arrondies)
Des WEB-DL déclarent une cadence arrondie (2997/125 au lieu de 30000/1001). En sortie `-f rawvideo`, ffmpeg dupliquait une image dès le début : 241 images au lieu de 240 sur 10 s. Toute la mesure était décalée d'une image, d'où un faux « couche en avance de 1 image ». La réparation aurait créé le décalage. Le contrôle d'image l'a refusée.
**Correctif** : `-fps_mode passthrough`. Repère rapide d'une mesure fausse : nombre d'images mesuré ≠ `tag_number_of_frames` de mkvmerge.

### 2.2 Le PPS du conteneur n'est pas celui du flux
Sur certains encodages, le PPS stocké dans le `hvcC` du MKV diffère de celui présent dans le flux. Les lecteurs utilisent celui du flux. Or `ffmpeg -bsf:v hevc_mp4toannexb` recopie les jeux de paramètres du `hvcC` avant chaque image clé : le mauvais PPS gagne, et l'image devient une bouillie grise. 37 réparations ont été cassées ainsi, puis remises en place depuis la Corbeille.
**Correctif** : toujours extraire avec `mkvextract`. Et surtout : **toute fabrication est vérifiée par décodage**. On compare `framemd5` sur plusieurs passages, images identiques au pixel, et VPS/SPS/PPS en vigueur identiques.

### 2.3 `dovi_tool extract-rpu` perd des RPU (le faux « glissement »)
**Le cas** : Dexter New Blood (WEB Showtime) semblait avoir une couche qui glisse, de 0 s au début à 16 s à la fin.
**La cause** : le MKV avait des horodatages abîmés.
- 431 images étaient coupées en deux paquets : 82 711 paquets pour 82 280 images.
- Le flux contient bien une RPU par image, mais `extract-rpu` n'en rendait que 81 849.
- Chaque RPU perdue décalait tout ce qui suit.

**Le correctif** : relire la RPU de chaque image dans l'**ordre d'affichage** (`rpu_par_image`).
- Lecture du flux Annex B de `mkvextract` par blocs de 16 Mo.
- Calcul du POC de chaque image à partir des SPS, des PPS et des en-têtes de tranche.
- Tri sur (CVS, POC), puis une RPU par image. Si une image n'en a pas, elle reprend celle de la précédente.
- Chaque RPU est validée : préfixe `0x19`, octet final `0x80`, et CRC32 MPEG-2 sur le corps. Ce contrôle est nécessaire car une seule RPU abîmée faisait échouer toute l'extraction (cas de Pinocchio et Boston Strangler).
- Le `rpu.bin` reconstruit suit le format attendu par dovi_tool : `00 00 00 01` puis la NAL **sans** son en-tête `7C 01`.

**Déclenchement** : seulement quand la couche n'a pas autant d'images que la vidéo. C'est rapide, environ 7 s par épisode.

**Résultat** :
- Dexter était parfait depuis le début : de 91 à 98 % de plans pile sur les 10 épisodes.
- Même cas pour les quatre premiers Transformers en QTZ : GENEREE ou incertains, ils sont devenus OK (73 à 82 %).

**Leçon** : avant de conclure qu'une couche est mauvaise, vérifier que le nombre d'images de la couche est égal au nombre d'images de la vidéo. Sinon, soupçonner l'extraction avant le fichier.

### 2.4 Minutage en double
Le même défaut de conteneur, vu sous un autre angle. Un QTZ annonçait 208 804 images pour 206 370 lisibles. Un hybride construit sur ce minutage tassait la vidéo de 101 s.
**Correctif** : l'assemblage refuse d'avancer si le nombre de lignes de minutage (`timestamps_v2`) ne correspond pas au nombre d'images de la couche. Dans ce cas, l'analyse conseille d'inverser les rôles : garder ce fichier comme base, et prendre seulement les pistes de l'autre.

### 2.5 Durée du fichier ≠ durée de la vidéo
L'audio ou les sous-titres dépassent souvent la vidéo de plusieurs minutes. Un contrôle « en fin de film » calé sur la durée du fichier décodait alors hors de la vidéo, d'où un faux refus. On prend désormais la durée de la vidéo seule, avec une tolérance de ±4 images sur le positionnement.

### 2.6 Horodatages d'origine à la fabrication
- `--default-duration` régularise les horodatages : 35 ms d'écart en fin de film.
- `--timestamps` les garde, mais mkvmerge recalcule alors une cadence fausse : 23,81 i/s au lieu de 23,976. Ensuite, ffmpeg écrit un avertissement « non monotonically increasing dts » toutes les 5 s, ce qui a bloqué une mesure dont le tuyau stderr débordait.

**Recette retenue** : `mkvextract timestamps_v2`, puis `mkvmerge --timestamps`, puis `mkvpropedit --set default-duration=<valeur d'origine>`. Les erreurs de ffmpeg vont dans un fichier, plus jamais dans un tuyau.

---

## 3. Les faux décalages de fin : génériques et « bulles »

Beaucoup de couches « décalées » ne l'étaient qu'en toute fin de fichier, dans le générique. La couche du WEB-DL avait un générique un peu différent de celui du Blu-ray. Sans importance pour le spectateur.

- **Chapitres** : si le passage décalé tombe dans un chapitre nommé crédits, générique, end titles ou closing, le verdict reste OK.
- **Images** : quand il y a au moins deux morceaux, l'appli capture **systématiquement** quelques images du passage décalé et reconnaît un carton de générique. Critères :
  - au moins 85 % de pixels noirs ;
  - entre 0,1 et 6 % de pixels clairs ;
  - saturation ≤ 30 ;
  - au moins 20 % de traits fins.

  Il faut 3 images sur 4, et que le passage soit dans le dernier quart du film. 13 fichiers sont passés à OK ainsi (Avatar, Astérix, Unabomber, War Machine…), et les images restent visibles dans le rapport.
- **Fin seule** : un décalage limité à la dernière minute (moins de 2 min, 40 plans au plus), avec des réglages L1 corrects et la même longueur, compte comme OK.
- **Bulle** : un passage décalé de plus de 2 images qui revient ensuite au décalage de départ. Ce n'est pas un vrai changement de montage. Un VARIABLE devient alors INCERTAIN, sans réparation automatique.
- **Décalé partout, sauf le générique** : une couche décalée du même nombre d'images sur tout le film, avec un court passage de fin à un autre décalage. Exemple : un épisode de série avec les réglages à +32 images partout, les repères de plan à +32 sauf 25 s de générique à +92 (10 plans), la luminosité à +36. Le contrôle concluait « montage différent » et bloquait une réparation simple. Il faut maintenant trois preuves :
  - les changements de réglage d'un seul tenant (DECALE, au moins 60 % pile) ;
  - les repères de plan au même décalage dès le début, le passage différent dans les 15 derniers % du film, moins de 2 min et moins de 3 % des plans ;
  - la luminosité qui suit, à 12 images près.

  Le verdict devient DECALE, et la réparation applique le décalage principal. Au contrôle final, ce même passage de générique est toléré : début du film à 0 image, passage différent compris dans celui écarté au contrôle (5 s de marge), pas plus de plans que lui, et au moins 60 % des plans pile ailleurs. Sans cette règle, le contrôle final refusait une réparation réussie.

---

## 4. Le glissement : un vrai cas, mais rare

Une couche qui dérive progressivement, comme si la cadence était fausse. La reconnaissance :
- découpe en tranches de 2 minutes, avec le meilleur décalage de chaque tranche ;
- droite robuste à pente médiane, qui résiste aux tranches aberrantes ;
- seconde passe autour de cette droite.

Le verdict est INCOMPATIBLE avec la mention « glissement ». La réparation se fait par morceaux, d'abord en copie de test. Le seul cas observé, Dexter, venait en fait de l'extraction (voir 2.3), mais la reconnaissance reste en place.

### 4.1 Un faux glissement : la couche d'un autre épisode

Une saison de série WEB (16 fichiers, en couleur et en noir et blanc) : les épisodes 2 à 8 portaient tous la couche Dolby Vision de l'épisode 1, étirée (dernière RPU répétée) ou coupée à la longueur de l'épisode. Le HDR10+ des fichiers, lui, était bon. Sur un épisode, une droite trouvée par hasard dans les tranches donnait un faux « glissement », avec un recalage proposé à tort.

Avant de chercher un glissement, une couche INCOMPATIBLE est maintenant comparée aux couches déjà contrôlées (`couche_ailleurs()`) :
- au moins 90 % de repères de plan identiques sur la partie commune, et au moins 100 repères ;
- on ignore le même SxxEyy (autre version du même épisode) ; pour les films, seuls des films d'années différentes sont comparés ; les couches générées sont écartées ;
- chaque résultat garde une empreinte compressée des repères, car le cache des mesures est effacé après 10 jours.

Le conseil devient « Couche à refaire » : générée depuis le HDR10+ (section 6) ou retirée, jamais recalée. Sur tout le banc d'essai, la règle a reconnu exactement les 14 fichiers concernés, aucun autre.

**À retenir** : si plusieurs épisodes d'une même saison sont INCOMPATIBLE, penser d'abord à une couche recopiée.

---

## 5. Réparer une couche décalée

1. **Carte image → image** : pour chaque image de la vidéo, la RPU de la couche qui lui correspond.
2. **Reconstruction de la couche** : on réordonne les NAL de RPU selon la carte.
   - Pour une image vidéo sans RPU, on duplique la voisine. Sur les copies, `scene_refresh_flag` est remis à faux, sinon on crée de faux repères de plan.
   - La L5 (zone active) est recalculée d'après le cadrage mesuré : lignes et colonnes ≤ 100 sur 1023. `cropdetect` ne voyait pas les bandes noires à 0.
3. **Injection** : `dovi_tool remove` sur la vidéo, puis `inject-rpu`. Le HDR10+ éventuel est recalé avec la même carte, puis réinjecté.
4. **Écriture unique** : la vidéo et sa couche entrent directement dans le remux final, qui met aussi les pistes au propre. Le fichier n'est écrit qu'une fois.
5. **Vérification du fichier livré**, pas d'une copie intermédiaire :
   - la couche relue doit retomber sur les coupes de la base ;
   - l'image décodée doit être identique à l'original sur 3 passages ;
   - la cadence et le minutage doivent être ceux d'origine.
6. **Remplacement sûr** : l'original part dans une Corbeille, d'où on peut le restaurer. Une copie de test est possible avant tout remplacement.

Quand une couche est réparable, la réparation part tout de suite, en tête de file. Garde-fou : aucun automatisme si la mesure est douteuse, c'est-à-dire si le nombre d'images mesuré diffère de celui du conteneur.

---

## 6. Générer une couche depuis le HDR10+

Quand la couche est fausse mais que le fichier contient du HDR10+ correct (≥ 60 % de ses scènes sur les vraies coupes) :
- `dovi_tool generate` produit une couche CM v4.0 (`histogram99`) ;
- la L5 vient du cadrage mesuré, la L6 des métadonnées du fichier ;
- la couche est ensuite contrôlée et fabriquée comme une réparation.

Exemples :
- Les Ensorceleuses (1998) : couche fausse confirmée par 5 preuves, couche générée à 93 % de plans pile.
- Verity : couche refaite depuis le HDR10+.

---

## 7. Hybrides : prendre la couche d'une autre release

L'analyse donne une réponse avant tout travail lourd :
- **Rien de nouveau** : les couches sont extraites sans décoder, en environ 40 s pour les deux, puis comparées **dans l'ordre** (recouvrement des réglages L1). Si c'est la même couche déjà bien calée, ou si la couche source est générée, on s'arrête là.
- **Étalonnage** : 40 images alignées sont comparées sur la zone d'image utile commune aux deux fichiers. Ça évite qu'un cadrage 2160 avec bandes contre 1606 sans bandes fasse croire à deux étalonnages différents.
- **Défauts de conteneur** (environ 10 s) : nombre d'images, doublons de minutage, image décodée comparée à 3 endroits.
- **AV1 profil 10** (Netflix) : dovi_tool ne lit que le HEVC. On récupère donc la couche par un petit encodage x265 (`-dolbyvision 1`) qui la transporte, puis on l'extrait.

Quand les deux fichiers ont la même vidéo au pixel près, comme le QTZ et le D4RK des Transformers, refaire un hybride ne sert à rien. Il suffit de prendre les bonnes pistes : c'est le rôle de l'**Atelier de pistes**.
- Comparaison des pistes audio des deux fichiers (variante VFF/VFQ/VO, qualité, état du son).
- Calage **au son seulement**, sans relire l'image (depuis le 08/12) : trois passages de 30 s (à 20, 50 et 80 % du film), cherchés à ±10 s dans l'autre fichier, à 100 ms près ; chaque piste est ensuite affinée à 10 ms près. Le même décalage aux trois endroits signifie le même montage. Sinon, une scène manque d'un côté et une piste ne peut pas passer d'un bloc. Des durées qui diffèrent de plus d'une minute sont refusées tout de suite (version longue, par exemple).
- Remux final avec la vidéo et le Dolby Vision du fichier de base.

### 7.1 Source en profil 5 (WEB)

Un profil 5 (IPTPQc2, sans repli HDR10) ne peut pas servir tel quel : sa RPU est prévue pour une image IPT. Pour un hybride, la couche de la source est convertie en 8.1 (`dovi_tool -m 3`). Ce mode n'est appliqué qu'à la source d'un hybride, avec son propre dossier de cache. Le contrôle ou la réparation d'un fichier profil 5 lui-même gardent sa couche en profil 5 : une couche 8.1 sur une image IPT l'abîmerait.

Les couleurs d'une image IPT ne se comparent pas à celles d'une base HDR10. Pour une source P5, le contrôle des couleurs est donc remplacé par le suivi de luminosité (L1 contre image de la base). S'il ne conclut pas, l'analyse émet une réserve (« à regarder sur la télé »), jamais un refus.

**Juger une source avant de la télécharger** : une source WEB peut peser 50 Go. Un outil à part lit le début d'un téléchargement séquentiel partiel (1,5 à 2 Go) :
- il extrait la couche de ce début (convertie en 8.1 si besoin) ;
- il l'aligne sur les coupes de la base déjà mesurées ;
- il vérifie la luminosité et cherche une couche recopiée.

Validé sur trois cas : bon épisode (81 % de concordance), mauvais épisode (2 %), couche recopiée reconnue.

### 7.2 Une saison entière d'un coup

L'onglet Hybride accepte deux dossiers :
- les épisodes sont associés par leur numéro SxxEyy ;
- ceux dont la couche est déjà bonne (et le fichier inchangé depuis) sont écartés et affichés ;
- une analyse d'hybride par épisode, avec la comparaison des pistes audio et sous-titres ;
- les pistes se choisissent une fois pour toute la saison (cases communes), puis on fabrique des copies de test ou on remplace.

Seuls les épisodes HYBRIDE_OK sont fabriqués. Ceux avec réserves ou refusés restent dans « À faire », un par un.

**Piège** : l'harmonisation des pistes (remux) d'un fichier après son contrôle change sa taille, donc sa clé de cache. Un hybride sur cette base remesure alors l'image (une relecture).

---

## 8. Ce qui reste volontairement non réparé

- **La luminosité ne suit pas** (Hulk, Rambo Last Blood version longue) : couche d'un autre étalonnage ou d'un autre montage. On la retire (profil 8.1) ou on cherche une autre source.
- **Plan-séquence** (1917) : presque pas de coupes, donc un score de plans pile bas par nature. Ça se juge à l'œil.
- **Couches générées ou presque fixes** : elles ne sont pas fausses, elles n'apportent juste pas grand-chose.

---

## 9. Pourquoi on ne convertit pas systématiquement le profil 7 en profil 8

Le profil 7, celui des Blu-ray UHD, comporte deux couches :
- une couche de base (BL) en HDR10 ;
- une couche d'amélioration (EL), soit **MEL** (minimale, presque vide), soit **FEL** (complète : un résidu qui reconstruit une image en 12 bits).

La RPU décrit comment combiner les deux. Le profil 8.1 n'a qu'une couche, la BL, plus une RPU. `dovi_tool convert -m 2` passe du 7 au 8.1 en **jetant l'EL** et en adaptant la RPU.

**MouFlencoder ne convertit pas les fichiers en profil 7 de la médiathèque**, pour quatre raisons :

1. **Aucun gain pour une simple conversion.** La Shield, comme la plupart des lecteurs grand public, lit un profil 7 en MKV comme un 8.1 : BL plus RPU, en ignorant l'EL. Après une conversion qui jette l'EL, l'image affichée serait exactement la même.
2. **C'est irréversible.** Sur un FEL, l'EL est la seule trace de l'image 12 bits du disque. Certains lecteurs savent l'exploiter (CoreELEC sur Amlogic récent, lecteurs Blu-ray). La jeter, c'est fermer cette porte pour toujours. Sur un MEL, on ne perd rien, mais on ne gagne rien non plus.
3. **Une RPU de FEL n'est pas toujours juste sur la BL seule.** Sur certains disques, les métadonnées (notamment les L1) ont été calculées pour l'image reconstruite BL+EL. Appliquées à la BL seule, elles donnent un rendu un peu différent, parfois nettement plus sombre ou plus clair sur les titres où l'EL « éclaircit » l'image. La conversion n'arrange rien à ça. Elle grave seulement ce compromis dans le fichier.
4. **Réécrire 50 à 80 Go pour rien**, c'est de l'usure de disques. Chaque réécriture exige en plus toute la chaîne de vérification (image au pixel, cadence, couche relue).

**À ne pas confondre : exploiter le FEL, ce n'est pas convertir.** De bonnes équipes d'encodage (QTZ notamment) partent du Blu-ray complet, reconstruisent l'image entière (BL + FEL, en 12 bits), puis encodent *cette* image en profil 8.1, avec une RPU adaptée. Le FEL est alors « incrusté » dans la vidéo, et le gain profite à tous les lecteurs, y compris ceux qui ignorent l'EL. C'est un vrai progrès, mais il exige la source complète (60 à 90 Go) et un réencodage de la 4K, ce que MouFlencoder ne fait pas. D'où deux conséquences pratiques :
- une vidéo « FEL incrusté » reste toujours la base d'un hybride ou de l'Atelier de pistes ;
- un profil 7 FEL reçu tel quel est laissé intact, pour les lecteurs qui savent l'exploiter.

Pour savoir ce qu'on a : `dovi_tool info -s` affiche `Profile: 7 (FEL)` ou `Profile: 7 (MEL)`. Un MEL n'apporte rien.

**En revanche, la conversion est faite quand on reconstruit le fichier de toute façon** (réparation, génération, hybride). La nouvelle vidéo ne porte que la BL. Injecter une RPU de profil 7, qui annonce une EL et des paramètres de reconstruction NLQ, dans un flux qui n'a plus d'EL donnerait un fichier incohérent. On utilise donc `-m 2` : RPU en profil 8.1, cohérente avec un flux à une seule couche. L'interface l'indique clairement : « Profil 7 (Blu-ray complet) : converti en 8.1, la couche d'amélioration FEL/MEL est abandonnée (sans effet sur la Shield). »

---

## 10. En chiffres (mi-décembre 2026)

- **1 263** fichiers Dolby Vision contrôlés OK, sur 1 287 contrôlés (dernier contrôle de chaque fichier présent).
- Il reste des cas justifiés : 14 couches générées, 8 incompatibles et 2 incertains, recontrôlés après chaque correction de méthode.
- **Couches recopiées** : 14 épisodes d'une même saison reconnus (section 4.1), aucun faux positif sur le banc d'essai.
- **Game of Thrones (QTZ)** : 72 épisodes décalés de +71 à +73 images, tous réparés.
- **Fausses alertes évitées** :
  - 13 fichiers grâce à la reconnaissance du générique ;
  - 10 épisodes de Dexter et 4 Transformers grâce à la relecture image par image ;
  - 3 films grâce à `-fps_mode passthrough`.
- **Incidents** : un seul de grande ampleur, 37 réparations à l'image cassée à cause du PPS (voir 2.2). Les originaux ont été remis, et depuis, aucune fabrication ne sort sans vérification au pixel.

---

## 11. Sous-titres en HDR et Dolby Vision : 64 % du blanc

Un sous-titre est écrit en valeurs de code, pas en nits. Dans une vidéo PQ (HDR10, Dolby Vision), un blanc pur (code 100 %) demande environ 10 000 nits : la télé l'affiche au maximum de ce qu'elle sait faire, alors que l'image autour est souvent à 100 ou 200 nits. Les lecteurs comme Emby n'appliquent aucun réglage de luminosité aux sous-titres. Plus la télé est lumineuse (OLED récent), plus le texte éblouit.

Plusieurs releases de QTZ le signalent dans leurs notes : leurs sous-titres en HDR sont ramenés à un gris à 64 %. MouFlencoder fait de même (`hdr_st.py`) :
- **ASS** : les couleurs des styles (selon la ligne `Format`, y compris les couleurs SSA en décimal) et les balises `\c`, `\1c` à `\4c` des répliques sont multipliées par 0,64. Un repère dans `[Script Info]` évite de le faire deux fois.
- **PGS** : dans les segments de palette (PDS), on mesure le Y le plus utilisé parmi les couleurs claires et opaques (en lisant le RLE des images). S'il dépasse 70 %, Y, Cr et Cb sont réduits pour ramener ce niveau à 64 % ; un sous-titre déjà sombre est laissé tel quel.
- Concerne les fichiers HDR10, HLG et Dolby Vision, à chaque harmonisation, réparation ou ajout de sous-titres (coréen compris). Les pistes déjà dans le fichier ne sont traitées qu'une fois : un fichier joint `mouflencoder_sous_titres_hdr.marker` le note. La piste réglée remplace l'originale à la même place, avec la même langue, le même nom et les mêmes drapeaux.

En PQ, 64 % du code donne environ 350 nits. Si la télé ramène le blanc de référence à 203 nits, on est plutôt vers 70 nits. Sur un écran SDR (conversion par le lecteur), le texte paraît gris clair.

---

## 12. Réglages de la couche et lumière réelle de l'image (1.56)

Le contrôle de synchro dit si la couche tombe au bon moment. Ces contrôles d'information disent **ce qu'elle contient**, et si elle s'accorde avec l'image. Ils ne changent jamais un verdict.

- **Version de la couche** : CM v2.9 (classique) ou CM v4.0 (réglages fins L8), lue dans `dovi_tool info -s`.
- **Trims** : réglages prévus par l'étalonneur pour les écrans de 100, 600, 1000 nits… (L2, et L8 en CM v4.0). Sans trims, la télé adapte l'image seule ; c'est courant pour les WEB-DL et les couches générées.
- **L6 face au HDR10** : le L6 de la couche (écran d'étalonnage, MaxCLL, MaxFALL) comparé aux étiquettes HDR10 du fichier. Un écart est sans danger pour l'image, mais c'est souvent le signe d'une couche venue d'une autre version.
- **Lumière réelle de l'image** : pendant la relecture du contrôle (aucune lecture de plus sur le NAS), une image par seconde est aussi réduite en 1920×1080, sa luminance passée de PQ en nits (`lutyuv`), puis mesurée (`signalstats`) : pic et moyenne de chaque image mesurée. On la compare au MaxCLL annoncé. C'est une **approximation** : luminance Y (pas le maximum de R, G, B), une image par seconde, en 1080p. Si cette mesure échoue, la relecture est refaite sans elle : elle ne peut pas coûter le contrôle.
- **Graphiques** : `dovi_tool plot` (L1, puis L2 pour chaque trim présent) et `hdr10plus_tool plot`, tracés à la demande depuis la couche en cache (environ 1 s chacun). La courbe de lumière est dessinée dans la page, sur une échelle PQ.

**Hybrides** : le L6 de la couche source est **aligné sur les étiquettes HDR10 de la base** (`dovi_tool editor`, bloc `level6`), comme le font les teams. La vérification du fichier fabriqué contrôle que la version CM et les trims sont ceux de la source, et que le L6 est celui attendu ; sinon le fichier est refusé. Une réparation (couche recalée du même fichier) doit garder version, trims et L6 à l'identique.

---

Le code est dans `dvmod.py` (moteur), `dvroutes.py` (API `/api/dv/*`), `static/dv.js` (interface : À faire, En cours, Terminé, puis les outils Contrôler, Hybride et Pistes) et `hdr_st.py` (sous-titres en HDR).
