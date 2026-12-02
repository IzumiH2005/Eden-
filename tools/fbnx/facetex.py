#!/usr/bin/env python3
"""facetex: your own PNG textures for a player's face (or hair) -> a Switch RomFS mod for FC 27 (Peanuts Native Mods / Eden LayeredFS).

Each PNG replaces one game texture of the same size: it is encoded in the game texture's own block format (BC1, BC3, BC4, BC5, BC7),
with its whole mip chain (box-filtered), each level swizzled to the Tegra X1 block-linear layout (nxtex.py), so the new chunk has
exactly the size the game expects and the res header stays as it is. The chunks go, as stored blocks, at the end of the small cas the game
always mounts, and the superbundle .tocs point there (chunk tables and bundle records), as facepack2nx.py does.

  python facetex.py <analysis folder> <items.zip> <out.zip> --set face_277643_0_0_color=color.png [--set ...] --base <mod.zip>

  analysis folder: Peanuts Nova's "Analyse for modding" output unpacked (index.tsv.gz, tables/romfs/<the tocs>)
  items.zip:       Peanuts Nova's "Extract items" output holding those textures' res (their headers)
  --base:          a mod made by these tools (facepack2nx, headswap...): its cas and tocs are the starting point, and the new mod
                   replaces it (both write the same files, so only one can be installed). Without --base, --cas must give the
                   original cas (Patch/NX/superbundlelayout/commentaryfull_eng_us/cas_01.cas).
  A one-channel PNG (L) is used as is for BC4; for BC4/BC5 an RGB PNG gives its R (and G) channels.
"""
import argparse, os, sys, zipfile

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks, fbtoc, nxtex
from facepack2nx import CAS, CAS_ID, tex_header, load_index

# Switch texture format -> (name, bytes per 4x4 block)
FORMATS = {0x37: ("bc1", 8), 0x3d: ("bc3", 16), 0x3e: ("bc4", 8), 0x3f: ("bc5", 16), 0x42: ("bc7", 16)}


def mip_chain(img, w, h, mips):
    """RGBA uint8 arrays, w x h down, each level box-filtered from the one above (in linear light for the colour)"""
    lin = (np.asarray(img, np.float32) / 255) ** 2.2
    lin[..., 3] = np.asarray(img, np.float32)[..., 3] / 255
    out = []
    for m in range(mips):
        lw, lh = nxtex.level_dims(w, h, m)
        if m: lin = np.stack([np.asarray(Image.fromarray(lin[..., c]).resize((lw, lh), Image.BOX)) for c in range(4)], -1)
        g = lin.copy(); g[..., :3] = np.clip(g[..., :3], 0, 1) ** (1 / 2.2)
        out.append((np.clip(g, 0, 1) * 255 + .5).astype(np.uint8))
    return out


