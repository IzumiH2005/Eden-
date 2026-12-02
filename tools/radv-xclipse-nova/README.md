# RADV Xclipse Nova

Build de [radv-xclipse](https://github.com/JimVulkan/radv-xclipse) **v1.9.0** (JimVulkan, Mesa
27.0.0-devel, Vulkan 1.4.368) compilé spécialement pour l'**Exynos 1580 / Xclipse 540**
(Galaxy A56).

> Ne fonctionne que sur un processeur Armv9.2 comme celui de l'Exynos 1580. Pour tout autre
> téléphone, utiliser le build d'origine de radv-xclipse.

Nova corrige quatre défauts de rendu de radv-xclipse (actifs par défaut, tous jeux et tous
émulateurs, section 0) et est compilé plus agressivement. Le maintien de l'alimentation du GPU
(section 0 bis) est désactivé par défaut depuis la v12. Le **shading adaptatif** (`debug.radv_xclipse_vrs`, désactivé par
défaut, section 0 ter) réduit le travail par image quand le GPU limite les FPS ; en mode **contenu**
(section 0 quater), il le réduit zone par zone d'après ce que montre l'image. Le **profil Nova**
(`debug.radv_xclipse_nova`, désactivé par défaut) active en plus les fonctions du Xclipse 540
que radv-xclipse laisse de côté.

**v9** ajoute deux protections contre les clignotements : les positions calculées de la même façon
dans tous les pipelines (section 0 quinquies, active par défaut) et **Vigie**, qui mesure le
clignotement sur l'image affichée et cherche lui-même le remède (section 0 sexies, désactivée par
défaut). Les deux ont été compilées, mais **aucune n'a encore été testée sur un vrai Xclipse**.

**v11** réduit de moitié le coût de Vigie : 0,1 ms par image en régime normal au lieu de 0,23 ms, en simulation.
Il ne garde plus aucun remède trop cher et trouve le bon remède aussi vite qu'avant. Si le temps par image a monté
depuis une mise à jour, la section 1 donne la marche à suivre pour trouver la cause.

**v12** revient à des réglages prudents. Deux options actives par défaut coûtaient du temps sans gain prouvé.
Elles deviennent optionnelles :

- **Maintien de l'alimentation du GPU** (section 0 bis). Le GPU restait allumé pendant toutes les pauses. Il
  chauffait, et la limitation thermique ne pouvait plus l'éteindre : le téléphone baissait alors plus tôt la
  fréquence du processeur, alors que c'est le processeur qui limite un émulateur.
- **`membarrier` avant chaque envoi** (section 0). Mesuré sur PC avec deux threads occupés : 3,5 µs par envoi
  sans, 22,9 µs avec, et 38 % de calcul en moins sur ces threads pendant les envois. Il n'a jamais supprimé de
  clignotement.

Les corrections de rendu, les positions invariantes et les options désactivées ne changent pas. radv-xclipse
n'a publié aucune version après la v1.9.0 : Nova part toujours de la dernière.

**v13** fait travailler le compilateur de shaders plus finement, sans changer aucun résultat (section 0 septies) :

- **Moins d'attentes dans le GPU.** Le compilateur choisit ses registres et range ses instructions de façon à
  éviter les cas où le GPU doit vider son pipeline de calcul. Sur les 156 pipelines de Witcher 3 (cache Eden) compilés sur PC, ces
  attentes passent de 1355 à 772 (−43 %), les fragment shaders perdent 1,5 % de leurs instructions, et les
  registres utilisés ne changent pas.
- **Un shader compilé deux fois donne enfin le même code.** Un défaut de Mesa, présent aussi dans la version
  officielle, laissait une valeur au hasard dans certains échantillonnages de cubemap : la texture lue pouvait
  changer d'une compilation à l'autre.

**v14** réduit le travail du processeur à chaque dessin, sans changer les commandes envoyées au GPU (section 0 octies) :
de 26 à 35 % d'instructions en moins par dessin dans le pilote, mesuré sur PC. Les commandes écrites pour le GPU
sont identiques octet pour octet à celles de la v13.

**v15** compile les pipelines plus vite, avec un résultat identique (section 0 nonies) : environ 3,5 à 4 % de temps
de compilation en moins sur 156 pipelines du corpus Witcher 3 (cache Eden), mesuré sur PC. Le code GPU produit est le même, octet
pour octet.

**v16** ajoute un réglage de diagnostic pour les défauts de texture : le décodage ASTC/ETC2 par un shader au lieu
du matériel (section 0 decies, désactivé par défaut). Les autres pistes étudiées et écartées, avec leurs mesures,
sont listées dans la même section.

## 0. Corrections de rendu (actives par défaut)

| Défaut | Ce qu'on voit | Réglage |
|---|---|---|
| Écritures du processeur pas encore visibles du GPU | flashes d'une image, particules, foules ou objets qui clignotent | `debug.radv_xclipse_hostsync` |
| Blending double source perdu dans les shaders compilés en morceaux | objets transparents ou invisibles, couleurs et reflets anormaux | aucun |
| Textures BC4-BC7 émulées que le jeu modifie lui-même | textures figées, fausses ou corrompues | `debug.radv_xclipse_bc_alias_all` |
| Pixels NaN (valeur « pas un nombre ») nés de la traduction des shaders | carrés noirs ou blancs qui grossissent et clignotent, flashes noirs de tout l'écran | `debug.radv_xclipse_nanfix` |

### Écritures du processeur

Le noyau Samsung mappe toute la mémoire du GPU en *write-combine*, et le GPU ne lit pas les
caches du processeur. Une donnée écrite par un cœur (descripteurs, constantes, sommets) peut
encore attendre dans le tampon d'écriture de ce cœur quand un autre cœur envoie au GPU les
commandes qui la lisent : le GPU lit l'ancienne valeur pendant une image. Avant chaque envoi,
Nova vide le tampon d'écriture du cœur qui envoie (`dsb sy`). Coût : moins d'une microseconde
par envoi.

Le mode `2` vide aussi les tampons de tous les autres cœurs du processus (`membarrier`). Il était
actif par défaut jusqu'à la v11, et la v12 l'a rendu optionnel. Mesures sur PC (`tests/bench_submit.c`) :

- l'envoi passe de 3,5 à 22,9 µs quand l'émulateur a d'autres threads occupés, et l'émulateur fait
  ces envois pendant qu'il bloque sa file de commandes ;
- les autres threads (recompilation ARM) sont interrompus à chaque envoi ;
- il n'a jamais fait disparaître de clignotement.

`debug.radv_xclipse_hostsync` : `1` (défaut) le cœur qui envoie, `2` tous les cœurs (`membarrier`),
`0` coupé (comportement de radv-xclipse).

### Blending double source

Le Xclipse exécute le jeu d'instructions RDNA3, mais l'unité qui reçoit les couleurs des
shaders est celle de RDNA2. Le blending double source (deux couleurs par pixel : DXVK, zink et
les émulateurs s'en servent pour des transparences et de l'éclairage) place la deuxième couleur
à un endroit différent sur les deux générations. Quand la fin du shader de pixel est compilée à
part (bibliothèques de pipeline, *shader objects*, blending dynamique), radv-xclipse prenait la
place RDNA3, que l'unité RDNA2 n'a pas : la couleur était perdue. Nova prend la place RDNA2,
comme radv-xclipse le faisait déjà pour les shaders compilés d'un bloc.

### Textures BC émulées

Le Xclipse n'a pas BC4-BC7 en matériel : radv-xclipse garde à côté de chaque texture une copie
décodée, la seule que le GPU lit, et lui fait partager la mémoire des blocs d'origine. Quand un
jeu ou un émulateur écrit lui-même dans les blocs (vues `uint` des textures créées
`BLOCK_TEXEL_VIEW_COMPATIBLE` : compression en temps réel, transcodage), l'écriture écrasait la
copie décodée, ou ne l'atteignait jamais. Nova :

