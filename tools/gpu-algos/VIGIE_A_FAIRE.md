# Vigie : état du travail et reste à faire

Vigie est l'algorithme anti-clignotement du pilote [RADV Xclipse Nova](../radv-xclipse-nova/). Ce document permet
de reprendre le travail ailleurs. Il décrit ce qui est fait, les chiffres obtenus, les décisions prises et la suite.

## 1. L'idée

Un clignotement, une texture qui saute ou un objet qui disparaît une image ont tous la même signature : sur une ou
deux images, une zone sort de ce que montrent l'image d'avant et l'image d'après, alors que ces deux-là sont
d'accord entre elles. Un effet voulu (mouvement, changement de plan, fondu) ne produit pas cette signature, ou très
peu.

Vigie a deux parties :

1. **Un détecteur.** Il mesure le clignotement sur l'image présentée, dans le pilote, sans rien demander au jeu.
2. **Un contrôleur.** Il essaie à tour de rôle des remèdes qui ne changent pas un rendu correct (barrières complètes,
   caches vidés, effacements rapides coupés…). Les périodes avec et sans remède alternent. Il garde le moins cher des
   remèdes qui fait baisser le clignotement mesuré et écrit dans le journal lequel c'est. Si aucun remède n'agit,
   il écrit que la cause est hors du pilote (jeu, émulateur, shader du jeu) et arrête d'essayer.

Le contrôleur sert de réponse à la remarque sur la v7 : le pilote ne parie plus sur une cause, il vérifie sur
l'appareil ce qui corrige réellement.

## 2. Fichiers

