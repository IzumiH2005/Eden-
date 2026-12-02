# FC 27 mod manager

Runtime mod loading for EA SPORTS FC 27 on Switch (Eden and Peanuts Native), as an added code module.
This folder holds source only: no game file, key or decoded code belongs here.

## probe/ — step 1: file-access log (changes nothing the game reads)

`subsdk8`, a freestanding module (C, no SDK headers). At module init it points main's GOT slots for
eight nn::fs functions (OpenFile, both ReadFile forms, CloseFile, GetEntryType, OpenDirectory, MountRom,
MountAddOnContent) at wrappers. This writes data only: it changes no instruction. Each wrapper calls the real function through the module's own
import, then appends a line to `sd:/fc27mods/_probe.log`:

- mounts, opens (path, mode, result, handle, size), stats and directory opens;
- the first four reads of each handle (offset, size), and every failed read;
- per-handle totals at close;
- a frame-pointer backtrace of the call (`m+<offset>` inside main), to find Frostbite's file layer.

The SD card, the mutex and the log file are set up at the first wrapped call, because the sdk's init runs after this module's.
Each line is written at once (WriteOption flush), so a hang or a crash keeps everything before it.

Peanuts binds nn::fs to its HLE ahead of any module export, so interposing exported symbols would not work there; the GOT swap works the
same on the console's rtld, in Eden and in Peanuts. The module has no `exlaunch` marker and patches no code, so Peanuts makes a plain
modded build (`--mod-exefs subsdk8=...`), not a hook pack.

Tied to one build: main build id `464512b3...` (update v524288). `probe_init` checks the MOD0 offset and stays idle on any other build.

```sh
sh probe/build.sh <out-dir>          # clang + ld.lld; writes subsdk8 (NSO, uncompressed, hashed)
# host test against the decoded main image (dm/tools/nso.py main main.bin), GOT offsets from its JUMP_SLOT relocations:
cc -O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -DPROBE_HOST_TEST probe/probe.c probe/test_host.c -lpthread -o t
./t main.bin probe.log ce6e960 ce6f338 ce6f318 ce6e970 ce6e988 ce6e410
```
