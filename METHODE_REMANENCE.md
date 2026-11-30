# Rémanence : calculer chaque pixel une fois, puis le déplacer exactement

Suite de [`METHODE_DELTA.md`](METHODE_DELTA.md). Ce document décrit un algorithme de rendu conçu pour le Xclipse 540
et ajoutable à un pilote Vulkan. Il ne dépend d'aucun jeu. Chaque règle a été testée sur un banc d'essai, et les
constantes ont été cherchées par le calcul, comme on a cherché celle de 0x5f3759df. Le banc d'essai se trouve dans
[`tools/remanence-lab/`](tools/remanence-lab/README.md). Rien n'a encore été mesuré sur un vrai Galaxy A56.

![Comparaison à coût réduit](tools/remanence-lab/remanence-comparaison.png)

*Même vue, caméra en marche. En haut, le rendu normal (tous les pixels calculés), un rendu en demi-résolution
(un pixel calculé sur quatre) et la Rémanence (un pixel calculé sur huit). En bas, l'erreur de chacun, multipliée
par 8.*

## Le résultat

Dans une image en mouvement, la Rémanence calcule **8 fois moins de pixels** que le rendu normal. Elle reste à
1,3 à 3,6 dB de lui, alors qu'un rendu en demi-résolution, qui calcule 4 fois moins de pixels, en perd 6 à 10.
En générant en plus une image sur deux à partir des sommets mémorisés, le calcul des pixels par image affichée
est divisé par 16.

| Méthode | Pixels calculés | Panoramique | Marche | Travelling | Rotation rapide |
|---|---|---|---|---|---|
| Rendu normal | 100 % | 40,4 dB | 39,4 dB | 40,5 dB | 44,2 dB |
| Demi-résolution | 25 % | 33,3 dB | 33,1 dB | 33,7 dB | 34,3 dB |
| Rémanence | 25 % | 39,8 dB | 37,8 dB | 40,0 dB | 43,2 dB |
| Rémanence | 12,5 % | 38,1 dB | 36,0 dB | 39,2 dB | 40,6 dB |

Le PSNR mesure l'écart avec une image de référence calculée avec 16 échantillons par pixel. Plus il est haut,
plus l'image est fidèle : 40 dB correspondent à un écart moyen de 1 %, soit 2,5 niveaux sur 255, et 36 dB à 1,6 %.
Le rendu normal n'atteint pas l'infini parce qu'il n'a pas d'anticrénelage.

Le facteur 8 porte sur le calcul des pixels, pas sur l'image entière. Sur le Xclipse 540, la section 5 estime le
gain à ×1,5 à ×2,5 sur le temps de rendu d'une scène limitée par les pixels, et à ×2,5 à ×3,8 en images affichées
avec la génération d'images intermédiaires.

## 1. D'où peut venir un facteur 5

Un facteur 5 ne peut pas venir d'une astuce arithmétique sur ce GPU, pour deux raisons mesurables.

D'abord, les astuces arithmétiques sont plafonnées. Le Xclipse 540 calcule au mieux deux fois plus vite en FP16
qu'en FP32, et il exécute déjà en matériel les racines, inverses, exponentielles et logarithmes que 0x5f3759df
remplaçait. Ensuite, le calcul arithmétique n'est qu'une petite part du temps d'une image. Une image en 720p avec
deux couches de pixels et 300 instructions par pixel représente environ 17 millions d'instructions de vague, soit
1,5 ms sur les 8 unités SIMD du GPU à 1408 MHz. Le reste de l'image part dans la mémoire, les textures, la
rastérisation et les attentes. Même infiniment rapide, l'arithmétique ne gagnerait que ces 1,5 ms.

Il reste une seule source capable d'un grand facteur : ne pas recalculer un pixel déjà calculé. À 60 images par
seconde, une surface visible à l'image t l'est presque toujours à l'image t+1, quelques pixels plus loin. Pour la
réutiliser, il faut savoir exactement où elle est allée. Sans ce mouvement exact, la réutilisation s'effondre :
dans les essais, réutiliser l'historique sans mouvement donne 21 à 25 dB, contre 34 à 40 dB avec le mouvement
exact, pour le même coût.

