#!/usr/bin/env python3
"""fifamod2nx: PC FC 27 mods (FIFA Editor Tool .fifamod) -> one Switch RomFS mod for Peanuts Native (Mods) or Eden (LayeredFS).

What a mod changes in assets the Switch game has too, under the same name:
  textures (res Texture): the chunk rebuilt in the Switch's layout (facepack2nx's way: the PC mips from the Switch's size down, swizzled
      for the Tegra X1), so its size, format and header stay the game's; skipped when the formats differ or the PC one is smaller
  ebx: only value edits. The PC asset is kept when its structure is the Switch one (partition, types and their signatures, imports,
      instances, resource-reference offsets), with the Switch's resource ids put back (a PC RID names nothing on the Switch); the
      bundle's manifest gets the new size when it changes. A texture's EBX stays the Switch's (it describes the Switch res/chunk).
New data goes at the end of the small cas file the game always mounts (facepack2nx.CAS); the bundles of the superbundle .tocs and their
own chunk tables point there. Not converted (reported): other res types (meshes, sounds...), assets the Switch game does not have, new
bundles, legacy files (chunkfiles: xml, .big) other than those --legacy picks.

  python fifamod2nx.py <analysis folder> <items.zip> <out.zip> <mod.fifamod>... [--base <a mod zip>] [--name "Mod name"] [--no-ebx]
  python fifamod2nx.py --kit <kit.zip> --cas <items.zip> <out.zip> <mod.fifamod>...    (no new extraction: a kit has the ebx, the
                   light res, every manifest and the tocs; heavy res such as meshes are not in a kit)

  analysis folder: Peanuts Nova's "Analyse for modding" output unpacked (index.tsv.gz, tables/romfs/<the tocs>)
  items.zip:       Peanuts Nova's "Extract items" output for these assets (and files/<facepack2nx.CAS>)
  --base:          a mod zip made by these tools (facepack2nx, this) to build on: its cas and tocs are the starting point, so one mod
                   holds both (two mods shipping the same cas and tocs would hide each other)
  --set EBX@OFF=VAL[,OFF=VAL...]: write float32 values in the game's own ebx (payload offsets), no PC mod needed; e.g. the crowd's
                   level-of-detail distances in content/common/configs/lodgroups/crowd_default_lodgrp (MeshLodGroup: LOD1..5 at
                   0x4c, 0x38, 0x44, 0x3c, 0x5c, cull distance 0x6c, crowd LOD cross-fade 0x48)
  --legacy REGEX:  (with --kit) the mod's legacy files (chunkfiles) whose name matches, e.g. 'data/avatar/' (the edit screens' JSON): each
                   one that has a chunk of its own in a collector manifest the kit holds (legacy/chunk/<guid>.bin) is written as that
                   chunk, and the manifest's entry gets the new sizes; files sharing a chunk with others are reported, not converted.
                   These chunks go in another cas (--legacy-cas): the game reads the collectors at boot, when only installpackage_00's
                   cas files are mounted (not the commentary chunk of CAS, nor its language chunks: its cas lookup then finds nothing,
                   a crash). By default a new Patch/.../installpackage_00/cas_03.cas, added to Patch/layout.toc's cas list
"""
import argparse, io, os, re, struct, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks, fbtoc, fetm, nxtex, bcresize, fbebx, ebxarrays
from facepack2nx import CAS, CAS_ID, tex_header, load_index

TEXTURE = "6bde20ba"


class Skip(Exception): pass


def bytes_per_block(h):
    blocks = nxtex._ceil(h["w"], 4) * nxtex._ceil(h["h"], 4)
    return h["mip_sizes"][0] // blocks if blocks else 0


