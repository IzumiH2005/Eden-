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

  python headswap.py <analysis folder> <items.zip> <mod.fifamod> <out.zip> --pair SRC[:VAR]=DONOR [--pair ...] [--base <mod zip>] [--name ...]

  SRC: the PC player id in the .fifamod, VAR its head variation (0 by default); DONOR: the Switch player id whose head bundle (var_0)
  receives it. DONOR can be SRC itself: 239085:2=239085 puts the PC var_2 head in the player's own var_0, nothing to change in the squads.
  items.zip: Peanuts Nova's "Extract items" output with the donor's head bundle (its res and items/manifest/<toc>~<bundle>.bin).

Toc copies: a head bundle can be in a Data toc and in a Patch toc (the one the game reads). items.zip keeps one res per name, so its
data is a copy's only where that manifest's sha1 (of the stored data) is the item's. The copies with all the data this tool reads are
converted; a Patch copy that EA's patch made another head (other hair, a unique "ultra" head mesh...) gets the converted copy's items
(Patch tocs point into Data cas files, and chunks missing from a Patch toc's table are looked up in the Data toc's, as the game's own
patch does), so the PC head lands on the version it fits.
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

MORPH, BASEMESH, TEXTURE, MESHSET = 0x675FA1B1, 0xED27DBDA, 0x6BDE20BA, 0x49B156D4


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


def name_hash(s):
    """the MeshSet's name hashes (djb2, xor variant)"""
    h = 5381
    for c in s.encode(): h = ((h * 33) ^ c) & 0xFFFFFFFF
    return h


# vertex streams, PC (layout A, 8 bone influences) -> Switch (4): (usage, format, size); the Switch keeps the PC's usage 2 stream
# and puts the PC's usage 5 stream as its usage 4; 30 (color), 33 and 34 (uv) and 52 are the same.  Streams follow each other, the
# 8 byte ones of format 25 start on 8 bytes.
PC_DECL = [(1, 3, 12), (2, 23, 8), (3, 23, 8), (4, 13, 4), (5, 13, 4), (30, 13, 4), (33, 6, 4), (34, 6, 4), (52, 25, 8)]
NX_DECL = [(1, 3, 12), (2, 23, 8), (4, 13, 4), (30, 13, 4), (33, 6, 4), (34, 6, 4), (52, 25, 8)]
NX_FROM = [0, 1, 4, 5, 6, 7, 8]          # the PC stream each Switch stream takes
EXTRA = (21, 3, 12)                      # declaration B: one more stream (not in the buffer)


def _streams(vb, decl, nv):
    out, o = [], 0
    for u, f, sz in decl:
        if f == 25: o = (o + 7) & ~7
        out.append(vb[o:o + sz * nv]); o += sz * nv
    return out


def _decl(d, at, decl):
    """a declaration: 16 x {usage, format, offset, stream}, 16 x u16 strides, {count, count, 0, 0}"""
    struct.pack_into("<64B", d, at, *([0, 0, 0xFF, 0] * 16))   # unused entries as the game writes them
    for k, (u, f, sz) in enumerate(decl): struct.pack_into("<4B", d, at + 4 * k, u, f, 0, k)
    struct.pack_into("<16H", d, at + 0x40, *([sz for u, f, sz in decl] + [0] * (16 - len(decl))))
    struct.pack_into("<4B", d, at + 0x60, len(decl), len(decl), 0, 0)


def _rename(h, rel, rsz, new):
    """give the MeshSet the full name `new` (path/name, e.g. the donor's): its strings ('Mesh:<name>_lodN', '<name>') are written
    again after the header, before the relocation table, and the pointers into them moved (pointers and relocation entries count from
    0x10).  Returns (header, reloc offset)."""
    old = _fullname(h)
    if old == new: return h, rel
    if len(old) == len(new): return bytearray(bytes(h).replace(old.encode(), new.encode())), rel
    po, pn = old.rfind("/") + 1, new.rfind("/") + 1
    block, at = bytearray(), {}
    def place(s):
        if s not in at: at[s] = len(block); block.extend(s.encode() + b"\0")
        return at[s]
    moves = []
    for x in struct.unpack_from(f"<{rsz // 4}I", h, rel):
        p = x + 0x10; t = struct.unpack_from("<Q", h, p)[0] + 0x10
        if not 0x10 <= t < rel: continue
        a = t
        while a > 0 and 0x20 <= h[a - 1] < 0x7F: a -= 1
        e = h.index(b"\0", t); st = bytes(h[a:e]).decode("latin-1")
        i = st.find(old)
        if i < 0: continue
        o = t - a
        if o <= i: no = o
        elif o == i + po: no = i + pn
        elif o == i + len(old): no = i + len(new)
        else: raise ValueError(f"MeshSet: pointer inside a name at {o}")
        moves.append((p, st.replace(old, new), no))
    if not moves: raise ValueError("MeshSet: no name pointers")
    for p, st, no in moves: struct.pack_into("<Q", h, p, rel + place(st) + no - 0x10)
    _pad16(block)
    return bytearray(h[:rel]) + block + h[rel:rel + rsz], rel + len(block)


