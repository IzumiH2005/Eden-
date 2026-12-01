# Algorithmes GPU maison

Chaque algorithme de ce dossier suit le même chemin : une idée, un banc d'essai qui la mesure contre une image de
référence, des variantes et des constantes ajustées jusqu'à ce que les mesures se stabilisent, puis une transcription
dans le pilote [RADV Xclipse Nova](../radv-xclipse-nova/). Un portage du shader du pilote est comparé au banc pour
vérifier que la transcription calcule la même chose.

Le banc réutilise la scène de [`remanence-lab`](https://github.com/IzumiH2005/Eden-/tree/ccr-0d800c0a-3goqe0/tools/remanence-lab)
(`scene.py`, `refcache.py`, copiés tels quels) : une scène 3D animée rendue par lancer de rayons en 480×270, avec une
référence à 16 échantillons par pixel. Il faut Python 3 et numpy. Les images sont gardées dans `cache/` après le
premier calcul.

## 1. VRS contenu (patch 0010 du pilote)

### Le problème

Le Xclipse 540 a 4 unités de calcul. Quand il limite les FPS, l'essentiel de son temps part dans le shader de pixel.
Le VRS (shading à taux variable) calcule une couleur pour 2 pixels (2x1 ou 1x2) ou 4 pixels (2x2). Appliqué
partout, il floute aussi les contours et les textes.

### L'idée

L'image que le jeu vient de terminer montre où se trouve le détail. Une zone unie perd peu à être calculée en 2x2,
une zone pleine de contours perd beaucoup. Le pilote peut lire cette image sans rien demander au jeu, et deux images
consécutives se ressemblent presque toujours. L'idée reprend les règles 4 et 5 de
[la Rémanence](https://github.com/IzumiH2005/Eden-/blob/ccr-0d800c0a-3goqe0/METHODE_REMANENCE.md) sous une forme
qu'un pilote peut appliquer seul : mesurer l'erreur zone par zone, puis donner le calcul aux zones qui en ont besoin.

### L'algorithme

Pour chaque zone de 8×8 pixels (la taille des zones VRS du matériel), à partir de l'image précédente O :

1. **Détail horizontal et vertical.** `ex` = moyenne sur la zone de `(Δx O)² / 4`, `ey` de même en vertical (moyenne
   des trois canaux). Si la zone a été calculée en 1 pixel de large, `Δx O = O[x+1] − O[x]`. Si elle a été calculée
   en 2 pixels de large, `Δx O = (O[x+2] − O[x]) / 2` : à l'intérieur d'un bloc de 2 la couleur est plate, le
   détail se voit d'un bloc à l'autre. Sans cette règle, une zone passée en 2x1 paraîtrait unie à l'image suivante
   et descendrait encore.
2. **Erreur de chaque taux.**

       E(2x1) = ex + 0,5·ey      E(1x2) = ey + 0,5·ex      E(2x2) = 1,1·(ex + ey)

   Le terme croisé vient du niveau de détail des textures : un pixel grossier lit une texture plus floue dans les
   deux directions.
3. **Seuil.** `limite = (τ · (L + 0,05))²`, L étant la luminance moyenne de la zone (0,2126 R + 0,7152 V + 0,0722 B).
   L'œil remarque moins un écart dans une zone claire (loi de Weber). Le +0,05 évite un seuil nul dans le noir.
4. **Choix.** Le taux le moins coûteux dont l'erreur reste sous la limite : 2x2, sinon 2x1, sinon 1x2, sinon 1x1.

Dans le pilote, τ est donné en millièmes (`debug.radv_xclipse_vrs_tau`, 10 par défaut ; 20 de plafond en
`content-auto`).

### Comment les constantes ont été trouvées

`calib.py` compare, zone par zone, l'erreur réelle de chaque taux (image calculée en 2x1, 1x2, 2x2 contre l'image
1x1) à `ex` et `ey`, puis cherche la combinaison qui les relie le mieux (`resultats/calib_walk.txt`) :

| Taux | Ajustement mesuré | Corrélation (log) |
|---|---|---|
| 2x1 | 0,89·ex + 0,68·ey | 0,62 sans le terme croisé |
| 1x2 | 1,34·ey + 0,28·ex | 0,96 |
| 2x2 | 0,89·ex + 1,31·ey | 0,96 |

Les coefficients diffèrent selon l'axe parce que la scène a plus de détail vertical. Le pilote garde la forme
symétrique, coefficient direct 1, croisé 0,5, 2x2 à 1,1 : elle ne dépend d'aucune scène particulière.

### Variantes essayées (`runvrs.py`)

Mouvements de caméra : `pan` rotation lente, `walk` marche avec rotation, `strafe` déplacement latéral, `fast`
rotation rapide. 24 images, les 8 premières écartées. Coût = part des exécutions du shader de pixel (1,0 = tout en
1x1). « vs ref » = PSNR contre la référence à 16 échantillons, « pire tuile » = 1 % des zones les plus mauvaises.

| Variante | Nom | Résultat |
|---|---|---|
| Choix par budget fixe (dichotomie sur λ, comme la règle 5) | `cas-0.5` | walk, coût 0,50 : 35,81 dB |
| + terme croisé 0,5 / 1,1 | `cas-0.5-x` | 36,35 dB, gardé |
| + prédiction du décalage global de l'image | `cas-0.5-x-g` | +0,75 dB en `fast`, rien ailleurs ; pas encore dans le pilote |
| + maintien de l'erreur d'une image à l'autre | `-h` | −0,15 à −0,4 dB, abandonné |
| Budget réglé en boucle fermée | `cas-0.5-x-g-l` | identique au budget fixe |
| Seuil de Weber au lieu d'un budget | `cas-t-<τ>-x-g` | gardé pour le pilote (voir ci-dessous) |
| Oracle : estimation faite sur l'image courante | `orc-0.5-x` | 37,31 dB : la limite de la méthode, 1 dB au-dessus |

Le seuil remplace le budget dans le pilote pour deux raisons. Une dichotomie sur λ demande de connaître toutes les
zones de l'image avant d'en décider une seule, donc une seconde passe ; le seuil se décide zone par zone. Et la
qualité reste constante d'une scène à l'autre : c'est le coût qui suit le contenu. En `content-auto`, le régulateur
du pilote (mesure du temps d'image) choisit τ, ce qui joue le rôle du budget.

### Résultats

`walk` (`resultats/r1_walk.txt`, `r3_walk.txt`) :

| Rendu | Coût | vs ref | Pire tuile |
|---|---|---|---|
| tout en 1x1 | 1,000 | 39,48 dB | 27,24 dB |
| tout en 2x1 | 0,503 | 33,62 dB | 24,64 dB |
| tout en 2x2 | 0,254 | 31,24 dB | 21,72 dB |
| contenu τ = 10 ‰ | 0,667 | 38,95 dB | 26,92 dB |
| contenu τ = 20 ‰ | 0,558 | 37,31 dB | 26,50 dB |
| contenu τ = 40 ‰ | 0,368 | 33,46 dB | 24,93 dB |

`fast` (`resultats/r1_fast.txt`, `r3_fast.txt`) :

| Rendu | Coût | vs ref | Pire tuile |
|---|---|---|---|
| tout en 1x1 | 1,000 | 43,93 dB | 31,10 dB |
| tout en 2x1 | 0,501 | 34,78 dB | 26,44 dB |
| tout en 2x2 | 0,252 | 32,16 dB | 24,00 dB |
| contenu τ = 10 ‰ | 0,655 | 42,98 dB | 30,29 dB |
| contenu τ = 20 ‰ | 0,522 | 38,92 dB | 27,75 dB |
| contenu τ = 40 ‰ | 0,299 | 33,16 dB | 25,06 dB |

À τ = 10 ‰, un tiers du shading disparaît pour moins de 1 dB. À τ = 20 ‰, le coût est proche d'un 2x1 partout
(0,52 à 0,56) et l'image garde 3,7 à 4,1 dB de plus. Entre deux images, 6 à 16 % des zones changent de taux.

### Vérification de la transcription

`shaderport.py` refait en numpy, en float32 et dans le même ordre, les calculs du shader du pilote
(`radv_meta_xclipse_cvrs.c` : lecture de 10×10 pixels par zone, masques de bord, taux précédent lu dans la carte) et
les compare à `vrslab.estimate` + `pick_thresh` sur 4 images, 3 valeurs de τ et des taux précédents tirés au hasard :
**24 480 zones, 0 écart**, zones partielles du bord inclus.

### Dans le pilote

1. À la fin de chaque passe qui a une couleur et une profondeur, un shader de calcul (une zone par invocation, 100
   lectures pour 64 pixels) écrit la carte des taux dans une petite image (512×512 octets au plus). Le pilote garde
   8 cartes, une par image cible ; la plus ancienne est réutilisée.
2. Au début de la passe suivante sur les mêmes images, la carte est copiée dans les bits VRS de HTILE (les
   métadonnées de la profondeur), que le matériel combine avec le taux des dessins (MAX).
3. Les dessins de l'interface et ceux dont le shader ne supporte pas le VRS restent en 1x1. La première image de
   chaque cible aussi.

Réglages et limites : [README du pilote, section 0 quater](../radv-xclipse-nova/README.md#0-quater-vrs-contenu-désactivé-par-défaut).

## 2. Vigie, anti-clignotement (patch 0012 du pilote, v9, coût revu en v11)

Un détecteur mesure le clignotement sur l'image présentée : une zone qui sort, sur une ou deux images, de ce que
montrent l'image d'avant et l'image d'après, alors que ces deux images sont d'accord entre elles. Un contrôleur
essaie ensuite des remèdes qui ne changent pas un rendu correct, en alternant des périodes avec et sans remède. Il
garde le moins cher de ceux qui font baisser le clignotement mesuré et l'écrit dans le journal.

Le détecteur est réglé sur le banc : 60 pannes visibles sur 60 détectées, 97 fausses alertes pour 100 images
propres, qui ne gênent pas le contrôleur puisqu'il compare des périodes entières. La version GPU du détecteur
(`vigieport.py`) en détecte 59 sur 60. Le contrôleur a été simulé (`vigiesim.py`, `vigiesim2.py`) puis écrit dans le
pilote avec le détecteur : c'est le patch 0012 de la v9, compilé mais pas encore testé sur l'appareil.

La **v11** reprend le coût de Vigie et la formule de ses tests :

- le détecteur tourne par rafales, à une cadence calculée sur son propre temps GPU (environ 1 % du temps d'image,
  0,5 % au calme) ;
- le test séquentiel utilise des bornes de Pocock, avec un arrêt pour futilité ;
- le coût de chaque remède est mesuré, et le remède n'est gardé que s'il reste dans le budget ;
- les recherches abandonnent quand le clignotement vient d'ailleurs.

En simulation, le coût en régime normal passe de 0,23 à 0,11 ms par image (0,4 % du temps d'image). Plus aucun remède
trop cher n'est gardé, et le bon remède est trouvé aussi vite qu'avant. Le détail est au §4.5 de
[VIGIE_A_FAIRE.md](VIGIE_A_FAIRE.md).

État détaillé, chiffres et suite : [VIGIE_A_FAIRE.md](VIGIE_A_FAIRE.md).

## Reproduire

```
cd tools/gpu-algos
python3 runvrs.py walk u-11,u-21,cas-t-0.01-x-g,cas-t-0.02-x-g,cas-t-0.04-x-g
python3 calib.py walk
python3 shaderport.py
python3 runvigie.py D2-r1-k1-d.05-s1-R3-B4
python3 vigiefeat.py D2-r1-k1-s1-R3-B4 && python3 vigieana.py && python3 vigieenergy.py
```

Noms des variantes : `u-<11|21|12|22>` taux uniforme ; `cas-<budget>` budget fixe ; `cas-t-<τ>` seuil ; suffixes
`x` terme croisé, `g` décalage global, `h` maintien, `d` dilatation, `l` boucle fermée ; `orc-` estimation sur
l'image courante.