def encode_level(rgba, fmt):
    """one level -> linear BC blocks (levels under 4 texels padded by edge copy)"""
    import etcpak
    h, w = rgba.shape[:2]
    pw, ph = -(-w // 4) * 4, -(-h // 4) * 4
    if (pw, ph) != (w, h): rgba = np.pad(rgba, ((0, ph - h), (0, pw - w), (0, 0)), mode="edge")
    b = np.ascontiguousarray(rgba).tobytes()
    name = FORMATS[fmt][0]
    if name == "bc1": return etcpak.compress_bc1(b, pw, ph)
    if name == "bc3": return etcpak.compress_bc3(b, pw, ph)
    if name == "bc4": return etcpak.compress_bc4(b, pw, ph)
    if name == "bc5": return etcpak.compress_bc5(b, pw, ph)
    return etcpak.compress_bc7(b, pw, ph, None)


def load_png(path, fmt):
    im = Image.open(path)
    if FORMATS[fmt][0] in ("bc4", "bc5") and im.mode in ("L", "I;16"):
        a = np.asarray(im.convert("L")); return np.stack([a, a, a, np.full_like(a, 255)], -1)
    return np.asarray(im.convert("RGBA"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis"); ap.add_argument("items"); ap.add_argument("out")
    ap.add_argument("--set", action="append", required=True, metavar="RES=PNG", help="a texture res (its name or its end) and its PNG")
    ap.add_argument("--base"); ap.add_argument("--cas", help="the original " + CAS + " (without --base)")
    ap.add_argument("--tocs", default="Patch,Data"); ap.add_argument("--name", default="FC27 Visages maison")
    a = ap.parse_args()
    tocsel = a.tocs.split(",")

    z = zipfile.ZipFile(a.items); names = z.namelist()
    todo = []
    for s in a.set:
        key, png = s.rsplit("=", 1)
        k = key.replace("/", "~")
        hits = [n for n in names if n.startswith("items/res/") and n.endswith(".blocks") and n[:-7].endswith(k)]
        if len(hits) != 1: raise SystemExit(f"{key}: {len(hits)} texture res in {a.items} end with it")
        h = tex_header(fbblocks.decode(z.read(hits[0]))[0])
        if h["format"] not in FORMATS: raise SystemExit(f"{key}: texture format {h['format']:#x} not handled")
        todo.append((hits[0][10:-7].replace("~", "/"), png, h))

    base = zipfile.ZipFile(a.base) if a.base else None
    tocs = {}
    if base:
        root = broot = next(n.split("/romfs/")[0] + "/romfs/" for n in base.namelist() if "/romfs/" in n)
        cas = bytearray(base.read(root + CAS))
        for n in base.namelist():
            if n.startswith(root) and n.endswith(".toc"): tocs[n[len(root):]] = base.read(n)
    elif a.cas: cas = bytearray(open(a.cas, "rb").read())
    else: raise SystemExit("give --base (a mod of these tools) or --cas (the original cas)")
    rd = next(p for p in (os.path.join(a.analysis, "romfs"), os.path.join(a.analysis, "tables", "romfs")) if os.path.isdir(p))
    def toc(t):
        if t not in tocs: tocs[t] = open(os.path.join(rd, t), "rb").read()
        return tocs[t]

    want = {h["chunk"] for _, _, h in todo}
    index = {}
    for key, rows in load_index(os.path.join(a.analysis, "index.tsv.gz")).items():
        if key[0].split("/")[0] in tocsel and any(r[2] == "chunk" and r[3] in want for r in rows): index[key] = rows

    new_chunks = {}; relocate = {}
    for res, png, h in todo:
        fmt, bpb = h["format"], FORMATS[h["format"]][1]
        img = load_png(png, fmt)
        if img.shape[1] != h["w"] or img.shape[0] != h["h"]: raise SystemExit(f"{png}: {img.shape[1]}x{img.shape[0]}, the game's is {h['w']}x{h['h']}")
        levels = [encode_level(lv, fmt) for lv in mip_chain(img, h["w"], h["h"], h["mips"])]
        data = nxtex.nx_chain(levels, h["w"], h["h"], bpb)
        if len(data) != sum(h["mip_sizes"][:h["mips"]]): raise SystemExit(f"{res}: {len(data)} bytes, the header says {sum(h['mip_sizes'][:h['mips']])}")
        locs = []
        for key, rows in index.items():
            for i, r in enumerate(rows):
                if r[2] == "chunk" and r[3] == h["chunk"]:
                    if int(r[4]) != len(data): raise SystemExit(f"{res}: the game's chunk is {r[4]} bytes, ours {len(data)}")
                    locs.append((key, i + 1, int(r[7]), int(r[8])))
        if not locs: raise SystemExit(f"{res}: its chunk {h['chunk']} is in no bundle of the index")
        stored = fbblocks.encode_stored(data)
        while len(cas) % 16: cas.append(0)
        off = len(cas); cas += stored
        new_chunks[h["chunk"]] = (off, len(stored))
        for key, i, o0, s0 in locs: relocate.setdefault(key, {})[i] = (off, len(stored), o0, s0)
        print(f"  {res.rsplit('/', 1)[-1]}: {h['w']}x{h['h']} {FORMATS[fmt][0]} {h['mips']} mips, {len(data)} bytes -> {len(locs)} bundle(s)")

    n_tab = 0
    for dp, _, fs in os.walk(rd):
        for f in fs:
            if not f.endswith(".toc") or f == "layout.toc": continue
            t = os.path.relpath(os.path.join(dp, f), rd).replace(os.sep, "/")
            if t.split("/")[0] not in tocsel: continue
            d = tocs[t] if t in tocs else open(os.path.join(dp, f), "rb").read()   # cached only when changed
            if len(d) < fbtoc.BODY + 0x40: continue
            tab = fbtoc.chunk_table(d); hit = [g for g in new_chunks if g in tab]
            if not hit: continue
            d = bytearray(d)
            for g in hit: fbtoc.set_chunk(d, tab[g], CAS_ID, *new_chunks[g]); n_tab += 1
            tocs[t] = bytes(d)
    for (t, bi), recs in sorted(relocate.items()):
        items = fbtoc.read_block(toc(t), bi)
        for i, (off, st, o0, s0) in recs.items():
            # the record must still be the game's (or one an earlier mod of these tools moved to our cas)
            if not ((items[i][1], items[i][2]) == (o0, s0) or items[i][0] == CAS_ID):
                raise SystemExit(f"{t} bundle {bi} record {i}: {items[i][1]}/{items[i][2]}, the index says {o0}/{s0}")
            items[i] = (CAS_ID, off, st, items[i][3])
        tocs[t] = fbtoc.replace_block(toc(t), bi, items)
    root = f"{a.name}/romfs/"
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as o:
        o.writestr(root + CAS, bytes(cas))
        for t, b in sorted(tocs.items()): o.writestr(root + t, b)
        for n in base.namelist() if base else []:   # the base's other files (fifamod2nx --legacy's cas) as they are
            r = n[len(broot):]
            if n.startswith(broot) and r and not n.endswith("/") and r != CAS and r not in tocs: o.writestr(root + r, base.read(n))
    print(f"{len(new_chunks)} textures, {n_tab} chunk table records, {len(relocate)} bundles; {len(tocs)} tocs -> {a.out}")


if __name__ == "__main__":
    main()
