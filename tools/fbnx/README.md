# fbnx : rétro-ingénierie des données Frostbite de FC 27 sur Switch

But : modifier les données graphiques d'EA SPORTS FC 27 (visages, textures, modèles 3D) pour la version Switch et
les charger dans Eden comme un mod RomFS (LayeredFS).

## Ce qui est établi

D'après le lecteur de Peanuts Native (`dm/gfx/tools/frostbite.py`, testé sur le vrai jeu) :

- RomFS de 31,8 Go : `Data/` (jeu de base) et `Patch/` (mise à jour), `Data/layout.toc`, des tables `.toc` par
  superbundle et des fichiers `cas_NN.cas` par install chunk. `Data/initfs_NX` est chiffré.
- Les manifestes des bundles (liste des ebx, res et chunks) sont stockés **non compressés** dans les `.cas`.
- Les données sont des blocs compressés en **Oodle Leviathan** (codec 0x19), mais le format accepte aussi des blocs
  **non compressés** (codec 0) : on peut réécrire des données modifiées sans compresseur Oodle.
- Textures : ressources `Texture` ; modèles 3D : `MeshSet`.

## Étapes

1. **Tables** (fait avec EdEn.claude › Propriétés du jeu › Extraire des fichiers du jeu, filtre par défaut) :
   `layout.toc`, toutes les `.toc`, `initfs_NX`, `main.npdm`, et `listing.txt` (tous les fichiers du jeu).
   `python3 fbnx.py info <dossier>`.
2. **Manifestes** : `python3 fbnx.py plan-manifests <dossier> --toc <motif>` écrit les lignes à coller dans
   EdEn.claude pour extraire les manifestes des superbundles voulus (personnages, visages), puis
   `python3 fbnx.py manifests <dossier> --grep head` liste leurs ressources.
3. **Ressources** : extraction des textures et des maillages d'un joueur, décodage Oodle (ooz, décodeur libre),
   analyse des formats Switch (textures en block-linear Tegra, maillages).