C'est le sens profond de 0x5f3759df : la réponse se trouvait déjà dans les bits du flottant. Ici, le mouvement de
chaque pixel se trouve déjà dans le travail que le GPU fait de toute façon : le shader de sommets calcule à chaque
image la position de chaque sommet à l'écran, puis la jette. Il suffit de s'en souvenir.

## 2. L'algorithme en six règles

### Règle 1 : la mémoire des sommets donne le mouvement exact

Le pilote garde, pour chaque sommet, sa position de découpage (x, y, w) de l'image précédente. Il retrouve un
dessin d'une image à l'autre grâce à son empreinte : pipeline, adresses des tampons, plage d'indices, nombre
d'instances.

La rastérisation calcule pour chaque pixel des coordonnées barycentriques λ₀, λ₁, λ₂, qui donnent tout attribut
du pixel comme combinaison des trois sommets du triangle (avec la correction de perspective). La position de ce
même point de surface à l'image précédente vaut donc exactement :

    P′ = λ₀ P′₀ + λ₁ P′₁ + λ₂ P′₂        puis        position à l'écran = (P′x / P′w , P′y / P′w)

Le résultat est exact pour tout mouvement que le jeu applique à ses sommets : caméra, objets rigides, squelettes
animés, déformations. Ce n'est pas une estimation par flot optique, qui devine le mouvement en comparant des
images et se trompe sur les bords, les surfaces unies et les motifs répétés. Le coût se limite à 12 octets par
sommet à écrire puis à relire.

### Règle 2 : vérifier que c'est la même surface

Un pixel réutilise l'historique seulement si trois conditions sont réunies : la position précédente est à
l'écran, elle appartient au même dessin (le pilote connaît l'identité de chaque dessin), et sa profondeur
correspond à la profondeur prévue, à la pente locale près.

La pente locale compte. Un test de profondeur à tolérance fixe rejette à tort le sol vu en biais, où la
profondeur change vite d'un pixel à l'autre. Dans les essais, ce contrôle accepte 95 à 100 % des pixels non
recalculés, et il rejette ceux qui viennent d'apparaître derrière un objet.

### Règle 3 : dans chaque bloc de 2×2, rafraîchir le pixel le plus ancien

Chaque pixel porte un âge : le nombre d'images depuis son dernier calcul. Cet âge voyage avec la surface (règle 1)
et devient infini pour un pixel qui vient d'apparaître. Quand un bloc de 2×2 pixels doit calculer un seul pixel,
il choisit le plus ancien.

Un ordre fixe, qui fait tourner le pixel calculé dans le bloc, a un défaut mathématique : la résonance. Si le
contenu se déplace d'un pixel en diagonale par image, l'ordre (0,0), (1,1), (1,0), (0,1) ne rafraîchit plus que
deux positions sur quatre, et les deux autres vieillissent sans fin. La règle du plus ancien n'a pas de vitesse de
résonance, puisqu'elle regarde l'âge réel. Elle traite aussi d'office les pixels qui viennent d'apparaître. Comme
l'algorithme de Bresenham, elle remplace un calcul par une décision entière simple : un compteur par pixel et un
maximum parmi quatre.

### Règle 4 : chaque pixel calculé mesure l'erreur de l'historique

Quand un pixel est recalculé, on connaît à la fois sa vraie valeur et celle que l'historique aurait donnée. Leur
écart mesure l'erreur de la réutilisation à cet endroit. Les pixels calculés servent donc aussi de sondes. Dans
chaque zone de 8×8 pixels, la moyenne de ces écarts donne une estimation R de l'erreur qu'on commettrait en
réutilisant, sans rien calculer de plus.

### Règle 5 : répartir le budget comme un encodeur vidéo

