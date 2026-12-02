#!/usr/bin/env python3
"""hairmesh: read FC 27 hair / haircap MeshSets (res 49b156d4, Switch layout) and draw them, to compare a game's hairstyles with photos.

MeshSet (both platforms): header (LOD table at 0x30, 7 x u64), then per LOD its vertex streams (SoA: one stream per attribute, packed
back to back with no alignment, total padded to 16), then its u16 indices (padded to 16).  Per LOD L: +0x18 sections, +0x1c their table
(0x170 bytes each), +0x68 index bytes, +0x6c vertex bytes, +0x90 data offset.  Per section: +0x30 triangles, +0x34 first index,
+0x3c vertices, +0x80 declaration (16 x {usage, format, offset, stream}), +0xe0 its entry count, +0x154 material hash.
Switch streams: 1 position float3, 2 (fmt 23, 8 bytes), 4 (fmt 13), 30 colour ubyte4, 33 uv half2, 34 uv1 half2, 52 bones (fmt 25).

  python hairmesh.py <items.zip> <out folder> [--ids 277643,...] [--all]   front/side/back sheets of the hair (alpha-textured)
"""
import argparse, os, re, struct, sys, zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks, nxtex

SIZES = {3: 12, 23: 8, 13: 4, 6: 4, 25: 8, 2: 8, 4: 16}


def lods(d):
    return [p for p in struct.unpack_from("<7Q", d, 0x30) if p]


def header_size(d):
    """the header's size, from where the last LOD's data ends (the res is header + data)"""
    end = 0
    for L in lods(d):
        ib, vb = struct.unpack_from("<II", d, L + 0x68); doff, = struct.unpack_from("<I", d, L + 0x90)
        end = max(end, doff + ((vb + 15) & ~15) + ((ib + 15) & ~15))
    return len(d) - end


def bbox(d):
    f = struct.unpack_from("<8f", d, 0x10); return np.array(f[0:3]), np.array(f[4:7])


def parse(d, hsize=None):
    """[{nv, tris (n,3), streams {usage: raw bytes}, decl, sections [(first index, triangles, material)]}] per LOD"""
    hs = header_size(d) if hsize is None else hsize
    out = []
    for L in lods(d):
        nsec, = struct.unpack_from("<I", d, L + 0x18); sp, = struct.unpack_from("<Q", d, L + 0x1C)
        ib, vb = struct.unpack_from("<II", d, L + 0x68); doff, = struct.unpack_from("<I", d, L + 0x90)
        secs, nv, decl = [], None, None
        for s in range(nsec):
            a = sp + 0x170 * s
            tri, first, _, n = struct.unpack_from("<4I", d, a + 0x30)
            secs.append((first, tri, struct.unpack_from("<I", d, a + 0x154)[0]))
            nv = n
            decl = [struct.unpack_from("<4B", d, a + 0x80 + 4 * k)[:2] for k in range(d[a + 0xE0])]
        x = d[hs + doff:]
        st, o = {}, 0
        for u, f in decl:
            st[u] = (f, x[o:o + SIZES[f] * nv]); o += SIZES[f] * nv
        idx = np.frombuffer(x[(vb + 15) & ~15:][:ib], "<u2")
        tris = np.concatenate([idx[f:f + 3 * t] for f, t, m in secs]).reshape(-1, 3)
        out.append(dict(nv=nv, tris=tris, streams=st, decl=decl, sections=secs, hsize=hs, doff=doff, vb=vb, ib=ib))
    return out


def positions(lod):
    return np.frombuffer(lod["streams"][1][1], "<f4").reshape(-1, 3).copy()


def uvs(lod, usage=33):
    f, b = lod["streams"][usage]
    return np.frombuffer(b, "<f2").reshape(-1, 2).astype(np.float32)


def colors(lod):
    return np.frombuffer(lod["streams"][30][1], np.uint8).reshape(-1, 4)


# --- items.zip access ------------------------------------------------------------------------------------------------------------

def item_names(z):
    """player id -> {kind: zip name} for hair_mesh, haircap_mesh, hair_color, hair_coeff (res)"""
    out = {}
    for n in z.namelist():
        m = re.match(r"items/res/.*~(hair|haircap)_(\d+)_0_0_(mesh|color|coeff)\.blocks$", n)
        if m: out.setdefault(m.group(2), {})[f"{m.group(1)}_{m.group(3)}"] = n
    return out


