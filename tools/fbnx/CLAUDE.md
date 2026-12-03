# fbnx: facts established on FC 27 Switch (TU 524288)

Read the game before building (see ../../CLAUDE.md). Facts below were read from main and the game's files.

## Reading main
- main.bin (decompressed, base 0 = `main+0`) is in the scratchpad: fc27code/work/main.bin. Crash logs give `pc=main+0x...`.
- Disassemble a range: wrap it in a minimal ELF and run `llvm-objdump -d` (scratchpad fc27code/dis.sh START END).
- Find code using a string: its offset in main.bin, then ADRP+ADD pairs pointing to it (scratchpad fc27code/xref.py; run from fc27code/work).

## Cas files and boot
- Patch|Data/layout.toc, `layeredInstallChunkFiles`: the cas files mounted with each install chunk, 8 bytes each
  {u16 number, u32 persistentIndex, u16 layer (1 Patch, 0 Data)}, read as u64 = number | pi << 16 | layer << 48.
  **Sorted on that u64**: the game finds a chunk's files by equal_range (main 0x9a4d8d0) and registers them in its cas map
  (0x9a4d460); an entry out of place is never found. fifamod2nx.layout_cas_files inserts in order and checks the sort.
- The cas map lookup (0x9a5b260) does not check: a cas id missing from it crashes (SIGSEGV, addr 0xa7, x3 = the key).
- At the chunkfile collectors' boot read only installpackage_00's cas files are mounted: not the language chunks
  (installpackage_00/xx), not commentaryfull_eng_us (facepack2nx.CAS, fine for textures, read later).
- Legacy chunks (collector manifests, chunkfiles) therefore go in a new Patch/NX/superbundlelayout/installpackage_00/cas_03.cas,
  registered in Patch/layout.toc (fifamod2nx --legacy). Peanuts' RomFS overlay serves files the base RomFS lacks (hle_fs.c).

## Facemaking
- Beard from photos: `--beard=PX --beardref=A,B` (the sharp close-ups) `--beardcov=C`; the close-ups' density replaces the shape
  rules where they show the face, and the drawn hairs' local tone is brought to theirs (`--beardtone`, per-side skin level).
  Courtois (Dec 2026): `--beard=30 --beardref=p_14.png,p_13.png --beardcov=.55 --mouthpull=1.7`.
- Zone comparison: scratchpad beardcmp.py TEXTURE RAWWARP (dbg_raw_<photo>.png).
- The head mesh stretches the texture beside the mouth's corners: Courtois v13 (Dec 2026), moustache strips 12-16 texels (512)
  past the painted lip corners (U[61]/U[291]) landed ~1.7x as far out in game as the mouth's width predicts (measured on the
  user's in-game capture). `--mouthpull=1.7` pulls those texels in. Not read from the mesh: the base head (res 49b156d4,
  createplayer/male_0/basehead_0_mesh, Data installpackage_03 cas_01) is not in the kit nor in items.zip; extracting it would
  give the exact UVs (with the player's headmorphblenduv0 UV morph) instead of this measured factor.
