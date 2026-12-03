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
  Courtois (Dec 2026): `--beard=30 --beardref=p_14.png,p_13.png --beardcov=.55 --mouthpull=1.7` (v13-v15); the user preferred
  the v12 beard (v9 textures) with the corners pulled 1.8x (scratchpad courtois/pull.py, v16).
- Zone comparison: scratchpad beardcmp.py TEXTURE RAWWARP (dbg_raw_<photo>.png).
- The head mesh stretches the texture beside the mouth's corners: Courtois v13 (Dec 2026), moustache strips 12-16 texels (512)
  past the painted lip corners (U[61]/U[291]) landed ~1.7x as far out in game as the mouth's width predicts (measured on the
  user's in-game capture). `--mouthpull=1.7` pulls those texels in. Not read from the mesh: the base head (res 49b156d4,
  createplayer/male_0/basehead_0_mesh, Data installpackage_03 cas_01) is not in the kit nor in items.zip; extracting it would
  give the exact UVs (with the player's headmorphblenduv0 UV morph) instead of this measured factor.

## What a mod may replace (match loading)
- A MeshSet (hair, haircap) must keep the game's vertex and triangle counts per LOD and section: its bundle's ShaderBlockDepot
  (res 73312045: draw parameters per section) and its GPU wrap (res f17ddabd: a small header + 12 bytes per LOD0 vertex) are
  made for them. The 31 heads (Nov-Dec 2026) shipped PC hair of other counts with the donors' wraps (e.g. 5978 vertices against a
  wrap for 3198): the tout-en-un hung on the match's loading screen. headswap now keeps the donor's hair when counts differ;
  hairswap pours a hair into the target's counts. Still open: hairswap points the target's wrap at the donor's (Yamal: wrap of
  ~6120 entries for 6697 vertices).
- No camera EBX (eSIM BroadcastCam, TV Broadcast, Setpieces): they hung the match's loading (Nov 2026) and came back in the
  Dec 2 rebuild (rebuild.sh), unvalidated. The grass ebx (TURFSREAL) also hung it; fifamod2nx refuses it.
- Before shipping a tout-en-un: list what really changed against the game (scratchpad hang/scan.py: toc entries whose cas,
  offset or size differ, by kind and res type; the 4th field is only the toc's cas-change flag) and check each non-texture item.
