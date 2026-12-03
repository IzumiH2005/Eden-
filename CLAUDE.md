# Rules for work in this repo

## Modding FC 27 (tools/fbnx): read the game, do not guess

When the game's files are at hand (kit, tables.zip, layout.toc, the decompressed main in the scratchpad's fc27code/work/main.bin),
a change to how the game loads data is designed from what the game's code and files actually do, read before the first build,
never from a guess tried on the user's device. Before shipping a structural change (a new cas, a moved chunk, a new table entry):

- find the code that reads that structure (strings → xrefs → disassembly, see tools/fbnx/CLAUDE.md) and check every condition it
  puts on it (when it is read, how it is looked up, ordering, sizes);
- check the change against the original files (same layout, same ordering, same flags as the game's own entries);
- only then build, and say plainly what is verified and what is not.

Each crash the user has to test costs them a round trip: three were wasted on the AIO edit mod (Dec 2026) by guessing which cas
is mounted at boot, then appending to a list the game binary-searches.

See tools/fbnx/CLAUDE.md for the facts established so far.

## Facemaking (tools/fbnx/facephoto.py, facetex.py): traced from the photos, not stylised

The bar is a face that looks traced from the user's photos: the skin, the beard, the moustache, the stubble, every mark,
reproduced zone by zone as the photos show them, not a simplified or "typical" version. Rules that fill a zone (a full goatee,
a uniform density, a symmetric shape) only fill what no photo shows; where a photo shows the face, the photo decides.

- Before delivering, compare the texture with each warped photo zone by zone (beard: moustache, mouth corners, under the lower
  lip's sides, soul patch, chin centre/low/sides, jaw, cheeks; face: cheekbones, forehead, marks, under the eyes), each
  normalised to its own skin level, from the raw warps (dbg_raw_*.png, not dbg_warp_* which are dimmed by their weight).
  Measure, fix, re-measure: the gaps should be ~0.05, and every pattern the photos show (bare patches, lighter or darker tufts,
  asymmetries, how the moustache meets the lips) must be visible side by side.
- Compare on the game's 3D head, not only on the flat texture: render the new texture on the head mesh (the shared base head
  createplayer/male_0/basehead_0_mesh for topology and UVs, the player's basemesh subsets for positions, his headmorphblenduv0
  for the UV morph) from the front and 3/4, beside the photos, before delivering. The mesh stretches parts of the UV layout
  (Courtois, Dec 2026: the texels beside the mouth's corners ~1.7x, a moustache that looked right flat came out too wide in game,
  one round trip lost). If the base head is not at hand (it is not in the kit), ask the user for it once (Peanuts Extract items)
  rather than deliver unchecked.
- Send the user a side-by-side image (photos | before | after) with the build and say what still differs.
