# Rejeu mémorisé : conception (pilote, v10 prévue)

Ce document remplace l'idée d'un mod greffé sur Peanuts Native pour compiler ses listes de commandes. L'étude du
code de Peanuts 0.1.9 a montré qu'un tel mod n'est pas réaliste. La même idée a en revanche sa place dans le
pilote, où elle marche avec n'importe quelle version de Peanuts, d'Eden ou d'un autre émulateur. Rien n'est encore
écrit ni mesuré.

## Pourquoi pas un mod greffé sur Peanuts

- **Le rejeu est un interpréteur à état.** La boucle qui lit les enregistrements NVN (`exec`, dans
  `dm/gfx/vk_android/vka_exec.c`) gère en même temps l'ouverture et la fermeture des passes de rendu, les mises à
  jour de constantes différées, les requêtes d'occlusion, les attentes GPU et le découpage des soumissions. Pour
  rejouer une liste « compilée », un mod devrait reproduire tout cet état.
- **Les fonctions visées sont internes.** `exec` est déclarée `static` : elle n'a pas de nom dans la bibliothèque
  compilée et peut être fusionnée avec ses appelants. Un mod devrait la retrouver par motif d'octets dans chaque
  nouvelle version, et réécrire du code machine.
- **Peanuts mémorise déjà beaucoup.** `DM_VK_VIN_SKIP`, `DM_VK_DRV_MEMO`, `DM_VK_DRV_STAMP`, `DM_VK_VB_FILTER` et
  `DM_VK_PUSH_DELTA` sautent déjà le travail dont le résultat égale ce qui est lié. D'après la documentation de
  Peanuts (`docs/reference/rendering.md`, Donkey Kong Bananza sur Adreno 840), l'enregistrement coûte environ
  0,85 µs par dessin plus 12 ms fixes par image, quel que soit le nombre de dessins. La part qu'une compilation des
  listes pourrait encore gagner dans le rejeu est donc plus petite que prévu dans `METHODE_DELTA.md`.

## Ce que le pilote voit

Peanuts confie tous ses appels `vkCmd*` à un second fil, l'encodeur (`vka_enc.c`), qui les passe au pilote dans
l'ordre. Dans une scène lourde, la documentation de Peanuts mesure environ 66 000 appels et 22 ms de travail de
l'encodeur par image sur Adreno 840. Ce fil devient le chemin critique quand le pilote est lent par appel.

Ces appels arrivent dans radv-xclipse. D'une image à l'autre, la suite des appels est presque la même : mêmes
pipelines, mêmes tampons, mêmes paramètres de dessin. Seules certaines valeurs changent : descripteurs de textures
lues au moment de l'exécution, décalages dans les tampons de constantes, nombres de dessins.

## Le principe

Dans RADV, chaque dessin produit des instructions pour le processeur de commandes du GPU (paquets PM4) : les
registres d'état qui ont changé, les données utilisateur des shaders, puis le dessin lui-même. Le rejeu mémorisé
garde ces paquets et les réutilise.

1. **L'empreinte d'un dessin.** Au moment du dessin, le pilote calcule une empreinte de tout ce qui détermine ses
   paquets : le pipeline lié, l'état dynamique, les tampons de sommets et d'indices, les ensembles et poussées de
   descripteurs, et les paramètres du dessin. RADV suit déjà ce qui a changé depuis le dessin précédent (ses bits
   « dirty »), donc l'empreinte se met à jour au fil des appels au lieu d'être recalculée en entier.
2. **Le cache.** Une table associe l'empreinte et l'état laissé par le dessin précédent aux paquets produits la
   dernière fois. Si l'empreinte est connue, le pilote recopie les paquets au lieu de refaire le travail.
3. **Les trous.** Les valeurs qui changent à chaque image sans changer la structure (adresses et décalages des
   données) sont notées comme des emplacements à corriger dans les paquets mémorisés, comme les relocalisations
   d'un éditeur de liens. Le pilote écrit seulement ces mots.
4. **Plus loin, par le GPU.** Pour une suite de dessins entièrement connue, le pilote peut sauter vers un tampon de
   paquets déjà en mémoire (le paquet IB2 que RADV utilise pour les command buffers secondaires), et laisser un
   petit shader de calcul écrire les trous. Le travail du processeur devient alors presque nul pour ces dessins.

L'image produite est identique : le GPU reçoit exactement les mêmes paquets qu'avant.

## Ce qu'il faut mesurer avant d'écrire

La valeur de la méthode dépend de deux nombres, à mesurer sur le téléphone avec Peanuts officiel :

- **le temps du pilote par appel** sur le fil d'encodage (`vkCmdDrawIndexed`, `vkCmdPushDescriptorSet`,
  `vkCmdBindPipeline`, `vkCmdBeginRendering`), par exemple avec `simpleperf` ;
- **la part des dessins dont l'empreinte se répète** d'une image à l'autre. Une version de diagnostic du pilote
  peut la compter et l'écrire dans le journal, sans rien changer au rendu. Ce sera la première étape.

Si le fil d'encodage n'est pas le chemin critique sur le Xclipse 540, ou si l'empreinte se répète peu, la méthode ne
rapportera rien et ne sera pas écrite.

## Ce que ça ne change pas

La traduction NVN vers Vulkan faite par le fil de rejeu de Peanuts reste hors de portée du pilote, ainsi que les
12 ms fixes par image mesurées par Peanuts. Pour un jeu limité par ce fil-là, seule une modification de Peanuts
(correctif ou contribution au projet officiel) peut aller plus loin.

## Ordre de travail

1. Version de diagnostic : compter les empreintes répétées et le temps du pilote par appel (`debug.radv_xclipse_memo
   log`).
2. Mémorisation des paquets par dessin, avec les trous corrigés par le processeur.
3. Suites entières par IB2, trous écrits par le GPU.

Ces trois étapes demandent de pouvoir compiler le pilote : voir `tools/gpu-algos/VIGIE_A_FAIRE.md` §4.4.