Chaque zone reçoit un taux : 0, 1, 2 ou 4 pixels calculés par bloc de 2×2. Le taux 0 veut dire que la zone est
entièrement réutilisée. Le choix suit des seuils d'erreur :

    taux 0 si R < λ      taux 1 si R < 4λ      taux 2 si R < 16λ      taux 4 sinon

Deux contraintes s'y ajoutent : une zone qui contient un pixel nouvellement apparu reçoit au moins le taux 1, et
une zone qui n'a rien recalculé depuis 6 images aussi. Le multiplicateur λ est ajusté à chaque image par
dichotomie, pour que le coût total tombe exactement sur le budget voulu.

C'est la méthode des multiplicateurs de Lagrange, que les encodeurs vidéo utilisent pour répartir leurs bits
(optimisation débit-distorsion). Ici, elle répartit des calculs. Les zones calmes (ciel, murs, sol lointain)
descendent à zéro calcul, et les zones agitées (contours, objets qui tournent, reflets) reçoivent le calcul
économisé ailleurs.

### Règle 6 : générer les images intermédiaires à partir des sommets

Entre deux images calculées t et t+1, le pilote connaît la position de chaque sommet aux deux instants. Il peut
donc retracer la géométrie de l'instant t+½ (rastérisation seule, sans lumière ni texture), puis aller chercher la
couleur de chaque point dans l'image t, dans l'image t+1 ou dans les deux, selon celle où il est visible.

### Le déroulé d'une image

1. Le jeu dessine. Pour les dessins opaques, le pilote applique à chaque zone le taux décidé à l'image précédente,
   et chaque bloc calcule ses pixels les plus anciens.
2. Le pilote écrit aussi, pour chaque pixel, le mouvement (règle 1) et l'identité du dessin. Il range les
   positions des sommets pour l'image suivante.
3. Une passe de reconstruction remplit les pixels non calculés à partir de l'historique déplacé (règle 2), ou à
   défaut à partir de leurs voisins calculés.
4. La même passe mesure l'erreur dans chaque zone (règle 4) et fixe les taux de l'image suivante (règle 5).
5. Au moment de l'affichage, le pilote peut insérer une image intermédiaire (règle 6).

## 3. Les essais

### Le banc d'essai

Une scène 3D animée en 480×270 sert de banc d'essai : un sol à damier fin, sept sphères texturées dont une qui
tourne sur elle-même et une qui se déplace, des ombres portées, des reflets qui dépendent du point de vue, du
brouillard et un ciel. Quatre mouvements de caméra la parcourent : une rotation lente (0,5° par image), une marche
avec rotation, un travelling latéral et une rotation rapide (2,5° par image). Le banc sépare le coût de la
géométrie (ce que fait la rastérisation) de celui du shading (ce que fait le shader de pixel). Chaque méthode
calcule ainsi la géométrie partout, mais ne paie le shading que pour les pixels qu'elle choisit. Les mesures
portent sur 16 images par mouvement, après 8 images de mise en route.

### Ce qui a marché, étape par étape, à coût égal (un pixel sur quatre)

| Étape | Panoramique | Marche | Travelling | Rotation rapide |
|---|---|---|---|---|
| Réutilisation sans mouvement | 24,6 dB | 23,8 dB | 22,1 dB | 20,8 dB |
| Mouvement exact, ordre de rafraîchissement fixe | 37,4 dB | 34,6 dB | 38,2 dB | 40,1 dB |
| Plus le pixel le plus ancien d'abord (règle 3) | 37,5 dB | 35,5 dB | 38,0 dB | 40,6 dB |
| Plus le budget réparti selon l'erreur mesurée (règles 4 et 5) | **39,8 dB** | **37,8 dB** | **40,0 dB** | **43,2 dB** |
| Pour comparaison, rendu normal (4 fois plus de calcul) | 40,4 dB | 39,4 dB | 40,5 dB | 44,2 dB |

Le mouvement exact apporte l'essentiel (11 à 19 dB). La répartition du budget selon l'erreur mesurée apporte
ensuite 2,0 à 2,6 dB de plus que la règle 3 seule.