| Fichier | Rôle | État |
|---|---|---|
| `flicklab.py` | Séquences de test : scène animée (`scene.py`), 10 mouvements de caméra, 9 types de pannes injectées (`obj_black` objet noir, `obj_wrong` mauvaise texture, `blocks` blocs de déchets, `stale` zone d'une image en retard, `tear` déchirure, `alt` alternance 8 images, `spike` pixels saturés, `nan` points noirs, `shimmer` z-fighting 12 images) | fait |
| `runflick.py` | Liste des séquences propres (`CLEAN`) et en panne (`FAULTY`), cache des séquences | fait |
| `vigielab.py` | Détecteur v2 de référence (numpy) | fait, réglé |
| `runvigie.py` | Mesure détection / fausses alertes : `python3 runvigie.py D2-r1-k1-d.05-s1-R3-B4` (≈ 200 s) | fait |
| `vigiefeat.py` | Extrait les événements (taille, pic, masse, masse claire / sombre) → `cache/vigie_feat_<cfg>.pkl` (≈ 200 s) | fait |
| `vigieana.py` | Seuils pic / masse sur les événements | fait |
| `vigierec.py` | Canal de récurrence par tuile (abandonné, voir §4) | fait |
| `vigieenergy.py` | Énergie de clignotement par image, images nécessaires par bras d'un test A/B | fait |
| `vigieport.py` | Le détecteur découpé en étapes GPU (S1 à S6), formats du GPU (half float, sommes en virgule fixe), plus la partie hôte (événements, énergie) | **validé** (§4.1), résultat dans `resultats/port.txt` |
| `vigiesim.py`, `vigiesim2.py` | Simulation du contrôleur : tests, déclenchement, recherche du remède | **fait** (§4.2), résultats dans `resultats/sim.txt` et `resultats/sim2.txt` |
| patch `0012` du pilote | Détecteur GPU, remèdes, contrôleur | **écrit et compilé** (§4.3). Le numéro 0011 est pris par les positions invariantes (§4.0) |

`cache/` n'est pas versionné. Le premier lancement rend la scène (quelques minutes), puis `vigiefeat.py` recrée le
fichier d'événements.

## 3. Le détecteur (réglé)

Pour chaque image présentée distincte :

1. **Basse résolution.** Moyenne par blocs de D×D pixels. Sur le banc, D = 2 (480×270 → 240×135). Sur l'appareil,
   blocs de 8×8, soit environ 292×135 pour un écran de 2340 de large. Une image identique à la précédente (écart de
   luminance max < 0,002) est ignorée : l'historique ne bouge pas.
2. **Décalage global** (rotation de la caméra), du grossier au fin sur la luminance : ±4 au 1/4, puis ±1 au 1/2,
   puis ±1 à pleine résolution basse. Critère : écart absolu moyen sur la zone commune + 1e-4·|g|.
3. **Vecteurs locaux.** Pour chaque bloc de BS = 4 pixels de B (l'image testée), le vecteur ±R = 3 autour du décalage
   global qui minimise la somme des écarts de luminance avec A (l'image d'avant), et de même avec C (l'image
   d'après). Une texture périodique peut tomber sur un alias : il explique quand même B.
4. **Violation.** Pour chaque pixel de B et chaque côté (A, C), on essaie les 9 vecteurs (son bloc et les 8 voisins).
   On garde celui dont la plage min..max 3×3 (r = 1) de l'image déplacée est la moins violée. Violation signée par
   canal : B − max si B > max, B − min si B < min, 0 sinon.
5. **Marge.** score = moyenne sur les canaux de min(|vA|, |vC|) quand vA et vC ont le même signe, sinon 0.
   dAC = moyenne de max(0, minA − maxC, minC − maxA). Marge = score − κ·dAC, avec κ = 1.
6. **Événements.** Pixels de marge > 0,02, groupés en amas connexes (8-voisins, après dilatation de 2). Pour chaque
   amas : pic (marge max), masse claire (pixels où l'écart éclaircit), masse sombre.
7. **Énergie de l'image.** E = Σ sur les événements de pic > 0,05 de min(1, (masse sombre + 0,25·masse claire) / 10).

Paramètres : `D2-r1-k1-s1-R3-B4`, δ = 0,02, pic 0,05, m0 = 10, c = 0,25.

### Chiffres (60 pannes visibles, 10 séquences propres de 72 images)

| Version | Détection | Fausses alertes / 100 images propres |
|---|---|---|
| v1 (signature par tuile 16 px) | 100 % | 314 |
| v2, décalage global seul | 60/60 | 868 |
| v2 + vecteurs par bloc de 8 | 60/60 | 120 |
| v2 + vecteurs par bloc de 4 (`R3-B4`) | 60/60 | 97 |
| + événement compté si pic > 0,08 | 56/60 | 44 |
| + pic > 0,05 et masse > 2 | 40/60 (`nan` 2/11, `shimmer` 0/9) | 17 |

Il reste des fausses alertes, et elles ne peuvent pas disparaître événement par événement. Les étincelles, les flashs
et les objets qui clignotent volontairement ont la même signature qu'une panne. C'est pourquoi le contrôleur ne
décide jamais sur un événement isolé : il compare des périodes entières avec et sans remède, et un effet voulu
apparaît autant dans les unes que dans les autres.

### Signe des écarts

Part de la masse qui éclaircit l'image :

| Séquences propres | Part claire | Pannes | Part claire |
|---|---|---|---|
| walk_fx (étincelles, flash) | 99 % | obj_black, nan | 0 % |
| walk, cut, walk_jit | 17 à 27 % | blocks | 4 % |
| fast, strafe | 40 à 44 % | spike, shimmer, stale | 17 à 23 % |
| walk_shake | 50 % | alt, tear | 29 à 41 % |
| | | obj_wrong | 79 % |

Les effets voulus ajoutent surtout de la lumière, les pannes en retirent. D'où le poids 0,25 sur la masse claire.

### Énergie et durée des tests (`vigieenergy.py`)

Images nécessaires par bras pour voir une panne toutes les 30 images (z = 3, test apparié, approximation normale) :

| Pondération | walk | fast | walk_shake | walk_fx |
|---|---|---|---|---|
| m0 = 20, sans signe | 21 | 21 | 21 | 649 |
| m0 = 5, sans signe | 89 | 22 | 110 | 3476 |
| **m0 = 10, c = 0,25 (retenu)** | 30 | 17 | 26 | 303 |
| m0 = 20, c = 0,25 | 23 | 23 | 23 | 333 |

Dans une scène calme, quelques secondes suffisent. Une scène pleine d'étincelles demande environ 10 secondes par bras
à 60 images/s.

### Abandonné

- **Compensation photométrique** (exposition globale) : elle masquerait les sauts d'exposition causés par une course
  de synchronisation. Les événements qui couvrent tout l'écran seront un canal séparé.
- **Canal de récurrence** par tuile (`vigierec.py`) : pas de séparation propre. Il attrape le z-fighting (9/9) mais
  avec 70 fausses alertes / 100 images.

## 4. Reste à faire, dans l'ordre

### 4.0 Fait : positions invariantes (patch 0011)

Le z-fighting est le clignotement que le détecteur voit le moins bien (`shimmer`, 0,79 d'énergie par panne) et
qu'aucun remède du §4.3 ne peut corriger, puisqu'il naît à la compilation. Le patch 0011 le traite à la source : la
position de sortie de chaque shader de sommets, d'évaluation de tessellation, de géométrie et de maillage est
traitée comme invariante, et `nir_propagate_invariant` marque exactes toutes les opérations qui y mènent. Deux
pipelines qui dessinent la même géométrie obtiennent alors la même profondeur au bit près. Propriété
`debug.radv_xclipse_invpos` : `1` (défaut) actif, `0` coupé. Elle fait partie de la clé du compilateur, donc le cache
de shaders suit le réglage. **Compilé** avec la v9, pas encore testé sur l'appareil.

### 4.1 Fait : `vigieport.py` validé

Résultat (`resultats/port.txt`, 201 s) : **59 pannes détectées sur 60** à pic > 0,05 (56 attendues), toutes les
catégories à 100 % sauf `tear` (4/5). Énergies par panne : 1,00 pour `obj_black`, `obj_wrong` et `blocks`, 0,75
`stale`, 0,74 `tear`, 5,75 `alt`, 1,41 `spike`, 0,27 `nan`, 0,79 `shimmer`. Énergie moyenne des séquences propres :
0 à 0,033 par image, sauf `walk_fx` (étincelles) à 0,25. Les amas de tuiles n'ont pas fusionné trop d'événements : les
tuiles de 8 px sont gardées. Le texte ci-dessous reste comme description de ce qui a été vérifié.

#### Ce qui a été vérifié

```
cd tools/gpu-algos && python3 vigieport.py      # 15 à 30 min, écrit cache/vigie_energy.pkl
```

Différences avec `vigielab` :

- formats half float ;
- un seul clamp aux bords (au lieu de deux warps) ;
- vecteurs intégrant le décalage global ;
- sommes par tuile de 8 px basse résolution en virgule fixe (×4096) ;
- événements = amas de tuiles et non plus de pixels ;
- marge en somme / 3.

À vérifier :

- La détection doit rester proche de 56/60 à pic > 0,05.
- Les énergies propres et par panne doivent rester proches de la ligne « m0 = 10, c = 0,25 » ci-dessus.

Si les amas de tuiles fusionnent trop d'événements, essayer des tuiles de 4 px.

### 4.2 Fait : le contrôleur simulé

**Premier essai** (`vigiesim.py`, `resultats/sim.txt`) :

- le SPRT sur les signes décide vite (5 à 11 s) mais ne reconnaît un remède efficace que dans 24 à 42 % des cas à
  λ = 1/30 : il ignore la taille des écarts ;
- Wilcoxon reconnaît 52 à 94 % des remèdes efficaces à λ = 1/30, en 21 à 43 s ;
- les deux se trompent rarement en sens inverse : 1,3 à 4,5 % de faux « remède efficace » ;
- la recherche du remède avec le SPRT, telle que prévue, **échoue** : elle désigne le mauvais remède dans 63 à 84 %
  des cas, parce que les erreurs des tests successifs s'accumulent.

**Déclenchement** : moyenne glissante de E sur 120 images. Au seuil **0,10**, le déclencheur reste muet sur les
scènes propres (0 %) et s'allume 12 à 30 % du temps avec une panne toutes les 30 images. La scène pleine d'étincelles
(`walk_fx`) dépasse tous les seuils jusqu'à 0,2 : le contrôleur y lance des essais qui concluent « aucun effet »,
puis l'attente doublée les espace. Seuil retenu : 0,10.

**Second essai, retenu** (`vigiesim2.py`, `resultats/sim2.txt`) : Wilcoxon à chaque étape (regard toutes les 10
quadruplets, au plus 120, soit 64 s), et un remède n'est gardé que si un second test indépendant le confirme.

| Fond | Panne toutes les 8 images | toutes les 30 | toutes les 120 |
|---|---|---|---|
| walk | 100 %, 2,6 min | 90 %, 4,2 min | 27 % |
| fast | 100 %, 2,6 min | 100 %, 3,3 min | 29 % |
| walk_shake | 100 %, 2,7 min | 92 %, 4,3 min | 22 % |
| walk_fx | 100 %, 2,8 min | 71 %, 2,7 min | 21 % |

*Part des recherches qui aboutissent à la bonne conclusion (le bon remède, ou « hors du pilote » quand aucun
n'agit), et temps médian. 6 remèdes, dont un seul ou aucun agit.*

Un clignotement rare (toutes les 2 s) n'est presque jamais attribué en 64 s par test. Suite prévue : après « aucun
effet », doubler la durée maximale du test en plus de l'attente.

#### Le plan d'origine

Données :

- **Fond :** énergies par image des séquences propres (`cache/vigie_energy.pkl`), tirées par blocs contigus de 8
  images pour garder les rafales d'étincelles.
- **Pannes :** pannes de Poisson au taux λ, chaque panne apportant une énergie tirée de `contrib[kind]`.
- **Remède efficace :** λ = 0 pendant les périodes avec remède.

À simuler :

- Blocs de 8 images dans l'ordre ABBA. Les 2 premières images après chaque bascule sont écartées, car le détecteur
  regarde une image en arrière.
- Deux tests à comparer :
  - SPRT sur le signe des différences appariées : paires à égalité ignorées, H0 p = 0,5, H1 p = 0,8, α = β = 0,05 ;
  - Wilcoxon à regards réguliers, corrigé par Bonferroni.
- Déclenchement : moyenne glissante de E sur 120 images > seuil, à régler.
- Après « aucun effet » : attente doublée (backoff).
- Recherche du remède : tous les remèdes ensemble d'abord ; si l'effet est confirmé, chaque remède seul par coût
  croissant ; le premier efficace gagne ; sinon on garde l'ensemble.

Mesures :

- temps de décision ;
- taux de faux « remède efficace » (λ = 0) ;
- puissance selon λ (1/8, 1/30, 1/120), pour chaque fond (walk, fast, walk_shake, walk_fx).

### 4.3 Fait : patch 0012 du pilote

Écrit et compilé (v9). Ce qui diffère du plan ci-dessous :

- **Une mémoire par adresse au lieu d'images.** Toutes les données du détecteur (couches basse résolution en
  `vec4` float 32 bits, luminance au 1/2 et au 1/4, min / max, vecteurs) sont dans un seul tampon GPU, et le
  contrôle et l'anneau de tuiles dans un tampon visible par l'hôte. Les shaders y accèdent par adresse
  (`load_global`, `store_global`, atomiques globales). Seul S1 lit une image : celle qui va être présentée.
- **Valeurs en 32 bits** au lieu des half float de `vigieport.py`. L'écart attendu est négligeable, mais il n'a
  pas été mesuré.
- **Une étape S1b** calcule la luminance au 1/2 et au 1/4 dans un dispatch à part, au lieu de la mémoire partagée de S1.
- **S1 fait une vraie moyenne 8×8** (64 lectures `txf` par pixel bas), plus exacte que les 4 lectures bilinéaires
  prévues.
- **S3** cherche le décalage avec un seul groupe de 256 invocations : chaque candidat est sommé par toutes les
  invocations, puis réduit en mémoire partagée par l'invocation 0.
- **Les tests du contrôleur** sont ceux du second essai (§4.2) : Wilcoxon unilatéral, regard toutes les 10 quadruplets
  jusqu'à 120, seuil z = 2,638 (0,05 / 12), confirmation d'un remède seul par un second test, seuil de
  déclenchement 0,10, attente de 60 s doublée jusqu'à 960 s, durée maximale des tests doublée jusqu'à 240
  quadruplets après « aucun effet ».
- **Remèdes** : R1 à R5 comme prévu, mais R3 vide les caches **à la fin** de chaque command buffer seulement (RADV
  les invalide déjà au début de chaque soumission). R6 (décompression forcée) n'est pas fait.
- **Point d'accroche** : `radv_CmdPipelineBarrier2`, pour toute barrière d'image vers `PRESENT_SRC_KHR` hors
  rendu, sur la file graphique. Le présent est compté dans `radv_QueueSignalReleaseImageANDROID`, à côté du
  régulateur VRS.

**Vérifié :** les sept shaders passent `nir_validate_shader` (`tools/radv-xclipse-nova/tests/test_vigie.c`, avec une
construction Mesa pour le PC) ; le pilote Android compile sans avertissement. **Pas vérifié :** leur compilation par
ACO, le coût réel, la lecture du tampon hôte par le processeur et le comportement du contrôleur sur le téléphone.

#### Le plan d'origine

Source : `build-nova.sh` clone radv-xclipse v1.9.0 et applique `patches/*.patch`. Le patch se fait par-dessus
0011. Le contrôleur suit le second essai du §4.2 (Wilcoxon, confirmation, seuil 0,10). Le modèle à suivre est le VRS contenu : `src/amd/vulkan/meta/radv_meta_xclipse_cvrs.c` et
`radv_xclipse_vrs.h`. On y retrouve les shaders NIR, les images internes, la régulation par le temps d'image et la
lecture des propriétés.

**Point d'accroche.** Eden copie `frame->image` dans l'image du swapchain, puis la fait passer de TRANSFER_DST à
PRESENT_SRC (`src/video_core/renderer_vulkan/present/vk_present_manager.cpp`, lignes 330 à 470 environ). Dans
`vkCmdPipelineBarrier(2)`, une barrière d'image dont `newLayout == VK_IMAGE_LAYOUT_PRESENT_SRC_KHR` déclenche
Vigie :

1. barrière transfert → lecture compute ;
2. dispatchs S1 à S6 ;
3. barrière d'origine.

Rien n'est fait si la propriété vaut `off`.

**Ressources** (créées à la première image présentée, recréées si la taille change) :

| Ressource | Contenu |
|---|---|
| `L` | image 2D array rgba16f, 4 couches (anneau de 3 + 1 de préparation), rgb + luminance en alpha |
| `l2`, `l4` | luminance au 1/2 et au 1/4, r16f, 4 couches |
| `LO`, `HI` | min / max 3×3, rgba16f, 4 couches |
| `ctl` | petit tampon GPU : couche la plus récente, nombre d'images gardées, écart max de l'image en préparation, décalages globaux par couche, indicateur « nouvelle image » |
| vecteurs | 2 tampons d'int2 par bloc (vers A, vers C) |
| tuiles | tampon visible par l'hôte, anneau de 8 emplacements. Par emplacement : numéro d'image, nombre de groupes terminés, puis par tuile pic (uint, bits du float positif, atomicMax), masse claire et masse sombre (uint, virgule fixe ×4096, atomicAdd) |

**Étapes GPU** (calcul exact : `vigieport.py`) :

- **S1** : moyenne 8×8 de l'image présentée par 4 lectures bilinéaires, écrite dans la couche de préparation. En
  mémoire partagée (groupe 8×8), luminance au 1/2 et au 1/4. atomicMax de |Δ luminance| contre la couche la plus
  récente.
- **S2** (1 invocation) : si écart ≥ 0,002 ou historique vide, la couche de préparation devient la plus récente.
  Sinon « pas de nouvelle image ». Remise à zéro de l'écart.
- **S3** (1 groupe de 256) : décalage global, 81 candidats au 1/4 puis 9 au 1/2 et 9 au 1/1.
- **S4** : min / max 3×3 de la nouvelle couche.
- **S5** : vecteurs par bloc de 4, 49 candidats. Vers A, autour de +g(B) ; vers C, autour de −g(C).
- **S6** : marge par pixel de B, sommes par tuile (atomiques en mémoire partagée puis globale). Le premier groupe
  écrit le numéro d'image ; chaque groupe incrémente « groupes terminés ».

S3 à S6 sortent tout de suite si « pas de nouvelle image » ou moins de 3 images gardées. Entre deux étapes :
barrière compute (CS partial flush + invalidation des caches vecteur / scalaire). Coût estimé : moins de 0,3 ms par
image ; à mesurer.

**Côté hôte.**

- Lecture avec 3 images de retard : on ne prend l'emplacement que si le numéro correspond et que tous les groupes
  sont terminés, jamais d'attente.
- Amas de tuiles (environ 37×17), énergie E (§3), contrôleur (§4.2).
- Le coût d'un remède se mesure avec les horodatages du temps d'image déjà utilisés par la régulation VRS (patch
  0009).
- Après une décision, le détecteur ne tourne plus qu'une image sur N : coût moyen quasi nul.

**Remèdes**, tous neutres pour un rendu correct. Ils s'appliquent aux tampons de commandes enregistrés après la
bascule. Eden réenregistre chaque image, donc l'effet est immédiat :

| | Remède | Où dans RADV |
|---|---|---|
| R1 | Barrières complètes : chaque barrière du jeu devient totale (tous les étages, tous les caches) | chemin des barrières de `radv_cmd_buffer.c`, OR sur `flush_bits` |
| R2 | Synchronisation aux frontières : barrière complète implicite au début et à la fin de chaque rendu, et entre dispatchs | `CmdBeginRendering` / `CmdEndRendering`, avant `radv_dispatch` |
| R3 | Caches à la soumission : WB + INV L2, INV caches vecteur / scalaire / instructions au début et à la fin de chaque soumission | à côté du patch 0005 |
| R4 | Effacements rapides coupés | `meta/radv_meta_clear.c` : là où `RADV_DEBUG_NO_FAST_CLEARS` est testé, ajouter le remède |
| R5 | Binning des primitives coupé | émission de `PA_SC_BINNER_CNTL_0` (mode BINNING_DISABLED) |
| R6 | Décompression DCC / HTILE forcée sur les passages en lecture shader | `radv_decompress_dcc` / `radv_expand_depth_stencil`. **Seulement si sûr** : changer à chaud les règles de compression des images ne l'est pas, décompresser l'est |

Ordre de coût supposé, du moins cher au plus cher : R4, R5, R3, R6, R2, R1. À mesurer sur l'appareil.

Ce qui ne peut pas se basculer à chaud : options de compilation (NGG culling, précision, correctif NaN) et
initialisation de la mémoire. Seuls les pipelines ou allocations créés après la bascule seraient concernés.

**Propriétés.**

- `debug.radv_xclipse_vigie` :
  - `off` (défaut) ;
  - `log` : mesure seulement, énergie toutes les 10 s dans logcat ;
  - `auto` : mesure et contrôleur.
- `debug.radv_xclipse_vigie_fix` : remèdes appliqués dès le lancement (ex. `r4,r5`). Le pilote ne peut pas écrire
  une propriété `debug.*` lui-même, donc il écrit dans le journal la ligne à recopier.

**Journal** (étiquette `radv-xclipse-vigie`), par exemple :

```
clignotement mesuré E=0.08/image ; R4 le supprime (p=0.01, +0.2 ms) ; setprop debug.radv_xclipse_vigie_fix r4
```

ou :

```
aucun remède n'agit : cause hors du pilote
```

### 4.4 Finir

État au 30 novembre 2026 : compilation faite (NDK r28c, glslang 16.6 compilé depuis ses sources), README du pilote
à jour (section 0 sexies). `vigieshader.py` n'a pas été écrit : la validation NIR et une relecture ligne à ligne
contre `vigieport.py` l'ont remplacé. Reste à tester sur l'appareil :

1. `setprop debug.radv_xclipse_vigie log`, un jeu sans clignotement : l'énergie doit rester proche de 0, et le jeu
   aussi rapide qu'avant (mesurer avec `RADV_PERF`).
2. Le même avec un jeu qui clignote : l'énergie doit monter.
3. `auto` sur ce jeu : lire la conclusion dans `adb logcat -s radv-xclipse-vigie`.

#### Ce qui était prévu

1. Écrire `vigieshader.py` : portage numpy des shaders NIR écrits, comparé à `vigieport.py`, comme `shaderport.py`
   pour le VRS.
2. Compiler. **Bloqué dans la session du 30 novembre 2026** : le téléchargement du NDK Android et de glslang a été
   refusé par les règles de sécurité de la session. Il faut l'autorisation de l'utilisateur, ou compiler ailleurs :
   ```
   sh build-nova.sh <ndk> <radv-src>
   ```
3. Documenter : section Vigie de ce README, section du README du pilote.
4. Commiter et pousser sur la branche de travail de la session.

## 5. Limites

- Rien n'est encore testé sur l'appareil. Les chiffres viennent de la scène de synthèse.
- Le z-fighting et les points NaN isolés sont faiblement détectés (`shimmer` 0,6 d'énergie par panne contre 1 pour
  la plupart des autres).
- Un remède ne peut corriger que ce que le pilote cause ou peut empêcher : synchronisation, caches, compression,
  effacements, binning. Une erreur du shader du jeu, de l'émulateur ou de la traduction des shaders n'est pas
  corrigible ainsi. Vigie le dit alors dans le journal au lieu de laisser deviner.

## 6. Diagnostic des clignotements avec la v7 (à faire par l'utilisateur)

1. **Vérifier que le pilote est chargé :** `adb logcat | grep -i xclipse` au lancement du jeu.
2. **Comparer avec le pilote Samsung d'origine.** Si le clignotement est identique, la cause est probablement hors
   du pilote.
3. **Bissecter avec les options RADV**, une à la fois, en relançant le jeu à chaque fois :
   ```
   adb shell setprop debug.radv_debug nodcc
   ```
   puis `nohiz`, `nofastclears`, `zerovram`, `syncshaders`, `nobinning`, `nongg`, `nonggc`. Remettre à zéro avec
   `adb shell setprop debug.radv_debug ""`.
4. **Désactiver un par un les correctifs Nova** (README du pilote).
5. **Envoyer :** jeu, scène, vidéo, et `adb logcat -d` après l'apparition du problème.

Le résultat de cette bissection dit quel remède du §4.3 viser en priorité.
