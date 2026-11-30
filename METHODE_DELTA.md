# Méthode Δ : compiler ce qui se répète, calculer juste ce qui se voit

Recherche pour le Galaxy A56 (Exynos 1580, GPU Xclipse 540) sous Eden, Peanuts Nova et
radv-xclipse-nova. Ce document ne contient aucun code : il décrit une méthode, ses fondements
mathématiques, ce qui existe déjà ailleurs, les gains qu'on peut en attendre et la façon de les
vérifier. Les chiffres marqués « calculé ici » ont été recalculés pour ce document, ceux marqués
« estimé » restent à confirmer sur le téléphone.

## Le verdict

Aucune formule ne fera exécuter au Xclipse 540 plus d'opérations par seconde que ses transistors
n'en permettent : 100 % de la puce restent 100 %. La marge se trouve ailleurs, dans la part de ces
opérations qui produit quelque chose de nouveau et de visible. Dans une image émulée, cette part
est faible. Le processeur retraduit à chaque image des listes de commandes que le jeu a
enregistrées une seule fois, le GPU calcule en 32 bits des valeurs que la Switch calculait en
16 bits, et le GPU sprinte puis attend, au tarif énergétique le plus cher.

La méthode Δ consiste à ne payer que pour ce qui change. Elle repose sur cinq outils. Quatre sont
**exacts** (l'image produite est identique, bit pour bit), et le cinquième ne s'écarte de la
Switch que d'une quantité qu'on prouve invisible :

| Outil | Principe mathématique | Où | Gain attendu | Exact ? |
|---|---|---|---|---|
| 1. Compiler les listes de commandes | Évaluation partielle (1re projection de Futamura) | processeur : rejeu de Peanuts, thread GPU d'Eden | rejeu ×2 à ×5 si 70 à 90 % des listes se répètent (estimé) | oui |
| 2. Spécialiser les shaders sur les valeurs observées | Évaluation partielle avec gardes | GPU, calcul et registres | 0 à 30 % du temps des shaders concernés (estimé) | oui |
| 3. Précision prouvée | Bornes de Lipschitz, arithmétique d'intervalles | GPU, Eden (FP16 de la Switch) | jusqu'à ×2 sur le code FP16, souvent 10 à 25 % de l'image (estimé) | oui, à un écart invisible près |
| 4. Ne pas refaire ce qui n'a pas changé | Mémoïsation par empreinte | processeur et GPU | très variable : gros dans les menus, faible en jeu | oui |
| 5. Calculer au prix le plus bas | Convexité de la puissance (inégalité de Jensen) | GPU et processeur, FPS tenus dans la durée | environ 30 % d'énergie GPU en moins quand le processeur limite (modèle) | oui |

Le premier outil est le plus nouveau et vise le goulot qu'on a mesuré : dans Tears of the
Kingdom, l'image prend 31 ms alors que le GPU ne travaille que 20 ms, parce que le thread de rejeu
de Peanuts est saturé. Si le rejeu devient deux fois plus rapide, le jeu passe de 32 FPS à la
limite du GPU, soit environ 50 FPS. Les autres outils relèvent ensuite cette limite.

Un Snapdragon 8 Gen 2 a environ trois fois la puissance de calcul brute du GPU de l'A56, et il le
devance de 1,7 à 2,8 fois selon les tests 3DMark. La méthode ne comble pas cet écart partout.
Elle le comble là où l'émulation gaspille le plus, c'est-à-dire dans les situations où l'A56
décroche aujourd'hui.

## 1. Ce que 0x5f3759df a vraiment fait

### La mécanique

Un flottant 32 bits IEEE s'écrit x = 2^(E−127) × (1 + m), avec un exposant E sur 8 bits et une
mantisse m comprise entre 0 et 1. Si on lit ses 32 bits comme un entier I(x), on obtient
I(x) = 2²³ × (E + m). Comme log₂(1 + m) est proche de m, l'entier I(x) est presque une copie
du logarithme :

    log₂(x) ≈ I(x) / 2²³ − 127 + σ

Sans le décalage σ, l'erreur ne dépasse jamais 0,086 (borne de Mitchell, 1962 ; calculé ici sur
20 000 valeurs), et σ sert à centrer cette erreur autour de zéro. Prendre la puissance p d'un nombre revient à multiplier son logarithme par p, donc à faire une
seule opération entière sur ses bits :

    I(x^p) ≈ p × I(x) + (1 − p) × 2²³ × (127 − σ)

Pour p = −1/2, cette formule donne I(1/√x) ≈ K − I(x)/2, avec K = 1,5 × 2²³ × (127 − σ).
Le choix σ ≈ 0,0450466 donne K = 0x5f3759df. L'erreur de cette première approximation vaut
3,44 %, et une étape de la méthode de Newton la ramène à 0,175 % (calculé ici). La constante de
Lomont (0x5f375a86) ne gagne qu'un dix-millième de point après l'étape de Newton. Celle de Moroz
et Walczyk (0x5f37642f) est optimale sans étape de Newton (3,42 %) ou avec des coefficients de
Newton modifiés.

### Pourquoi la même astuce ne sert plus sur un GPU