### Ce qui a échoué

Deux idées ont échoué, et elles sont écartées de la méthode.

**Accumuler les échantillons comme un anticrénelage temporel.** Calculer chaque pixel en un point légèrement
décalé, puis le mélanger à moitié avec l'historique, fait perdre 2,5 à 2,8 dB par rapport au simple remplacement.
L'historique a été rééchantillonné à chaque image, il est donc plus flou qu'un pixel frais, et le mélanger abîme
l'image. Avec beaucoup plus d'images accumulées et un rééchantillonnage plus net, le résultat pourrait
s'inverser, mais à ce budget, remplacer vaut mieux que mélanger.

**Corriger la dérive à la manière de l'étape de Newton.** L'idée consistait à ajouter aux pixels réutilisés
l'écart mesuré sur leurs voisins frais (règle 4). Elle fait perdre 0,2 à 2,4 dB : l'écart mesuré contient surtout
le bruit du rééchantillonnage, qui ne se transmet pas d'un pixel à l'autre, et l'ajouter aux voisins le
multiplie.

### La courbe coût et qualité

| Pixels calculés | Panoramique | Marche | Travelling | Rotation rapide |
|---|---|---|---|---|
| 100 % (rendu normal) | 40,4 dB | 39,4 dB | 40,5 dB | 44,2 dB |
| 50 % | 40,3 dB | 39,1 dB | 40,4 dB | 44,0 dB |
| 25 % | 39,8 dB | 37,8 dB | 40,0 dB | 43,2 dB |
| 18 % | 39,2 dB | 37,0 dB | 39,7 dB | 42,3 dB |
| 12,5 % | 38,1 dB | 36,0 dB | 39,2 dB | 40,6 dB |
| 11 % | 37,4 dB | 35,3 dB | 38,8 dB | 39,9 dB |
| 9 % | 36,7 dB | 34,5 dB | 38,4 dB | 38,6 dB |
| Demi-résolution, 25 % | 33,3 dB | 33,1 dB | 33,7 dB | 34,3 dB |

À 50 %, la Rémanence est indiscernable du rendu normal : comparée à lui, elle obtient 49 à 57 dB, soit un écart
moyen inférieur à un niveau sur 255. À 9 %, soit 11 fois moins de calcul, elle reste au-dessus de la demi-résolution, qui calcule
pourtant 2,7 fois plus de pixels. Cette courbe a été tracée avec un rafraîchissement obligatoire des zones toutes
les 4 images, avant la recherche des constantes ci-dessous. C'est lui qui empêche le coût de descendre sous 9 %.

### Les deux constantes

La règle 5 a deux constantes : la période maximale sans rafraîchissement d'une zone, et le rapport entre deux
seuils successifs. Elles ont été cherchées sur une grille, au budget de 12,5 %, dans les deux cas les plus
difficiles (la marche et la rotation rapide) :

| Période maximale | Rapport 2 | Rapport 4 | Rapport 8 |
|---|---|---|---|
| 3 images | 35,74 / 40,30 | 35,58 / 40,35 | 35,33 / 40,24 |
| 4 images | 35,85 / 40,57 | 35,96 / 40,62 | 35,62 / 40,52 |
| 6 images | 36,01 / 40,59 | **36,00 / 40,70** | 35,48 / 40,48 |
| 8 images | 35,00 / 40,18 | 34,96 / 40,18 | 34,73 / 40,11 |

*Chaque case donne le PSNR de la marche puis celui de la rotation rapide.*

L'optimum est plat autour de **6 images et d'un rapport de 4**. C'est une bonne nouvelle, parce que la méthode ne
dépend pas d'un réglage fin. À 60 images par seconde, aucune zone ne reste plus de 100 ms sans un seul pixel
recalculé. Au-delà de 8 images, la qualité chute nettement.

### Les images intermédiaires

L'image t+½ est générée à partir des images t et t+1, puis comparée à la vraie image de l'instant t+½ :

