# Banc d'essai de la Rémanence

Ces scripts Python ont servi à concevoir et mesurer la méthode décrite dans
[`METHODE_REMANENCE.md`](../../METHODE_REMANENCE.md). Ils ne font partie ni d'Eden ni du pilote : ils simulent
une scène 3D animée par lancer de rayons, séparent le coût de la géométrie (ce que fait la rastérisation) de celui
du shading (ce que fait le shader de pixel), et comparent plusieurs façons de calculer moins de pixels.

Il faut Python 3 avec numpy et Pillow. Les images de référence (16 échantillons par pixel) sont lentes, donc
elles sont gardées dans `cache/` après le premier calcul.

| Script | Ce qu'il mesure |
|---|---|
| `run1.py [pan walk strafe fast]` | rendu normal, demi-résolution, réutilisation avec et sans mouvement exact |
| `run2.py <mouvement> <variantes>` | variantes au choix, par exemple `age-bayer,ad-0.125-n,ad-0.25-c` |
| `grid.py <mouvement> <budget> <amax> <rapport>` | recherche des deux constantes de la méthode |
| `interp.py <mouvement>` | génération d'une image intermédiaire t+½ |
| `figure.py` | image de comparaison `remanence-comparaison.png` |

Noms des variantes de `run2.py` : `rem-<ordre>` ordre fixe (`bayer`, `raster`, `zig`) ; `age-bayer` le plus ancien
d'abord ; `age2` deux pixels sur quatre ; `agej-<décalage>-<alpha>` décalage sous-pixel et mélange ;
`ad-<budget>-<n|c>` budget réparti selon l'erreur mesurée, sans (`n`) ou avec (`c`) correction de dérive. La
méthode retenue est `ad-<budget>-n`, classe `Adaptive` de `remanence.py`.

Mouvements de caméra : `pan` rotation lente (0,5° par image), `walk` marche avec rotation, `strafe` déplacement
latéral, `fast` rotation rapide (2,5° par image).