En 1999, la racine carrée et la division coûtaient des dizaines de cycles sur le processeur. Les
GPU actuels ont des instructions matérielles pour 1/x, 1/√x, 2^x et log₂ x. Sur le jeu
d'instructions RDNA3 du Xclipse, elles passent par une unité séparée qui tourne en parallèle des
calculs ordinaires. La formule générale reste vraie pour d'autres puissances, mais son erreur
grimpe vite : 4,5 % pour x^0,5, 10 % pour x^2,2 et 31 % pour x^8 (calculé ici). Aucune mesure
publiée ne montre de gain de ces astuces sur un GPU moderne.

### Les trois leçons qui, elles, restent valables

1. **Trouver l'opération qui domine le coût à son époque.** En 1999, c'était la racine carrée.
   En 2026, sur l'A56, ce n'est plus une opération arithmétique : c'est la retraduction de
   commandes déjà traduites, le déplacement des données et l'énergie perdue en sprints.
2. **Exploiter ce que la représentation contient déjà.** Le flottant contenait déjà son
   logarithme. Une liste de commandes préenregistrée contient déjà sa traduction, il suffit de
   ne pas la jeter.
3. **Accepter un écart borné et le corriger à bas prix.** L'étape de Newton corrigeait l'erreur.
   Ici, une analyse mathématique prouve qu'un écart reste sous le seuil de ce que l'écran peut
   afficher, et une correction ciblée traite les rares endroits où il ne l'est pas.

## 2. Où l'A56 perd vraiment

| | Xclipse 540 (A56) | Adreno 740 (8 Gen 2) | Adreno 830 (8 Elite) | Tegra X1 (Switch) |
|---|---|---|---|---|
| Unités de calcul | 2 WGP, 4 CU, 256 voies | 1536 ALU | 1536 ALU | 256 cœurs Maxwell |
| Fréquence max. | 1408 MHz | 680 à 719 MHz | 1100 à 1200 MHz | 768 MHz en salon, 307 à 384 en portable |
| FP32 | 0,72 TFLOPS (1,44 avec le double envoi VOPD, rarement utilisé) | 2,09 à 2,21 TFLOPS | 3,38 à 3,69 TFLOPS | 0,39 TFLOPS en salon |
| FP16 | 1,44 TFLOPS par paires | double de FP32 | double de FP32 | 0,79 TFLOPS en salon |
| Mémoire | LPDDR5, 25,6 ou 51,2 Go/s (largeur de bus incertaine) | LPDDR5X, 67,2 Go/s | LPDDR5X, 84,8 Go/s | LPDDR4, 25,6 Go/s |
| Rendu | immédiat, compression DCC active | par tuiles, 3 Mo de GMEM | par tuiles, 12 Mo de GMEM | immédiat |

Samsung ne publie aucun chiffre de TFLOPS pour le Xclipse 540 : ceux du tableau sont calculés à
partir de la taille du GPU et de sa fréquence maximale, que le device tree du noyau confirme.
Les tests 3DMark donnent un écart plus faible que les TFLOPS. Le Galaxy A56 fait 1322 points en
Wild Life Extreme, contre 3645 pour un S23 Ultra (8 Gen 2), soit 2,8 fois moins. En Steel Nomad
Light, il fait 641 points contre 1098, soit 1,7 fois moins. Un Adreno garde aussi ses cibles de
rendu en mémoire interne (GMEM) et lit et écrit donc beaucoup moins la mémoire vive. Celle de
l'A56 offre de 1,3 à 2,6 fois moins de débit que celle d'un 8 Gen 2, selon la largeur réelle de
son bus.

Trois constats ressortent de l'analyse du code et des mesures déjà faites.

