#!/usr/bin/env python3
"""headswap: a PC FC 27 head (FIFA Editor Tool .fifamod) into a Switch player's head bundle (the "donor"), for Peanuts Native (Mods)
or Eden (LayeredFS).

The donor's bundle keeps all its EBX (the asset declarations and their wiring: preset -> morphs, mesh variation db...) and its hair;
only the data of these res and chunks changes:
  face_<d>_0_0_{color,normal,specmask}   the PC face textures, rebuilt for the Switch (fifamod2nx.convert_texture) in the donor's chunks
  <guid>_basemesh_lod0_subset{0,1,2}     the PC gpudeformbasemeshasset/1 (lod1) subsets: the Switch's only level is the PC's second one,
                                         byte for byte the same format
  headmorphblend / headmorphblenduv0     the PC morphs (res 675fa1b1) without their first level (convert_morph)
The bundle's manifest gets the new sizes and res metas ({reloc table offset, its size, MurmurHash3 x64-128 h1 of the res data}); the new
data, the manifest and the textures' chunks go at the end of facepack2nx.CAS, the .toc records (the bundle's items and the superbundles'
chunk tables) point there. Built over a mod zip of these tools (--base), so one mod holds everything.

  python headswap.py <analysis folder> <items.zip> <mod.fifamod> <out.zip> --pair SRC=DONOR [--pair ...] [--base <mod zip>] [--name ...]

  SRC: the PC player id in the .fifamod (its var_0 head); DONOR: the Switch player id whose head bundle receives it.
  items.zip: Peanuts Nova's "Extract items" output with the donor's head bundle (its res and items/manifest/<toc>~<bundle>.bin).
"""
import argparse, hashlib, os, re, struct, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks, fbtoc, fetm
from fbmanifest import Manifest
from facepack2nx import CAS, CAS_ID, tex_header
from fifamod2nx import convert_texture

try:
    import mmh3
except ImportError:
    raise SystemExit("pip install mmh3")

MORPH, BASEMESH, TEXTURE = 0x675FA1B1, 0xED27DBDA, 0x6BDE20BA


def res_hash(data):
    """the last 8 bytes of a morph's or base mesh's manifest meta"""
    return struct.pack("<Q", mmh3.hash64(bytes(data), signed=False)[0])


def _pad16(b):
    while len(b) % 16: b.append(0)


