# Ce que contient le kit FC 27 (Switch, mise à jour v524288)

Analyse du premier kit complet (3,5 Go), produit par fc27probe sur le téléphone.

| Partie | Nombre | Taille stockée |
|---|---|---|
| ebx | 982 191 | 607 Mio |
| res | 486 583 | 333 Mio |
| manifests de bundles | 86 345 | 358 Mio |
| legacy (fichiers « hors Frostbite ») | 60 291 | 1 917 Mio |

## Ebx, par dossier

- content/character (758 k) : psd/meshcompute, kits (kit_0, kit_1500…), cranium (decals, presets, fbmorph, textures), wardrobe, createplayer, player_*.
- content/worlds (288 k), sound/speech (166 k), antifreeze/assets (157 k), fe/fut (68 k).

## Fichiers legacy décodés

| Type | Nombre | Taille décodée |
|---|---|---|
| DDS | 58 041 | 6,8 Gio |
| BIGF | 1 615 | 1,1 Gio |
| XML | 264 | 107 Mio |
| TrueType | 137 | 972 Mio |
| PNG | 100 | |
| WebM | 48 | 21 Mio |

- **DDS** : ce sont les images d'interface.
  - 180×180 : les minifaces des joueurs (environ 40 %).
  - 256×256 : les écussons et les vignettes de maillots.
  - 512×512 : les portraits d'entraîneurs et les aperçus de l'éditeur.
  - 216×148 : les vignettes de stades.
  - 50×50, 32×32 et 16×16 : les petits écussons et les drapeaux.
- **BIGF** : les écrans d'interface EA Apt (« Apt Data », Apt1, plus un DDS sg1).
- **XML** : la configuration de l'interface flux, les ressources du mode histoire, les menus et les propriétés des ligues.

## Le collecteur principal

- Le collecteur `core/chunkfiles/chunkfilecollector` nomme 25 chunks dans le jeu de base (102 Mio stockés).
- La mise à jour en remplace 3 (42 Mio stockés).
- La base d'effectifs (fifa_ng_db) et les tables de langue se trouvent selon toute vraisemblance dans ce collecteur.
- Dans ce kit, ces chunks ont été « skipped (size) », parce que les images de `cfc_gamemodes` avaient déjà rempli le plafond de 2 Gio.
- fc27probe les passe maintenant en premier :
  1. le collecteur principal ;
  2. saga, launch et muse ;
  3. cfc_gamemodes.

  Dans chaque groupe, les chunks Patch passent avant ceux de Data.
- Les manifests de niveau 1 ne contiennent pas de chemins. Les noms y semblent hachés, et leurs entrées (28 octets) sont triées sur une valeur de 64 bits croissante.

## Convertir des mods PC avec le kit

`fifamod2nx.py --kit <kit.zip> --cas <items.zip ou cas_01.cas> <sortie.zip> <mod.fifamod>...` lit l'index, les manifests,
les ebx/res et les tables directement dans le kit. Seul le `cas_01.cas` d'origine (commentaryfull_eng_us, celui où les mods
sont écrits) vient d'ailleurs : le kit ne garde pas les fichiers .cas.

- Ce que le kit couvre : tous les ebx (les caméras et les réglages par stade d'eSIM en profitent), les textures et les
  chunks qu'il a extraits.
- Ce qu'il ne couvre pas : les res lourdes non extraites (MeshSet 49b156d4, 675fa1b1, ed27dbda), qui demandent toujours un
  « Extract items » de ces types.
- Un ebx dont le mod ajoute ou retire des instances (les caméras) est repris entier depuis le PC quand partition, types,
  signatures et imports sont identiques et qu'aucune instance ne nomme de ressource ; la taille du manifest suit.