**Le processeur limite Tears of the Kingdom.** L'image prend 31 ms pour 20 ms de travail GPU.
Peanuts n'est pas un émulateur au sens classique : le code ARM64 du jeu tourne nativement, et ses
appels à NVN (l'API graphique de la Switch) sont enregistrés puis rejoués en Vulkan par un seul
thread. Pour Donkey Kong Bananza, la documentation de Peanuts note que l'enregistrement des
commandes (18 à 20 ms) est devenu la limite, même sur un Adreno 840. Le cœur le plus rapide de
l'A56 (Cortex-A720 à 2,9 GHz) est nettement plus lent que ceux des Snapdragon récents.

**Eden fait tourner en FP32 le code FP16 des jeux Switch.** La Switch calcule le FP16 deux fois
plus vite que le FP32, ce qui pousse les développeurs à s'en servir. Sur Xclipse, l'option « Shaders FP32 sur
Xclipse/AMD » (`amd_fp32_shaders`, activée par défaut) transforme chaque instruction FP16 double
(HADD2, HMUL2, HFMA2) en une conversion, deux opérations FP32 et une reconversion. Sur ce code,
l'A56 tombe au niveau d'une Switch en mode salon, avant même le coût de la traduction. La suite
du document montre que cette conversion ne reproduit pas non plus la mise à zéro FP16 de la
Switch qu'elle était censée garantir.

**Rien n'est réutilisé d'une image à l'autre, sauf les pipelines.** Ni Eden ni Peanuts ne
gardent une commande traduite. Eden relit les poignées de texture dans la mémoire du jeu, réécrit
les descripteurs et recopie les petits tampons de constantes à chaque dessin, même quand rien n'a
changé. Il marque aussi l'état « modifié » quand le jeu réécrit un registre avec la même valeur
(`maxwell_3d.cpp:307-311`).

## 3. La loi du rendement utile

Ton intuition « 100 % = 3400 calculs, puis 100 % = 7000 » a un sens précis. Appelons C la
capacité de la puce (opérations par seconde), W le travail utile d'une image et η la part des
opérations exécutées qui sert à ce travail utile. Alors :

    FPS = η × C / W

C est fixé par le silicium et W par le jeu. Seul η peut bouger. Passer de 3400 à 7000 calculs
utiles pour le même 100 % revient à doubler η. Le rendement η se perd de quatre façons, et chaque
outil de la méthode en vise une :

- **la répétition** : on recalcule un résultat déjà connu (outils 1 et 4) ;
- **la généralité** : on exécute un programme prévu pour tous les cas alors que les données
  n'en utilisent qu'un (outil 2) ;
- **l'excès de précision** : on calcule des bits que l'écran ne peut pas afficher (outil 3) ;
- **le mauvais moment** : on paie l'énergie au tarif du sprint (outil 5).

Deux limites physiques encadrent le tout. D'abord, on ne peut pas sauter un calcul dont le
résultat est réellement nouveau : c'est l'équivalent, pour le calcul, du théorème de Shannon sur
la compression. Le gain maximal est donc borné par la quantité de répétition, pas par
l'ingéniosité. Ensuite, déplacer une donnée coûte bien plus cher que la calculer.

Les mesures de Mark Horowitz (Stanford, ISSCC 2014, gravure 45 nm) et de Bill Dally (NVIDIA,
Hot Chips 2023) donnent les ordres de grandeur suivants :

| Opération | Énergie |
|---|---|
| Multiplication-addition FP16 | 1,5 pJ |
| Multiplication FP32 | 3,7 pJ |
| Décodage et ordonnancement d'une instruction | 30 à 70 pJ |
| Lecture d'un mot de 32 bits dans une petite mémoire locale | 5 pJ |
| Lecture d'un mot de 32 bits en mémoire vive (LPDDR) | 640 pJ |

Ces chiffres datent de la gravure 45 nm. Les gravures actuelles les divisent tous, mais le
déplacement des données a moins baissé que le calcul, donc les rapports restent au moins de cet
ordre. Lire un mot en mémoire vive coûte environ 400 fois plus qu'une multiplication-addition FP16,
et le simple fait d'envoyer une instruction coûte plus cher que le calcul qu'elle porte. Il en
découle deux règles pour la méthode. Une instruction qui fait deux opérations (le FP16 par paires)
divise presque par deux le coût réel, pas seulement le nombre d'opérations. Une donnée qu'on ne
relit pas, une commande qu'on ne retraduit pas et une passe qu'on ne refait pas économisent
beaucoup plus que des calculs plus rapides.

## 4. Les cinq outils

### Outil 1 : compiler les listes de commandes

**Le constat.** Les jeux Switch enregistrent beaucoup de leurs commandes graphiques une seule fois
et les rappellent à chaque image. La documentation de Peanuts le note pour Breath of the Wild
(« records its command blocks once, submits them every frame »). Pour Tears of the Kingdom, elle
décrit des listes préenregistrées pour chaque modèle, rangées dans des emplacements fixes, et le
relevé d'appels compte 1,33 million de `nvnCommandBufferCallCommands` en 60 secondes de jeu. Le
rejeu de Peanuts reparcourt pourtant chaque liste à chaque appel, résout à nouveau chaque
pipeline et chaque descripteur, puis l'encodeur refait tous les appels au pilote.

**Le principe mathématique.** Le rejeu est un *interpréteur* : il lit des enregistrements NVN et
exécute pour chacun les appels Vulkan correspondants. Yoshihiko Futamura a montré en 1971 qu'en
spécialisant un interpréteur sur un programme fixé, on obtient un programme compilé. Appliquée
ici, cette « première projection de Futamura » dit qu'une liste NVN préenregistrée, rejouée par un
rejeu spécialisé sur elle, devient une liste Vulkan préenregistrée. On ne traduit plus la liste à
chaque image, on la traduit une fois, comme un JIT compile une fois le code d'un processeur
émulé. Les émulateurs font cela depuis vingt ans pour le code du processeur, et aucun de ceux
étudiés ne le fait aujourd'hui pour les listes de commandes du GPU.

**Les trous.** Une liste n'est pas entièrement figée. Le jeu réécrit en place des poignées de
texture dans ses commandes enregistrées, il lie des textures « différées » dont la poignée est lue
au moment de l'exécution (`nvnCommandBufferBindTexturesDeferred`), et il change le contenu des
tampons de constantes à chaque image. L'évaluation partielle traite ces valeurs comme les
paramètres du programme compilé : la structure de la liste va dans le programme compilé, les
valeurs vont en mémoire. En Vulkan, cela donne :

- la structure (pipelines, ordre des dessins, états) dans un *command buffer secondaire*,
  enregistré une fois et rejoué avec `vkCmdExecuteCommands`, que RADV exécute par chaînage sans
  recopie ;
- les trous dans de la mémoire que le GPU lit au moment de l'exécution : descripteurs dans un
  tampon de descripteurs (`VK_EXT_descriptor_buffer`), adresses de tampons, paramètres de dessin
  indirects.

radv-xclipse v1.9.0 expose les trois extensions nécessaires : `VK_EXT_descriptor_buffer`,
`VK_EXT_nested_command_buffer` et `VK_KHR_maintenance7`. Les deux dernières permettent de mêler
des commandes directes et des secondaires dans une même passe. Sur la file graphique, le pilote
rejoue un secondaire par un simple saut vers ses commandes (paquet IB2,
`radv_amdgpu_cs.c:820-835`), quelle que soit sa longueur. Personne n'a encore vérifié ces
extensions sur un vrai 540. Peanuts lie aujourd'hui ses ressources par des *push descriptors*,
donc passer aux tampons de descripteurs demande de changer son modèle de liaison.

Peanuts connaît déjà ces trous un par un : `OP_BIND_TEX1` et `bh_fresh` existent parce que le jeu
patche ses commandes. La liste des endroits à laisser variables est donc déjà écrite dans son code.

**La validité.** Une liste compilée reste valable tant que le jeu ne la réenregistre pas. Le rejeu
voit chaque réenregistrement passer par les appels NVN, donc la vérification ne coûte qu'un
compteur de génération par liste. Pour les écritures directes du jeu dans la mémoire des
commandes, une empreinte de 128 bits du contenu suffit : la probabilité qu'une liste modifiée
garde la même empreinte vaut environ 10⁻²⁵ par heure de jeu (calculé ici, 3000 consultations par
image et 100 000 listes en mémoire), bien en dessous du taux de pannes du matériel lui-même.

**Le gain.** Appelons C_f le coût de traduction d'un dessin, C_e le calcul de son empreinte, C_r
le rejeu d'un dessin déjà compilé et r la part des dessins déjà compilés. Le coût moyen vaut
alors C_e + (1 − r) × C_f + r × C_r. Avec C_f = 10 µs (30 ms de rejeu pour environ 3000
dessins), C_e = 0,05 µs et C_r = 0,3 µs, tous trois des ordres de grandeur estimés :

| Listes déjà compilées | Coût moyen par dessin | Rejeu accéléré de |
|---|---|---|
| 50 % | 5,2 µs | ×1,9 |
| 70 % | 3,3 µs | ×3,1 |
| 85 % | 1,8 µs | ×5,5 |
| 95 % | 0,8 µs | ×12 |

Dans Tears of the Kingdom, le rejeu n'a besoin d'être que 1,6 fois plus rapide pour que le GPU
(20 ms) redevienne la limite. L'image passe alors de 31 à 20 ms environ, soit de 32 à 50 FPS.

**Ce qui existe déjà.** Dolphin a eu une option « Cache Display Lists » qui compilait les listes
d'affichage du GameCube. Elle a été retirée dans la version 4.0-751 pour un effet minime et des
bugs, parce qu'elle se fondait sur des hypothèses fragiles au lieu d'un suivi exact des écritures. Les
émulateurs Switch (yuzu, Ryujinx, Eden) mettent en cache les *macros* du GPU par empreinte, pas
les commandes. vkd3d retraduit les « bundles » D3D12 à chaque exécution. Aucun émulateur ni
traducteur d'API étudié (yuzu, Eden, Ryujinx, suyu, Citron, Sudachi, Dolphin, RPCS3, Xenia, Cemu,
PCSX2, DXVK, vkd3d-proton, zink, Winlator, Peanuts) ne rejoue une liste de commandes Vulkan
précompilée.