def read_res(z, name):
    return fbblocks.decode(z.read(name))[0]


def read_texture(z, res_name):
    """RGBA (h, w, 4) uint8 of a texture res's first level"""
    import texture2ddecoder as t2d
    from facepack2nx import tex_header
    h = tex_header(read_res(z, res_name))
    d = fbblocks.decode(z.read(f"items/chunk/{h['chunk']}.blocks"))[0]
    fmt = {0x37: ("bc1", 8), 0x3d: ("bc3", 16), 0x3e: ("bc4", 8), 0x3f: ("bc5", 16), 0x42: ("bc7", 16)}[h["format"]]
    lin = nxtex.nx_levels(d, h["w"], h["h"], fmt[1], 1)[0]
    rgba = getattr(t2d, "decode_" + fmt[0])(lin, h["w"], h["h"])
    a = np.frombuffer(rgba, np.uint8).reshape(h["h"], h["w"], 4)
    return a[..., [2, 1, 0, 3]].copy()


def hair_texture(z, names):
    """the hair's colour (hair_color RGB, an atlas of strand cards and a scalp patch) with its coverage as alpha: the R channel of
    hair_coeff (half the size; G is another mask, A a detail map), the colour texture's own alpha being only a faint detail"""
    if "hair_color" not in names: return None
    from PIL import Image
    t = read_texture(z, names["hair_color"])
    if "hair_coeff" in names:
        c = read_texture(z, names["hair_coeff"])
        t[..., 3] = np.asarray(Image.fromarray(c[..., 0]).resize(t.shape[1::-1], Image.BILINEAR))
    return t


# --- drawing -----------------------------------------------------------------------------------------------------------------------

class Canvas:
    """orthographic drawing of several meshes in one z-buffer.  yaw: degrees the head turns to its left (0: looking at the viewer,
    90: its left side, 180: its back); box: (centre x, centre y, span) in the turned frame, the same for every view of a sheet"""
    def __init__(self, size, yaw, box):
        self.size, self.box = size, box
        a = np.radians(yaw); self.rot = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
        self.img = np.zeros((size, size, 3), np.float32); self.zb = np.full((size, size), -1e9, np.float32)

    def screen(self, pos):
        p = pos @ self.rot.T; cx, cy, span = self.box
        return np.stack([(p[:, 0] - cx) / span * self.size + self.size / 2, self.size / 2 - (p[:, 1] - cy) / span * self.size, p[:, 2]], 1)

    def mesh(self, pos, tris, uv=None, tex=None, color=(1, 1, 1), cutoff=0.35, light=True):
        s = self.screen(pos); size = self.size
        th, tw = (tex.shape[:2] if tex is not None else (1, 1))
        if light:   # flat shading from the triangles' normals (two sided), light from the front, slightly above
            n = np.cross((pos[tris[:, 1]] - pos[tris[:, 0]]) @ self.rot.T, (pos[tris[:, 2]] - pos[tris[:, 0]]) @ self.rot.T)
            n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
            lit = .45 + .55 * np.abs(n @ np.array([0, .45, .89]))
        for k, t in enumerate(tris):
            x0, y0, z0 = s[t, 0], s[t, 1], s[t, 2]
            xmin, xmax = int(max(0, np.floor(x0.min()))), int(min(size - 1, np.ceil(x0.max())))
            ymin, ymax = int(max(0, np.floor(y0.min()))), int(min(size - 1, np.ceil(y0.max())))
            if xmin > xmax or ymin > ymax: continue
            d = (y0[1] - y0[2]) * (x0[0] - x0[2]) + (x0[2] - x0[1]) * (y0[0] - y0[2])
            if abs(d) < 1e-9: continue
            X, Y = np.meshgrid(np.arange(xmin, xmax + 1) + .5, np.arange(ymin, ymax + 1) + .5)
            w0 = ((y0[1] - y0[2]) * (X - x0[2]) + (x0[2] - x0[1]) * (Y - y0[2])) / d
            w1 = ((y0[2] - y0[0]) * (X - x0[2]) + (x0[0] - x0[2]) * (Y - y0[2])) / d
            w2 = 1 - w0 - w1
            m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not m.any(): continue
            zz = w0 * z0[0] + w1 * z0[1] + w2 * z0[2]
            if tex is not None:
                u = w0 * uv[t[0], 0] + w1 * uv[t[1], 0] + w2 * uv[t[2], 0]
                v = w0 * uv[t[0], 1] + w1 * uv[t[1], 1] + w2 * uv[t[2], 1]
                c = tex[(np.mod(v, 1) * th).astype(int).clip(0, th - 1), (np.mod(u, 1) * tw).astype(int).clip(0, tw - 1)].astype(np.float32) / 255
                m &= c[..., 3] >= cutoff; c = c[..., :3]
            else:
                c = np.broadcast_to(np.array(color, np.float32), X.shape + (3,))
            yy, xx = np.nonzero(m); gy, gx = yy + ymin, xx + xmin
            near = zz[yy, xx] > self.zb[gy, gx]
            gy, gx, yy, xx = gy[near], gx[near], yy[near], xx[near]
            self.zb[gy, gx] = zz[yy, xx]
            self.img[gy, gx] = c[yy, xx] * (lit[k] if light else 1)
        return self

    def points(self, pos, color=(.75, .6, .5), r=1):
        """a point cloud (the face of a head base mesh), each point a small square"""
        s = self.screen(pos)
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                x = (s[:, 0] + dx).astype(int); y = (s[:, 1] + dy).astype(int)
                ok = (x >= 0) & (x < self.size) & (y >= 0) & (y < self.size)
                x, y, z = x[ok], y[ok], s[ok, 2]
                near = z > self.zb[y, x]
                self.zb[y[near], x[near]] = z[near]; self.img[y[near], x[near]] = color
        return self

    def image(self, bg=(1, 1, 1)):
        out = self.img.copy(); out[self.zb <= -1e9] = bg
        return (out.clip(0, 1) * 255).astype(np.uint8)