| Méthode | Panoramique | Marche | Travelling | Rotation rapide |
|---|---|---|---|---|
| Répéter l'image t | 28,8 dB | 28,2 dB | 27,2 dB | 22,4 dB |
| Fondu des deux images | 32,5 dB | 31,9 dB | 31,1 dB | 25,2 dB |
| Vecteurs de mouvement classiques | 38,6 dB | 35,6 dB | 38,0 dB | 35,3 dB |
| Géométrie retracée depuis les sommets (règle 6) | **39,3 dB** | **37,4 dB** | **40,8 dB** | **38,5 dB** |

La règle 6 bat la méthode classique de 0,7 à 3,2 dB, surtout là où elle échoue d'habitude : les bords d'objets et
les rotations rapides. Hors du ciel, la quasi-totalité des pixels a trouvé sa couleur dans au moins une des deux
images.

## 4. Ce qui est nouveau, et ce qui ne l'est pas

Une recherche des travaux existants a été faite avant d'écrire ce document. Elle conduit à séparer nettement ce
qui existe de ce qui semble nouveau.

**Ce qui existe déjà, séparément :**

- **Mémoriser les sommets pour en tirer le mouvement.** Un brevet de T5 Labs (2002, expiré) le faisait pour
  l'encodage vidéo du jeu à distance. RTX Remix le fait pour son propre rendu par lancer de rayons, et RT64 (rendu
  de jeux Nintendo 64) pour générer des images intermédiaires.
- **Calculer un pixel sur quatre en faisant tourner sa position.** C'est le cas de *Temporally Dense Ray
  Tracing* (NVIDIA, 2019), en lancer de rayons, avec un ordre choisi selon le mouvement par essais et erreurs.
  Des brevets d'Intel, en vigueur jusqu'en 2037 environ, décrivent un motif de décalage par image à l'intérieur
  des blocs de 2×2 du shading grossier.
- **Le contrôle par identité d'objet.** La PS4 Pro l'utilisait pour son rendu en damier.

**Ce qui n'a pas été trouvé :**

- la règle du plus ancien d'abord (règle 3) ;
- l'erreur mesurée par les pixels calculés eux-mêmes et le budget réparti par multiplicateur de Lagrange, avec
  des zones à zéro calcul (règles 4 et 5) ;
- l'ensemble placé dans un pilote généraliste, pour n'importe quel jeu, sans aucune aide de celui-ci. Aucun pilote
  de constructeur ni aucun émulateur courant ne capture les sommets pour obtenir le mouvement exact.

Les brevets d'Intel concernent la rotation du point de calcul dans les blocs de shading grossier. La règle 3
choisit ce point d'après l'âge plutôt que selon un motif fixe, mais cela ne suffit peut-être pas à sortir de leur
champ. Il faudra le vérifier avant toute diffusion d'un pilote qui l'utilise.

## 5. Ce que ça donne sur le Xclipse 540

La méthode ajoute trois coûts en 720p :

| Poste | Données par image | Temps estimé (bus de 25,6 à 51,2 Go/s) |
|---|---|---|
| Mémoire des sommets, 500 000 sommets, écriture et relecture | 12 Mo | 0,25 à 0,5 ms |
| Passe de reconstruction et de mesure, environ 42 octets par pixel | 39 Mo | 0,75 à 1,5 ms |
| Une image intermédiaire (géométrie retracée et deux lectures de couleur) | 30 à 40 Mo | 1,5 à 3 ms |

Deux exemples d'image de 20 ms limitée par le GPU, au budget de 12,5 % :

- **Les dessins opaques prennent la moitié de l'image (10 ms).** Ils tombent à 1,25 ms, le reste de l'image ne
  change pas (10 ms), et la méthode ajoute environ 2 ms. L'image prend 13,25 ms au lieu de 20, soit ×1,5. Avec une
  image générée sur deux (2,5 ms de plus), deux images s'affichent toutes les 15,75 ms, soit ×2,5 en images
  affichées.