**Dans Eden.** Le principe s'applique aussi, mais c'est plus difficile. Eden ne voit pas des
appels NVN : il voit le flux brut de registres Maxwell que NVN a produit dans la mémoire de
commandes, et chaque segment de ce flux dépend de l'état laissé par le précédent. La clé d'un
segment devient alors son adresse, la génération d'écriture de ses pages (le suivi mémoire d'Eden
la connaît déjà, page par page) et une version de l'état à l'entrée. Avant d'en arriver là, Eden
peut supprimer des répétitions plus simples à chaque dessin, décrites à l'outil 4.

**Comment le vérifier avant de l'écrire.** Il suffit de compter, dans le rejeu de Peanuts, la part
des enregistrements rejoués qui viennent d'une liste déjà rejouée sans réenregistrement, et le
temps passé à les rejouer. Ces deux nombres donnent r et C_f, donc le gain, avant d'écrire la
moindre ligne de la compilation.

### Outil 2 : spécialiser les shaders sur les valeurs observées

**Le constat.** Beaucoup de shaders de jeux sont des « ubershaders » : un seul programme couvre
plusieurs matériaux, et des valeurs de tampons de constantes choisissent les branches (brouillard
actif ou non, nombre de lumières, options du matériau). Une grande partie de ces valeurs ne change
jamais pendant une partie. Le GPU charge pourtant ces valeurs, évalue les conditions et, surtout,
réserve les registres du chemin le plus lourd. Avec quatre CU seulement, chaque registre réservé
réduit le nombre de vagues qui cachent la latence des textures.