def frame_box(pos, yaws, pad=.06):
    """one (centre x, centre y, span) that holds pos in every view"""
    lo, hi = np.full(2, 1e9), np.full(2, -1e9); cx = []
    for y in yaws:
        a = np.radians(y); q = pos @ np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]).T
        lo = np.minimum(lo, q[:, :2].min(0)); hi = np.maximum(hi, q[:, :2].max(0))
    return ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, max(hi - lo) * (1 + pad))


def sheet(z, pid, names, size=256, yaws=(0, 90, 180), head=None):
    """one row: the hair, textured, over its haircap (grey) and, given, a head's face points, in each view, all on the same scale"""
    hair = parse(read_res(z, names["hair_mesh"]))[0]
    cap = parse(read_res(z, names["haircap_mesh"]))[0] if "haircap_mesh" in names else None
    return draw(hair, read_hair_texture(z, names), cap, head, size, yaws)


def draw(hair, tex, cap=None, head=None, size=256, yaws=(0, 90, 180), hair_pos=None, cap_pos=None, hair_tris=None):
    hp = positions(hair) if hair_pos is None else hair_pos
    cp = (positions(cap) if cap_pos is None else cap_pos) if cap is not None else None
    allp = np.concatenate([x for x in (hp, cp, head) if x is not None])
    box = frame_box(allp, yaws)
    out = []
    for y in yaws:
        c = Canvas(size, y, box)
        if head is not None: c.points(head)
        if cp is not None:
            if tex is not None and 33 in cap["streams"]: c.mesh(cp, cap["tris"], uvs(cap), tex)
            else: c.mesh(cp, cap["tris"], color=(.42, .40, .40))
        c.mesh(hp, hair["tris"] if hair_tris is None else hair_tris, uvs(hair), tex)
        out.append(c.image())
    return np.concatenate(out, 1)


read_hair_texture = hair_texture


def main():
    from PIL import Image
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items"); ap.add_argument("out"); ap.add_argument("--ids", default=""); ap.add_argument("--size", type=int, default=256)
    a = ap.parse_args()
    z = zipfile.ZipFile(a.items); allnames = item_names(z)
    ids = [i for i in a.ids.split(",") if i] or sorted(k for k, v in allnames.items() if "hair_mesh" in v)
    os.makedirs(a.out, exist_ok=True)
    for pid in ids:
        try:
            img = sheet(z, pid, allnames[pid], a.size)
        except Exception as e:
            print(f"  {pid}: {e}"); continue
        Image.fromarray(img).save(os.path.join(a.out, f"hair_{pid}.png"))
        print(f"  {pid}: ok")


if __name__ == "__main__":
    main()