def convert_texture(pch, pcd, nx):
    """a PC texture's chunk (pch its header, pcd its data) -> the chunk for the Switch header nx"""
    if pch["format"] != nx["format"]: raise Skip(f"format PC {pch['format']:#x}, Switch {nx['format']:#x}")
    bpb = bytes_per_block(pch)
    if bpb not in (8, 16): raise Skip(f"{bpb} bytes per block")
    if pch["h"] * nx["w"] != nx["h"] * pch["w"]:   # another shape (hair): each level stretched to the Switch's
        try: return bcresize.convert(pch, pcd, nx, bpb)
        except bcresize.Skip as e: raise Skip(str(e))
    if pch["w"] < nx["w"] or pch["w"] % nx["w"]:
        raise Skip(f"PC {pch['w']}x{pch['h']}, Switch {nx['w']}x{nx['h']}")
    k = (pch["w"] // nx["w"]).bit_length() - 1
    if k + nx["mips"] > pch["mips"]: raise Skip(f"PC {pch['mips']} mips, {k + nx['mips']} needed")
    levels = nxtex.linear_levels(pcd, pch["w"], pch["h"], bpb, pch["mips"])[k:k + nx["mips"]]
    return nxtex.nx_chain(levels, nx["w"], nx["h"], bpb)


def convert_ebx(pc, sw):
    """the PC EBX for the Switch, or Skip: same structure required, the Switch's RIDs kept"""
    try: a, b = fbebx.Ebx(pc), fbebx.Ebx(sw)
    except (ValueError, struct.error, IndexError): raise Skip("EBX illisible")
    if a.partition != b.partition: raise Skip("autre partition (asset remplacé)")
    if a.types != b.types or a.sigs != b.sigs: raise Skip("types différents (version PC)")
    if a.imports != b.imports: raise Skip("imports différents")
    ra, rb = a.rids(), b.rids()
    if a.n_exported != b.n_exported or len(a.instances) != len(b.instances):
        # instances added or removed (cameras a mod adds): the PC asset whole is fine when nothing in it names a resource
        if ra or rb: raise Skip("instances différentes")
        # other partitions import this one's instances by GUID: one the Switch has and the PC lacks leaves a dangling
        # reference, and the match never finishes loading
        lost = set(b.guids()) - set(a.guids())
        if lost: raise Skip(f"instances différentes ({len(lost)} instance(s) du Switch absente(s) sur PC)")
        return bytes(a.raw)
    if [o for o, _ in ra] != [o for o, _ in rb]: raise Skip("références de ressources différentes")
    # same instances but arrays of another length: the Switch keeps its own settings there (the PC pitch grass has 2
    # entries where the Switch has 3), and a match using the PC file never finishes loading
    if a.boxed_off - a.array_off != b.boxed_off - b.array_off or len(a.raw) != len(sw):
        raise Skip("tableaux de taille différente (réglages propres au Switch)")
    for (o, _), (_, rid) in zip(ra, rb): a.set_rid(o, rid)
    out = bytes(a.raw)
    if out == bytes(sw): raise Skip("aucun changement une fois les RID du Switch remis")
    return out


def manifest_set_size(raw, kind, i, size):
    """a bundle manifest (as stored: u32 BE length, then the body) with the size of its i-th ebx or res changed"""
    b = bytearray(raw); h = 4
    magic, total, ne, nr = struct.unpack_from("<4I", b, h)
    if magic != 0x9D798ED6: raise ValueError("not a bundle manifest")
    p = h + 32 + 20 * total + 8 * (i if kind == "ebx" else ne + i) + 4
    struct.pack_into("<I", b, p, size)
    return bytes(b)


class ItemsSource:
    """the analysis folder (index.tsv.gz, tables/romfs) and an items.zip (Extract items)"""
    def __init__(self, analysis, items, wanted):
        import gzip
        self.analysis = analysis; self.in_game = set()
        with gzip.open(os.path.join(analysis, "index.tsv.gz"), "rt") as f:
            for l in f:
                p = l.split("\t", 4)
                if (p[2], p[3].lower()) in wanted: self.in_game.add((p[2], p[3].lower()))
        self.z = zipfile.ZipFile(items); self.names = set(self.z.namelist())
        self.item_key = {}
        for n in self.names:
            m = re.match(r"items/(ebx|res|chunk)/(.+)\.blocks$", n)
            if m: self.item_key[(m.group(1), m.group(2).replace("~", "/").lower())] = n
        self.where, self.rtype, self.chunk_len = {}, {}, {}
        for r in (l.split("\t") for l in self.z.read("items.tsv").decode().splitlines()):
            self.where.setdefault((r[2], r[3].lower()), set()).add((r[0], int(r[1])))
            if r[2] == "res": self.rtype[r[3].lower()] = r[5]
            elif r[2] == "chunk": self.chunk_len[r[3].lower()] = int(r[4])
        self.rd = next(p for p in (os.path.join(analysis, "romfs"), os.path.join(analysis, "tables", "romfs")) if os.path.isdir(p))

    def game_item(self, kind, name):
        k = self.item_key.get((kind, name.lower()))
        return fbblocks.decode(self.z.read(k))[0] if k else None

    def index(self, want): return load_index(os.path.join(self.analysis, "index.tsv.gz"), want)

    def manifest(self, t, bi):
        mk = f"items/manifest/{t.replace('/', '~')}~{bi}.bin"
        return self.z.read(mk) if mk in self.names else None

    def cas(self):
        if "files/" + CAS not in self.names: raise SystemExit(f"items.zip has no files/{CAS}")
        return self.z.read("files/" + CAS)

    def toc(self, t): return open(os.path.join(self.rd, t), "rb").read()

    def toc_names(self):
        for dp, _, fs in os.walk(self.rd):
            for f in fs:
                if f.endswith(".toc") and f != "layout.toc": yield os.path.relpath(os.path.join(dp, f), self.rd).replace(os.sep, "/")


def collectors(kit):
    """the collector manifests a kit holds (legacy/chunk/<guid>.bin, decoded), by legacy file hash: [(manifest GUID, entry offset,
    chunk GUID, files in that chunk)]. Layout (u32 words): 1 = 80, 3/4 = entry count/offset (0x60), 12 = the chunk GUIDs' offset;
    an entry is the file's u64 hash, then stored start, stored end, offset in the decoded chunk, size, chunk index"""
    found, mans = {}, {}
    for n in kit.z.namelist():
        mm = re.fullmatch(r"legacy/chunk/([0-9a-f]{32})\.bin", n)
        if not mm: continue
        d = kit.z.read(n)
        if len(d) < 0x60: continue
        w = struct.unpack_from("<13I", d)
        if w[1] != 80 or w[4] != 0x60 or w[4] + 28 * w[3] > len(d): continue
        mans[mm[1]] = d; ents = []
        for i in range(w[3]):
            o = 0x60 + 28 * i; ents.append((d[o:o + 8].hex(), o, struct.unpack_from("<I", d, o + 24)[0]))
        share = {}
        for _, _, ci in ents: share[ci] = share.get(ci, 0) + 1
        for h, o, ci in ents:
            found.setdefault(h, []).append((mm[1], o, d[w[12] + 16 * ci:w[12] + 16 * ci + 16].hex(), share[ci]))
    return found, mans


class KitSource:
    """a Peanuts Nova modding kit (fbkit.Kit): its index, spans (ebx, light res, manifests) and tables.zip; the original cas
    (a kit has no .cas) from --cas"""
    def __init__(self, path, wanted, cas_from):
        import fbkit
        self.kit = fbkit.Kit(path); self.cas_from = cas_from
        self.in_game, self.rows, self.rtype, self.where, self.chunk_len = set(), {}, {}, {}, {}
        for r in self.kit.index():
            if r["kind"] == "chunk":   # every chunk: which texture chunk the game's res names is known later
                g = r["name"].lower(); self.chunk_len[g] = int(r["size"])
                self.where.setdefault(("chunk", g), set()).add((r["toc"], int(r["bundle"])))
                continue
            k = (r["kind"], r["name"].lower())
            if k not in wanted: continue
            self.in_game.add(k); self.rows.setdefault(k, []).append(r)
            self.where.setdefault(k, set()).add((r["toc"], int(r["bundle"])))
            if r["kind"] == "res": self.rtype[k[1]] = r["type"]
        self.tables = zipfile.ZipFile(io.BytesIO(self.kit.z.read("tables.zip")))

    @staticmethod
    def crowd_placements(kit):
        """the stadiums' crowd placement ebx (agent positions and per-agent channels; first type 1407020d...)"""
        found = set()
        for r in kit.index():
            n = (r["name"] or "").lower()
            if r["kind"] != "ebx" or n in found or not re.search(r"/stadiums/.*crowd", n): continue
            try: d = kit.data(r)
            except ValueError: d = None
            if not d or d[8:12] != b"EBX\0": continue
            try: e = fbebx.Ebx(d)
            except Exception: continue
            if e.types and e.types[0][:4] == CROWD_TYPE: found.add(n)
        return found

    def game_item(self, kind, name):
        """the game's asset, the Patch copy first (the one the game reads)"""
        for r in sorted(self.rows.get((kind, name.lower()), []), key=lambda r: not r["toc"].startswith("Patch")):
            try: d = self.kit.data(r)
            except ValueError: d = None
            if d is not None: return d
        return None

    def index(self, want): return load_index(self.kit.z.open("index.tsv.gz"), want)

    def manifest(self, t, bi): return self.kit.manifest(t, bi)

    def cas(self):
        if not self.cas_from: raise SystemExit(f"--kit needs --cas (an items.zip with files/{CAS}, or the file) or --base")
        if zipfile.is_zipfile(self.cas_from):
            with zipfile.ZipFile(self.cas_from) as z:
                try: return z.read("files/" + CAS)
                except KeyError: raise SystemExit(f"{self.cas_from} has no files/{CAS}")
        return open(self.cas_from, "rb").read()

    def toc(self, t): return self.tables.read("romfs/" + t)

    def toc_names(self):
        for n in self.tables.namelist():
            if n.startswith("romfs/") and n.endswith(".toc") and not n.endswith("/layout.toc"): yield n[len("romfs/"):]


CROWD_TYPE = bytes.fromhex("1407020d")
LEGACY_CAS = "Patch/NX/superbundlelayout/installpackage_00/cas_03.cas"   # a new cas of the boot install chunk (Patch has cas_01, cas_02)


def _leb_enc(v):
    out = bytearray()
    while True:
        b = v & 0x7F; v >>= 7
        if v: out.append(b | 0x80)
        else: out.append(b); return bytes(out)


def layout_cas_files(d, add=None):
    """the cas files a layout.toc registers (layeredInstallChunkFiles: {u16 cas number, u32 install chunk persistentIndex, u16 1 =
    Patch}), the ones the game mounts with their install chunk; with add=(number, persistentIndex, patch): the toc with it added
    (the DbObject's enclosing lengths fixed)"""
    import fbnx
    stack = []
    def walk(p):
        t = d[p]; q = p + 1; name = None
        if not t & 0x80:
            e = d.index(b"\0", q); name = d[q:e].decode(errors="replace"); q = e + 1
        k = t & 0x1F
        if k in (1, 2):
            n, q2 = fbnx._leb(d, q); end = q2 + n; stack.append((q, q2 - q, n))
            while q2 < end and d[q2]:
                r, q2 = walk(q2)
                if r: return r, q2
            stack.pop(); return None, end
        if k == 19 and name == "layeredInstallChunkFiles":
            n, q2 = fbnx._leb(d, q); return (q, q2 - q, n), q2 + n
        return None, fbnx.dbobject(d, p)[1]
    f, _ = walk(fbnx.TOC_BODY)
    if f is None: raise SystemExit("layout.toc: no layeredInstallChunkFiles")
    lp, ll, n = f; body = bytes(d[lp + ll:lp + ll + n])
    files = [struct.unpack_from("<HIH", body, i) for i in range(0, n, 8)]
    if add is None: return files
    if add in files: return bytes(d)
    # the game finds a chunk's files by binary search (equal_range on u64 = number | pi << 16 | layer << 48, main 0x9a4d8d0): the
    # list stays sorted, an entry out of place is never found (its cas missing from the mounted files: the boot crash again)
    ents = [body[i:i + 8] for i in range(0, n, 8)]
    if ents != sorted(ents, key=lambda e: struct.unpack("<Q", e)[0]): raise SystemExit("layout.toc: the cas list is not sorted as expected")
    ents.append(struct.pack("<HIH", *add)); ents.sort(key=lambda e: struct.unpack("<Q", e)[0])
    out = bytearray(d); new = b"".join(ents)
    rep = _leb_enc(len(new)) + new; out[lp:lp + ll + n] = rep; delta = len(rep) - (ll + n)
    for ap, al, an in reversed(stack):   # inner first: an outer length sits before, untouched by the inner splices
        enc = _leb_enc(an + delta); out[ap:ap + al] = enc; delta += len(enc) - al
    return bytes(out)


def cas_id_of(path, layout):
    """the cas id of a RomFS cas path, its install chunk's persistentIndex from layout.toc"""
    import fbnx
    m = re.fullmatch(r"(Data|Patch)/NX/(superbundlelayout/.+)/cas_(\d+)\.cas", path)
    if not m: raise SystemExit(f"{path}: not a cas path")
    (_, lay), _ = fbnx.dbobject(layout, fbnx.TOC_BODY)
    pi = {c["name"]: c["persistentIndex"] for c in lay["installManifest"]["installChunks"]}.get(m[2])
    if pi is None: raise SystemExit(f"{path}: {m[2]} is no install chunk of layout.toc")
    return fbtoc.cas_id(m[1] == "Patch", pi, int(m[3]))


def crowd_edit(sw, how):
    """a crowd placement ebx with no agent ("empty": its arrays cut to 0, smaller) or its agents 10 km under the pitch
    ("sink": same size)"""
    if how == "empty": return ebxarrays.empty_data_arrays(sw)
    e, _, order = ebxarrays.info(sw)
    pos = next(a for a in order if a["esz"] == 16)          # the Vec4 positions
    b = bytearray(sw)
    for i in range(pos["cnt"]): struct.pack_into("<f", b, e.base + pos["off"] + 16 * i + 4, -10000.0)
    return bytes(b)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("args", nargs="+", help="<analysis> <items.zip> <out.zip> <mod.fifamod>... ; with --kit: <out.zip> <mod.fifamod>...")
    ap.add_argument("--kit", help="a Peanuts Nova modding kit (kit.zip) in place of the analysis and items.zip")
    ap.add_argument("--cas", help=f"with --kit and no --base: a zip holding files/{CAS} (an items.zip) or that file itself")
    ap.add_argument("--base"); ap.add_argument("--name", default="FC27 Mod PC")
    ap.add_argument("--no-ebx", action="store_true", help="textures only")
    ap.add_argument("--skip", default="", help="regex: assets of the mods to leave out")
    ap.add_argument("--pick", default="", help="regex: only the mods' assets whose own name (before --rename) matches")
    ap.add_argument("--rename", action="append", default=[], help="PATTERN=>REPLACEMENT (re.sub) from a mod's names to the game's")
    ap.add_argument("--tocs", default="Patch,Data")
    ap.add_argument("--legacy", help="(with --kit) regex: the mod's legacy files to convert (their own chunk in a collector manifest)")
    ap.add_argument("--legacy-cas", default=LEGACY_CAS, help="the cas file the legacy chunks go in (mounted before the boot collectors)")
    ap.add_argument("--legacy-cas-size", type=int, default=0, help="its size in the game when it is one (kept, zeros when --base lacks the file); 0: a new file, registered in <Data|Patch>/layout.toc")
    ap.add_argument("--set", action="append", default=[], metavar="EBX@OFF=VAL[,OFF=VAL...]",
                    help="write float32 VAL at payload offset OFF (hex or decimal) of the game's own ebx EBX; repeatable, "
                         "applied after the mods (the ebx keeps its size)")
    ap.add_argument("--crowd", choices=("empty", "sink"),
                    help="every stadium's crowd: empty (no agent: arrays cut to 0) or sink (agents 10 km under the pitch)")
    a = ap.parse_args()
    if a.kit: a.out, a.mods = a.args[0], a.args[1:]
    else:
        if len(a.args) < 4: ap.error("<analysis> <items.zip> <out.zip> <mod.fifamod>... (or --kit)")
        a.analysis, a.items, a.out, a.mods = a.args[0], a.args[1], a.args[2], a.args[3:]
    if not a.mods and not a.set and not a.crowd: ap.error("no mod, no --set and no --crowd")
    sets = []
    for x in a.set:
        n, _, kv = x.partition("@")
        if not kv: ap.error(f"--set {x}: EBX@OFF=VAL")
        sets.append((n.lower(), [(int(k, 0), float(v)) for k, v in (p.split("=") for p in kv.split(","))]))
    tocsel = a.tocs.split(","); skip = re.compile(a.skip) if a.skip else None; pick = re.compile(a.pick) if a.pick else None
    renames = [(re.compile(x.split("=>")[0]), x.split("=>")[1]) for x in a.rename]
    def game_name(n):
        for rx, to in renames: n = rx.sub(to, n)
        return n.lower()
    mods = [fetm.Mod(p) for p in a.mods]
    if pick:   # several of a mod's assets can map to one game asset (variations): keep the chosen ones before renaming
        for m in mods: m.ebx = [e for e in m.ebx if pick.search(e["name"])]; m.res = [e for e in m.res if pick.search(e["name"])]
    wanted = {("ebx", game_name(e["name"])) for m in mods for e in m.ebx} | {("res", game_name(e["name"])) for m in mods for e in m.res}
    wanted |= {("ebx", n) for n, _ in sets}
    crowd = set()
    if a.crowd:
        if not a.kit: ap.error("--crowd needs --kit")
        import fbkit
        crowd = KitSource.crowd_placements(fbkit.Kit(a.kit))
        wanted |= {("ebx", n) for n in crowd}
    src = KitSource(a.kit, wanted, a.cas) if a.kit else ItemsSource(a.analysis, a.items, wanted)
    in_game, game_item, where, rtype, chunk_len = src.in_game, src.game_item, src.where, src.rtype, src.chunk_len
    legacy = re.compile(a.legacy) if a.legacy else None
    if legacy:
        if not a.kit: ap.error("--legacy needs --kit")
        coll, mans = collectors(src.kit)
    man_edits, legacy_ids = {}, set()   # manifest GUID -> {entry offset: (stored, size, chunk index)}; the chunks read at boot
    absent = "pas dans le kit (type lourd non extrait)" if a.kit else "pas dans items.zip"

    # what each mod changes, later mods over earlier ones
    chunk_ops, ebx_ops, report = {}, {}, []   # GUID -> data; name -> data; (mod, kind, name, what)
    for mod in mods:
        t = mod.title
        used_chunks = set()
        for e in mod.res:
            n = game_name(e["name"])
            if skip and skip.search(n): continue
            ty = rtype.get(n)
            if ty is None:
                report.append((t, "res", n, "absent du jeu Switch" if ("res", n) not in in_game else absent)); continue
            if ty != TEXTURE: report.append((t, "res", n, f"type {ty} (pas une texture) : non converti")); continue
            nx = tex_header(game_item("res", n)); pch = tex_header(mod.data(e)); used_chunks.add(pch["chunk"])
            ch = mod.chunk_by_id.get(pch["chunk"])
            if ch is None or "off" not in ch: report.append((t, "res", n, "le mod n'a pas les données de la texture")); continue
            try: data = convert_texture(pch, mod.data(ch), nx)
            except Skip as x: report.append((t, "res", n, f"texture non convertie : {x}")); continue
            # some Switch chunks start at a later mip (the game dropped the first ones): keep the same levels
            want_len = chunk_len.get(nx["chunk"], len(data))
            if want_len != len(data):
                cut = [sum(nx["mip_sizes"][:j]) for j in range(nx["mips"])]
                if len(data) - want_len not in cut:
                    report.append((t, "res", n, f"texture non convertie : chunk du jeu {want_len} octets, reconstruit {len(data)}")); continue
                data = data[len(data) - want_len:]
            chunk_ops[nx["chunk"]] = (data, n)
            report.append((t, "res", n, f"texture {nx['w']}x{nx['h']} ok"))
        for c in mod.chunks:
            if c["id"] in used_chunks: continue
            if legacy and "legacy" in c and legacy.search(c["legacy"]):
                locs = coll.get(c["legacy_hash"])
                if not locs: report.append((t, "legacy", c["legacy"], "absent des manifestes du kit : non converti")); continue
                if any(l[3] > 1 for l in locs):
                    report.append((t, "legacy", c["legacy"], f"chunk partagé avec {max(l[3] for l in locs) - 1} autres fichiers : non converti")); continue
                data = mod.data(c); stored = len(fbblocks.encode_stored(data))
                for mg, o, g, _ in locs:
                    chunk_ops[g] = (data, c["legacy"]); legacy_ids.add(g)
                    ci = struct.unpack_from("<I", mans[mg], o + 24)[0]
                    man_edits.setdefault(mg, {})[o] = (stored, len(data), ci)
                report.append((t, "legacy", c["legacy"], f"ok ({len(data)} octets, manifeste {', '.join(l[0][:8] for l in locs)})")); continue
            what = f"fichier legacy {c['legacy']}" if "legacy" in c else "chunk sans texture"
            report.append((t, "chunk", c["id"], what + " : non converti"))
        if a.no_ebx: continue
        for e in mod.ebx:
            n = game_name(e["name"])
            if skip and skip.search(n): continue
            sw = game_item("ebx", n)
            if sw is None:
                report.append((t, "ebx", n, "absent du jeu Switch" if ("ebx", n) not in in_game else absent)); continue
            if rtype.get(n) == TEXTURE: report.append((t, "ebx", n, "EBX de texture : celui du Switch est gardé")); continue
            try: pc = convert_ebx(mod.data(e), sw)
            except Skip as x: report.append((t, "ebx", n, f"ebx non converti : {x}")); continue
            ebx_ops[n] = pc
            same = len(pc) == len(sw)
            diff = sum(x != y for x, y in zip(pc, sw)) if same else None
            report.append((t, "ebx", n, f"ebx ok ({'même taille, %d octets changés' % diff if same else '%d -> %d octets' % (len(sw), len(pc))})"))

    for mg, ed in man_edits.items():   # the collector manifests: the new files' sizes (a manifest keeps its own size)
        b = bytearray(mans[mg])
        for o, (stored, size, ci) in ed.items(): struct.pack_into("<5I", b, o + 8, 0, stored, 0, size, ci)
        chunk_ops[mg] = (bytes(b), f"manifeste {mg}"); legacy_ids.add(mg)
        report.append(("--legacy", "chunk", mg, f"manifeste : {len(ed)} entrées"))

    # values written in the game's own ebx (after the mods)
    for n, kv in sets:
        sw = ebx_ops.get(n) or game_item("ebx", n)
        if sw is None: raise SystemExit(f"--set {n}: " + ("absent du jeu Switch" if ("ebx", n) not in in_game else absent))
        x = fbebx.Ebx(sw); b = bytearray(sw)
        for off, v in kv:
            if not 0 <= off <= x.array_off - 4: raise SystemExit(f"--set {n}: offset {off:#x} hors des instances (0..{x.array_off - 4:#x})")
            old, = struct.unpack_from("<f", b, x.base + off); struct.pack_into("<f", b, x.base + off, v)
            report.append(("--set", "ebx", n, f"{off:#x}: {old:g} -> {v:g}"))
        ebx_ops[n] = bytes(b)

    for n in sorted(crowd):
        sw = ebx_ops.get(n) or game_item("ebx", n)
        try: ebx_ops[n] = crowd_edit(sw, a.crowd)
        except ValueError as x: report.append(("--crowd", "ebx", n, f"non modifié : {x}")); continue
        report.append(("--crowd", "ebx", n, f"foule {a.crowd} ({len(sw)} -> {len(ebx_ops[n])} octets)"))

    # where the game lists them
    want = set()
    for n in ebx_ops: want |= where.get(("ebx", n), set())
    for g in chunk_ops: want |= where.get(("chunk", g), set())
    want = {k for k in want if k[0].split("/")[0] in tocsel}
    index = src.index(want)

    base = zipfile.ZipFile(a.base) if a.base else None
    tocs = {}
    if base:
        root = broot = next(n.split("/romfs/")[0] + "/romfs/" for n in base.namelist() if "/romfs/" in n)
        cas = bytearray(base.read(root + CAS))
        for n in base.namelist():
            if n.endswith(".toc"): tocs[n[len(root):]] = base.read(n)
    else: cas = bytearray(src.cas())
    def toc(t):
        if t not in tocs: tocs[t] = src.toc(t)
        return tocs[t]
    def put(data, c=None):
        c = cas if c is None else c
        while len(c) % 16: c.append(0)
        off = len(c); c.extend(data); return off, len(data)

    # the legacy chunks (read at boot) in their own cas, the rest in CAS
    lcas, lid, extra = None, None, {}
    if legacy_ids:
        top = a.legacy_cas.split("/")[0]; lay = toc(f"{top}/layout.toc")
        lid = cas_id_of(a.legacy_cas, lay)
        reg = (struct.unpack(">H", lid[6:8])[0], struct.unpack(">I", lid[2:6])[0], lid[1])
        if reg not in layout_cas_files(lay):
            if a.legacy_cas_size: raise SystemExit(f"{a.legacy_cas}: not registered in {top}/layout.toc")
            tocs[f"{top}/layout.toc"] = layout_cas_files(lay, reg)
            report.append(("--legacy", "layout", f"{top}/layout.toc", f"{a.legacy_cas} enregistré"))
        lcas = bytearray(base.read(root + a.legacy_cas)[:a.legacy_cas_size]) if base and root + a.legacy_cas in base.namelist() else bytearray()
        lcas.extend(bytes(a.legacy_cas_size - len(lcas)))
    placed, cas_of = {}, {}
    for g, (data, n) in chunk_ops.items():
        if g in legacy_ids: placed[("chunk", g)] = put(fbblocks.encode_stored(data), lcas); cas_of[("chunk", g)] = lid
        else: placed[("chunk", g)] = put(fbblocks.encode_stored(data))
    for n, data in ebx_ops.items(): placed[("ebx", n)] = put(fbblocks.encode_stored(data))
    nb = 0
    for (t, bi), brows in sorted(index.items()):
        items = fbtoc.read_block(toc(t), bi); man = None; ne = sum(r[2] == "ebx" for r in brows); hit = False
        for i, r in enumerate(brows):
            key = (r[2], r[3].lower())
            if key not in placed: continue
            if r[2] == "chunk":
                if int(r[4]) != len(chunk_ops[r[3]][0]):
                    raise SystemExit(f"{chunk_ops[r[3]][1]}: the game's chunk is {r[4]} bytes, the rebuilt one {len(chunk_ops[r[3]][0])}")
            elif int(r[4]) != len(ebx_ops[key[1]]):
                if man is None:
                    man = src.manifest(t, bi)
                    if man is None: raise SystemExit(f"{r[3]}: changes size, and there is no manifest for {t} {bi}")
                man = manifest_set_size(man, "ebx", i, len(ebx_ops[key[1]]))
            off, st = placed[key]; items[i + 1] = (cas_of.get(key, CAS_ID), off, st, items[i + 1][3]); hit = True
        if man is not None:
            off, st = put(man); items[0] = (CAS_ID, off, st, items[0][3])
        if hit: tocs[t] = fbtoc.replace_block(toc(t), bi, items); nb += 1
    # the superbundles' own chunk tables
    n_tab = 0; tabbed = set()
    for t in src.toc_names():
        if t.split("/")[0] not in tocsel: continue
        d = tocs.get(t) or src.toc(t)
        if len(d) < fbtoc.BODY + 0x40: continue
        tab = fbtoc.chunk_table(d); hit = [g for g in chunk_ops if g in tab]
        if not hit: continue
        d = bytearray(d)
        for g in hit: fbtoc.set_chunk(d, tab[g], cas_of.get(("chunk", g), CAS_ID), *placed[("chunk", g)]); n_tab += 1
        tocs[t] = bytes(d); tabbed.update(hit)
    lost = [chunk_ops[g][1] for g in chunk_ops if g not in tabbed and not where.get(("chunk", g))]
    if lost: raise SystemExit(f"chunks listed nowhere (no bundle, no chunk table): {lost}")
    root = f"{a.name}/romfs/"
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as o:
        o.writestr(root + CAS, bytes(cas))
        for t, b in sorted(tocs.items()): o.writestr(root + t, b)
        if lcas is not None: o.writestr(root + a.legacy_cas, bytes(lcas))
        for n in base.namelist() if base else []:   # the base's other files as they are
            r = n[len(broot):]
            if n.startswith(broot) and r and not n.endswith("/") and r != CAS and r not in tocs and not (lcas is not None and r == a.legacy_cas):
                o.writestr(root + r, base.read(n))
    rep = os.path.splitext(a.out)[0] + "-rapport.tsv"
    with open(rep, "w") as f:
        for r in report: f.write("\t".join(r) + "\n")
    print(f"{len(chunk_ops)} chunks, {len(ebx_ops)} ebx in {nb} bundles; {n_tab} chunk table records; {len(cas) >> 20} MiB cas; "
          f"{len(tocs)} tocs -> {a.out} (report: {rep})")


if __name__ == "__main__":
    main()