**Le principe.** C'est encore l'évaluation partielle : un programme dont une partie des entrées est
connue se réécrit en un programme plus court. Vulkan prévoit exactement l'outil pour cela, les
*constantes de spécialisation* : le pilote reçoit la valeur au moment de créer le pipeline, plie
les constantes et supprime le code mort. L'émulateur n'a donc pas besoin d'un optimiseur à lui.
Il observe les valeurs, choisit celles qui restent constantes, et demande en arrière-plan un
pipeline spécialisé. Une *garde* compare à chaque dessin les quelques mots concernés (quelques
nanosecondes sur le processeur) : si l'une des valeurs a changé, le pipeline générique sert, et
l'image reste exacte.

**Ce qui existe déjà.** Eden le fait déjà, sans garde, pour une seule banque de constantes : celle
du pilote NVN, que `FoldDriverConstBuffer` remplace par des valeurs immédiates
(`constant_propagation_pass.cpp:910-932`). La spécialisation généralisée, avec gardes, ne figure
dans aucun émulateur étudié. Peanuts réécrit déjà le SPIR-V de chaque module à son chargement (la
correction des positions, patch 0009, y marque `NoContraction`), donc l'endroit pour insérer des
constantes de spécialisation existe.

**Le gain** dépend des jeux et se mesure hors ligne : pour chaque shader, il faut relever les mots
de constantes qui gardent la même valeur pendant une partie, puis compter les instructions et les
registres que la spécialisation supprime. On peut attendre de 0 à 30 % sur les shaders concernés.
Le coût vient du nombre de pipelines à compiler, qu'il faut limiter aux shaders les plus utilisés.

### Outil 3 : la précision prouvée

**Le constat.** Le FP16 calcule deux opérations par instruction, occupe deux fois moins de
registres et consomme moins. radv-xclipse le gère entièrement sur le Xclipse 540 : le pilote
regroupe les opérations FP16 par paires (`v_pk_*`), et il sait appliquer la mise à zéro des
dénormaux FP16 que demande la Switch (`shaderDenormFlushToZeroFloat16`). Eden désactive pourtant
le FP16 sur Xclipse, pour deux raisons écrites dans son code : les dépassements et l'impossibilité
supposée de mettre à zéro les dénormaux FP16.

**Pourquoi ces raisons ne tiennent pas.** La conversion en FP32 ne reproduit pas la mise à zéro de
la Switch : un dénormal FP16 (entre 6 × 10⁻⁸ et 6 × 10⁻⁵) devient un nombre FP32 ordinaire, et il
est conservé. Elle ne protège pas non plus des dépassements, puisque le résultat est reconverti
en FP16 à chaque écriture de registre et donne l'infini au-delà de 65504, comme sur la Switch.
Enfin, le bug de peau qui avait motivé cette option venait d'ailleurs (fix2 et fix6 de
`EDEN_CLAUDE.md`), et la fix4 note que les tests avaient écarté le FP16. Avec radv-xclipse-nova,
le chemin exact est donc le FP16 natif avec la mise à zéro FP16 demandée au pilote par
`VK_KHR_shader_float_controls`. Ce chemin suppose de couper « Diag B », qui retire justement
cette extension.

Le pilote exprime ce mode par une contrainte : le FP16 et le FP64 partagent le même réglage des
dénormaux (`32_BIT_ONLY`). Les shaders Switch n'utilisent presque jamais le FP64, donc la
contrainte ne gêne pas, mais il faut vérifier dans le journal d'Eden que le mode FP16 est bien
demandé une fois Diag B coupé.

**L'outil mathématique, pour les cas où le pilote ne suffit pas.** Le pilote Samsung, qui ne
garantit pas la mise à zéro FP16, et la conversion de calculs FP32 en FP16 dans les shaders
traduits demandent une preuve. L'écart introduit par un dénormal ne dépasse pas 2⁻¹⁴ ≈ 6,1 × 10⁻⁵ par opération. Cet écart se propage
jusqu'à la sortie multiplié au plus par la *constante de Lipschitz* L du chemin, c'est-à-dire la
plus grande dérivée possible de la sortie par rapport à la valeur. Une arithmétique d'intervalles
(Moore, 1966) calcule ces bornes à la compilation : une addition, un min, un max ou un clamp ont
L = 1, une multiplication par une valeur bornée par M a L = M. Si L × 6,1 × 10⁻⁵ reste sous la
moitié d'un pas de la cible (1/510 pour une couleur sur 8 bits), l'écart est invisible et le FP16
natif suffit. Seules quelques opérations ont une sensibilité infinie : les comparaisons, les
arrondis (`floor`, `fract`), les inverses et racines de valeurs pouvant être minuscules, les
logarithmes et les conversions en entier. On insère une mise à zéro explicite (deux instructions)
seulement à l'entrée de ces opérations. Le shader garde la vitesse du FP16 et le comportement
de la Switch, à un écart près qu'on a prouvé invisible.

**Le gain** reste borné par la part de FP16 dans les shaders d'un jeu, qu'il faut mesurer. Eden
traduit chaque instruction FP16 double en deux opérations FP16 séparées, que le pilote regroupe
ensuite en une seule instruction par paires (`nir_opt_vectorize`). Sans FP16, la même instruction
coûte de trois à neuf instructions FP32, selon le nombre de conversions que le compilateur
parvient à supprimer. Les registres libérés augmentent en plus l'occupation. Sur le code FP16 lui-même, le gain peut dépasser ×2. Sur
l'image entière, on peut attendre 10 à 25 % dans les jeux Switch 1 qui utilisent beaucoup le FP16.