def convert_meshset(pc, meta, name=None):
    """a PC MeshSet res (layout A: LOD table at 0x30 -> 0xd0, 9 vertex streams) -> the Switch's.
    meta: its 16 byte manifest meta (reloc table offset, size, data size).  name: the full name to give it (the donor's, e.g.
    'content/character/player/.../var_0/hair_<id>_0_0_mesh'); the name hashes follow.  Returns (data, meta)."""
    rel, rsz, dsize = struct.unpack("<IIQ", meta)
    hsize = len(pc) - dsize
    if hsize != (rel + rsz + 15) & ~15: raise ValueError("MeshSet: header size")
    if struct.unpack_from("<Q", pc, 0x30)[0] != 0xD0: raise ValueError("MeshSet: not layout A (the FC 27 one)")
    h = bytearray(pc[:hsize]); data = pc[hsize:]
    full = name or _fullname(h)
    if name:
        h, rel = _rename(h, rel, rsz, name); _pad16(h)
    lods = [p for p in struct.unpack_from("<7Q", h, 0x30) if p]
    struct.pack_into("<I", h, 0x78, name_hash(full))
    if struct.unpack_from("<I", h, 0xA4)[0] == 0x784: struct.pack_into("<I", h, 0xA4, 0x785)
    out = bytearray()
    for li, L in enumerate(lods):
        nsec, = struct.unpack_from("<I", h, L + 0x18); sp, = struct.unpack_from("<Q", h, L + 0x1C)
        ib, vb = struct.unpack_from("<II", h, L + 0x68); doff, = struct.unpack_from("<I", h, L + 0x90)
        if doff == 0xFFFFFFFF: raise ValueError("MeshSet: LOD data in a chunk")
        nvs, lays = set(), set()
        for s in range(nsec):
            a = sp + 0x170 * s
            decl = [struct.unpack_from("<4B", h, a + 0x80 + 4 * k) for k in range(h[a + 0xE0])]
            uf = [(u, f) for u, f, o, st in decl]
            if uf == [(u, f) for u, f, sz in PC_DECL]: lay = (PC_DECL, NX_FROM)
            elif uf == [(u, f) for u, f, sz in NX_DECL]: lay = (NX_DECL, range(len(NX_DECL)))   # 4 influences: already the Switch's
            else: raise ValueError(f"MeshSet: vertex declaration {decl}")
            lays.add((tuple(lay[0]), tuple(lay[1])))
            nvs.add(struct.unpack_from("<I", h, a + 0x3C)[0])
            if struct.unpack_from("<H", h, a + 0x2E)[0] == 0x338: struct.pack_into("<H", h, a + 0x2E, 0x32C)
            _decl(h, a + 0x80, NX_DECL); _decl(h, a + 0xE4, NX_DECL + [EXTRA])
            if struct.unpack_from("<H", h, a + 0x15A)[0] > 4: struct.pack_into("<H", h, a + 0x15A, 4)
        if len(nvs) != 1 or len(lays) != 1: raise ValueError("MeshSet: sections with different vertex counts or layouts")
        nv = nvs.pop(); src, take = lays.pop()
        vbd = data[doff:doff + vb]                                   # each level: its vertex streams first (padded to 16),
        ibd = data[doff + ((vb + 15) & ~15):][:ib]                   # then its 16 bit indices
        if len(vbd) < sum(sz for u, f, sz in src) * nv: raise ValueError("MeshSet: vertex buffer cut short")
        ps = _streams(vbd, src, nv)
        nvb = bytearray()
        for (u, f, sz), k in zip(NX_DECL, take):
            if f == 25:
                while len(nvb) % 8: nvb.append(0)
            nvb += ps[k]
        _pad16(nvb)
        while len(out) % 16: out.append(0)
        struct.pack_into("<I", h, L + 0x6C, len(nvb)); struct.pack_into("<I", h, L + 0x90, len(out))
        struct.pack_into("<I", h, L + 0xB0, name_hash(full + f"_lod{li}"))
        out += nvb; out += ibd; _pad16(out)
    return bytes(h) + bytes(out), struct.pack("<IIQ", rel, rsz, len(out))


def mesh_shape(h):
    """per LOD, the sections' material hashes: two MeshSets of the same shape fit the same MeshSet ebx"""
    out = []
    for L in [p for p in struct.unpack_from("<7Q", h, 0x30) if p]:
        nsec, = struct.unpack_from("<I", h, L + 0x18); sp, = struct.unpack_from("<Q", h, L + 0x1C)
        out.append(tuple(struct.unpack_from("<I", h, sp + 0x170 * k + 0x154)[0] for k in range(nsec)))
    return out


