# Plan : tout faire dans le pilote radv-xclipse-nova

Ce document rassemble les objectifs, les hypothèses et le plan de travail issus de
[`METHODE_DELTA.md`](METHODE_DELTA.md) et [`METHODE_REMANENCE.md`](METHODE_REMANENCE.md). Il fixe ce que le
pilote doit apporter au Galaxy A56 (Exynos 1580, Xclipse 540), dans quel ordre, et comment le vérifier. Aucun
chiffre de ce document n'a encore été mesuré sur le téléphone : ce sont des estimations tirées des essais et des
modèles.

## Objectifs

1. **Tenir 30 FPS stables**, c'est-à-dire chaque image en moins de 33 ms, y compris les plus lourdes, et encore
   après 20 minutes de jeu, téléphone chaud.
2. **Tout faire dans le pilote.** Un pilote fonctionne avec les versions officielles de Peanuts Native et d'Eden,
   quelles que soient leurs mises à jour. Le but est de ne plus avoir à maintenir un fork d'émulateur pour gagner
   en performance.
3. **Ne jamais dégrader l'image sans le savoir.** Chaque algorithme est soit exact (image identique), soit
   accompagné d'une mesure de son écart.
4. **Concevoir et tester chaque algorithme avant de l'écrire dans le pilote**, avec un banc d'essai, comme pour
   la Rémanence (`tools/remanence-lab/`).

## Hypothèses

### Sur le pilote

- Le pilote est une bibliothèque chargée dans le processus de l'émulateur. Il s'exécute sur le processeur et voit
  tout ce qui passe par Vulkan : les commandes graphiques, les shaders (qu'il compile lui-même avec ACO), la
  mémoire et les calculs confiés au GPU.
- Le pilote ne voit pas le code du jeu qui tourne sur le processeur (IA, physique, logique), ni le travail interne
  de l'émulateur : la traduction NVN vers Vulkan du rejeu de Peanuts, l'émulation GPU et les macros d'Eden. Il ne
  peut pas les modifier proprement. Réécrire leur code en mémoire serait techniquement possible mais fragile, et
  ce plan l'exclut.
- Le pilote peut reconnaître l'application qui l'utilise et lui appliquer des réglages propres (fichiers `drirc`
  de Mesa).

### Sur le matériel

- Le Xclipse 540 compte 2 WGP (4 CU), monte à 1408 MHz et calcule environ 0,72 TFLOPS en FP32. radv-xclipse le
  traite au niveau matériel RDNA2 (GFX10_3) avec le jeu d'instructions RDNA3 (GFX11).
- Le calcul arithmétique ne pèse qu'environ 1,5 ms dans une image en 720p. Le reste part dans la mémoire, les
  textures, la rastérisation et les attentes. Une astuce arithmétique ne peut donc pas donner un grand facteur.
- Les fonctions suivantes n'ont jamais été testées sur un vrai 540 : le shading à taux variable (et le registre
  `DB_VRS_OVERRIDE_CNTL`, jamais écrit), le regroupement des triangles (PBB) sans valeurs constructeur,
  l'élimination des triangles invisibles (NGG culling), `VK_EXT_device_generated_commands`,
  `VK_EXT_nested_command_buffer` et `VK_EXT_descriptor_buffer`.
- Le niveau 2 de Nova (VOPD, `v_permlane64`) est risqué : il fait planter le cœur du Xclipse 920, dont le 540
  reprend la conception.

### Sur les jeux

- Un jeu est limité soit par le GPU (`LIMITER=GPU/US`), soit par le processeur (`LIMITER=APP CPU`), et les gains
  ne se multiplient que s'ils visent la même limite.
- Le processeur limite surtout les villes et les foules, les combats avec beaucoup d'ennemis, les mondes ouverts
  qui chargent en continu, la physique et les scènes avec énormément de dessins. Tears of the Kingdom dans
  Peanuts en est l'exemple mesuré : 31 ms par image, dont 20 ms de GPU.
- Dans Peanuts, les appels au pilote représentent environ un quart du temps du thread de rejeu. C'est la seule
  part du travail processeur de l'émulateur que le pilote peut réduire.
- La chaleur est la première cause d'instabilité : le noyau bride le GPU (GVF) après quelques minutes. Le
  processeur et le GPU partagent la même enveloppe thermique.

## Ce que le pilote peut faire