### Outil 4 : ne pas refaire ce qui n'a pas changé

Une passe de rendu est une fonction pure : mêmes shaders, mêmes états, mêmes données en entrée,
même image en sortie. Si toutes ses entrées sont identiques à celles de l'image précédente, et
que sa cible n'a pas été modifiée depuis, la passe peut être sautée sans aucune différence.
Eden possède déjà l'essentiel de l'information nécessaire : son suivi mémoire marque page par page
ce que le processeur a écrit, et chaque image du cache de textures porte un compteur de
modification (`modification_tick`). Arm fait l'équivalent en matériel sur ses Mali (Transaction
Elimination), et une étude simulée (Rendering Elimination, Anglada et al., 2018) rapporte
×1,74 en moyenne et 38 % d'énergie en moins. Aucun émulateur ne le fait en logiciel.

Le gain est très inégal. Dans un menu ou une scène figée, presque tout disparaît, et le
téléphone refroidit. En jeu, la caméra bouge et la plupart des passes changent, mais certaines
restent stables : les tables de correction des couleurs régénérées à chaque image par beaucoup
de moteurs, des tables d'atmosphère, des couches d'interface.

Le même principe s'applique à une échelle plus fine dans Eden, à chaque dessin :

- ne marquer un registre « modifié » que si sa valeur change, ce qui demande une seule
  comparaison par écriture ;
- ne recopier un tampon de constantes de 4 Kio ou moins que si ses pages ont été écrites
  (`buffer_cache.h:943-969` le recopie aujourd'hui à chaque dessin) ;
- garder les poignées de texture et les descripteurs d'un dessin à l'autre tant que la mémoire qui
  les contient n'a pas été écrite.

### Outil 5 : calculer au prix le plus bas

La puissance dynamique d'une puce vaut environ C × V² × f, et la tension V doit monter avec la
fréquence f. L'énergie par opération croît donc à peu près comme le carré de la fréquence. Cette
fonction est convexe, et l'inégalité de Jensen dit alors que, pour une quantité de travail et un
délai donnés, la vitesse constante consomme le moins d'énergie (résultat de Yao, Demers et
Shenker, 1995). Un GPU qui sprinte à 1408 MHz puis attend paie chaque opération au prix fort.
La table de tension publique d'un GPU mobile comparable (Mali-G57 du MediaTek MT8195, de 0,625 V
à 390 MHz jusqu'à 0,75 V à 880 MHz) montre l'ordre de grandeur : quand la fréquence est
multipliée par 2,26, l'énergie de chaque opération augmente de 44 %. La table du Xclipse 540 se
trouve dans son micrologiciel et n'a pas pu être lue.

Dans le cas de Tears of the Kingdom (20 ms de travail sur une image de 31 ms), un modèle de
tension typique donne 68 mJ par image en sprint suivi d'attente et 43 mJ à 908 MHz réguliers, soit
36 % de moins (calculé ici sur un modèle, pas mesuré sur le téléphone). Le processeur et le GPU partagent la
même enveloppe thermique : chaque joule que le GPU ne dépense pas laisse au processeur, qui limite
ce jeu, plus de marge avant le bridage thermique (GVF). Des études sur téléphone rapportent 24 à
26 % de puissance en moins à FPS égal avec un réglage commun du processeur et du GPU (Pathania et
al., 2014 ; zTT, 2021). Une thèse trouve l'effet inverse sur d'autres charges, donc ce gain reste
à mesurer sur l'Exynos 1580.

Deux réglages de Nova vont dans le sens contraire quand le jeu est limité par le processeur : le
maintien d'alimentation du GPU et les WGP toujours allumés. Ils suppriment des délais de réveil,
mais ils ajoutent de la consommation pendant les attentes. Il faut comparer les FPS après
dix minutes de jeu, et pas seulement à froid.

### Et les pixels ?

Rendre moins de pixels et reconstruire l'image est l'approche la plus répandue (FSR 2 : +46 à
+92 % en 4K ; checkerboard : ×1,14 à ×1,4), mais elle est approchée, et Eden propose déjà la
résolution réduite avec FSR 1. Aucune unité matricielle n'est accessible sur le Xclipse 540 :
radv-xclipse le traite au niveau matériel RDNA2 et n'expose pas `VK_KHR_cooperative_matrix`, et
rien n'indique que le 540 exécute les instructions WMMA. La génération d'images intermédiaires
(Lossless Scaling) existe déjà dans Peanuts et dans les versions récentes d'Eden, mais personne
n'a publié son coût en GPU ni en énergie sur un téléphone. Le
NPU de l'Exynos 1580 reste inutilisé pendant le jeu, mais la seule expérience publique d'un NPU de
téléphone pour l'upscaling (FSR 4 sur le NPU Hexagon d'une Retroid Pocket 6) gagne 14 à 22 % de
FPS pour une énergie par image légèrement plus élevée. C'est une piste de recherche, pas un levier
immédiat.