- ne fait plus partager la mémoire à ces textures-là (un peu plus de mémoire, pour elles seules) ;
- décode à nouveau la zone écrite après chaque barrière qui termine une écriture de shader ou
  de rendu ;
- copie aussi la copie décodée lors d'une copie entre deux textures BC, au lieu de redécoder.

`debug.radv_xclipse_bc_alias_all 1` remet le partage partout (moins de mémoire, ancien
comportement).

### Pixels NaN

Un shader Maxwell traduit vers un autre jeu d'instructions n'arrondit pas exactement comme
l'original (racines et inverses de valeurs limites, multiplications « 0 × ∞ », FMA fusionnées ou
non) : un pixel peut sortir NaN là où la console écrivait un nombre. Un NaN ne s'efface jamais :
le blending, les réductions du bloom, les flous et l'historique du TAA le recopient sur ses
voisins à chaque image (carrés noirs qui grossissent et clignotent). Si le NaN tombe dans la
luminosité moyenne de l'image (exposition automatique), c'est tout l'écran qui flashe en noir.
Nova remplace NaN par 0 au moment où le shader écrit la couleur : le NaN s'arrête au pixel qui
l'a produit.

- Cibles flottantes 16 bits et 11/10 bits (couleur de la scène, bloom, TAA) : toujours nettoyées.
  Aucune donnée ne survit comme suite de bits à une conversion 32 → 16 bits, donc rien de
  légitime n'est perdu.
- Cibles 32 bits : un jeu peut y ranger des entiers déguisés en flottants (`uintBitsToFloat`, et
  `-1` y est un NaN). Le pilote regarde donc, à la compilation, d'où vient chaque valeur écrite :
  seules celles calculées par des opérations flottantes (suivies à travers copies, vecteurs,
  sélections et branches) sont nettoyées ; une lecture de mémoire, une texture ou un entier
  restent intacts, bit pour bit.

Coût : deux instructions par canal nettoyé, au moment de l'écriture, rien ailleurs.

`debug.radv_xclipse_nanfix` : `1` (défaut) comme ci-dessus, `2` toutes les cibles flottantes
sans exception, `0` coupé.

Ce nettoyage existait dans RADV mais ne marchait qu'à moitié, deux erreurs corrigées par Nova :
la liste des cibles à nettoyer était réduite à la première seule (un `&&` à la place d'un
masque), et les fins de shader compilées à part (bibliothèques de pipeline, que Peanuts utilise,
*shader objects*, blending dynamique) ne recevaient jamais la liste.

Vérifier dans le journal : `adb shell setprop debug.radv_xclipse_log 1`, relancer le jeu, puis
`adb logcat -s RADV_ARM RADV_KILL`. On doit voir `[ARM] hostsync=1 membarrier=unused`, `[ARM] nanfix=1`,
et une ligne `[BCREDECODE]` chaque fois qu'une texture BC écrite par le jeu est décodée à
nouveau.

## 0 bis. GPU alimenté en continu (désactivé par défaut depuis la v12)

Le noyau Samsung coupe l'alimentation du GPU entier dès qu'il n'a plus de travail (IFPO), puis la
rallume au travail suivant. Le noyau prévoit une commande pour l'empêcher (`SGPU_DRIVER_CONTROL`,
maintien d'alimentation). Jusqu'à la v11, Nova la prenait tant que le jeu tournait.

Le code noyau de l'A56 (s5e8855, IFPO de type *abort*) montre que ce n'était pas une bonne idée :

- **Le rallumage est le fonctionnement normal.** radv-xclipse d'origine et le pilote Samsung le laissent faire.
  C'est une écriture dans le contrôleur d'alimentation, suivie d'une attente du signal « prêt » du GPU (sa
  durée réelle sur l'A56 n'a pas été mesurée). Les blocages du téléphone observés sur ce chemin concernent le
  Xclipse 920 (S22), pas le 540.
- **Un GPU maintenu allumé chauffe pendant toutes les pauses**, même quand il ne calcule rien.
- **La limitation thermique (GVF) ne peut plus l'éteindre.** Elle arrête bien ses files de travail, mais le
  GPU reste alimenté. La chaleur monte plus vite et le téléphone baisse plus tôt la fréquence du
  processeur. Or c'est le processeur qui limite un émulateur.
- **La fréquence du GPU n'en dépend pas.** Le réglage de fréquence compte le temps de calcul sur le temps réel,
  pas sur le temps allumé.

`debug.radv_xclipse_power_hold 1` le réactive, pour comparer. Dans le journal (`adb logcat | grep "power hold"`) :
`GPU power hold -> ok` (actif), `no IFPO` (noyau sans coupure) ou `refused`. Sans la propriété, aucune ligne.

Autre changement : chaque écriture de registre GPU passait par un compteur jamais lu, qui
modifiait une variable partagée. Il est retiré du chemin, l'enregistrement des commandes est un
peu plus léger.

## 0 ter. Shading adaptatif (désactivé par défaut)

La puissance de calcul du 540 est fixe. Ce qu'on peut changer, c'est la quantité de travail
qu'une image demande. Avec le **VRS** (shading à taux variable), un seul calcul de couleur sert à
2 pixels (2x1) ou 4 pixels (2x2) : le calcul des couleurs coûte alors jusqu'à 2 ou 4 fois moins.
Les contours, la profondeur et l'interface restent nets : seuls les dégradés à l'intérieur des
objets sont calculés moins finement.

Ce n'est utile que si le GPU limite les FPS. Nova le décide en mesurant plutôt qu'en devinant :

1. il mesure le temps entre deux images (médiane de 24 images, en ignorant les 6 qui suivent un
   changement et toute image de plus de 100 ms : chargements, pauses) ;
2. il essaie le taux suivant (1x1 → 2x1 → 2x2) et le garde seulement si l'image est au moins
   5 % plus rapide, sinon il revient en arrière et attend 15 s, puis 30, 60, 120 avant de
   réessayer ;
3. toutes les 20 s il essaie le taux plus fin et le garde s'il coûte moins de 4 % : l'image
   redevient pleine définition dès que le gain disparaît ;
4. si le temps d'image change de plus de 15 % (nouvelle scène), il réessaie tout de suite, et
   jamais plus d'un essai toutes les 8 s.

Un jeu limité par le processeur ou plafonné à 30/60 images/s ne gagne rien : il reste en 1x1.
Le GPU ne travaille donc jamais plus qu'avant, seulement moins.

Sont exclus automatiquement les shaders qui lisent la position du pixel, peuvent jeter des
pixels (`discard`), écrivent la profondeur, le stencil ou la mémoire, ou ont besoin du VRS
coupé : leur résultat changerait.

| Commande | Effet |
|---|---|
| `adb shell setprop debug.radv_xclipse_vrs auto` | régulateur adaptatif, jusqu'à 2x2 |
| `adb shell setprop debug.radv_xclipse_vrs_max 2x1` | limite le régulateur à 2x1 (image plus fine) |
| `adb shell setprop debug.radv_xclipse_vrs 2x1` (ou `2x2`, `1x2`) | taux fixe, sans mesure |
| `adb shell setprop debug.radv_xclipse_vrs off` | coupé (défaut) |
| `adb shell setprop debug.radv_xclipse_vrs_log 1` | chaque décision dans le journal |

À relancer le jeu après le réglage. Les shaders sont recompilés une fois (le cache existant ne
correspond plus), d'où quelques saccades au premier lancement. Dans le journal
(`adb logcat | grep "xclipse vrs"`) : `adaptive, ladder 1x1..2x2` au démarrage, puis
`1x1 -> 2x1 (probe coarser ...)`, `keep 2x1`, `no gain`, etc.