| Domaine | Algorithme | Ce qu'il change | Gain estimé | Exact ? |
|---|---|---|---|---|
| Shaders | Positions toujours calculées de la même façon | Supprime les clignotements de type z-fighting dans tous les jeux | aucun gain de FPS, image propre | oui |
| Shaders | Spécialisation sur les valeurs qui ne changent jamais | Des shaders plus courts et moins de registres | 0 à 30 % sur les shaders concernés | oui |
| Shaders | Précision 16 bits prouvée invisible | Deux opérations par instruction, moins de registres | jusqu'à ×2 sur ces calculs | oui, à un écart prouvé invisible près |
| Commandes | Mémorisation de l'enregistrement | Les suites de commandes répétées ne sont plus préparées à nouveau | part processeur du pilote divisée par 3 à 10 | oui |
| Commandes | Correction des commandes mémorisées par un shader | Le processeur n'écrit plus les valeurs qui changent | part processeur du pilote proche de zéro sur les suites répétées | oui |
| Commandes | Barrières inutiles supprimées | Le GPU attend et vide ses caches moins souvent | quelques %, jusqu'à 10 à 15 % dans les émulateurs | oui |
| Commandes | Dessins fusionnés et envois groupés | Moins de travail pour la lecture des commandes et le noyau | faible, à mesurer | oui |
| Matériel | PBB, NGG culling, shading à taux variable | Le GPU traite moins de triangles et de pixels | 5 à 20 % selon les jeux, si le 540 les gère | oui |
| Pixels | Rémanence | 8 fois moins de pixels calculés pour les dessins opaques | ×1,5 à ×2,5 en images calculées si le GPU limite | non, écart mesuré (1,3 à 3,6 dB au budget de 12,5 %) |
| Affichage | Images intermédiaires depuis les sommets mémorisés | Une image générée sur deux | images affichées doublées, environ une demi-image de latence en plus | non, écart mesuré |
| Énergie | Moins de travail GPU à FPS bloqués | Moins de chaleur, bridage thermique plus tardif | FPS tenus plus longtemps, à mesurer après 20 minutes | oui |

## Gains attendus en FPS

| Cas | Avant | Images calculées | Images affichées avec génération |
|---|---|---|---|
| Le GPU limite | 25 FPS | 45 à 75 FPS (×1,8 à ×3) | ×3 à ×5 |
| Le processeur limite (TotK dans Peanuts) | 32 FPS | 36 à 40 FPS (+15 à +25 %) | 64 à 80 FPS |
| Les deux à la fois | 30 FPS | 40 à 50 FPS | 70 à 90 FPS |

Quand le processeur limite, le pilote seul gagne peu, parce que le travail qui bloque appartient à l'émulateur.
Une image générée rend le mouvement plus fluide, mais le jeu ne va pas plus vite. Pour l'objectif de 30 FPS
stables, la meilleure combinaison reste un jeu calculé à 30 ou 40 FPS stables, bloqué à cette valeur, que la
génération double ensuite vers 60 ou 80 images affichées. Sur l'écran à 120 Hz de l'A56, 40 ou 60 images par
seconde paraissent plus régulières que 80.

## Ce qui reste hors du pilote

| Travail | Où il se trouve | Gain possible | Coût |
|---|---|---|---|
| Compilation des listes de commandes du jeu (outil 1 de Δ) | Rejeu de Peanuts | TotK d'environ 32 à 50 FPS, si au moins 40 % du rejeu vient de listes répétées | un correctif de Peanuts à réappliquer à chaque mise à jour |
| Émulation GPU asynchrone, macros compilées sur ARM | Eden | à mesurer | un correctif d'Eden, ou une option existante |
| IA, physique et logique du jeu | Code du jeu | aucun sans réécrire le jeu | hors de portée |

Ce plan ne prévoit pas ces modifications. Si elles deviennent nécessaires, elles tiendront dans quelques
correctifs isolés, sur le modèle de `tools/peanuts-native-nova/patches`, qu'une session peut réappliquer sur une
nouvelle version.

## Ordre de travail

Chaque étape suit le même cycle : concevoir l'algorithme, le tester sur un banc d'essai, chercher ses réglages,
puis seulement l'écrire dans le pilote, et le mesurer sur le téléphone.

1. **Correction des clignotements dans le compilateur.** C'est simple, exact et utile à tous les jeux. **Fait en
   v9** (patch 0011), avec Vigie, la mesure du clignotement et la recherche du remède (patch 0012). Compilés, pas
   encore testés sur le téléphone.
2. **Mémorisation des commandes**, avec correction des valeurs par un shader. Elle réduit la part processeur du
   pilote.
3. **Barrières inutiles** et fonctions du 540 laissées de côté (PBB, NGG culling, shading à taux variable). Ces
   tests sont courts et révèlent ce que le matériel accepte.
4. **Spécialisation des shaders et précision 16 bits prouvée.**
5. **Rémanence**, le plus gros gain pour les jeux limités par le GPU et le plus gros chantier : plusieurs
   semaines.
6. **Images intermédiaires** depuis les sommets mémorisés, qui réutilisent la mémoire des sommets de l'étape 5.

## Tests à faire dès maintenant, sans écrire de code

1. Bloquer chaque jeu à 30 FPS dans l'émulateur, pour que le GPU se repose entre deux images et chauffe moins.
2. Activer le niveau 1 de Nova (`adb shell setprop debug.radv_xclipse_nova 1`) et éviter le niveau 2.
3. Dans Eden : désactiver « Shaders FP32 sur Xclipse/AMD » et « Diag B », puis essayer « Émulation GPU
   asynchrone ». Comparer FPS, image et stabilité.
4. Laisser le cache de shaders se remplir avant de juger les saccades.

## Comment mesurer

Toutes les mesures se font dans la même scène, cache de shaders rempli, avec
`adb shell setprop debug.radv_xclipse_perf 1` puis `adb logcat -s RADV_PERF`. On relève :

- les FPS et la ligne `LIMITER=`, qui indiquent ce qui limite ;
- les FPS à froid, puis après 20 minutes de jeu, pour juger la stabilité ;
- la pire image d'une minute de jeu, et pas seulement la moyenne.

Pour savoir sans outil ce qui limite un jeu, il suffit de baisser la résolution dans l'émulateur. Si les FPS
montent nettement, le GPU limitait. S'ils ne bougent presque pas, c'est le processeur.