- **Les pixels prennent 80 % de l'image (16 ms).** L'image passe à 2 + 4 + 2 = 8 ms, soit ×2,5. Avec une image
  générée sur deux, deux images s'affichent toutes les 10,5 ms, soit ×3,8 en images affichées.

La méthode ne change rien quand le processeur limite le jeu, sauf par les images générées : elles doublent les
images affichées, pas la vitesse du jeu lui-même, et elles ajoutent environ une demi-image de latence.

## 6. Comment l'ajouter au pilote

radv-xclipse peut accueillir chacune des pièces. Sur le Xclipse 540, tous les étages avant la rastérisation
passent par des shaders NGG que le pilote compile lui-même, et le shading à taux variable est exposé.

1. **L'empreinte des dessins.** À l'enregistrement de chaque dessin, une table associe l'empreinte (pipeline,
   adresses et décalages des tampons, plage d'indices, instances) à un emplacement de la mémoire des sommets. Un
   dessin sans correspondance à l'image précédente est traité comme nouveau, donc sans historique.
2. **La mémoire des sommets.** ACO ajoute à la fin de chaque shader NGG l'écriture de (x, y, w) dans
   l'emplacement du dessin, et la lecture de la valeur de l'image précédente, transmise au shader de pixel comme un
   attribut de plus.
3. **Le shader de pixel.** Pour les dessins opaques (sans mélange, avec écriture de profondeur), le pilote active
   le shading 2×2 avec une image de taux par zone. Un prologue choisit le pixel le plus ancien du bloc et y évalue
   les attributs. Deux sorties de plus, dans des cibles du pilote, reçoivent le mouvement et l'identité du dessin.
   Le taux 0 devient un shader qui s'arrête dès sa première instruction.
4. **La reconstruction.** Un shader de calcul s'exécute à la fin des dessins opaques de chaque passe, avant le
   premier dessin avec mélange : le pilote coupe la passe à cet endroit. Il remplit les pixels, mesure l'erreur et
   fixe les taux de l'image suivante.
5. **Les images intermédiaires.** Au moment de l'affichage (`vkQueuePresentKHR`), le pilote rejoue une version
   légère des dessins (positions mémorisées, aucun calcul de lumière) à l'instant t+½.
6. **Ce qui reste au rendu normal.** Les dessins transparents, l'interface et les passes plein écran restent
   inchangés. Les passes plein écran qui lisent des données de surface, comme l'éclairage différé, pourraient
   suivre plus tard, puisque leurs pixels ont le même mouvement.

Les risques propres au Xclipse 540 sont connus. Personne n'a testé le shading à taux variable sur ce GPU, et
l'audit du pilote a trouvé qu'un de ses registres (`DB_VRS_OVERRIDE_CNTL`) n'est jamais écrit. Chaque cible de
rendu traitée demande aussi un historique (7,4 Mo en 720p pour du RGBA16F). La quantité de travail est grande :
c'est un projet de plusieurs semaines, pas un correctif. Eden offre un terrain d'essai plus simple, parce qu'il
connaît les cibles de rendu de la Switch et sait déjà changer leur résolution.

## 7. Limites

Le banc d'essai est une scène de synthèse, plus simple qu'un jeu. Il ne contient pas de transparences, de
particules, d'effets plein écran (flou, bloom, occlusion ambiante), de textures animées ni de lumières qui
bougent. Toutes ces choses changent sans que la géométrie bouge. La règle 4 les détecte, puisqu'elle mesure
l'erreur réelle, mais elle les paie en calcul : le budget nécessaire sera plus élevé dans un vrai jeu que dans ces
essais. Les chiffres de coût sur le Xclipse 540 sont des estimations, et la seule mesure qui comptera sera celle
de `RADV_PERF` sur le téléphone.

## Reproduire les essais

Le dossier [`tools/remanence-lab/`](tools/remanence-lab/README.md) contient le banc d'essai complet (Python avec
numpy et Pillow) et explique quel script produit quel tableau.