Simulé hors téléphone (temps d'image bruité à ±8 %) : scène limitée par le GPU 2x2 en 4 s,
retour en 1x1 quand le processeur limite ou que les FPS sont plafonnés, +22 % d'images/s sur une
scène qui alterne léger et lourd. **Le VRS n'a jamais été testé sur un vrai Xclipse** : les
registres sont aux bonnes adresses d'après les en-têtes du noyau Samsung, mais si l'image se
dégrade ou plante, revenir à `off`.

## 0 quater. VRS contenu (désactivé par défaut)

Le régulateur de la section 0 ter donne le même taux à toute l'image. Le mode **contenu** choisit le taux pour
chaque zone de 8×8 pixels d'après l'image que le jeu vient de dessiner : les zones unies (ciel, murs, sol, ombres)
passent en 2x1, 1x2 ou 2x2, les zones détaillées (contours, textes, feuillages) restent en 1x1.

1. À la fin de chaque passe de rendu qui a une couleur et une profondeur, un petit shader de calcul lit l'image
   terminée et mesure, dans chaque zone, le détail horizontal et vertical (écarts entre pixels voisins).
2. Il en déduit l'erreur qu'ajouterait chaque taux et garde le moins coûteux dont l'erreur reste sous un seuil. Le
   seuil suit la luminosité de la zone : l'œil remarque moins un écart dans une zone claire.
3. La carte des taux est appliquée à la passe suivante sur les mêmes images, donc à l'image suivante. Une zone déjà
   calculée en 2x1 est mesurée avec un pas de 2 pixels, pour qu'elle ne paraisse pas plus unie qu'elle ne l'est et
   ne descende pas d'image en image.

L'analyse coûte environ 1,6 lecture de texture par pixel, une fois par passe. L'algorithme, ses constantes et les
mesures sont dans [`tools/gpu-algos`](../gpu-algos/). Sur le banc d'essai, à τ = 10 ‰, le calcul des couleurs baisse
d'un tiers pour moins de 1 dB de PSNR ; à τ = 20 ‰, de 45 à 48 % pour 2 à 5 dB selon le mouvement.

| Commande | Effet |
|---|---|
| `adb shell setprop debug.radv_xclipse_vrs content` | VRS contenu, seuil fixe (10 ‰ par défaut) |
| `adb shell setprop debug.radv_xclipse_vrs content-auto` | le régulateur de la section 0 ter choisit le seuil (coupé → 10 → 20 ‰) et ne le garde que si les FPS y gagnent |
| `adb shell setprop debug.radv_xclipse_vrs_tau 20` | seuil en ‰, de 1 à 100. Plus haut = plus rapide et moins fin. En `content-auto`, c'est le plafond : jusqu'à 10 → 10, jusqu'à 20 → 20 (défaut), au-delà → 40 |
| `adb shell setprop debug.radv_xclipse_vrs off` | coupé (défaut) |

La variable d'environnement `RADV_XCLIPSE_VRS_TAU` remplace `debug.radv_xclipse_vrs_tau` hors Android. À relancer le
jeu après le réglage. Dans le journal : `radv/xclipse vrs: content, tau 10/1000` ou
`content-adaptive, ladder off..tau20`.

Restent en 1x1 :

- l'interface (dessins en 2D) et les shaders exclus par la section 0 ter (`discard`, écriture de profondeur, etc.) ;
- les passes sans profondeur, en MSAA ou en multivue, les images de moins de 128 ou de plus de 4096 pixels de côté,
  les formats de couleur autres que RGBA 8, 10 ou 16 bits et R11G11B10 ;
- la première image de chaque cible, les command buffers secondaires et les passes reprises dans un autre command
  buffer.

Le mode active les métadonnées VRS des images de profondeur : celles sans stencil perdent une petite optimisation
de compression, un léger coût même quand la carte ne sert pas. **Pas testé sur un vrai Xclipse** : si le 540
ignorait les taux de la profondeur, l'image resterait normale avec l'analyse en plus ; si l'image se dégrade ou
plante, revenir à `off`.

## 0 quinquies. Positions identiques dans tous les pipelines (actif par défaut, v9)

Un jeu, une couche de traduction ou un émulateur dessine souvent la même géométrie deux fois, avec deux pipelines
différents : une passe de profondeur puis la couleur, plusieurs cascades d'ombres, des décalcomanies. Si le shader ne
déclare pas sa position invariante, le compilateur peut fusionner une multiplication et une addition (FMA) dans un
pipeline et pas dans l'autre. Les deux profondeurs diffèrent alors de quelques bits, et surfaces, ombres et
décalcomanies clignotent (z-fighting).

Nova traite la position de sortie de chaque shader de sommets, de tessellation, de géométrie et de maillage comme
invariante : toutes les opérations qui y mènent sont calculées sans fusion, de la même façon dans tous les
pipelines. Seul le calcul de la position perd cette optimisation, pas les couleurs. C'est la version pilote du
correctif 0009 de Peanuts Nova, valable pour tous les jeux et tous les émulateurs.

`debug.radv_xclipse_invpos` : `1` (défaut) actif, `0` coupé. Le réglage fait partie de la clé du compilateur : le
premier lancement après un changement recompile les shaders. Dans le journal : `[ARM] invpos=1` (avec
`debug.radv_xclipse_log 1`). **Compilé, pas encore testé sur un vrai Xclipse.**

## 0 sexies. Vigie, la mesure du clignotement (désactivée par défaut, v9, coût revu en v11)

Un clignotement, une texture qui saute ou un objet qui disparaît une image ont tous la même signature : pendant une ou
deux images, une zone sort de ce que montrent l'image d'avant et l'image d'après, alors que ces deux-là sont d'accord
entre elles. Un mouvement, un changement de plan ou un fondu voulus ne la produisent pas, ou très peu.

**Le détecteur.** Quand le jeu ou l'émulateur passe une image au système pour l'afficher, Nova la compare, réduite au
huitième, aux deux images gardées avant elle. Il compense d'abord le mouvement de la caméra, puis celui de chaque bloc
de 4×4 pixels, et additionne, par zone de 8×8, de combien l'image sort de ce que montrent ses deux voisines. Sept
petits shaders de calcul font ce travail sur le GPU. Le processeur relit le résultat quelques images plus tard, sans
jamais attendre le GPU, et en tire une « énergie de clignotement » par image. L'algorithme et ses réglages viennent de
[`tools/gpu-algos`](../gpu-algos/VIGIE_A_FAIRE.md) : sur le banc d'essai, il repère 59 pannes injectées sur 60.

**Le contrôleur** (mode `auto`, v11). Il se déclenche quand l'énergie moyenne dépasse 0,10 par image, sur les
120 dernières images mesurées **ou** sur les 60 dernières (la plus haute des deux) : un clignotement qui commence est
vu deux fois plus vite, sans fausse alerte de plus. Nova essaie alors chaque remède seul, du moins cher au plus cher. Il
alterne des blocs de 8 images avec et sans remède, dans l'ordre A B B A (un « quad »), et écarte les 2 premières images
de chaque bloc, le temps que le changement prenne effet. Deux tests décident :

- **Le remède baisse-t-il le clignotement ?** C'est un test des rangs signés de Wilcoxon, unilatéral, sur l'écart
  par quad, avec des **bornes séquentielles de Pocock**. Nova regarde tous les 5 quads, jusqu'à 120 quads (24 regards).
  La borne vaut 2,098 au premier test, soit 10 % d'erreur sur l'ensemble des 24 regards, et 2,699 à la confirmation
  (2,5 %). Un remède sans effet n'est donc gardé qu'avec une probabilité inférieure à 0,25 %. Ces constantes se
  vérifient avec `tests/pocock.c`. Le test s'arrête plus tôt pour **futilité** quand, même si la tendance actuelle
  continuait, il n'aurait presque aucune chance d'atteindre la borne (puissance conditionnelle < 10 %, après 20 quads).
- **Combien coûte-t-il ?** Le coût est l'intervalle entre deux images avec et sans le remède, en médiane par quad. Le
  budget vaut 3 % du temps d'image, au moins 0,5 ms (`debug.radv_xclipse_vigie_budget`, en millièmes). Les 2 premiers
  quads ne mesurent que le coût. Un quad à plus de 6 budgets, ou deux quads à plus de 3, arrêtent l'essai
  immédiatement. Au premier test, le coût doit être nettement sous le budget (rangs signés, z < −2). À la
  confirmation, une médiane sous le budget suffit.

Si aucun remède ne suffit seul, Nova essaie une fois ensemble les remèdes bon marché qui ont chacun un peu aidé. Après
3 recherches sans résultat, la suivante attend une heure, sauf si le clignotement double : un jeu dont le clignotement
vient d'ailleurs ne paie pas des essais sans fin.

| Remède | Ce qu'il fait |
|---|---|
| `r1` | chaque barrière du jeu attend toutes les étapes et vide tous les caches |
| `r2` | la même barrière complète au début et à la fin de chaque rendu, et avant chaque calcul |
| `r3` | tous les caches écrits et invalidés à la fin de chaque command buffer |
| `r4` | pas d'effacements rapides |
| `r5` | pas de regroupement des triangles (binning) |

| Commande | Effet |
|---|---|
| `adb shell setprop debug.radv_xclipse_vigie log` | mesure seulement, une ligne toutes les 10 s dans le journal |
| `adb shell setprop debug.radv_xclipse_vigie auto` | mesure et cherche le remède |
| `adb shell setprop debug.radv_xclipse_vigie_fix r4,r5` | applique ces remèdes dès le lancement |
| `adb shell setprop debug.radv_xclipse_vigie_budget 30` | coût permis à un remède, en millièmes du temps d'image (défaut 30, soit 3 %) |
| `adb shell setprop debug.radv_xclipse_vigie off` | coupé (défaut) |

Il faut relancer le jeu après un réglage. Le journal se lit avec `adb logcat -s radv-xclipse-vigie`. On y trouve par
exemple :

```
flicker energy 0.184 a frame, 41 events, over 598 measured frames of 2390 presents; detector 0.95 ms a run, 0.12 ms a frame on average; frame 25.3 ms; remedies kept: none, too costly: none
flicker measured: 0.212 a frame over the last 120 measured frames; testing the remedies one by one
r4 lowers the flicker (z 2.4 over 30 quads) for 0.18 ms a frame (budget 0.76 ms); confirming
remedy found, kept until the game closes: r4 (0.18 ms a frame). To apply it from launch: adb shell setprop debug.radv_xclipse_vigie_fix r4
```

ou :

```
r5 costs 1.62 ms a frame, above the budget of 0.76 ms: stopped, not tried again
no remedy lowers the flicker within the budget: the cause is outside the driver (game, emulator, shader translation); next try in 60 s
```

**Le coût du détecteur.** Jusqu'à la v9, l'analyse tournait à chaque image et, en mode `auto`, tous les remèdes étaient
essayés ensemble avant d'être testés un par un : c'est la piste la plus probable pour les 40 ms observées avec Vigie
actif. Depuis la v11, le détecteur tourne par **rafales** : il faut 3 images pour une mesure, et une rafale en compte
`b = clamp(⌈4/ρ⌉, 4, 12)`, où ρ est la part des passages qui donnent une mesure (les images répétées n'en donnent pas).
Deux horodatages GPU mesurent son temps `t` à chaque passage. La période entre deux rafales vaut alors

`P = clamp(⌈b · t / (d · T)⌉, 2b, 64)`, T étant le temps d'image,

avec `d` = 1 % du temps d'image en temps normal. Quand rien n'est à chercher, `d` passe à 0,5 % (P jusqu'à 128). C'est
le cas si la fenêtre et ses 30 dernières mesures sont toutes deux loin sous le seuil, ou si les recherches ont abandonné.
Pendant un essai, le détecteur ne tourne que sur une partie des quads, de quoi rester près de 4 % (au moins un quad sur
quatre). Les shaders eux-mêmes ont été allégés :

- S2 n'efface plus sa zone (un mot d'en-tête dit combien d'entrées sont valides) ;
- S3 essaie ses 9 vecteurs candidats en une passe, avec une réduction en arbre ;
- S6 accumule ses tuiles en mémoire partagée.

**Simulation** (`tests/sim_vigie.c`, le contrôleur du pilote compilé tel quel sur un modèle de GPU et de jeu : 25 ms par
image, bruit, pics, latence d'une image ; 20 graines × 30 min, détecteur à 2 ms par passage, soit environ 4 fois
l'estimation). « Ajouté » est le temps moyen que Vigie et les remèdes ajoutent à chaque image.

| Cas | v9/v10 (réf.) | v11 |
|---|---|---|
| A : pas de clignotement | 0,23 ms | **0,11 ms** (0,4 % du temps d'image) |
| B : clignotement, aucun remède n'aide | 0,37 ms, 15,6 % du temps en essai | **0,21 ms**, 9,1 % |
| D / E : le bon remède coûte trop cher | 0,37–0,39 ms, 1 remède gardé à tort | **0,22 ms**, aucun |
| C : r4 enlève 80 %, 0,2 ms | trouvé en 86 s | trouvé en 85 s (0,38 ms au total, remède compris) |
| F / G : autres remèdes | 168 s / 145 s | 161 s / 131 s |
| L : clignotement qui commence à 5 min | recherche 30 s après | 33 s après |
| M : clignotement faible qui commence à 5 min | recherche 93 s après | **53 s** après |
| Session de 2 h, cas A / B | 0,23 / 0,31 ms | **0,10 / 0,14 ms** |

Avec un détecteur à 4 ms par passage (cas pessimiste), les remèdes gardés à tort tombent de 3 à 0 (cas D) et de 2 à 0
(cas O, remède à 1,6 budget). Les pires 10 secondes restent autour de 2 ms ajoutées par image dans les deux versions :
c'est la part d'essai à 4 %, qui ne dure que le temps d'une recherche. En régime normal, Vigie coûte donc environ
0,1 ms sur 25 ms. Il ne peut pas, à lui seul, faire passer une image de 25 à 40 ms.

**Pas encore testé sur un vrai Xclipse.** Ce qui a été vérifié sur l'ordinateur :

- les 7 shaders passent la validation de Mesa (`tests/test_vigie.c`) ;
- ACO les compile pour un GPU Xclipse 920, Navi21 et Navi31 (`tests/aco_harness.c`) ;
- la série de correctifs se compile pour Android.

Leur temps réel sur le 540 n'a pas été mesuré : le journal l'affiche (`detector … ms a run`). Si un jeu plante ou
s'affiche mal avec Vigie actif, revenir à `off` : désactivé, Vigie n'enregistre rien et ne change rien.

## 0 septies. Moins d'attentes dans le GPU, code identique à chaque compilation (actif par défaut, v13)

Sur le Xclipse, ACO produit le jeu d'instructions RDNA3. Dans deux situations, le compilateur doit insérer une
attente (`s_waitcnt_depctr`) qui laisse finir **tous** les calculs vectoriels en cours avant de continuer :

- un registre de masque (celui qui dit quels pixels prennent quelle branche d'un `v_cndmask`, d'une retenue…)
  est réécrit puis relu ;
- le résultat d'une fonction transcendante (racine, inverse, exp, log, sin…) est utilisé trop tôt.

La v13 apprend à deux étapes du compilateur à éviter ces attentes :

- **l'allocation des registres** prend, quand un autre registre est libre, un registre scalaire qui n'a pas
  servi de masque récemment ;
- **l'ordonnanceur** compte le prix d'une attente : il place d'abord une autre instruction prête, s'il y en a une.

Seuls le choix des registres et l'ordre des instructions changent : chaque instruction calcule la même valeur,
l'image est la même.

Mesures sur PC (ACO compile pour un Xclipse 920, wave64, les 156 pipelines du cache Eden de Witcher 3) :

| | v12 | v13 |
|---|---|---|
| Attentes `s_waitcnt_depctr` | 1355 | **772 (−43 %)** |
| dont masques réécrits | 423 | 43 (−90 %) |
| dont fonctions transcendantes | 932 | 729 (−22 %) |
| Instructions des fragment shaders | 38 756 | 38 172 (−1,51 %) |
| Latence estimée des fragment shaders, attentes comprises | | −0,76 % (99 shaders mieux, 7 moins bien, 6 cycles au pire) |
| Vertex shaders | | mêmes instructions ; latence +5 cycles sur l'ensemble des 156 |
| Registres VGPR et SGPR | | identiques : même nombre de vagues en parallèle |
| Validation IR et allocation d'ACO | | aucune erreur |
| Temps de compilation du corpus | 6,60 s | 6,67 s, dans le bruit de mesure |

Le gain attendu est **petit** : il porte sur environ 1 % du temps des fragment shaders, et seulement quand le GPU
limite (`LIMITER=GPU/US`, section 1). Il reste 729 attentes sur des fonctions transcendantes. Dans 344 cas,
l'instruction qui utilise le résultat suit directement : il n'y a rien à placer entre les deux sans changer
le calcul.

**Code identique à chaque compilation.** En comparant deux compilations du corpus, un shader de Witcher 3 sortait
différent à chaque fois. Cause : la fonction de Mesa qui précalcule un échantillonnage de cubemap
(`cube_amd`) ne fixe pas le numéro de face quand la coordonnée contient un NaN. Le numéro gardait la valeur
laissée en mémoire (0x55c0, 0x5626, 0x5627 sur trois compilations). Dans un tableau de cubemaps, ce numéro
désigne aussi le calque, donc la texture lue pouvait changer selon la compilation. La v13 précalcule comme le GPU,
avec la même structure que LLVM : face 0 pour un NaN, et un résultat identique à l'ancien pour toute autre valeur.
Vérifié sur 20 millions de coordonnées (`tests/cube_fold.c`). Les 312 shaders du corpus sortent maintenant
identiques d'une compilation à l'autre. Ce défaut est aussi dans la version officielle de Mesa.

**Pas encore testé sur un vrai Xclipse.** Pour revenir au code de la v12 (le cache de shaders change, donc mesurer
au deuxième lancement) :

```
adb shell setprop debug.radv_xclipse_hazard_aware 0
```

La correction des cubemaps reste active : elle ne change que des shaders dont le résultat était indéfini.

## 0 octies. Moins de travail processeur par dessin (actif par défaut, v14)

À chaque dessin, l'émulateur appelle le pilote plusieurs fois : lier un pipeline, des descripteurs, des vertex
buffers, des constantes, puis dessiner. Le pilote traduit ces appels en commandes pour le GPU. La v14 fait le
même travail avec moins d'instructions. Les commandes produites ne changent pas :

- **Écritures de registres.** Sur le Xclipse 540, chaque écriture de registre passe par une table de
  correspondance propre au TITAN. Avant, chaque écriture relisait plusieurs réglages (une dizaine
  d'instructions). La v14 les résume une fois au démarrage en un seul mode. Dans le cas normal, une adresse
  connue à la compilation est convertie à la compilation, et une adresse variable coûte une lecture de table.
  Les tables sont remplies à partir de la fonction d'origine et vérifiées au démarrage.
- **Journal et prélecture DMA.** Le pilote ne prépare plus les arguments d'un message de journal qui ne sera
  pas affiché. Il ne calcule plus non plus une prélecture DMA que le Xclipse ignore.
- **Descripteurs.**
  - Une seule suite de paquets pour tous les étages graphiques.
  - L'adresse des registres de chaque jeu de descripteurs est calculée une fois par shader au lieu d'une fois
    par dessin.
  - Relier les jeux déjà liés (sans offset dynamique) ne fait plus rien, comme le pilote d'origine le faisait
    jeu par jeu.
  - Les mots constants d'un descripteur de buffer sont calculés au démarrage. Ce raccourci n'est utilisé que
    s'il a redonné exactement le résultat du calcul complet sur un jeu d'adresses et de tailles de test.
- **Entrée des sommets.** Ce que `vkCmdSetVertexInputEXT` déduit de chaque format est calculé une fois au
  démarrage. Les descripteurs de vertex buffers lisent leurs constantes une fois par envoi au lieu d'une fois
  par attribut.
- **Prologues et épilogues de shaders.** Une petite mémoire par command buffer garde le dernier résultat de la
  recherche dans le cache des morceaux de shaders. Elle ne renvoie que des morceaux que ce cache a déjà
  renvoyés pour la même clé, et ces morceaux restent valides jusqu'à la destruction du device.

**Comment c'est vérifié.** Un banc rejoue les mêmes 4000 dessins à travers le pilote compilé pour PC, avec
l'identité du Xclipse 540, et enregistre tout ce que le pilote écrit pour le GPU. Il couvre quatre cas :

- **A** : un pipeline différent à chaque dessin, le pire cas ;
- **B** : un changement de pipeline une fois sur quatre ;
- **C** : un pipeline par passe de 400 dessins, le plus proche de Peanuts (push descriptors, entrée des sommets
  dynamique) ;
- **D** : ce qu'utilise Eden. On y trouve des push descriptors par template, des jeux de descripteurs alloués
  et remplis à chaque dessin avec un offset dynamique, des constantes poussées, des dessins non indexés et
  instanciés, et des dispatchs de calcul entre les passes.

Dans les quatre cas, les commandes et les données envoyées au GPU sont **identiques octet pour octet** à celles
de la v13, y compris avec `RADV_XCLIPSE_MAPFAST=0`. La mémoire des jeux de descripteurs est identique aussi.
Dans D, 16 octets de remplissage par descripteur d'image poussé varient d'une exécution à l'autre, dans les deux
versions. Le pilote d'origine ne les initialise jamais et le GPU ne les lit pas. Avec un remplissage fixe
(`MALLOC_PERTURB_`), tout est identique. Le compilateur de shaders n'a pas changé : le corpus Witcher 3 sort
identique.

Mesures sur PC (x86, GCC -O3). Instructions du pilote par dessin (callgrind) et temps minimal par dessin :

| Cas | v13 instr./dessin | v14 instr./dessin | v13 ns/dessin | v14 ns/dessin |
|---|---|---|---|---|
| A, pipeline à chaque dessin | 7739 | **5209 (−32,7 %)** | 726 | **444 (−38,9 %)** |
| B, changement 1 fois sur 4 | 3389 | **2242 (−33,8 %)** | 280 | **222 (−20,7 %)** |
| C, profil Peanuts | 1966 | **1279 (−34,9 %)** | 126 | **95 (−24,5 %)** |
| D, profil Eden | 3578 | **2662 (−25,6 %)** | 348 | **276 (−20,6 %)** |

**L'échelle réelle.** Le pilote ne prend qu'une petite part du temps processeur d'un émulateur : environ 0,5 à
2 ms par image, selon le nombre de dessins. Pour 3000 dessins par image, la v14 économise environ 0,1 à 0,2 ms par
image sur ce PC. Sur l'A720 du téléphone, l'économie devrait être du même ordre ou un peu plus grande : c'est une
estimation. La v14 rend le pilote plus léger, mais elle ne fera pas à elle seule passer une image de 40 ms à 30 ms.
Les pics de 40 ms viennent plus probablement de la compilation des shaders (environ 15 ms par pipeline sur PC).

Deux pistes essayées ont été abandonnées, parce qu'elles ralentissaient un des cas. La première lisait le mode
des registres une fois par bloc de commandes au lieu d'une fois par écriture. La seconde sortait de la boucle le
calcul des constantes de buffer, dans `vkUpdateDescriptorSets`.

**Pas encore testé sur un vrai Xclipse.** Deux options permettent de comparer avec les anciens chemins :

```
adb shell setprop debug.radv_xclipse_mapfast 0    # conversion des registres : chemin général
adb shell setprop debug.radv_xclipse_epimemo 0    # sans la mémoire des épilogues
```

Les autres changements n'ont pas d'option : ils font les mêmes calculs que le code d'origine, dans un autre
ordre ou une seule fois.

## 0 nonies. Compilation des pipelines plus courte, même résultat (actif par défaut, v15)

Quand un jeu demande un nouveau pipeline, le pilote compile ses shaders pendant la partie : c'est la source
principale des saccades. Le profil de cette compilation est plat : aucune fonction ne prend plus de 6 % du
temps. Il n'existe donc pas d'astuce unique qui la rende deux fois plus rapide. La v15 retire des calculs dont on
peut prouver qu'ils ne changent rien :

- **Passes sans effet détectées d'avance.** Deux passes NIR (propagation des copies, suppression des écritures
  mortes) parcourent tout le shader pour souvent ne rien trouver. Un test rapide prouve qu'il n'y a rien à faire :
  une écriture ne peut être remplacée ou supprimée que si le chemin d'accès d'une autre opération commence par le
  sien. En cas de doute, la passe complète tourne.
- **Cache de classes flottantes invalidé au plus juste.** Après chaque simplification algébrique, le pilote
  vidait tout le cache de l'analyse « ce nombre est-il positif, entier, fini… ». La classe d'une valeur ne dépend
  que de ses sources. Seuls les utilisateurs de la valeur remplacée, et leurs propres utilisateurs, sont donc
  oubliés. Le résultat est le même qu'avec un cache vidé.
- **Table de l'élimination des sous-expressions communes dimensionnée dès le départ**, au lieu d'être agrandie
  plusieurs fois.

**Vérifications.** Sur les 156 pipelines du corpus, les hashes et les statistiques ACO sont identiques. Les
6166 tests NIR passent. Le test rapide a été comparé à la passe complète sur 100 000 shaders aléatoires : il n'a
jamais conclu « rien à faire » quand la passe faisait quelque chose. Le cache partiel a été comparé à un cache
recalculé de zéro après chacun des 62 000 remplacements du corpus, soit environ 12,3 millions d'entrées : toutes
étaient identiques.

| Corpus, 156 pipelines (PC, moyenne de 3) | v14 | v15 |
|---|---|---|
| Temps total de compilation | ≈ 844 ms | **813 ms (≈ −3,7 %)** |

Pour un pipeline d'environ 15 ms sur PC, cela fait environ 0,5 ms de moins par compilation. Les saccades sont un
peu plus courtes, mais elles ne disparaissent pas. Ce changement ne corrige aucun défaut graphique : le code
produit est exactement le même. **Pas encore testé sur le téléphone.** Il n'y a pas d'option pour le désactiver,
parce que le résultat est identique.

## 0 decies. Décodage ASTC/ETC2 par le matériel ou par shader, au choix (v16, matériel par défaut)

Le Xclipse décode l'ASTC et l'ETC2 dans son unité de texture, et le pilote s'en sert par défaut. Le pilote Samsung
utilise la même unité. Un défaut de texture visible avec les deux pilotes (peau blanche ou sombre de près dans
The Witcher 3) peut donc venir de ce décodeur matériel. Deux réglages permettent de le vérifier :

```
adb shell setprop debug.radv_xclipse_astc 0   # ASTC décodé par un shader (décodeur de référence)
adb shell setprop debug.radv_xclipse_etc2 0   # idem pour ETC2/EAC
# relancer le jeu ; « setprop ... 1 » ou un téléphone redémarré revient au matériel
```

- **Le défaut disparaît** : il vient du décodeur matériel du Xclipse. Le format fautif est alors identifié, et on
  pourra ne contourner que lui.
- **Le défaut reste** : le décodage n'y est pour rien. Il vient de la traduction des shaders par l'émulateur ou
  des données du jeu, et pas du pilote.

Avec le décodage par shader, chaque texture est décodée à l'envoi et occupe plus de mémoire. Le chargement est
plus lent, et les FPS peuvent baisser dans les scènes riches en textures. C'est un outil de diagnostic, pas un
réglage à garder. Sans réglage, rien ne change par rapport à la v15. **Pas encore testé sur le téléphone.**

### Pistes étudiées pour la v16 et écartées

- **Multiplications « D3D9 » (x·0 = 0).** Eden traduit ce mode des shaders Switch par deux comparaisons, un
  « ou » et une sélection autour de la multiplication, soit 4 à 5 instructions au lieu d'une (`v_mul_legacy`). Le
  compilateur sait déjà reconnaître ce motif pour la multiplication. Pour la multiplication-addition, la
  réécriture changerait le signe d'un zéro, car Eden demande de le conserver. Surtout, le motif n'apparaît que
  dans **au plus 5 des 316 shaders Witcher 3** (56 comparaisons à zéro en tout) du cache Eden envoyé (le corpus des sections précédentes, mal
  nommé « FC 27 » jusqu'à la v15). Le gain serait invisible, donc rien n'a été changé.
- **Lecture par le processeur de la mémoire écrite par le GPU.** Toute la mémoire visible par le CPU est en
  écriture combinée sur le noyau sgpu (`CONFIG_DRM_SGPU_FORCE_WRITECOMBINE`) : les relectures d'Eden y sont
  plusieurs fois plus lentes qu'en mémoire cachée. Le noyau permet une mémoire cachée seulement par import d'un
  dma-buf (`/dev/dma_heap/system`). `USERPTR` est refusé sur ce GPU non cohérent, et `CACHESYNC` ignore la
  mémoire combinée. Il faudrait alors invalider les caches du CPU à la main après chaque fin de travail du GPU,
  sur les zones écrites. Un oubli donnerait des données périmées, donc de nouveaux défauts graphiques. Le gain
  dépend du volume relu par Eden, qui dépend de la précision GPU choisie et ne peut être mesuré que sur le
  téléphone. Ce n'est pas fait tant que ce volume n'est pas connu.
- **« CPU 100 % ».** Le pilote n'attend pas en boucle : il dort dans le noyau. La v14 a déjà réduit son travail
  par dessin. La charge affichée vient surtout de l'émulation du processeur de la Switch, et aucun pilote
  graphique ne peut l'alléger.

## 1. Mesurer d'abord : qui limite les FPS ?

Un pilote ne peut accélérer que le travail du GPU. Si l'émulateur attend le **processeur**
(recompilation ARM, émulation du CPU de la Switch, audio), un pilote plus rapide ne donne
**aucune** image de plus. radv-xclipse contient déjà un instrument qui tranche :

```
adb shell setprop debug.radv_xclipse_perf 1
# relancer le jeu, se placer dans la scène lente, puis :
adb logcat -s RADV_PERF
```

Toutes les 2 secondes, une ligne `[PERF] … fps=… | LIMITER=…` :

| `LIMITER=` | Signification | Ce que Nova peut faire |
|---|---|---|
| `GPU/US` | le jeu attend le GPU plus de la moitié du temps | **c'est le cas où Nova peut aider** |
| `MIXED` | attente GPU entre 20 et 50 % | gain possible, mais partiel |
| `APP CPU` | le GPU attend l'émulateur | rien : il faut alléger le CPU (réglages d'Eden, résolution n'y change rien) |
| `SHADER COMPILE` | compilation de shaders | saccades, pas un manque de puissance : elles disparaissent une fois le cache rempli |

Pour couper la mesure : `adb shell setprop debug.radv_xclipse_perf ""`. Elle ne modifie pas
le cache de shaders.

### Le temps par image a monté après une mise à jour du pilote ?

Exemple : 40 ms au lieu de 20 à 30. Avant de conclure, deux pièges sont à écarter :

- **Le cache de shaders est froid.** Le premier lancement après un changement de pilote, ou de
  `debug.radv_xclipse_invpos`, recompile tous les shaders : saccades et temps par image plus haut,
  `LIMITER=SHADER COMPILE` dans le journal. Il faut mesurer au **deuxième** lancement, après une minute de jeu.
- **Le téléphone est chaud.** Il faut toujours comparer à la même température : après 10 à 15 minutes de jeu,
  l'Exynos 1580 baisse ses fréquences.

Si le temps reste haut, on coupe les nouveautés **une par une**. On relance le jeu à chaque fois, dans la même scène,
en lisant `fps=` dans `adb logcat -s RADV_PERF` (temps par image = 1000 / fps) :

| Étape | Commande | Si le temps redescend |
|---|---|---|
| 1 | `adb shell setprop debug.radv_xclipse_vigie off` et `adb shell setprop debug.radv_xclipse_vigie_fix ""` | c'était Vigie : envoyer `adb logcat -s radv-xclipse-vigie` |
| 2 | `adb shell setprop debug.radv_xclipse_invpos 0` (mesurer au 2ᵉ lancement) | c'étaient les positions invariantes (section 0 quinquies) |
| 3 | `adb shell setprop debug.radv_xclipse_nanfix 0` | c'était le nettoyage des NaN (section 0) : environ 2,5 % de calcul en plus sur les cibles 16 bits |
| 4 | `adb shell setprop debug.radv_xclipse_hostsync 0` | c'était la synchronisation des écritures (section 0) |
| 5 | `adb shell setprop debug.radv_xclipse_vrs off` et `adb shell setprop debug.radv_xclipse_nova ""` | c'était le shading adaptatif ou le profil Nova |
| 6 | `adb shell setprop debug.radv_xclipse_hazard_aware 0` (mesurer au 2ᵉ lancement) | c'était le nouvel ordonnancement de la v13 (section 0 septies) |

À l'inverse, pour vérifier que la v12 a raison de les couper, on peut réactiver les deux anciennes options :
`adb shell setprop debug.radv_xclipse_power_hold 1` (à mesurer après 10 minutes de jeu) et
`adb shell setprop debug.radv_xclipse_hostsync 2`. Si une ligne `fps=` monte avec l'une d'elles, il faut me le dire.

Une fois le coupable trouvé, on remet les autres réglages à leur valeur par défaut avec `adb shell setprop <nom> ""`.

## 2. Le profil Nova

| Commande | Effet |
|---|---|
| `adb shell setprop debug.radv_xclipse_nova 1` | **wave32** partout + **WGP toujours allumés** |
| `adb shell setprop debug.radv_xclipse_nova 2` | niveau 1 + fonctions RDNA3 (**VOPD**, `v_permlane64`, `s_delay_alu`) |
| `adb shell setprop debug.radv_xclipse_nova ""` | retour au comportement d'origine |

Relancer l'application après chaque changement. Les propriétés `debug.*` disparaissent au
redémarrage du téléphone. Chaque réglage `debug.radv*` fait partie de la clé du cache de
shaders : le premier lancement après un changement recompile les shaders (saccades le temps
que le cache se remplisse), puis tout redevient fluide.

### Niveau 1 : wave32

Le devicetree de l'Exynos 1580 déclare `gc-wave-front-size = 32` : la taille de vague native
du Xclipse 540 est 32. radv-xclipse exécute pourtant tous les shaders en **wave64** (défaut
RADV), ce qui a deux coûts sur ce GPU :

- en wave64, radv-xclipse désactive `v_permlane64` sur tous les Xclipse. Chaque *shuffle* de
  sous-groupe à index variable devient alors « one readlane per lane » : **jusqu'à 64
  instructions au lieu d'une**. Eden en génère pour l'instruction `SHFL` de la Switch, et les
  shaders de Peanuts Native en utilisent aussi ;
- les petits dessins (peu de pixels, peu de sommets) occupent mal une vague de 64.

En wave32, un shuffle est une seule instruction `ds_bpermute_b32`. Le niveau 1 équivaut aux
options RADV standard `cswave32,pswave32,gewave32`, déjà testées en amont sur RDNA.

### Niveau 1 : WGP toujours allumés

Le Xclipse 540 n'a que **2 WGP** (4 CU). Le noyau Samsung (`sgpu`) les met hors tension dès
qu'ils sont inactifs (`RLC_PG_CNTL.STATIC_PER_WGP_PG_ENABLE`, masque « toujours allumé » à 0),
et les rallume au travail suivant, ce qui coûte un délai à chaque reprise. Le noyau expose un
ioctl privé (`AMDGPU_WGP_GATING`, `DRM_COMMAND_BASE + 0x5e`) qui fixe le nombre de WGP toujours
alimentés. Nova le règle à 2 tant que le jeu tourne, et le remet à 0 à la fermeture.

Le journal (`adb logcat | grep "WGP always-on"`) indique si le noyau a accepté :
`radv/xclipse nova: WGP always-on 2 -> ok (0)`. Avec `refused`, le noyau du téléphone refuse et
seul le wave32 s'applique. Coût : un peu plus de consommation au repos pendant le jeu. Réglable
seul avec `debug.radv_xclipse_wgp_aon 1`.

### Niveau 2 : fonctions RDNA3

radv-xclipse compile en jeu d'instructions GFX11 (RDNA3) mais désactive sur **tous** les
Xclipse trois fonctions mises au point sur le Xclipse 920 (RDNA2), qui ne les a pas :

| Fonction | Effet si le 540 l'a |
|---|---|
| **VOPD** (dual-issue VALU) | jusqu'à 2 opérations de calcul par cycle, en wave32 seulement (d'où le niveau 1 inclus) |
| **`v_permlane64_b32`** | shuffles rapides en wave64 (ceux qui restent, par exemple dans les shaders internes) |
| **`s_delay_alu`** | indications d'ordonnancement, moins d'attentes entre instructions dépendantes |

Personne n'a vérifié que le 540 les exécute correctement. Si le niveau 2 donne une image
cassée, un plantage ou un blocage, revenir au niveau 1. Chaque fonction reste réglable seule :
`debug.radv_xclipse_vopd`, `debug.radv_xclipse_permlane64`, `debug.radv_xclipse_delay_alu`.

## 3. Protocole de test

Toujours **dans la même scène**, cache de shaders déjà rempli (jouer une minute avant de
noter), en relevant `fps=` et `LIMITER=` du journal `RADV_PERF` :

1. référence : `setprop debug.radv_xclipse_nova ""` ;
2. `setprop debug.radv_xclipse_nova 1` ;
3. `setprop debug.radv_xclipse_nova 2`.

Garder le niveau qui donne le plus de FPS sans défaut d'image. Faire les mesures téléphone
froid : après quelques minutes de jeu, la limitation thermique (ci-dessous) fausse la
comparaison.

## 4. Ce qu'un pilote ne peut pas changer

L'analyse du noyau Samsung de l'Exynos 1580 (`drivers/gpu/drm/sgpu`, `s5e8855-sgpu.dtsi`) montre
que les autres leviers sont déjà utilisés, ou hors de portée d'un pilote Vulkan :

| Mécanisme | Constat |
|---|---|
| Fréquence GPU (102 à 1408 MHz) | le gouverneur du noyau la monte d'après le temps où le GPU a du travail en cours. Quand le GPU limite, il est déjà au maximum. Un pilote ne peut pas la forcer. |
| Cache LLC du SoC | déjà attribué au GPU par le noyau (16 voies au-delà de 544 MHz, réglages « golden » `GL2ACEM_LLC_MTY0_CTRL` pour la mémoire de type 0 qu'utilise RADV). Rien à gagner. |
| `cl_boost` (1,3 GHz) | réservé aux charges 100 % compute (OpenCL), jamais actif en jeu. |
| **GVF** (limitation thermique) | le noyau insère des périodes d'inactivité forcée quand le GPU chauffe. C'est la cause la plus probable des chutes de FPS au bout de quelques minutes. Seul le refroidissement y peut quelque chose (coque retirée, ventilateur, pièce fraîche). |

## 5. Ce qui change par rapport à radv-xclipse

| | radv-xclipse | Nova |
|---|---|---|
| Optimisation | `debugoptimized` (`-O2 -g`) | `release` (`-O3`) |
| Optimisation à l'édition de liens (LTO) | non | non : Mesa la refuse explicitement (« Building Mesa with LTO is not supported ») |
| Processeur ciblé | `-march=armv8.2-a`, générique, tous les Exynos | `-mcpu=cortex-a720+nosve` : instructions et ordonnancement A720/A520, sans vectorisation SVE (aucun gain pour ce code, et un risque de plantage si le noyau ne l'expose pas) |
| Profil Nova | — | `debug.radv_xclipse_nova` 1 / 2, désactivé par défaut |
| Corrections de rendu | — | écritures du processeur, blending double source, textures BC écrites par le jeu, pixels NaN (section 0), actives |
| Alimentation du GPU | coupée à chaque pause | pareil depuis la v12 ; `debug.radv_xclipse_power_hold 1` la maintient (section 0 bis) |
| Synchronisation avant envoi | — | `dsb sy` du cœur qui envoie (v12) ; `debug.radv_xclipse_hostsync 2` ajoute `membarrier` |
| Shading adaptatif | — | `debug.radv_xclipse_vrs` auto / 2x1 / 2x2, désactivé par défaut (section 0 ter) |
| VRS contenu | — | `debug.radv_xclipse_vrs` content / content-auto, désactivé par défaut (section 0 quater) |
| Positions invariantes | — | `debug.radv_xclipse_invpos`, actif (section 0 quinquies, v9) |
| Mesure du clignotement | — | `debug.radv_xclipse_vigie` log / auto, désactivé par défaut (section 0 sexies, v9, coût revu en v11) |
| Attentes du pipeline vectoriel | insérées sans chercher à les éviter | registres et ordre choisis pour les éviter, `debug.radv_xclipse_hazard_aware`, actif (section 0 septies, v13) |
| Cubemaps précalculées sur un NaN | face au hasard, code différent à chaque compilation | face calculée comme le GPU (section 0 septies, v13) |
| Travail processeur par dessin | — | −26 à −35 % d'instructions, mêmes commandes GPU ; `debug.radv_xclipse_mapfast` 0 et `debug.radv_xclipse_epimemo` 0 pour comparer (section 0 octies, v14) |
| Compilation des pipelines | — | ≈ −3,7 % de temps, même code GPU (section 0 nonies, v15) |

La compilation seule réduit le coût CPU du pilote (enregistrement des commandes, compilation
des shaders par ACO, donc un peu moins de saccades) : quelques pourcents du temps passé dans le
pilote. **Aucune de ces modifications n'a été mesurée sur un vrai Xclipse** : à comparer
soi-même avec le protocole ci-dessus.

## Analyse faite

### Comparaison avec Turnip

Turnip (pilote Mesa des Adreno) doit ses performances à des mécanismes propres à l'architecture
Adreno : rendu par tuiles en GMEM, LRZ, UBWC, réglage des bins. Rien de cela n'existe sur un GPU
RDNA comme le Xclipse. L'équivalent de Turnip pour cette architecture est **RADV/ACO**, le pilote
AMD de Mesa (Valve), et radv-xclipse en est déjà un portage. Le chemin CPU de RADV est déjà très
optimisé en amont, et la journalisation et les statistiques ajoutées par radv-xclipse sont
désactivées ou presque gratuites par défaut. Aucun gaspillage évident n'a été trouvé à supprimer
dans le code.

### Compatibilité avec Peanuts Native

D'après sa section « GPUs other than Adreno », Peanuts Native (testé seulement sur Snapdragon)
a besoin, sur un autre GPU, de :

| Exigence de Peanuts Native | radv-xclipse / Nova |
|---|---|
| `VK_EXT_map_memory_placed` (sinon écran noir) | **oui** (`memoryMapPlaced`, `memoryUnmapReserve`) |
| Mémoire device-local + host-visible + coherent + **cached** (sinon lectures CPU lentes) | **oui** (type GTT en cache, marqué device-local sur Xclipse) |
| Textures BC1-BC7 natives | oui : BC1-3 en matériel, BC4-7 émulées par le pilote (conversion avec perte par défaut, voir les options `debug.radv_xclipse_*`) |
| Push descriptors, vertex input dynamic state, null descriptors, update-after-bind, timeline semaphores | oui |
| Sous-groupes de 32 ou 64 | oui (RDNA : 32/64) |
| Float64, geometry, tessellation, lecture d'images sans format | oui |

Le pilote Samsung d'origine n'a probablement pas `VK_EXT_map_memory_placed` : avec lui, Peanuts
Native risque l'écran noir. radv-xclipse/Nova coche toutes les cases connues, mais personne n'a
encore lancé Peanuts Native sur un Xclipse : c'est à tester. Peanuts Native demande aussi 12 Go
de RAM, le Galaxy A56 en a 8.

## Installer

Importer le zip comme pilote GPU personnalisé (Eden : gestionnaire de pilotes ; Peanuts Native :
Settings › GPU driver › Install, fichier zip). En cas de problème, effacer les propriétés
`debug.radv_xclipse_*` ou revenir au zip radv-xclipse v1.9.0 d'origine.

## Reconstruire

`./build-nova.sh <android-ndk> [checkout radv-xclipse]` (NDK r28+, meson ≥ 1.4, ninja, mako,
glslangValidator). Le script récupère radv-xclipse v1.9.0, applique `patches/` et écrit le zip
dans `dist/`. La v9, la v11 et la v12 ont été compilées ainsi avec le NDK r28c et glslang 16.6.

`tests/test_vigie.c` construit les sept shaders de Vigie et les fait passer par le validateur de Mesa. Il se compile
contre une construction de Mesa pour le PC (debug), en incluant `meta/radv_meta_xclipse_vigie.c` ; la marche à suivre
est en tête du fichier.

Les autres outils de `tests/` :

- `sim_vigie.c` simule le contrôleur de Vigie. Il inclut `radv_xclipse_vigie.c` sans modification et le fait tourner
  sur un modèle de GPU et de jeu, avec 15 scénarios. Commande : `./sim_vigie <graines> <minutes> <ms par passage du
  détecteur> [lettres des scénarios]`. Il se compile avec les options de ce fichier dans la construction PC, en le
  liant à `libmesa_util.a` et `libmesa_util_c11.a`.
- `pocock.c` recalcule les bornes de Pocock par Monte-Carlo : `./pocock 24 0.10` donne 2,098 et `./pocock 24 0.025`
  donne 2,699.
- `aco_harness.c` charge le pilote construit pour le PC avec le faux noyau de Mesa (drm-shim) et enregistre des
  barrières de présentation, ce qui force la compilation des shaders de Vigie par ACO. Commande :
  `LD_PRELOAD=libamdgpu_noop_drm_shim.so AMDGPU_GPU_ID=navi21 RADV_XCLIPSE_VIGIE=auto RADV_DEBUG=metashaders,asm ./aco_harness libvulkan_radeon.so 6`.
- `test_vigie_stubs.c` contient les fonctions vides que `test_vigie.c` doit lier.
- `bench_submit.c` mesure le coût d'un envoi de commandes (`vkQueueSubmit` puis attente), avec des threads occupés à
  côté, comme ceux d'un émulateur. Commande : `LD_PRELOAD=libamdgpu_noop_drm_shim.so AMDGPU_GPU_ID=xclipse920
  RADV_XCLIPSE_HOSTSYNC=<0|1|2> ./bench_submit libvulkan_radeon.so 5000 2`. Il se compile avec
  `cc -O2 -I<mesa>/include bench_submit.c -ldl -lpthread`.
