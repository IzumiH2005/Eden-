# Peanuts Nova

[Peanuts Native](https://github.com/igawa6/peanuts-native) **0.1.10** (tag `v0.1.10-1`) recompilé pour le
processeur de l'**Exynos 1580** (Galaxy A56), avec des changements qui allègent le travail du processeur.

S'installe **à côté** de Peanuts Native : application « Peanuts Nova », paquet `dev.nxnative.android.nova`,
avec ses propres données.

> Ne fonctionne que sur un processeur Armv9.2 comme celui de l'Exynos 1580.

## Pourquoi le processeur

Sur le Galaxy A56, Tears of the Kingdom tourne à 32 FPS (31 ms par image) alors que le GPU ne travaille que
20 ms par image : le GPU attend le processeur un tiers du temps. Dans Peanuts, le travail graphique passe par
une chaîne de threads :

**thread du jeu** → **replay** (traduction NVN → Vulkan, un seul cœur) → **encodeur** (appels au pilote) → **GPU**

L'étape la plus lente fixe les FPS. Le replay est la plus lourde, et ton cœur le plus rapide (Cortex-A720 à
2,9 GHz) est bien plus lent que ceux des Snapdragon sur lesquels Peanuts est réglé.

## Ce qui change

| Changement | Avant | Nova | Effet |
|---|---|---|---|
| Optimisation du moteur natif | `-O1 -g` (réglage de l'hôte Mac de développement), replay seul en `-O2` | tout en `-O2`, replay en `-O3` | appels NVN du jeu, audio, synchronisation des threads, services : moins de temps processeur |
| Processeur ciblé | armv8-a générique (tous les téléphones) | `-mcpu=cortex-a720+nosve` | instructions Armv9.2 et ordonnancement A720 ; atomiques LSE directes au lieu de boucles LL/SC (le replay et l'encodeur échangent par des atomiques des dizaines de milliers de fois par image) |
| `DM_VK_PUSH_DELTA` | actif sur Snapdragon seulement | actif aussi avec **RADV** | à chaque dessin, seules les ressources qui ont changé sont envoyées au pilote. Vérifié dans le code de radv-xclipse (`radv_init_push_descriptor_set`) : le jeu de descripteurs garde son contenu entre deux envois de même layout |
| `DM_VK_CS_WARM` | Turnip seulement | aussi avec **RADV** et le **pilote Samsung** | les shaders de calcul sont compilés à l'avance en arrière-plan, au lieu d'un blocage de 45 à 105 ms à leur premier usage |
| Use fast cores | désactivé par défaut | **activé** par défaut | le replay garde le cœur à 2,9 GHz pour lui seul ; le jeu et l'encodeur ont les trois cœurs à 2,6 GHz, jamais les petits cœurs à 1,95 GHz |
| Indicateur CPU de l'overlay | fréquence des 4 petits cœurs A520 (le groupe qui a le plus de cœurs) | fréquence des cœurs A720 à 2,6 GHz, ceux du jeu | l'indicateur dit enfin si les cœurs du jeu sont bridés par la chaleur |
| Sous-groupes des shaders de calcul (`DM_VK_SUBGROUP_SMALL`) | 64 threads, la taille Adreno | **32 threads** avec RADV et le pilote Samsung | la taille native du Xclipse. En 64, radv-xclipse n'a pas `v_permlane64` : chaque échange de données entre threads (shuffle) devient une lecture par thread, jusqu'à 64 instructions au lieu d'une. La bibliothèque de shaders est prévue pour 32 ou 64 (elle découpe ses opérations en moitiés de 32) |

Rien d'autre ne change : même traduction de shaders, mêmes profils de jeux, mêmes réglages.

### Passage à la 0.1.10

Les 9 changements de Nova sont reportés sur la 0.1.10 (patchs 0001 à 0009), plus le **Kit code** (patch 0010). Ce
que la 0.1.10 apporte est gardé : nouvelle fiche du jeu, envoi des descripteurs en une passe (`push_same`), décodeur
Oodle intégré, nouveaux réglages (`DM_VK_PUSH_DESC`, `DM_VK_DEPTH_ONLY_BLEND`, `DM_VK_CUBE_VIEW_FIX`). Le `DM_VK_PUSH_DELTA`
de Nova reste actif avec RADV par-dessus le `push_same` de l'officiel. Dans la nouvelle fiche du jeu, le gros bouton jaune
devient **Analyser pour le modding**, la carte « Rebuild » devient une carte **Modding**, « Build anyway » et la ligne
d'espace disque sont retirés.

## La préparation des jeux (Build)

Nova contient le vrai préparateur, reconstruit depuis le code source de la 0.1.10 (`peanuts/scripts/ondevice-stage.sh` :
Python 3.14, Capstone, lz4, le traducteur de shaders en .NET NativeAOT, SPIRV-Tools, le worker de découpe). Elle a été
vérifiée pour le Xclipse :

| Ce que la préparation fixe | Valeur | Sur Xclipse |
|---|---|---|
| Taille de sous-groupe des modules | 64 threads (Adreno) | correcte : les modules sont justes sur 32 ou 64. Seul le choix fait **au lancement** comptait, corrigé ci-dessus |
| Alignement des tampons de stockage | 64 octets | correct : l'alignement du Xclipse (RADV : 4) divise 64 |
| Décalage des coordonnées de `textureGather` | 1/512 de texel | identique à la correction qu'Eden applique sur AMD et RADV (et Samsung, fix1 d'EdEn.claude) |
| Mémoire partagée par groupe de travail | 32 Kio au plus | en dessous des 64 Kio du Xclipse |
| Nombre de workers | selon les cœurs rapides (4 sur l'Exynos 1580) puis la RAM (2 sur un téléphone de 8 Go) | déjà adapté à l'A56 |

Changer ces valeurs aurait changé la bibliothèque de shaders sans gain : les packs de l'officiel ne seraient plus
compatibles. Elles restent identiques, et l'empreinte de la bibliothèque (`DMSH_VK_CHAIN` `ed3afea18bbf`) est celle de
Peanuts Native 0.1.9 : un pack préparé par l'une des deux applications fonctionne dans l'autre. (Valeurs vérifiées sur la 0.1.9 ; la 0.1.10 garde la même règle : Nova ne change pas la bibliothèque de shaders, donc ses packs restent ceux de l'officiel de même version.)

**Non mesuré sur un vrai Galaxy A56** : à comparer avec Peanuts Native, au même endroit et dans les mêmes
réglages (FPS, FT et 1 %L de l'overlay).

## Analyse pour le modding (et plus de Build)

Nova ne prépare plus les jeux : le bouton **Build** de la fiche du jeu et **Prepare again / Build again** de sa page sont
remplacés par **« Analyser pour le modding »**. Les packs viennent de Peanuts Native officiel (**Export pack…** là-bas,
**Import pack…** ici). L'analyse lance `dm/tools/fc27probe.py all` dans le Python embarqué du préparateur, sur le `.nup` du
jeu là où il est : liste des fichiers, tables `.toc` de chaque superbundle et manifeste de chaque bundle, lus avec un
thread par cœur. Le résultat est un zip dans `Download/PeanutsNova-modding/`, à envoyer pour le travail de conversion
des mods PC. Les mods convertis sont des mods RomFS au format Switch, que Peanuts Native officiel importe (Mods).

**Extraire des éléments…** (bouton **Plus…** de la fenêtre de l'analyse) copie hors du jeu les éléments dont le nom correspond à une expression
régulière (ebx, res, et les chunks et le manifeste de leurs bundles), ainsi que les fichiers RomFS dont le chemin
correspond (`Data/…`, `Patch/…`, 64 Mio au plus chacun), dans `Download/PeanutsNova-modding/<title ID>-items-<date>.zip`.
Elle reprend l'index de la dernière analyse. L'expression par défaut prend ce qu'il faut pour convertir le pack de
visages de ViP3eR (`tools/fbnx/facepack2nx.py`) ; `Download/PeanutsNova-modding/extract.txt` la remplace s'il existe.

**Kit modding complet** (bouton **Plus…** de la fenêtre de l'analyse) : une seule extraction pour tous les mods PC à
venir. Tous les EBX, les ressources légères, le manifeste de chaque bundle, les fichiers legacy et leurs collecteurs
(décodés par libooz.so, dans l'APK), les tables et l'index, dans `Download/PeanutsNova-modding/<titre>-kit-<date>.zip`
(environ 1 à 1,5 Go). À refaire seulement après une mise à jour du jeu ; `tools/fbnx/fbkit.py` le lit sur le PC.
Le kit tient en environ 400 Mo de mémoire : les fichiers legacy décodés attendent sur le disque, les lectures sont
plafonnées, et une ligne de progression sort toutes les 2 s. Si Android arrête le moteur en route, l'application le
voit (plus de processus `:pack`), donne la raison qu'Android a enregistrée et copie le journal dans
`Download/PeanutsNova-modding/<journal>-<date>-arret.log` (patch 0007). La ligne « Low disk space » de la fiche du jeu,
héritée du Build de Peanuts Native, a été retirée.
Les fichiers cas que l'index nomme mais que le jeu n'a pas (une langue de commentaires absente, comme
`commentaryfull_dut_nl`) sont laissés de côté et listés dans `missing.txt` du kit ; une erreur du moteur reste affichée
comme échec, avec sa ligne `[RED]` (patch 0008).

**Positions exactes, contre le clignotement** (patch 0009, tous les jeux, tous les pilotes) : les shaders sont traduits
en précision relâchée, si bien que le compilateur du pilote peut fusionner une multiplication et une addition (FMA)
dans un pipeline et pas dans un autre ; la même géométrie, dessinée par deux passes, n'a alors plus tout à fait la
même profondeur (z-fighting, ombres et décors qui clignotent). Au chargement de chaque module, Nova marque
`NoContraction` toutes les opérations qui mènent à la position, au clip et au cull des shaders de sommets, de
tessellation, de géométrie et de mesh. Pas besoin de refaire la préparation. `DM_VK_PRECISE` (Advanced › Exact
geometry) : `1` par défaut, `2` toutes les opérations de tous les stades (traduction exacte, plus lent), `0` coupé.
La ligne `precise positions` du journal compte les modules touchés.

**Kit code** (bouton **Plus…** de la fenêtre de l'analyse, patch 0010) : seulement ce qui manque au gestionnaire de
mods FC (un module subsdk qui s'accroche au système de fichiers de Frostbite) et que le kit modding complet n'a pas.
Lance `fc27probe.py code` et écrit `Download/PeanutsNova-modding/<titre>-code-<date>.zip` (quelques dizaines de Mo) :

| Dans le zip | Contenu |
|---|---|
| `exefs/` | `main` et `main.npdm` du paquet qui tourne (la mise à jour la plus haute) : le NSO d'origine, pas la traduction de Peanuts |
| `romfs/` | les fichiers `initfs` (`Data/initfs_NX`, `Patch/initfs_NX`) |
| `info.txt` | paquets et versions (numéro et affichage) ; taille, SHA-256 et build ID de chaque fichier exefs ; SHA-256 des `layout.toc` et des modules `.nro` / `.nrs` |

`sdk`, `subsdk*`, `rtld`, les `layout.toc` (déjà dans le kit complet) et les modules de rendu `.nro` / `.nrs` sont
seulement nommés dans `info.txt`, pas copiés. À refaire après chaque mise à jour du jeu. Ce sont des fichiers du jeu :
pour son propre usage, à ne pas partager ni mettre dans un dépôt.

## Installer et récupérer ses jeux

1. Installer `peanuts-nova-0.1.10-a56.apk` (elle remplace la 0.1.9 de Nova sans perdre les données), ouvrir **Peanuts Nova** et accorder l'accès à tous les fichiers.
2. Ajouter le jeu, puis reprendre la préparation de l'officiel : **Export pack…** sur la page du jeu dans
   Peanuts Native, puis **Import pack…** dans Nova (Nova n'a plus de Build).
3. Sauvegardes : **Back up saves** dans l'officiel, puis **Import save** (ou **Restore saves**) dans Nova depuis
   `Switch2/save-backups/<title ID>/`.
4. Réinstaller le pilote GPU (radv-xclipse ou Nova) dans Settings › GPU driver.

Pour comparer les deux applications, garder les mêmes réglages : Nova active « Use fast cores » par défaut,
on peut l'activer aussi dans l'officiel, ou le couper dans Nova.

## Reconstruire

`./build-nova.sh [checkout peanuts-native]` (SDK Android avec NDK 28.2.13676358 et CMake 3.22.1 dans
`$ANDROID_HOME`, JDK 17+, python3 avec fontTools, zsh, SDK .NET 10). Le script récupère le tag `v0.1.10-1`, applique
`patches/`, construit le préparateur dans `stage-work/` (`dotnet` doit être dans le `PATH` ; la 0.1.10 vérifie aussi `libdmsh_spvn.so`, `libdmsh_rwspin.so` et `libunoodle.so` contre l'arbre) et écrit l'APK dans `dist/`. L'APK est signé avec une clé de
débogage.

Licence : Peanuts Native est sous GPL-3.0-or-later ; ces changements aussi.
