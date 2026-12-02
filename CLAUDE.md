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