def mesh_counts(h):
    """per LOD, per section: (vertices, triangles).  The bundle's ShaderBlockDepot (draw parameters) and the GPU wrap (12 bytes per
    LOD0 vertex) are the game's, made for these counts: a MeshSet of other counts must not replace it"""
    out = []
    for L in [p for p in struct.unpack_from("<7Q", h, 0x30) if p]:
        nsec, = struct.unpack_from("<I", h, L + 0x18); sp, = struct.unpack_from("<Q", h, L + 0x1C)
        out.append(tuple((struct.unpack_from("<I", h, sp + 0x170 * k + 0x3C)[0], struct.unpack_from("<I", h, sp + 0x170 * k + 0x30)[0])
                         for k in range(nsec)))
    return out


def _fullname(h):
    """the mesh's full name: the last string of the header's name block (after the 'Mesh:..._lodN' ones)"""
    m = list(re.finditer(rb"content/[ -~]+?(?=\0)", bytes(h)))
    names = [x.group().decode() for x in m if not re.search(r"_lod\d+$", x.group().decode())]
    if not names: raise ValueError("MeshSet: no name")
    return names[-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis"); ap.add_argument("items"); ap.add_argument("mod"); ap.add_argument("out")
    ap.add_argument("--pair", action="append", required=True, help="SRC[:VAR]=DONOR player ids")
    ap.add_argument("--base"); ap.add_argument("--name", default="FC27 Visages PC")
    ap.add_argument("--tocs", default="Patch,Data")
    ap.add_argument("--no-hair", dest="hair", action="store_false", help="keep the donor's hair (mesh and textures)")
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
        src, svar = (src.split(":") + ["0"])[:2]
        # the PC head (in <bucket>/<id>/ or <bucket>/<name>_<id>/)
        pcres = {e["name"].lower(): e for e in mod.res if re.search(rf"[/_]{src}/var_{svar}/", e["name"])}
        if not pcres: raise SystemExit(f"{src}: no var_{svar} head in {a.mod}")
        def pcname(base_name): return base_name.replace(f"{donor}_0_0", f"{src}_0_{svar}", 1)
        def pc(suffix):
            hits = [e for n, e in pcres.items() if n.endswith(suffix)]
            if len(hits) != 1: raise SystemExit(f"{src}: {len(hits)} res end with {suffix}")
            return hits[0]
        # the donor's head bundles (one per toc copy)
        key = f"/headmorphblend_{donor}_0_0"
        bundles = sorted({(r[0], int(r[1])) for r in rows if r[2] == "res" and r[3].lower().endswith(key)})
        bundles = [b for b in bundles if b[0].split("/")[0] in tocsel]
        if not bundles: raise SystemExit(f"{donor}: its head bundle is not in items.zip")
        def manifest(t, bi):
            items = fbtoc.read_block(toc(t), bi)
            if items[0][0] == CAS_ID:   # already rewritten by an earlier mod of these tools
                return items, Manifest(bytes(cas[items[0][1]:items[0][1] + items[0][2]]))
            mk = f"items/manifest/{t.replace('/', '~')}~{bi}.bin"
            if mk not in names: raise SystemExit(f"items.zip has no manifest for {t} {bi}")
            return items, Manifest(z.read(mk))
        reads = re.compile(rf"face_{donor}_0_0_(color|normal|specmask)|(hair|haircap)_{donor}_0_0_mesh|hair_{donor}_0_0_(color|coeff)")
        def complete(t, bi):
            """items.zip has this copy's data for every res the conversion reads or checks"""
            for r in manifest(t, bi)[1].res:
                n = r["name"].lower()
                if r["type"] in (MORPH, BASEMESH) or reads.fullmatch(n.rsplit("/", 1)[-1]):
                    if n not in res_item or hashlib.sha1(z.read(res_item[n])).digest() != r["sha1"]: return False
            return True
        whole = [b for b in bundles if complete(*b)]
        if not whole: raise SystemExit(f"{donor}: items.zip has no copy of its head bundle whole ({bundles})")
        others = [b for b in bundles if b not in whole]
        new_res = {}    # donor res name -> (data, meta)
        new_chunk = {}  # donor chunk GUID -> data
        report = []; hair_ok, hair_tex, done_tex = set(), [], set()
        for t, bi in whole:
            items, man = manifest(t, bi); ne, nr = len(man.ebx), len(man.res)
            for i, r in enumerate(man.res):
                n = r["name"].lower()
                if n in new_res: continue
                base_name = n.rsplit("/", 1)[-1]
                game = fbblocks.decode(z.read(res_item[n]))[0] if n in res_item else None
                if r["type"] == MESHSET and re.fullmatch(rf"(hair|haircap)_{donor}_0_0_mesh", base_name) and a.hair:
                    if game is None: raise SystemExit(f"{n}: not in items.zip")
                    try: e = pc(pcname(base_name))
                    except SystemExit: report.append(f"{base_name}: no PC mesh, the donor's stays"); continue
                    if mesh_shape(mod.data(e)) != mesh_shape(game):
                        report.append(f"{base_name}: LODs or materials differ from the donor's, the donor's stays"); continue
                    d, meta = convert_meshset(mod.data(e), bytes.fromhex(e["meta"]), name=_fullname(game))
                    if mesh_counts(d) != mesh_counts(game):
                        # Dec 2026: 31 heads shipped like this hung the match's loading (wrap and draw parameters made for the
                        # donor's counts); hairswap.py fits another hair into the donor's counts instead
                        report.append(f"{base_name}: vertex/triangle counts differ from the donor's, the donor's stays"); continue
                    new_res[n] = (d, meta); hair_ok.add(base_name.split("_")[0])
                    report.append(f"{base_name}: {r['size']} -> {len(d)} bytes")
                    continue
                if r["type"] == TEXTURE and re.fullmatch(rf"hair_{donor}_0_0_(color|coeff)", base_name) and a.hair:
                    hair_tex.append((n, r, base_name, game)); continue
                if r["type"] == TEXTURE and re.fullmatch(rf"face_{donor}_0_0_(color|normal|specmask)", base_name):
                    if game is None: raise SystemExit(f"{n}: not in items.zip")
                    nx = tex_header(game); e = pc(pcname(base_name)); ph = tex_header(mod.data(e))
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
                    d, rel, rsz = convert_morph(mod.data(pc(pcname(base_name))), ident)
                    if d[8:12] != game[8:12]: raise SystemExit(f"{n}: morph kind differs")
                    new_res[n] = (d, struct.pack("<II", rel, rsz) + res_hash(d))
                    report.append(f"{base_name}: {r['size']} -> {len(d)} bytes")
            # hair textures go with the PC hair mesh only
            for n, r, base_name, game in hair_tex:
                if "hair" not in hair_ok or n in done_tex: continue
                done_tex.add(n)
                if game is None: raise SystemExit(f"{n}: not in items.zip")
                nx = tex_header(game)
                try: e = pc(pcname(base_name))
                except SystemExit: report.append(f"{base_name}: no PC texture"); continue
                ph = tex_header(mod.data(e))
                new_chunk[nx["chunk"]] = convert_texture(ph, mod.data(mod.chunk_by_id[ph["chunk"]]), nx)
                report.append(f"{base_name}: texture {nx['w']}x{nx['h']}")
            hair_tex.clear()
            # sanity: the hash rule on the game's own res
            for r in man.res:
                n = r["name"].lower()
                if r["type"] in (MORPH, BASEMESH) and n in res_item:
                    g = fbblocks.decode(z.read(res_item[n]))[0]
                    if res_hash(g) != r["meta"][8:]: raise SystemExit(f"{n}: the meta hash rule does not hold")
        written = {}
        for t, bi in whole:
            items, man = manifest(t, bi); ne, nr = len(man.ebx), len(man.res)
            for i, r in enumerate(man.res):
                n = r["name"].lower()
                if n not in new_res: continue
                d, meta = new_res[n]
                r["size"] = len(d); r["meta"] = meta   # the sha1 stays the game's, as for the textures' chunks
                off, st = put(fbblocks.encode_stored(d)); items[1 + ne + i] = (CAS_ID, off, st, items[1 + ne + i][3])
            for j, c in enumerate(man.chunks):
                if c["id"] in new_chunk:
                    if c["id"] not in chunk_new: chunk_new[c["id"]] = put(fbblocks.encode_stored(new_chunk[c["id"]]))
                    off, st = chunk_new[c["id"]]; k = 1 + ne + nr + j; items[k] = (CAS_ID, off, st, items[k][3])
            mo, ms = put(man.build()); items[0] = (CAS_ID, mo, ms, items[0][3])
            tocs[t] = fbtoc.replace_block(toc(t), bi, items); written[(t, bi)] = items
        for t, bi in others:
            if t.startswith("Data/") and any(w[0].startswith("Patch/") for w in whole):
                report.append(f"{t} {bi}: another version of the head, left as it is (the game reads the Patch copy)"); continue
            st, sbi = whole[0]; nres = len(manifest(t, bi)[1].res)
            tocs[t] = fbtoc.replace_block(toc(t), bi, written[(st, sbi)])
            report.append(f"{t} {bi}: EA's patch made another head ({nres} res); it now gets the items of {st} {sbi}, with the PC head")
        print(f"{src} var_{svar} -> {donor} ({', '.join(f'{t} {bi}' for t, bi in bundles)})")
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