La suite de cette recherche, [`METHODE_REMANENCE.md`](METHODE_REMANENCE.md), propose une autre voie pour les
pixels, sans unité matricielle ni NPU. Le pilote retient la position de chaque sommet, connaît donc le mouvement
exact de chaque pixel, et ne recalcule qu'une partie des pixels à chaque image.

## 5. Ce que ça donne en chiffres

Les gains se multiplient seulement quand ils visent le même goulot. Dans Tears of the Kingdom, la
limite est le rejeu : l'outil 1 seul peut porter le jeu de 32 à environ 50 FPS, si au moins
40 % du coût du rejeu vient de listes répétées. Au-delà, le GPU limite, et ce sont les outils 2,
4 et 5 qui comptent. Dans un jeu Switch 1 limité par le GPU sous Eden, l'outil 3 vient en
premier.

| Scénario | Limite aujourd'hui | Outils | Estimation |
|---|---|---|---|
| TotK sous Peanuts Nova | rejeu (31 ms) | 1, puis 2, 4, 5 | de 32 à environ 50 FPS avec l'outil 1, au-delà si le GPU descend sous 20 ms |
| Jeu Switch 1 limité par le GPU sous Eden | shaders | 3, puis 2, 4 | 10 à 25 % de temps GPU en moins avec l'outil 3, cumulable avec les autres |
| Jeu limité par le processeur sous Eden | thread GPU d'Eden | 4 (par dessin), puis 1 | à mesurer |
| Session longue, téléphone chaud | bridage thermique | 5 | FPS tenus plus longtemps, à mesurer après 10 min |

## 6. Ce qui ne tient pas dans le texte collé

Le texte collé a raison sur le principe : une meilleure méthode peut valoir plus qu'une puce
plus rapide, et l'histoire de 0x5f3759df le montre. Plusieurs affirmations sont cependant
fausses ou très exagérées.

- **Les « mathématiques floues » à 15 % de l'effort** : aucun résultat ne garantit 99,9 % de
  ressemblance pour 15 % du calcul en général. L'approximation se prouve cas par cas, comme à
  l'outil 3.
- **L'acquisition comprimée (« compressed sensing »)** : reconstruire une image à partir de
  quelques échantillons demande une optimisation itérative bien plus lente que le rendu lui-même.
  En temps réel, ce sont des reconstructions apprises (FSR 4, DLSS, PSSR) qui jouent ce rôle, et
  elles demandent des unités matricielles qu'aucun pilote n'expose sur le Xclipse 540.
- **L'occupation qui passerait de 60 % à 99,9 % grâce à des « algèbres non commutatives »** :
  le GPU ordonnance déjà ses vagues de façon asynchrone en matériel. Les gains réalistes sur
  l'occupation tiennent en quelques dizaines de pour cent, et ils viennent des registres
  économisés (outils 2 et 3), pas d'une nouvelle algèbre.
- **Le Xclipse 540 « rivalisant partout » avec un Snapdragon 8 Gen** : les outils exacts
  rattrapent une partie de l'écart là où l'émulation gaspille, pas sur un calcul réellement
  nouveau, qui reste borné par le silicium.

## 7. Ce qu'on peut tester dès aujourd'hui, sans écrire de code

Chaque test se fait dans la même scène, cache de shaders rempli, en relevant les FPS et la ligne
`LIMITER=` de `adb logcat -s RADV_PERF` (voir `tools/radv-xclipse-nova/README.md`, section 1).

1. **Eden, FP16 natif.** Avec radv-xclipse-nova, désactiver « Shaders FP32 sur Xclipse/AMD » et
   « Diag B » (Paramètres › Vidéo › Contournements), puis comparer FPS et image dans The Witcher 3.
   Si l'image reste juste, le FP16 natif est acquis.
2. **Eden, émulation GPU asynchrone.** Cette option est désactivée par défaut sur Android : le
   processeur émulé attend alors le GPU émulé à chaque commande (`gpu_thread.cpp:97-109`). Il
   faut l'activer et vérifier la stabilité dans le jeu testé.
3. **Eden, options Diag A à F.** Une fois la cause du bug de peau connue, couper celles qui ne
   servent plus, une par une : chacune impose un chemin plus lent ou retire une fonction du GPU.
4. **radv-xclipse-nova, niveau 1** (`setprop debug.radv_xclipse_nova 1`), en évitant le niveau 2 :
   les notes du pilote indiquent que VOPD fait planter le cœur RDNA2 du Xclipse 920 et que
   `v_permlane64` y lit 0. Le 540 partage la même conception de cœur.
5. **Énergie.** Comparer les FPS après dix minutes avec et sans `debug.radv_xclipse_power_hold 0`
   dans un jeu limité par le processeur.

## 8. Ordre de travail, si on passe un jour à l'écriture

1. Mesurer r et C_f dans le rejeu de Peanuts (outil 1). Ces deux nombres décident de la suite
   pour TotK.
2. Supprimer les répétitions par dessin d'Eden (outil 4) : peu de code, sans risque pour l'image.
3. Compiler les listes de Peanuts, d'abord sans command buffer secondaire (garder les pipelines et
   descripteurs résolus), puis avec.
4. Spécialiser les shaders les plus coûteux (outil 2).
5. Régler la cadence pour l'énergie (outil 5).

Côté pilote, l'audit de radv-xclipse a trouvé quatre pistes non testées sur un vrai 540 :