def convert_morph(pc, ident):
    """a PC morph res (4 levels) -> the Switch's (3: the PC's last three), ident: the u32 at 0xe0 (the donor's)"""
    v, nl, flags, one = struct.unpack_from("<4I", pc, 0)
    if v != 2 or nl != 4: raise ValueError(f"morph version {v}, {nl} levels")
    offs = struct.unpack_from("<12Q", pc, 0x10)
    arr = [list(struct.unpack_from("<4I", pc, 0x70 + 16 * k)) for k in range(8)]
    nverts, nfl, nsg, nrg = arr[0], arr[1], arr[2], arr[3]
    singles = struct.unpack_from(f"<{sum(nsg)}I", pc, offs[8])
    ranges = struct.unpack_from(f"<{2 * sum(nrg)}I", pc, offs[9])
    floats = pc[offs[10]:offs[10] + 4 * sum(nfl)]
    if len(floats) != 4 * sum(nfl): raise ValueError("morph data cut short")
    # drop level 0
    singles = singles[nsg[0]:]; ranges = ranges[2 * nrg[0]:]; floats = floats[4 * nfl[0]:]
    sh = lambda a: a[1:] + [0]
    nverts, nfl, nsg, nrg = sh(nverts), sh(nfl), sh(nsg), sh(nrg)
    cum = lambda a: [0, a[0], a[0] + a[1], 0]
    out = bytearray(0xF0)
    struct.pack_into("<4I", out, 0, 2, 3, flags, one)
    arrays = [nverts, nfl, nsg, nrg, cum(nfl), cum(nsg), cum(nrg), [ident, 0, 0, 0]]
    for k, a in enumerate(arrays): struct.pack_into("<4I", out, 0x70 + 16 * k, *a)
    p_sg = len(out); out += struct.pack(f"<{len(singles)}I", *singles); _pad16(out)
    p_rg = len(out); out += struct.pack(f"<{len(ranges)}I", *ranges); _pad16(out)
    p_dt = len(out); out += floats; _pad16(out)
    struct.pack_into("<12Q", out, 0x10, *[0x70 + 16 * k for k in range(8)], p_sg, p_rg, p_dt, 0)
    reloc = len(out)
    out += struct.pack("<11I", *range(0x10, 0x68, 8))
    return bytes(out), reloc, 0x2C


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis"); ap.add_argument("items"); ap.add_argument("mod"); ap.add_argument("out")
    ap.add_argument("--pair", action="append", required=True, help="SRC=DONOR player ids")
    ap.add_argument("--base"); ap.add_argument("--name", default="FC27 Visages PC")
    ap.add_argument("--tocs", default="Patch,Data")
    a = ap.parse_args()
    tocsel = a.tocs.split(",")
    mod = fetm.Mod(a.mod)
    z = zipfile.ZipFile(a.items); names = set(z.namelist())
    res_item = {}
    for n in names:
        m = re.match(r"items/res/(.+)\.blocks$", n)
        if m: res_item[m.group(1).replace("~", "/").lower()] = n
    rows = [l.split("\t") for l in z.read("items.tsv").decode().splitlines()]

    base = zipfile.ZipFile(a.base) if a.base else None
    tocs = {}
    if base:
        root = next(n.split("/romfs/")[0] + "/romfs/" for n in base.namelist() if "/romfs/" in n)
        cas = bytearray(base.read(root + CAS))
        for n in base.namelist():
            if n.endswith(".toc"): tocs[n[len(root):]] = base.read(n)
    elif "files/" + CAS in names: cas = bytearray(z.read("files/" + CAS))
    else: raise SystemExit(f"items.zip has no files/{CAS}")
    rd = next(p for p in (os.path.join(a.analysis, "romfs"), os.path.join(a.analysis, "tables", "romfs")) if os.path.isdir(p))
    def toc(t):
        if t not in tocs: tocs[t] = open(os.path.join(rd, t), "rb").read()
        return tocs[t]
    def put(data):
        while len(cas) % 16: cas.append(0)
        off = len(cas); cas.extend(data); return off, len(data)

    chunk_new = {}   # GUID -> (cas offset, stored)
    for pair in a.pair:
        src, donor = pair.split("=")
        # the PC head
        pcres = {e["name"].lower(): e for e in mod.res if re.search(rf"/{src}/var_0/", e["name"])}
        if not pcres: raise SystemExit(f"{src}: no var_0 head in {a.mod}")
        def pc(suffix):
            hits = [e for n, e in pcres.items() if n.endswith(suffix)]
            if len(hits) != 1: raise SystemExit(f"{src}: {len(hits)} res end with {suffix}")
            return hits[0]
        # the donor's head bundles (one per toc copy)
        key = f"/headmorphblend_{donor}_0_0"
        bundles = sorted({(r[0], int(r[1])) for r in rows if r[2] == "res" and r[3].lower().endswith(key)})
        bundles = [b for b in bundles if b[0].split("/")[0] in tocsel]
        if not bundles: raise SystemExit(f"{donor}: its head bundle is not in items.zip")
        new_res = {}    # donor res name -> (data, meta)
        new_chunk = {}  # donor chunk GUID -> data
        report = []
        for t, bi in bundles:
            items = fbtoc.read_block(toc(t), bi)
            if items[0][0] == CAS_ID:   # already rewritten by an earlier mod of these tools
                raw = bytes(cas[items[0][1]:items[0][1] + items[0][2]])
            else:
                mk = f"items/manifest/{t.replace('/', '~')}~{bi}.bin"
                if mk not in names: raise SystemExit(f"items.zip has no manifest for {t} {bi}")
                raw = z.read(mk)
            man = Manifest(raw); ne, nr = len(man.ebx), len(man.res)
            for i, r in enumerate(man.res):
                n = r["name"].lower()
                if n in new_res: continue
                base_name = n.rsplit("/", 1)[-1]
                game = fbblocks.decode(z.read(res_item[n]))[0] if n in res_item else None
                if r["type"] == TEXTURE and re.fullmatch(rf"face_{donor}_0_0_(color|normal|specmask)", base_name):
                    if game is None: raise SystemExit(f"{n}: not in items.zip")
                    nx = tex_header(game); e = pc(base_name.replace(donor, src, 1)); ph = tex_header(mod.data(e))
                    new_chunk[nx["chunk"]] = convert_texture(ph, mod.data(mod.chunk_by_id[ph["chunk"]]), nx)
                    report.append(f"{base_name}: texture {nx['w']}x{nx['h']}")
                elif r["type"] == BASEMESH:
                    k = re.search(r"_basemesh_lod0_subset(\d+)$", n)
                    if not k: raise SystemExit(f"{n}: unexpected base mesh name")
                    d = mod.data(pc(f"_basemesh_lod1_subset{k.group(1)}"))
                    if d[:4] != (game or d)[:4]: report.append(f"{base_name}: header differs from the game's")
                    rel, rsz = struct.unpack_from("<II", r["meta"], 0)
                    pm = bytes.fromhex(pc(f"_basemesh_lod1_subset{k.group(1)}")["meta"])
                    new_res[n] = (d, pm[:8] + res_hash(d))
                    report.append(f"{base_name}: {r['size']} -> {len(d)} bytes")
                elif r["type"] == MORPH and re.fullmatch(rf"headmorphblend(uv0)?_{donor}_0_0", base_name):
                    if game is None: raise SystemExit(f"{n}: not in items.zip")
                    if game[:4] != b"\2\0\0\0": raise SystemExit(f"{n}: morph version")
                    ident, = struct.unpack_from("<I", game, 0xE0)
                    d, rel, rsz = convert_morph(mod.data(pc(base_name.replace(donor, src, 1))), ident)
                    if d[8:12] != game[8:12]: raise SystemExit(f"{n}: morph kind differs")
                    new_res[n] = (d, struct.pack("<II", rel, rsz) + res_hash(d))
                    report.append(f"{base_name}: {r['size']} -> {len(d)} bytes")
            # sanity: the hash rule on the game's own res
            for r in man.res:
                n = r["name"].lower()
                if r["type"] in (MORPH, BASEMESH) and n in res_item:
                    g = fbblocks.decode(z.read(res_item[n]))[0]
                    if res_hash(g) != r["meta"][8:]: raise SystemExit(f"{n}: the meta hash rule does not hold")
        for t, bi in bundles:
            items = fbtoc.read_block(toc(t), bi)
            if items[0][0] == CAS_ID: raw = bytes(cas[items[0][1]:items[0][1] + items[0][2]])
            else: raw = z.read(f"items/manifest/{t.replace('/', '~')}~{bi}.bin")
            man = Manifest(raw); ne, nr = len(man.ebx), len(man.res)
            for i, r in enumerate(man.res):
                n = r["name"].lower()
                if n not in new_res: continue
                d, meta = new_res[n]
                if n in res_item and hashlib.sha1(fbblocks.decode(z.read(res_item[n]))[0]).digest() == r["sha1"]:
                    r["sha1"] = hashlib.sha1(d).digest()   # only where the game's sha1 is the data's
                r["size"] = len(d); r["meta"] = meta
                off, st = put(fbblocks.encode_stored(d)); items[1 + ne + i] = (CAS_ID, off, st, items[1 + ne + i][3])
            for j, c in enumerate(man.chunks):
                if c["id"] in new_chunk:
                    if c["id"] not in chunk_new: chunk_new[c["id"]] = put(fbblocks.encode_stored(new_chunk[c["id"]]))
                    off, st = chunk_new[c["id"]]; k = 1 + ne + nr + j; items[k] = (CAS_ID, off, st, items[k][3])
            mo, ms = put(man.build()); items[0] = (CAS_ID, mo, ms, items[0][3])
            tocs[t] = fbtoc.replace_block(toc(t), bi, items)
        print(f"{src} -> {donor} ({', '.join(f'{t} {bi}' for t, bi in bundles)})")
        for l in report: print("  " + l)
    # the superbundles' own chunk tables
    for dp, _, fs in os.walk(rd):
        for f in fs:
            if not f.endswith(".toc") or f == "layout.toc": continue
            t = os.path.relpath(os.path.join(dp, f), rd).replace(os.sep, "/")
            if t.split("/")[0] not in tocsel: continue
            d = tocs.get(t) or open(os.path.join(dp, f), "rb").read()
            if len(d) < fbtoc.BODY + 0x40: continue
            tab = fbtoc.chunk_table(d); hit = [g for g in chunk_new if g in tab]
            if not hit: continue
            d = bytearray(d)
            for g in hit: fbtoc.set_chunk(d, tab[g], CAS_ID, *chunk_new[g])
            tocs[t] = bytes(d); print(f"  {t}: {len(hit)} chunks")
    root = f"{a.name}/romfs/"
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as o:
        o.writestr(root + CAS, bytes(cas))
        for t, b in sorted(tocs.items()): o.writestr(root + t, b)
    print(a.out, len(cas), "bytes of cas")


if __name__ == "__main__":
    main()