4. **Écriture** : nouveaux blocs non compressés dans un `cas` ajouté, `.toc` modifiées, le tout dans un mod RomFS
   pour Eden. À vérifier : si le jeu contrôle la signature des `.toc` (sinon, patch de l'ExeFS nécessaire).
5. **Conversion** d'un mod de visage PC vers ces formats.

## Conversion des visages PC (FIFA Editor Tool) → Switch : où on en est (28/11/2026)

| Outil | Rôle |
|---|---|
| `fetm.py` | lit un mod PC `.fifamod` (format « FETM » v3 du FIFA Editor Tool, décodé sur l'AIO FacePack de ViP3eR) : bundles, ebx, res, chunks et leurs données |
| `fbblocks.py` | blocs Frostbite : décodage (Oodle via ooz) et écriture en blocs non compressés |
| `nxtex.py` | textures Tegra X1 : swizzle block-linear (GOB 64 × 8, hauteur de bloc par niveau) |
| `fbtoc.py` | lit et réécrit l'emplacement des éléments d'un bundle dans une `.toc` (réécriture identique vérifiée octet pour octet) |
| `facepack2nx.py` | pack de visages PC → mod RomFS Switch pour Peanuts Native (Mods) ou Eden |

Établi sur le vrai jeu (analyse Peanuts Nova) :

- Les textures de visage Switch ont le **même format de blocs** que sur PC, en **demi-résolution** (512 au lieu de 1024)
  et en block-linear : 512² BC1 sur 10 mips = 177 152 octets, 512² à blocs de 16 octets = 351 744, 256² = 89 600 ;
  ce sont exactement les tailles des chunks de Saka dans le jeu. La conversion ne recompresse rien : elle prend les mips
  PC à partir de 512 et les swizzle. L'en-tête de texture du jeu et le manifeste du bundle ne changent pas.
- La `.toc` donne l'emplacement (fichier cas, décalage, taille) de chaque élément de chaque bundle : on redirige
  les chunks d'une texture sans toucher au reste.
- `layout.toc` énumère chaque fichier cas existant : un nouveau `cas_NN` n'y serait pas connu. Les nouvelles données vont
  donc à la fin d'un petit cas existant, `Patch/NX/superbundlelayout/commentaryfull_eng_us/cas_01.cas` (4 Kio, toujours
  installé), livré par le mod avec ses 4 Kio d'origine devant.
- Les `.toc` sont signées (RSA, en-tête `00D1CE01`), mais **le jeu accepte une toc modifiée** : vérifié le 28/11/2026 dans
  Peanuts Native officiel avec un mod de test (deux textures de Saka échangées dans la toc : son visage change en jeu).
- En-têtes de texture Switch : même structure que sur PC (format à 0x0C, largeur/hauteur à 0x16, mips à 0x1E, GUID du
  chunk à 0x28, tailles des mips à 0x38), mêmes codes de format ; seul le mot à 0x14 diffère (0x0801 au lieu de 0x0001).
  Le swizzle de `nxtex.py` est vérifié sur la vraie texture du visage de Saka (mips 0 et 3 lisibles).
- Premier mod produit : 43 joueurs, 129 textures (couleur, normal, specmask) dans 82 bundles de `contentsb` et
  `contentlaunchsb` (Data et Patch).
- Restent à faire : les 31 visages absents de la Switch et les 37 textures de corps tatoués (2 seulement existent sur
  Switch) demandent d'ajouter des ressources et des bundles ; les maillages (forme de la tête, cheveux) ont un format
  Switch différent, à décoder.
- Le pack de ViP3eR ajoute pour 43 joueurs une variation `var_1` (nouveaux bundles) : la conversion remplace leur
  `var_0` du jeu. 31 autres visages sont des joueurs sans tête « star » sur Switch : il faudra ajouter des bundles.
- Visage seulement par défaut (couleur, normal, specmask : le dépliage UV des têtes est commun) ; les textures de
  cheveux (`--hair`) vont avec le maillage de cheveux du mod, que la Switch n'a pas.

ooz (décodeur Oodle libre, https://github.com/powzix/ooz) en bibliothèque partagée :
`g++ -O2 -fPIC -shared -w -fpermissive -o libooz.so kraken_lib.cpp lzna.cpp bitknit.cpp ooz_api.cpp`, avec un
`ooz_api.cpp` qui exporte `extern "C" int ooz_decompress(src, src_len, dst, dst_len)` (appel de `Kraken_Decompress`).
Le tout est scripté : `sh ooz/build-ooz.sh . host` (PC) ou `sh ooz/build-ooz.sh OUT arm64` (téléphone, NDK 28.2 :
`sse2neon.h` v1.8.0, MIT, inclus depuis `stdafx.h` à la place des en-têtes SSE ; c'est la libooz.so de Peanuts Nova,
à côté de libzbicdec.so). `fc27probe.py` la charge par `$FBNX_OOZ`, sinon `libooz.so` à côté du script, sinon le nom nu (Android).

## Kit modding complet (Peanuts Nova, `fc27probe.py kit`)

Une seule extraction sur le téléphone, réutilisée pour tous les mods PC : `kit.zip` contient
- `spans.bin` : les octets stockés (blocs Frostbite, Oodle) de tous les EBX, des res légères (pas les textures, maillages
  ni sons), du manifeste de chaque bundle et des chunks legacy, bout à bout ; `spans.tsv.gz` dit ce qu'est chacun
  (sorte, fichier cas, offset, taille stockée, position dans `spans.bin`, référence) ;
- `files/…` : les fichiers de la RomFS hors `.cas` et `.toc`, jusqu'à 64 Mio ;
- `legacy.tsv` et `legacy/…` : les collecteurs de fichiers legacy (`core/chunkfiles/*`, `*filecollector*`) décodés, les
  chunks de niveau 1 (manifestes) trouvés par leurs GUID dans les tables de chunks des toc, puis les fichiers (niveau 2) ;
- `tables.zip`, `index.tsv.gz` (les tables des archives et l'index complet de l'analyse) et un `README.txt`.
Sur le PC, `fbkit.py` le lit (`info`, `ls`, `get`, `legacy`, ou `Kit(chemin).find(nom)` depuis Python).
Le journal affiche `ooz: N / M collectors decode` : sans libooz, le kit est fait quand même, sans fichiers legacy.

## Têtes complètes PC → Switch (en cours, 28/11/2026)

Comparé sur Bukayo Saka (sa tête du jeu Switch, `var_0`, et celle du pack PC, `var_1`) :

| Élément | PC | Switch | Conversion |
|---|---|---|---|
| EBX (toutes les déclarations d'assets) | RIFF `EBX`/`EBXD` | **identique** (mêmes tailles, mêmes structures) | aucune, sauf noms et références |
| Maillage de base (`gpudeformbasemeshasset`, res `ed27dbda`) | 2 niveaux de détail | 1 seul : **le niveau 1 du PC, octet pour octet de même format** | copier le niveau 1 du PC comme niveau 0 |
| Morphs (`headmorphblend*`, res `675fa1b1`) | 4 niveaux, encodage dense (une plage par niveau) | 3 niveaux (ceux du PC moins le premier), encodage creux (plages + sommets isolés) | retirer le niveau 0 ; l'en-tête (9 tableaux de 4 u32 par niveau, 2 listes, données float32) accepte les deux encodages |
| Cheveux, haircap (`MeshSet`, res `49b156d4`) | en-tête, puis par niveau : sommets (un flux par attribut), indices 16 bits | **même en-tête champ pour champ** | fait (`headswap.convert_meshset`) : 9 flux → 7 (le PC a 8 influences d'os, la Switch 4 ; certains maillages PC sont déjà à 7 flux), voir plus bas |
| Textures | BC 1024² | BC 512² block-linear | fait (`facepack2nx.py`) |

Les métadonnées de res du manifeste (16 octets) : `{u32 offset de la table de relocation, u32 sa taille, 8 octets}` ;
les 8 derniers octets sont la taille des données après l'en-tête pour un `MeshSet`, et pour les morphs et maillages de base
le **MurmurHash3 x64-128 (graine 0) des données de la res, moitié h1 en u64 little-endian** (vérifié sur toutes les res du
jeu extraites).

Manifeste d'un bundle (`fbmanifest.py`, réécriture identique vérifiée sur 84 manifestes) : `{u32 BE taille}` puis l'en-tête
`{magic 9D798ED6, total, nb ebx, nb res, nb chunks, offset des chaînes, offset et taille du bloc de métadonnées des chunks}`,
SHA-1 × total, (nom, taille) des ebx puis des res, types des res, métadonnées 16 octets × res, RID 8 octets × res, chunks (GUID,
offset logique, taille), chaînes (une par ebx/res, **sans partage**), puis le bloc de métadonnées des chunks (DbObject).

EBX (`fbebx.py`) : RIFF `EBX`/`EBXD` puis `EFIX` (partition, types, instances triées par GUID, pointeurs, références de res,
imports). Le `headmorphpreset` n'est que du câblage : il importe les ebx `headmorphblend` et `headmorphblenduv0` du joueur.

Morph (res `675fa1b1`) : en-tête 0x70 `{u32 2, u32 niveaux (PC 4, Switch 3), u32 1 = forme / 0x21 = UV, u32 1, 12 × u64
offsets}`, puis 8 tableaux de 4 u32 par niveau à 0x70…0xe0 (sommets, floats, sommets isolés, plages, cumuls des trois
derniers, et un identifiant en 0xe0 propre au joueur), la liste des sommets isolés, celle des plages (début, nombre), les
floats ; chaque bloc aligné sur 16 ; table de relocation de 11 u32 (0x10…0x60).

### Ajouter une tête : `headswap.py` (approche « donneur »)

Une tête PC va dans le bundle d'un joueur Switch existant (le donneur) : ses ebx et ses cheveux restent, seules les données
changent : textures de visage (converties), maillage de base (niveau 1 du PC), morphs (sans le niveau 0 du PC, identifiant
0xe0 du donneur). Le manifeste reçoit tailles et métadonnées (hash mmh3), la toc pointe vers les nouvelles données.
`python3 headswap.py <analyse> <items.zip> <mod.fifamod> <sortie.zip> --pair 255001=246669 --base <mod.zip>`.
Premier test : la tête 255001 du pack sur Saka, puis avec ses cheveux. Ensuite : les 31 têtes sur des donneurs
inutilisés et la base d'effectifs (`headassetid`).

`--pair SRC:VAR=DONNEUR` prend la variante VAR d'une tête du pack (`face_SRC_0_VAR_…`, `hair_SRC_0_VAR_…`) au lieu de la 0,
par exemple une tête de rechange d'un joueur sur sa propre tête Switch : `--pair 239085:2=239085`.

Copies Data / Patch : un bundle de tête peut être dans une toc Data et dans une toc Patch (celle que le jeu lit), et
items.zip ne garde qu'une res par nom. Ses données sont celles d'une copie seulement si le sha1 du manifeste de cette copie
(calculé sur les données **stockées**, pas décodées) est celui de l'item. Les copies complètes sont converties ; une copie
Patch que le patch d'EA a refaite (autres cheveux, maillage « ultra » propre au joueur) reçoit les items de la copie
convertie. Le jeu le permet : les blocs d'une toc Patch pointent dans des cas Data, et un chunk absent de la table d'une
toc Patch est cherché dans celle de la toc Data (le patch d'EA fait les deux). La tête PC remplace alors la version patchée.
Pour mémoire, chunkMeta : h64 = djb2-xor 64 bits du nom de l'asset propriétaire, entrées dans l'ordre des GUID triés.

MeshSet (cheveux, haircap) PC → Switch (`convert_meshset`), vérifié sur les cheveux 192505 présents des deux côtés :
- en-tête de taille round16(relocs), table de relocation à l'offset donné par les métadonnées ; entrées et pointeurs
  relatifs à 0x10. Le nom complet (chemin + nom) est pointé en 0x68/0x70, et « Mesh:… _lodN » par chaque niveau ;
  renommer = réécrire ces chaînes à la fin de l'en-tête et déplacer la table de relocation.
- hash djb2-xor (`h = (h*33) ^ c`, graine 5381) : 0x78 = nom complet, niveau +0xb0 = nom complet + `_lodN`,
  section +0x154 = matériau. 0xa4 : 0x784 → 0x785.
- par niveau : d'abord les sommets en SoA (un flux par attribut, collés ; seul le format 25 est aligné sur 8 ; total
  arrondi à 16), puis les indices u16 (arrondis à 16). Flux PC (usages) 1, 2, 3, 4, 5, 30, 33, 34, 52 → Switch 1, 2, 4, 30, 33, 34, 52.
- par section (pas 0x170) : +0x2e 0x338 → 0x32c, déclarations A (+0x80) et B (+0xe4 = A + l'entrée (21, 3, 12)),
  16 × {usage, format, 0, flux}, **entrées vides `00 00 FF 00`**, strides en +0x40, nombres en +0x60 ; +0x15a = max
  d'influences (≤ 4). Les floats en +0x68 et l'identifiant en +0x148 restent ceux du PC.
- un maillage n'est remplacé que si ses niveaux et matériaux sont ceux du donneur, sinon celui du donneur reste.

Textures de cheveux : formes différentes (PC 1024 × 256 ; Switch 512² pour `color` en BC3, 256² pour `coeff` en BC7).
`bcresize.py` garde l'en-tête et la taille du chunk Switch et étire chaque niveau PC de même largeur : BC1/BC3 sans perte
sur les blocs (index de lignes recopiés), BC7 décodé (Pillow) puis réencodé en mode 6 (≈ 50 dB sur la texture `coeff`).

Un joueur est relié à son bundle de tête par la table `content/common/configs/bundlereftable/starhead_brt`
(res `428ec9d4`, 1,6 Mio, dans `contentlaunchsb`) ; le FIFA Editor Tool la complète à l'installation. Ajouter une tête =
nouveau bundle (toc + manifeste), entrée dans cette table, et dans la base d'effectifs `headclasscode` 1 → 0.


## Facemaking maison (photos → visage FC 27 Switch, 02/12/2026)

Approche 2D, comme les facemakers « Photoshop » : la forme 3D d'EA et ses cheveux restent, seule la peau du visage change.

1. Décoder les textures du joueur depuis items.zip (`face_<id>_0_0_color` BC1, `_specmask` BC4, 512², 10 mips, swizzle Tegra : `nxtex.nx_levels`).
2. `facelm.py <face_landmarker.task> photo1 photo2 color_bc1.png` : 478 repères MediaPipe sur les photos **et** sur la texture dépliée du jeu.
3. `facephoto.py <dossier> photo1 photo2` : warp par triangles (Delaunay sur les repères UV), fusion des photos (orientation, résolution),
   dé-éclairage en Lab (éclairage lent des photos remplacé par celui de la texture EA), reflets atténués ; paupières EA gardées
   (les globes oculaires sont des maillages à part), narines et pores EA réinjectés ; poils du visage limités à la moustache (entre le nez et la lèvre, largeur des commissures) et au menton, le reste du bas du visage plus sombre que la peau (ombres, plis, moustache étalée par le flou des photos) ramené au ton de la peau ; poils → specmask assombri. Le détail fin (pores, poils, plis) vient de la seule photo la plus définie (pixels photo par texel ; une moyenne de photos jamais alignées au pixel près est un flou), les basses fréquences du mélange. Si `normal_bc5.png` (la normal map du jeu décodée) est dans le dossier : le relief fin de la photo (poils de moustache et de sourcils, plis des lèvres) est ajouté à celle d'EA (convention mesurée sur sa carte : R ≈ -dh/dx, G ≈ +dh/dy) → `new_normal.png` (BC5). Bouche : chaque photo compte autour de la bouche selon qu'elle est fermée (dents et creux ne tombent plus sur les lèvres) ; sans photo nette bouche fermée (visage < ~300 px), lèvres EA recolorées. `--beard=PX` : barbe complète (joues, mâchoire, menton), tout le bas du visage peut être poil (hors ajustement de l'éclairage), prolongée de PX texels sous le menton et le long de la mâchoire, densité et couleur de la barbe, mate dans la specmask, relief dans la normal map ; la barbe est dessinée poil par poil (traits courts et courbes dans le sens de la pousse, anti-crénelés) sur la peau débarbée, en forme de bouc + moustache denses sur une barbe de 3 jours : dense autour de la bouche, du menton et de l'avant de la mâchoire, plus claire en remontant vers les oreilles, légère sur les joues jusqu'aux pattes. `--beardref=PHOTO` (avec `--beard`) : une des photos, un gros plan net ; la densité de la barbe y est relevée (plus sombre ou plus granuleuse que la peau). `--taper=PX` : coupe dégradée, la repousse peinte par EA sur le crâne prolongée de PX texels vers le bas sur les côtés (tempes, pattes, autour des oreilles ; ni le front ni les oreilles), granuleuse et de moins en moins dense, mate dans la specmask. → `new_color.png`, `new_specmask.png`, `new_normal.png`.
4. `facetex.py <analyse> <items.zip> <out.zip> --set face_<id>_0_0_color=new_color.png --set face_<id>_0_0_specmask=new_specmask.png --base <mod>.zip` :
   encode (etcpak, mips en lumière linéaire), swizzle, ajoute les chunks au cas commentaryfull et repointe les .toc (tables de chunks + bundles),
   en vérifiant que chaque enregistrement est encore celui du jeu. Sans copie du cas d'origine dans items.zip, il faut `--base` (le mod qu'on remplace).

Les mèches qui tombent sur le front dans les photos sont exclues de la fusion (plus sombres que la peau, au-dessus des sourcils) :
le front EA reste dessous, c'est le maillage de cheveux qui les dessine.

Limites : pas de nouvelle forme de tête (il faudrait `content/character/createplayer/male_0/basehead_0_mesh`, absent du kit : Data contentlaunchsb.toc
bundle 10253 / Patch 1537). La coiffure, elle, se refait : voir ci-dessous.

## Coupes de cheveux maison (photos → coiffure FC 27 Switch, 02/12/2026)

Comme les facemakers qui partent d'une coiffure existante et la retravaillent (cartes de mèches), on garde la topologie, les UV et le
wrap GPU d'une coiffure du jeu (le donneur) et on ne déplace que les sommets, mesurés contre les photos.

1. `hairmesh.py <items.zip> <dossier> --all` : lit les MeshSet hair/haircap (LOD, sections, flux SoA, index u16) et dessine les 195
   coiffures du jeu (face, profil, dos) pour choisir un donneur proche (bouclé, volume rond, côtés courts).
2. `hairscan.py <items.zip> <id> scan.json photo1 photo2 ... [--weights] [--check scan.jpg]` : chaque photo est ramenée dans le repère
   de la tête de base du joueur (similitude sur les iris et la bouche, repères `facelm.py`) ; les cheveux (sombres, texturés, collés à
   la tête, au-dessus des sourcils) donnent, par angle frontal (-100° à 100°), l'épaisseur hors du contour de la tête (97e centile),
   et la frange (le plus bas des cheveux au milieu du front). Médiane pondérée des photos, symétrisée.
3. `hairswap.py <analyse> <items.zip> <out.zip> --donor <id> --target <id> --base <mod>.zip --scan scan.json --color R,G,B --preview p.png` :
   recalage du donneur sur le crâne (ICP affine + champ radial), cartes de barbe du donneur écrasées, épaisseur sculptée direction par
   direction jusqu'à la silhouette des photos, cartes avant glissées rigidement jusqu'à la frange (jamais à travers le front), LOD1
   transféré, boîtes englobantes, textures recolorées ; écrit dans le bundle de tête du joueur (Patch et Data). Les mèches sont
   coulées dans le MeshSet du joueur lui-même (mêmes nombres de sommets et de triangles, mêmes offsets, sommets en trop dupliqués,
   triangles en trop dégénérés) : le ShaderBlockDepot du bundle (res 73312045) garde par section les paramètres de dessin
   (!primitiveCount, !startIndex, offsets des flux) calculés pour son maillage d'origine ; un maillage d'autres tailles est dessiné
   avec ces valeurs (UV lus au mauvais endroit : cheveux invisibles). Le LOD0 du donneur doit donc tenir dans celui de la cible ;
   la cible garde son propre haircap.
4. `hairview.py` : rendu de contrôle (peau de la tête de base, haircap, cartes texturées) sous 4 angles, et superposition aux photos.

Premier cas : Yamal 2026 (cible 277643, donneur 262105 : 6120 sommets, 1476 cartes) : silhouette 9,1 → 2,7 mm RMS des photos,
frange à 1,767 m mesurée sur le maillage pour 1,766 m sur les photos ; 6120/6697 sommets, 3234/5698 triangles. Limites : le wrap reste celui du donneur (lié à la tête de base
commune, donc valable), la densité de mèches est celle du donneur, et le rendu en jeu n'est pas vérifiable ici.