- le registre `DB_VRS_OVERRIDE_CNTL`, jamais écrit sur la carte de registres TITAN du 540,
  semble l'être par erreur et coupe le shading à taux variable automatique de RADV ;
- le 540 n'a pas de valeurs constructeur pour le regroupement des primitives (PBB), qui ont donné
  +47 à +95 % sur les copies du 920 ;
- l'élimination des triangles invisibles dans les shaders (NGG culling) reste désactivée, parce
  qu'elle a été mesurée plus lente seulement sur le 920 et le 940 ;
- le mode WGP des shaders de calcul n'est jamais utilisé, à cause d'un bug du 920.

## Sources

Mathématiques et calcul

- Mitchell, « Computer Multiplication and Division Using Binary Logarithms », IRE Trans. Electronic
  Computers, 1962. https://doi.org/10.1109/TEC.1962.5219391
- Blinn, « Floating-point tricks », IEEE CG&A 17(4), 1997. https://doi.org/10.1109/38.595279
- Lomont, « Fast Inverse Square Root », 2003.
- Moroz, Walczyk et al., constantes magiques optimales, 2018. https://arxiv.org/abs/1603.04483
- Futamura, « Partial Evaluation of Computation Process: An Approach to a Compiler-Compiler », 1971.
- Moore, « Interval Analysis », 1966.
- Yao, Demers, Shenker, « A Scheduling Model for Reduced CPU Energy », FOCS 1995.
- Horowitz, « Computing's Energy Problem », ISSCC 2014.
  https://www.gwern.net/doc/cs/hardware/2014-horowitz-2.pdf
- Dally, keynote Hot Chips 2023.
  https://www.hc2023.hotchips.org/assets/program/conference/day2/Keynote%202/Keynote-NVIDIA_Hardware-for-Deep-Learning.pdf

Réutilisation du travail de rendu

- Nehab et al., « Accelerating Real-Time Shading with Reverse Reprojection Caching », 2007 (×1,7 à
  ×1,9). https://gfx.cs.princeton.edu/pubs/Nehab_2007_ARS/NehEtAl07.pdf
- Arnau et al., « Eliminating Redundant Fragment Shader Executions on a Mobile GPU », ISCA 2014
  (38 % d'exécutions redondantes, +15 %). https://core.ac.uk/download/33348056.pdf
- Anglada et al., « Rendering Elimination », 2018 (×1,74 en simulation).
  https://arxiv.org/abs/1807.09449
- Álvarez, Corbal, Valero, « Fuzzy Memoization for Floating-Point Multimedia Applications », IEEE TC
  2005.
- Arm, Transaction Elimination. https://arm.com/technologies/graphics-technologies/transaction-elimination
- Pathania et al., DAC 2014 (réglage commun processeur et GPU, −26 %).
  https://www.comp.nus.edu.sg/~tulika/DAC14.pdf
- Dolphin, bug 7000 (retrait du cache des listes d'affichage).
  https://bugs.dolphin-emu.org/issues/7000

Matériel

- Samsung, Exynos 1580. https://semiconductor.samsung.com/processor/mobile-processor/exynos-1580/
- Device tree GPU de l'Exynos 1580 (`s5e8855-sgpu.dtsi`).
  https://github.com/Flopster101/kernel_platform_common-s5e8855/blob/master/arch/arm64/boot/dts/exynos/s5e8855-sgpu.dtsi
- radv-xclipse v1.9.0 (commit cc87fdf7). https://github.com/JimVulkan/radv-xclipse
- 3DMark, fiches UL du Galaxy A56, du S23 Ultra et des autres téléphones cités.
  https://benchmarks.ul.com/hardware/phone/Samsung+Galaxy+A56+review
- Snapdragon et Adreno. https://en.wikipedia.org/wiki/List_of_Qualcomm_Snapdragon_systems_on_chips
- Tailles de GMEM, table freedreno de Mesa.
  https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/freedreno/common/freedreno_devices.py
- Chips and Cheese, microbenchmarks RDNA3.
  https://chipsandcheese.com/p/microbenchmarking-amds-rdna-3-graphics-architecture
- Tegra X1. https://en.wikipedia.org/wiki/Tegra

Code étudié

- Eden (ce dépôt) : `vulkan_device.cpp:620-633` et `settings.h:563-583` (FP16, Diag A à F),
  `half_floating_point_*.cpp` et `lower_fp16_to_fp32.cpp` (traduction du FP16),
  `constant_propagation_pass.cpp:910-932` (constantes du pilote NVN),
  `buffer_cache.h:943-969` (petits tampons recopiés), `maxwell_3d.cpp:307-311` (registres marqués
  sans comparaison), `gpu_thread.cpp:97-109` (émulation GPU synchrone), `macro.cpp:1446-1452`
  (JIT des macros sur x86_64 seulement).
- Peanuts Native v0.1.9 : `dm/games/01007EF00011E000/README.md` (Breath of the Wild),
  `dm/games/0100F2C0115B6000/README.md` et `usage.tsv` (Tears of the Kingdom),
  `docs/reference/nvn-objects.md` (listes préenregistrées), `dm/gfx/vk_android/vka_draw.c`.
  https://github.com/igawa6/peanuts-native
