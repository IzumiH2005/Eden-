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
| `vigieport.py` | Le détecteur découpé en étapes GPU (S1 à S6), formats du GPU (half float, sommes en virgule fixe), plus la partie hôte (événements, énergie) | écrit, **jamais exécuté jusqu'au bout** |
| `vigiesim.py` | Simulation du contrôleur | **à écrire** |
| patch `0011` du pilote | Détecteur GPU, remèdes, contrôleur | **à écrire** |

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

### 4.1 Valider `vigieport.py` (le détecteur tel que le GPU le calcule)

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

### 4.2 Écrire `vigiesim.py` (le contrôleur, simulé)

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

### 4.3 Patch 0011 du pilote

Source : `build-nova.sh` clone radv-xclipse v1.9.0 et applique `patches/*.patch`. Le patch 0011 se fait par-dessus
0010. Le modèle à suivre est le VRS contenu : `src/amd/vulkan/meta/radv_meta_xclipse_cvrs.c` et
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

1. Écrire `vigieshader.py` : portage numpy des shaders NIR écrits, comparé à `vigieport.py`, comme `shaderport.py`
   pour le VRS.
2. Compiler :
   ```
   sh build-nova.sh <ndk> <radv-src>
   ```
3. Documenter : section Vigie de ce README, section du README du pilote.
4. Commiter et pousser sur `ccr-a434b86a-0olmit`.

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
