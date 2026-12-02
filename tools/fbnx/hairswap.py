#!/usr/bin/env python3
"""hairswap: another player's hairstyle on a player's head (FC 27 Switch), fitted to his skull, a fringe added, recoloured, as a RomFS mod
for Peanuts Native (Mods) or Eden (LayeredFS).

Every Switch player has his own hair (hair_<id>_0_0_mesh: strand cards, LOD0 and a 200 vertex LOD1) and haircap (the scalp shell),
both MeshSets of the same shape (same LODs, same materials, only their vertex counts differ), drawn with hair_<id>_0_0_color (a 512x512
BC3 atlas of strand cards) and _coeff (coverage in R).  Each is tied to the head by a GPU wrap (res f17ddabd
<guid>_gpudeformsetting_wrap_(hair|haircap)_to_head_wrap[0][0][0]: a small header and 12 bytes per LOD0 vertex, against the base head
every player shares), which moves it with the head's morphs.  So the hair of player D goes on player T's head as:
  hair            D's strand cards poured into T's own MeshSet (refill): T's header, names, hashes, vertex and triangle counts and
                  offsets kept byte for byte, D's vertex streams and triangles written in them (positions fitted to T's skull: an
                  affine ICP of D's cap onto T's, then a radial field carried to every vertex), T's extra vertices copies of the
                  first, its extra triangles degenerate; bounding boxes follow.  The counts must stay T's: the bundle's
                  ShaderBlockDepot (res 73312045) holds per mesh section draw parameters (!primitiveCount, !startIndex, the vertex
                  streams' offsets) computed for T's mesh, which this tool cannot rewrite; a mesh of other counts is drawn with T's
                  (the UVs read at the wrong offsets: the cards land in the atlas' empty texels, nothing shows).  So the donor's LOD0
                  must have no more vertices and triangles than T's; a LOD1 that has more loses its innermost cards / smallest
                  triangles.  T keeps his own haircap (the scalp shell) and its wrap.
  wrap            T's hair wrap record points at D's wrap data where the game has it (same cas package), with D's size and meta: one
                  entry per vertex of D's LOD0, in D's order (kept), binding it to the shared base head
  hair textures   D's colour atlas, recoloured (--color: the median colour to reach, tips' highlights compressed), and D's coeff,
                  in T's chunks (same format, size and mips)
--scan (hairscan.py's json, the haircut measured on photos) replaces --fringe/--sides/--volume: the donor's facial hair cards are
collapsed (zero-area), each vertex's height over the cap is scaled per frontal direction until the mesh's frontal silhouette matches
the photos' (a few passes, smoothed), then the front cards slide down rigidly, card by card, to the photos' fringe (curls stay curls,
none goes through the forehead); LOD1 follows LOD0 (nearest vertices' displacement).
T's EBX (the asset wiring) stay as they are.  Written in T's head bundle in every toc copy (Patch, Data), over a mod of these tools.

  python hairswap.py <analysis> <items.zip> <out.zip> --donor 231352 --target 277643 --base <mod.zip> [--fringe 0.025] [--color 26,21,19]
                     [--preview out.png]
                     [--scan scan.json]   (instead of --fringe: the cut of the photos, see hairscan.py)

  items.zip: Peanuts Nova's "Extract items" output with both players' head bundles (their res, chunks and manifests)
"""
import argparse, os, re, struct, sys, zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks, fbtoc, nxtex, hairmesh
from fbmanifest import Manifest
from facepack2nx import CAS, CAS_ID, tex_header
from facetex import FORMATS, mip_chain, encode_level
from headswap import name_hash, _rename, _fullname, _pad16, mesh_shape, MESHSET, TEXTURE

WRAP = 0xF17DDABD


# --- fitting -------------------------------------------------------------------------------------------------------------------------

def affine_icp(src, dst, iters=30, reg=1e-3):
    """an affine map (A, t) of the point cloud src onto dst: nearest points both ways, a ridge towards the identity"""
    from scipy.spatial import cKDTree
    A = np.eye(3); t = dst.mean(0) - src.mean(0)
    td = cKDTree(dst)
    for _ in range(iters):
        p = src @ A.T + t
        _, j = td.query(p)
        _, i = cKDTree(p).query(dst)
        X = np.concatenate([src, src[i]]); Y = np.concatenate([dst[j], dst])
        Xh = np.c_[X, np.ones(len(X))]
        R = reg * len(X)
        M = np.linalg.solve(Xh.T @ Xh + R * np.diag([1, 1, 1, 0]), Xh.T @ Y + R * np.r_[np.eye(3), np.zeros((1, 3))])
        A, t = M[:3].T, M[3]
    return A, t


def radial_field(cap_src, cap_dst, c, smooth=3):
    """per vertex of cap_src: how much farther from c cap_dst is, in the same direction (smoothed over neighbours)"""
    from scipy.spatial import cKDTree
    us = cap_src - c; rs = np.linalg.norm(us, axis=1); us = us / rs[:, None]
    ud = cap_dst - c; rd = np.linalg.norm(ud, axis=1); ud = ud / rd[:, None]
    dist, j = cKDTree(ud).query(us, 12)
    w = np.exp(-(dist / 0.03) ** 2); ok = dist[:, 0] < 0.08
    delta = (w * rd[j]).sum(1) / (w.sum(1) + 1e-12) - rs
    if (~ok).any():
        _, jj = cKDTree(cap_src[ok]).query(cap_src[~ok]); delta[~ok] = delta[ok][jj]
    t = cKDTree(cap_src)
    for _ in range(smooth):
        _, nn = t.query(cap_src, 8); delta = delta[nn].mean(1)
    return delta


def apply_field(pts, cap_src, delta, c, k=8):
    from scipy.spatial import cKDTree
    d, j = cKDTree(cap_src).query(pts, k); w = 1 / (d + 2e-3); w /= w.sum(1, keepdims=True)
    u = pts - c; u /= np.linalg.norm(u, axis=1, keepdims=True)
    return pts + u * (w * delta[j]).sum(1)[:, None]


class Fit:
    """D's cap onto T's: affine, then the radial field; the same map for every vertex of D's hair"""
    def __init__(self, cap_d, cap_t):
        self.A, self.t = affine_icp(cap_d, cap_t)
        self.cap1 = cap_d @ self.A.T + self.t
        lo, hi = cap_t.min(0), cap_t.max(0)
        self.c = np.array([(lo[0] + hi[0]) / 2, lo[1] + .2 * (hi[1] - lo[1]), (lo[2] + hi[2]) / 2])
        self.delta = radial_field(self.cap1, cap_t, self.c)

    def __call__(self, p):
        return apply_field(p @ self.A.T + self.t, self.cap1, self.delta, self.c)


def surface(head):
    """z of the head's front surface at (x, y): the largest z of the base head near there"""
    from scipy.interpolate import LinearNDInterpolator
    f = head[head[:, 2] > 0.0]
    # the outer shell only: per (x, y) cell of 4 mm, the largest z
    key = np.round(f[:, :2] / 0.004).astype(int)
    best = {}
    for k, p in zip(map(tuple, key), f):
        if k not in best or p[2] > best[k][2]: best[k] = p
    s = np.array(list(best.values()))
    return LinearNDInterpolator(s[:, :2], s[:, 2])


def taper(p, cap, c, sides, lo=0.55, hi=0.9, most=0.04):
    """the hair's thickness over the cap (along the direction from c) scaled by `sides` on the sides and back, kept on top
    (between the elevations lo and hi of that direction, a smooth blend): short sides under a full top; and nowhere thicker than
    about `most` (a soft limit: rounds off the tufts sticking out)"""
    from scipy.spatial import cKDTree
    uc = cap - c; rc = np.linalg.norm(uc, axis=1); uc /= rc[:, None]
    v = p - c; r = np.linalg.norm(v, axis=1); u = v / r[:, None]
    dist, j = cKDTree(uc).query(u, 8); w = 1 / (dist + 1e-3); w /= w.sum(1, keepdims=True)
    base = (w * rc[j]).sum(1)
    t = np.clip((u[:, 1] - lo) / (hi - lo), 0, 1); k = sides + (1 - sides) * t * t * (3 - 2 * t)
    thick = r - base
    t2 = thick * k; t2 = most * np.tanh(t2 / most)
    r2 = np.where(thick > 0, base + t2, r)
    return c + u * r2[:, None]


def add_fringe(p, amount, surf, cap, width=0.06, ref=None, gap=0.006, skip=None, ref_skip=None):
    """the front-centre strands pulled down by `amount` at their lowest (none at the top of the head), following the forehead;
    ref: the LOD0 positions the weights are measured on (the same for every LOD); skip, ref_skip: vertices left out (the facial
    hair dropped) of p and of ref"""
    if amount <= 0: return p
    r = p if ref is None else ref
    rs = (skip if ref is None else ref_skip)
    if rs is not None: r = r[~rs]
    p0 = p; p = p.copy()
    zc, zf = cap[:, 2].mean(), np.percentile(r[:, 2], 99)
    t = np.clip((p[:, 2] - zc) / (zf - zc), 0, 1); wz = t * t * (3 - 2 * t)
    wx = np.exp(-(p[:, 0] / width) ** 2)
    tr = np.clip((r[:, 2] - zc) / (zf - zc), 0, 1); core = (tr * tr * (3 - 2 * tr) > .7) & (np.abs(r[:, 0]) < width / 2)
    ytop, ybot = r[core, 1].max(), r[core, 1].min()
    wy = np.clip((ytop - p[:, 1]) / (ytop - ybot), 0, 1)
    dy = -amount * wz * wx * wy
    s0 = surf(p[:, 0], p[:, 1]); y1 = p[:, 1] + dy; s1 = surf(p[:, 0], y1)
    dz = np.where(np.isfinite(s0) & np.isfinite(s1), s1 - s0, 0)
    p[:, 1] = y1; p[:, 2] += dz * np.clip(wz * wx * 4, 0, 1)
    # the strands brought down rest on the forehead, `gap` out of it (cards inside the skin would vanish)
    w = np.clip(wz * wx * wy * 3, 0, 1); out = np.where(np.isfinite(s1), s1 + gap * w, -np.inf)
    m = w > .02; p[m, 2] = np.maximum(p[m, 2], out[m])
    if skip is not None: p[skip] = p0[skip]
    return p


def cards(tris, n):
    """each vertex's card (connected component of the triangles)"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    t = np.asarray(tris)
    g = coo_matrix((np.ones(3 * len(t)), (np.r_[t[:, 0], t[:, 1], t[:, 2]], np.r_[t[:, 1], t[:, 2], t[:, 0]])), shape=(n, n))
    return connected_components(g, directed=False)[1]


def drop_face(p, lab, below=1.70, front=0.04):
    """the facial hair cards (beard, moustache: their centre under `below` and in front of z `front`) collapsed to their centre, a
    point the GPU draws nothing of; the vertex count, the triangles and the wrap stay. Returns (positions, the vertices dropped)"""
    p = p.copy(); k = lab.max() + 1
    cnt = np.bincount(lab, minlength=k); cen = np.stack([np.bincount(lab, p[:, i], k) for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    face = (cen[:, 1] < below) & (cen[:, 2] > front)
    m = face[lab]; p[m] = cen[lab[m]]
    return p, m


def front_angle(p, cy):
    """the frontal angle of each point (degrees; 0 up, +-90 level with cy, + the head's +x)"""
    return np.degrees(np.arctan2(p[:, 0], p[:, 1] - cy))


def shape_to(p_lods, tris0, cap, c, frame, scan, iters=4, lo=0.45, hi=1.8):
    """every LOD's hair thickness over the cap (along the direction from c) scaled per frontal angle so that LOD0's frontal silhouette
    (how far it stands out of the head's outline, hairscan's profile) meets the measured one; a few passes, each from the last
    silhouette. Returns (new LODs, the ratio per angle, the silhouette before, after)"""
    from scipy.spatial import cKDTree
    import hairscan
    ang = np.array(scan["angles"], float); tgt = np.array(scan["mm"], float)
    brow, cy = scan["brow_y"], scan["centre_y"]
    uc = cap - c; rc = np.linalg.norm(uc, axis=1); uc /= rc[:, None]; tree = cKDTree(uc)
    def split(p):
        v = p - c; r = np.linalg.norm(v, axis=1); u = v / r[:, None]
        d, j = tree.query(u, 8); w = 1 / (d + 1e-3); w /= w.sum(1, keepdims=True)
        return u, r, (w * rc[j]).sum(1)
    parts = [split(p) for p in p_lods]
    A = [front_angle(p, cy) for p in p_lods]
    def build(k):
        out = []
        for (u, r, base), a in zip(parts, A):
            s = np.interp(a, ang, k); th = r - base
            out.append(c + u * np.where(th > 0, base + th * s, r)[:, None])
        return out
    prof = lambda p: frame.profile(hairscan.mesh_mask(frame, p, tris0, brow))
    k = np.ones(len(ang)); before = prof(p_lods[0]); cur = before
    for _ in range(iters):
        ok = (cur > 2) & (tgt > 0)
        step = np.where(ok, (tgt + 1) / (cur + 1), np.where(tgt <= 0, 1.0, 1.25))
        k = np.clip(k * step, lo, hi)
        k = np.convolve(np.r_[k[0], k, k[-1]], [.25, .5, .25], "valid")
        new = build(k); cur = prof(new[0])
    return new, k, before, cur


def fringe_cards(p, lab, low, surf, skip=None, width=.045, depth=.05, jitter=.35, gap=.006, seed=7):
    """a fringe made of whole cards: the front hairline's cards slid down the forehead, each in one piece (its curl kept, not
    stretched), the lowest row so that their tips reach y `low`, the rows above it less (no gap opens), most at the middle of the
    forehead (a flat-topped weight of half width `width`), each a random share shorter (up to `jitter`: an uneven edge, like
    real curls); every card then lifted off the forehead by at least `gap`. Returns (positions, cards moved, the hairline before)"""
    p = p.copy(); k = lab.max() + 1; rng = np.random.default_rng(seed)
    cnt = np.bincount(lab, minlength=k); cen = np.stack([np.bincount(lab, p[:, i], k) for i in range(3)], 1) / np.maximum(cnt, 1)[:, None]
    bot = np.full(k, np.inf); np.minimum.at(bot, lab, p[:, 1])
    ok = np.ones(k, bool)
    if skip is not None: ok[np.unique(lab[skip])] = False
    zf = np.percentile(cen[ok, 2], 97)
    front = ok & (cen[:, 2] > zf - .035) & (np.abs(cen[:, 0]) < 2.5 * width) & (cen[:, 1] > low)
    if not front.any(): return p, 0, None
    mid = front & (np.abs(cen[:, 0]) < width)
    hair = float(np.percentile(bot[mid], 10)) if mid.any() else float(bot[front].min())
    amount = hair - low
    if amount <= 0: return p, 0, hair
    y0 = float(np.percentile(cen[mid if mid.any() else front, 1], 10))
    wx = 1 / (1 + (cen[:, 0] / width) ** 4)
    t = np.clip(1 - (cen[:, 1] - y0) / depth, 0, 1); wy = t * t * (3 - 2 * t)
    dy = amount * wx * wy * (1 - jitter * rng.uniform(0, 1, k)) * front
    moved = 0
    for c in np.nonzero(dy > 1e-4)[0]:
        m = lab == c; q = p[m]
        s0 = surf(cen[c, 0], cen[c, 1]); s1 = surf(cen[c, 0], cen[c, 1] - dy[c])
        q[:, 1] -= dy[c]
        if np.isfinite(s0) and np.isfinite(s1): q[:, 2] += s1 - s0
        sf = surf(q[:, 0], q[:, 1]); need = np.where(np.isfinite(sf), sf + gap - q[:, 2], 0).max()
        if need > 0: q[:, 2] += need
        p[m] = q; moved += 1
    return p, moved, hair


def transfer(p_new0, p_old0, p_old, k=6):
    """another LOD's vertices moved as their nearest LOD0 vertices were (inverse distance weights)"""
    from scipy.spatial import cKDTree
    d, j = cKDTree(p_old0).query(p_old, k); w = 1 / (d + 1e-3); w /= w.sum(1, keepdims=True)
    return p_old + (w[..., None] * (p_new0 - p_old0)[j]).sum(1)


def fringe_low(p, lab_face, cy):
    """the lowest hair over the middle of the forehead (|x| < 1.5 cm, in front), facial cards left out"""
    m = (np.abs(p[:, 0]) < .015) & (p[:, 2] > np.percentile(p[:, 2], 85)) & ~lab_face & (p[:, 1] > cy - .01)
    return float(np.percentile(p[m, 1], 3)) if m.any() else None


# --- MeshSet rewrite -------------------------------------------------------------------------------------------------------------

def _boxes(lods):
    b = [(p.min(0), p.max(0)) for p in lods]
    return b, (np.min([x[0] for x in b], 0), np.max([x[1] for x in b], 0))


def rebuild(d, meta, name, new_pos):
    """D's MeshSet `d` (meta: its manifest meta) renamed `name` with the new positions per LOD: (data, meta)"""
    rel, rsz, dsize = struct.unpack("<IIQ", meta)
    hs = len(d) - dsize
    if hs != (rel + rsz + 15) & ~15 or hs != hairmesh.header_size(d): raise ValueError("MeshSet: header size")
    lods = hairmesh.parse(d, hs)
    old = [hairmesh.positions(l) for l in lods]
    body = bytearray(d[hs:])
    for l, p in zip(lods, new_pos):
        if p.shape != (l["nv"], 3) or l["decl"][0][0] != 1 or hairmesh.SIZES[l["decl"][0][1]] != 12: raise ValueError("MeshSet: positions")
        body[l["doff"]:l["doff"] + 12 * l["nv"]] = p.astype("<f4").tobytes()
    h = bytearray(d[:hs])
    h, rel = _rename(h, rel, rsz, name); _pad16(h)
    if len(h) != (rel + rsz + 15) & ~15: raise ValueError("MeshSet: renamed header size")
    struct.pack_into("<I", h, 0x78, name_hash(name))
    for i, L in enumerate(hairmesh.lods(h)): struct.pack_into("<I", h, L + 0xB0, name_hash(name + f"_lod{i}"))
    # bounding boxes: per LOD and their union, wherever the header has them (as float triplets: min at +0, max at +0x10)
    ob, ou = _boxes(old); nb, nu = _boxes(new_pos)
    swap = {}
    for (a, b), (c, e) in zip(ob, nb): swap[struct.pack("<3f", *a)] = c; swap[struct.pack("<3f", *b)] = e
    swap[struct.pack("<3f", *ou[0])] = nu[0]; swap[struct.pack("<3f", *ou[1])] = nu[1]
    n = 0
    for o in range(0x10, rel - 12, 4):
        k = bytes(h[o:o + 12])
        if k in swap: struct.pack_into("<3f", h, o, *swap[k]); n += 1
    if n < 2 * len(lods) + 2: raise ValueError(f"MeshSet: {n} bounding box corners found")
    return bytes(h) + bytes(body), struct.pack("<IIQ", rel, rsz, len(body))


def _fit_tris(tris, pos, n):
    """at most n of the triangles: the collapsed ones (zero area: facial hair cards) dropped first, then whole cards, the innermost
    (nearest the mesh's centre, under the others) first; when that would leave under 60 % (a few big sheets), the n largest"""
    t = np.asarray(tris)
    if len(t) <= n: return t, 0
    a = np.linalg.norm(np.cross(pos[t[:, 1]] - pos[t[:, 0]], pos[t[:, 2]] - pos[t[:, 0]]), axis=1)
    t = t[a > 1e-12]
    if len(t) <= n: return t, 0
    lab = cards(t, len(pos))[t[:, 0]]; k = lab.max() + 1
    cen = np.stack([np.bincount(lab, pos[t[:, 0], i], k) for i in range(3)], 1) / np.bincount(lab, minlength=k)[:, None]
    r = np.linalg.norm(cen - pos.mean(0), axis=1)
    cnt = np.bincount(lab, minlength=k); drop, left = set(), len(t)
    for c in np.argsort(r):
        if left <= n: break
        drop.add(int(c)); left -= cnt[c]
    if left >= .6 * n: return t[~np.isin(lab, list(drop))], len(drop)
    # a few big cards (a low LOD is one sheet): its n largest triangles instead
    a = np.linalg.norm(np.cross(pos[t[:, 1]] - pos[t[:, 0]], pos[t[:, 2]] - pos[t[:, 0]]), axis=1)
    return t[np.sort(np.argsort(-a)[:n])], 0


def refill(t, d, new_pos):
    """D's hair (MeshSet `d`, positions new_pos per LOD) poured into T's MeshSet `t`, byte for byte T's layout: its header (name,
    hashes, materials), its vertex and triangle counts per LOD, so every offset is T's.  The game keeps per mesh section draw
    parameters in the bundle's ShaderBlockDepot (res 73312045: !primitiveCount, !startIndex, the vertex streams' offsets), written
    for T's mesh; a mesh of other counts is drawn with T's (the streams after the positions read at T's offsets: the strands' UVs
    land in the atlas' empty texels, the cards are not drawn).  D's vertices keep their order (LOD0's are bound to the head by D's
    wrap, one entry per vertex), T's extra vertices are copies of the first and its extra triangles degenerate (0, 0, 0).  A LOD with
    more triangles than T's loses its innermost cards (LOD1 only: LOD0 must fit).  Returns (data, notes)."""
    tl, dl = hairmesh.parse(t), hairmesh.parse(d)
    if len(tl) != len(dl): raise ValueError("MeshSet: LOD counts differ")
    out, notes, olds = bytearray(t), [], []
    for i, (a, b, p) in enumerate(zip(tl, dl, new_pos)):
        if len(a["sections"]) != 1 or len(b["sections"]) != 1 or a["sections"][0][0] or b["sections"][0][0]:
            raise ValueError("MeshSet: one section from index 0 per LOD expected")
        if a["decl"] != b["decl"]: raise ValueError(f"LOD{i}: vertex formats differ")
        nt, nd, tt = a["nv"], b["nv"], a["sections"][0][1]
        tris = b["tris"]
        if i == 0 and (nd > nt or len(tris) > tt):
            raise ValueError(f"LOD0: the donor's {nd} vertices / {len(tris)} triangles do not fit the target's {nt} / {tt}: another donor")
        if nd > nt:   # a lower LOD: keep the vertices its kept cards use, renumbered (no wrap on it)
            tris, dropped = _fit_tris(tris, p, tt)
            used = np.unique(tris)
            while len(used) > nt:
                tris, dr = _fit_tris(tris, p, len(tris) - 1); dropped += dr; used = np.unique(tris)
            remap = np.full(nd, -1); remap[used] = np.arange(len(used)); tris = remap[tris]; keep = used
        else:
            tris, dropped = _fit_tris(tris, p, tt); keep = np.arange(nd)
        if dropped: notes.append(f"LOD{i}: {dropped} inner cards dropped to fit {tt} triangles")
        elif len(tris) < len(b["tris"]): notes.append(f"LOD{i}: the {len(b['tris']) - len(tris)} smallest triangles dropped to fit {tt}")
        base, o = a["hsize"] + a["doff"], 0
        for u, f in a["decl"]:
            sz = hairmesh.SIZES[f]
            src = np.frombuffer(p.astype("<f4").tobytes() if u == 1 else b["streams"][u][1], np.uint8).reshape(nd, sz)[keep]
            src = np.concatenate([src, np.repeat(src[:1], nt - len(src), 0)])
            out[base + o:base + o + sz * nt] = src.tobytes(); o += sz * nt
        if (o + 15) & ~15 != (a["vb"] + 15) & ~15 or not 0 <= a["ib"] - 6 * tt < 4: raise ValueError(f"LOD{i}: buffer sizes")
        idx = np.zeros((tt, 3), "<u2"); idx[:len(tris)] = tris
        ib = base + ((a["vb"] + 15) & ~15); out[ib:ib + 6 * tt] = idx.tobytes()
        notes.append(f"LOD{i}: {len(keep)} of {nt} vertices, {len(tris)} of {tt} triangles")
        olds.append(hairmesh.positions(a)); new_pos[i] = p[keep]
    # bounding boxes, as in rebuild
    rel = hairmesh.header_size(t)
    ob, ou = _boxes(olds); nb, nu = _boxes(new_pos)
    swap = {}
    for (x, y), (c, e) in zip(ob, nb): swap[struct.pack("<3f", *x)] = c; swap[struct.pack("<3f", *y)] = e
    swap[struct.pack("<3f", *ou[0])] = nu[0]; swap[struct.pack("<3f", *ou[1])] = nu[1]
    n = 0
    for o in range(0x10, rel - 12, 4):
        k = bytes(out[o:o + 12])
        if k in swap: struct.pack_into("<3f", out, o, *swap[k]); n += 1
    if n < 2 * len(tl) + 2: raise ValueError(f"MeshSet: {n} bounding box corners found")
    if len(out) != len(t): raise ValueError("MeshSet: size changed")
    return bytes(out), notes


# --- colour ----------------------------------------------------------------------------------------------------------------------

def recolour(rgba, color, knee=45.0):
    """the strands' colour brought to `color` (its median, over the covered texels), the brightest (tips' highlights) compressed"""
    rgb = rgba[..., :3].astype(np.float32)
    lum = rgb @ np.float32([.299, .587, .114])
    cov = rgba[..., 3] > 96
    ln = knee * np.tanh(lum / knee)
    tgt = np.float32(color); tl = float(tgt @ np.float32([.299, .587, .114]))
    med = float(np.median(ln[cov])) if cov.any() else float(np.median(ln))
    out = (ln * (tl / max(med, 1e-3)))[..., None] * (tgt / tl)
    r = rgba.copy(); r[..., :3] = np.clip(out + .5, 0, 255).astype(np.uint8)
    return r


def read_rgba(z, res_name):
    """RGBA (h, w, 4) of a texture res's first level, as stored (the colour texture's own alpha)"""
    return hairmesh.read_texture(z, res_name)


def encode_texture(rgba, h):
    fmt, bpb = h["format"], FORMATS[h["format"]][1]
    levels = [encode_level(lv, fmt) for lv in mip_chain(rgba, h["w"], h["h"], h["mips"])]
    data = nxtex.nx_chain(levels, h["w"], h["h"], bpb)
    if len(data) != sum(h["mip_sizes"][:h["mips"]]): raise ValueError("texture size")
    return data


# --- main ------------------------------------------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis"); ap.add_argument("items"); ap.add_argument("out")
    ap.add_argument("--donor", required=True); ap.add_argument("--target", required=True)
    ap.add_argument("--base"); ap.add_argument("--name", default="FC27 Visages maison")
    ap.add_argument("--fringe", type=float, default=0.0, help="metres the front-centre strands come down (0.025: mid-forehead)")
    ap.add_argument("--sides", type=float, default=1.0, help="the sides' and back's thickness kept (0.5: half as thick; the top stays)")
    ap.add_argument("--volume", type=float, default=0.0, help="metres of hair over the scalp at most (a soft limit, e.g. 0.04)")
    ap.add_argument("--color", default="", help="R,G,B median colour of the hair (e.g. 26,21,19 black); none: the donor's")
    ap.add_argument("--scan", help="hairscan.py's json: the thickness sculpted per direction to the photos' silhouette, the donor's beard and "
                                   "moustache cards dropped, the fringe brought to the measured one (unless --fringe)")
    ap.add_argument("--keep-beard", action="store_true", help="with --scan: keep the donor's facial hair cards")
    ap.add_argument("--no-fit", dest="fit", action="store_false")
    ap.add_argument("--tocs", default="Patch,Data"); ap.add_argument("--preview")
    ap.add_argument("--save-pos", help="the new hair's LOD0 positions, as a .npy (to measure them)")
    a = ap.parse_args()
    D, T = a.donor, a.target
    tocsel = a.tocs.split(",")

    z = zipfile.ZipFile(a.items); names = set(z.namelist())
    hn = hairmesh.item_names(z)
    for p in (D, T):
        miss = {"hair_mesh", "haircap_mesh", "hair_color", "hair_coeff"} - set(hn.get(p, {}))
        if miss: raise SystemExit(f"{p}: {', '.join(sorted(miss))} not in {a.items}")
    res = {(p, k): hairmesh.read_res(z, hn[p][k]) for p in (D, T) for k in ("hair_mesh", "haircap_mesh", "hair_color", "hair_coeff")}
    for k in ("hair_mesh", "haircap_mesh"):
        if mesh_shape(res[(D, k)]) != mesh_shape(res[(T, k)]): raise SystemExit(f"{k}: LODs or materials differ, {D}'s does not fit {T}'s EBX")
    th = {p: {k: tex_header(res[(p, k)]) for k in ("hair_color", "hair_coeff")} for p in (D, T)}
    for k in ("hair_color", "hair_coeff"):
        x, y = th[D][k], th[T][k]
        if (x["format"], x["w"], x["h"], x["mips"]) != (y["format"], y["w"], y["h"], y["mips"]): raise SystemExit(f"{k}: formats differ")

    # the bundles: T's and D's head bundle copies (the ones holding their hair mesh), their manifests
    rows = [l.split("\t") for l in z.read("items.tsv").decode().splitlines()]
    def bundles(p):
        k = f"/hair_{p}_0_0_mesh"
        return sorted({(r[0], int(r[1])) for r in rows if r[2] == "res" and r[3].endswith(k) and r[0].split("/")[0] in tocsel})
    tb, db = bundles(T), bundles(D)
    if not tb or not db: raise SystemExit("the head bundles are not in items.zip")

    base = zipfile.ZipFile(a.base) if a.base else None
    tocs = {}
    if base:
        root = next(n.split("/romfs/")[0] + "/romfs/" for n in base.namelist() if "/romfs/" in n)
        cas = bytearray(base.read(root + CAS))
        for n in base.namelist():
            if n.endswith(".toc"): tocs[n[len(root):]] = base.read(n)
    elif "files/" + CAS in names: cas = bytearray(z.read("files/" + CAS))
    else: raise SystemExit(f"items.zip has no files/{CAS}: give --base")
    rd = next(p for p in (os.path.join(a.analysis, "romfs"), os.path.join(a.analysis, "tables", "romfs")) if os.path.isdir(p))
    def toc(t):
        if t not in tocs: tocs[t] = open(os.path.join(rd, t), "rb").read()
        return tocs[t]
    def put(data):
        while len(cas) % 16: cas.append(0)
        off = len(cas); cas.extend(data); return off, len(data)
    def manifest(t, bi):
        items = fbtoc.read_block(toc(t), bi)
        if items[0][0] == CAS_ID: return items, Manifest(bytes(cas[items[0][1]:items[0][1] + items[0][2]]))
        mk = f"items/manifest/{t.replace('/', '~')}~{bi}.bin"
        if mk not in names: raise SystemExit(f"items.zip has no manifest for {t} {bi}")
        return items, Manifest(z.read(mk))

    # D's wrap res: their records and manifest entries (any copy: they point at the same data)
    items, man = manifest(*db[0]); ne = len(man.ebx)
    dwrap = {}
    for i, r in enumerate(man.res):
        m = re.search(r"_gpudeformsetting_wrap_(hair|haircap)_to_head_wrap\[0\]\[0\]\[0\]$", r["name"])
        if m and r["type"] == WRAP: dwrap[m.group(1)] = (r, items[1 + ne + i])
    if set(dwrap) != {"hair", "haircap"}: raise SystemExit(f"{D}: its wraps are not in its bundle ({sorted(dwrap)})")
    dmeta = {k: next(r["meta"] for r in man.res if r["name"].endswith(f"/{k}_{D}_0_0_mesh")) for k in ("hair", "haircap")}

    # the fit
    mesh = {(p, k): hairmesh.parse(res[(p, k)]) for p in (D, T) for k in ("hair_mesh", "haircap_mesh")}
    capd = hairmesh.positions(mesh[(D, "haircap_mesh")][0]); capt = hairmesh.positions(mesh[(T, "haircap_mesh")][0])
    hair_new = [hairmesh.positions(l) for l in mesh[(D, "hair_mesh")]]; cap_new = [capd]
    report = []
    if a.fit:
        f = Fit(capd, capt)
        hair_new = [f(p) for p in hair_new]; cap_new = [f(capd)]
        from scipy.spatial import cKDTree
        e0 = cKDTree(capt).query(capd @ f.A.T + f.t)[0].mean(); e1 = cKDTree(capt).query(cap_new[0])[0].mean()
        if a.sides < 1 or a.volume:
            hair_new = [taper(p, cap_new[0], f.c, a.sides, most=a.volume or 1.0) for p in hair_new]
            report.append(f"sides: {a.sides:.0%} of their thickness" + (f", {a.volume * 100:.1f} cm at most" if a.volume else ""))
        report.append(f"fit: {D}'s cap {e0 * 1000:.1f} mm from {T}'s after the affine map, {e1 * 1000:.1f} mm after the radial field")
    head = None
    if a.fringe > 0 or a.preview or a.scan:
        hb = [n for n in names if re.search(rf"[/~][a-z_]*{T}~var_0~head_{T}_0_0_mesh~.*_basemesh_lod0_subset0\.blocks$", n)]
        if len(hb) != 1: raise SystemExit(f"{T}: its base head (basemesh subset0) is not in items.zip")
        b = fbblocks.decode(z.read(hb[0]))[0]; nh, = struct.unpack_from("<I", b, 0)
        head = np.frombuffer(b, "<f4", 3 * nh, 16).reshape(-1, 3)
    if a.scan:
        import json, hairscan
        if not a.fit: raise SystemExit("--scan needs the fit")
        scan = json.load(open(a.scan))
        hl = mesh[(D, "hair_mesh")]
        faces = [np.zeros(l["nv"], bool) for l in hl]
        if not a.keep_beard:
            dropped = []
            for i, l in enumerate(hl):
                lab = cards(l["tris"], l["nv"]); hair_new[i], m = drop_face(hair_new[i], lab)
                dropped.append(f"{len(np.unique(lab[m]))} of {lab.max() + 1}")
                faces[i] = m
            report.append(f"facial hair: {', '.join(dropped)} cards (beard, moustache) collapsed, per LOD")
        fr = hairscan.Frame(np.asarray(head, np.float64), scan["centre_y"])
        hair_new, k, p0, p1 = shape_to(hair_new, hl[0]["tris"], cap_new[0], f.c, fr, scan)
        rms = lambda pr: float(np.sqrt(np.mean((pr - np.array(scan["mm"]))[1:-1] ** 2)))
        report.append(f"scan: silhouette {rms(p0):.1f} -> {rms(p1):.1f} mm rms from the photos'; thickness x{k.min():.2f}..x{k.max():.2f}")
        report.append("  measured " + " ".join(f"{v:.0f}" for v in scan["mm"]))
        report.append("  donor    " + " ".join(f"{v:.0f}" for v in p0))
        report.append("  sculpted " + " ".join(f"{v:.0f}" for v in p1))
        if scan.get("fringe_y") and a.fringe == 0:
            sf = surface(head); old0 = hair_new[0]
            lab0 = cards(hl[0]["tris"], hl[0]["nv"])
            q, n, hl0 = fringe_cards(old0, lab0, scan["fringe_y"], sf, skip=faces[0])
            hair_new = [q] + [transfer(q, old0, p) for p in hair_new[1:]]
            report.append(f"fringe: {n} front cards slid down the forehead, hairline {hl0:.3f} -> tips at {scan['fringe_y']:.3f}")
    if a.fringe > 0:
        s = surface(head)
        if not a.scan: faces = [None] * len(hair_new)
        ref = hair_new[0]; c = (np.abs(ref[:, 0]) < .03) & (ref[:, 2] > np.percentile(ref[:, 2], 90))
        if faces[0] is not None: c &= ~faces[0]
        hair_new = [add_fringe(p, a.fringe, s, cap_new[0], ref=ref if i else None, skip=faces[i], ref_skip=faces[0])
                    for i, p in enumerate(hair_new)]
        report.append(f"fringe: front-centre strands down {a.fringe * 100:.1f} cm (their lowest point {ref[c, 1].min():.3f} -> {hair_new[0][c, 1].min():.3f})")

    if a.save_pos: np.save(a.save_pos, hair_new[0])
    tname = {k: _fullname(res[(T, f"{k}_mesh")]) for k in ("hair", "haircap")}
    # the hair poured into T's own MeshSet (its ShaderBlockDepot's draw parameters stay right); T keeps his haircap and its wrap
    man_t = manifest(*tb[0])[1]
    tmeta = {"hair": next(r["meta"] for r in man_t.res if r["name"].lower() == tname["hair"].lower())}
    try: d, notes = refill(res[(T, "hair_mesh")], res[(D, "hair_mesh")], hair_new)
    except ValueError as e: raise SystemExit(f"hair: {e}")
    new_res = {tname["hair"].lower(): (d, tmeta["hair"])}
    report.append(f"hair_{T}_0_0_mesh: {D}'s strands in {T}'s MeshSet ({'; '.join(notes)}), {len(d)} bytes")
    report.append(f"haircap_{T}_0_0_mesh: {T}'s own")
    cap_new = [capt]

    # textures
    tex = read_rgba(z, hn[D]["hair_color"])
    if a.color:
        tex = recolour(tex, [float(x) for x in a.color.split(",")]); report.append(f"hair_color: recoloured to {a.color}")
    new_chunk = {th[T]["hair_color"]["chunk"]: encode_texture(tex, th[T]["hair_color"]),
                 th[T]["hair_coeff"]["chunk"]: fbblocks.decode(z.read(f"items/chunk/{th[D]['hair_coeff']['chunk']}.blocks"))[0]}
    for g, d in new_chunk.items():
        if len(d) != sum(th[T]["hair_color" if g == th[T]["hair_color"]["chunk"] else "hair_coeff"]["mip_sizes"][:th[T]["hair_color" if g == th[T]["hair_color"]["chunk"] else "hair_coeff"]["mips"]]):
            raise SystemExit(f"chunk {g}: size")

    # T's bundles
    chunk_new = {}
    stored = {}
    for t, bi in tb:
        items, man = manifest(t, bi); ne, nr = len(man.ebx), len(man.res)
        hit = set()
        for i, r in enumerate(man.res):
            n = r["name"].lower()
            if n in new_res:
                d, meta = new_res[n]
                if n not in stored: stored[n] = put(fbblocks.encode_stored(d))
                r["size"] = len(d); r["meta"] = meta
                off, st = stored[n]; items[1 + ne + i] = (CAS_ID, off, st, items[1 + ne + i][3]); hit.add(n)
                continue
            m = re.search(r"_gpudeformsetting_wrap_(hair|haircap)_to_head_wrap\[0\]\[0\]\[0\]$", r["name"])
            if m and r["type"] == WRAP and m.group(1) == "hair":
                dr, it = dwrap[m.group(1)]
                r["size"], r["meta"], r["sha1"] = dr["size"], dr["meta"], dr["sha1"]
                items[1 + ne + i] = (it[0], it[1], it[2], items[1 + ne + i][3]); hit.add(m.group(1) + " wrap")
        for j, c in enumerate(man.chunks):
            if c["id"] in new_chunk:
                if c["id"] not in chunk_new: chunk_new[c["id"]] = put(fbblocks.encode_stored(new_chunk[c["id"]]))
                k = 1 + ne + nr + j; items[k] = (CAS_ID, *chunk_new[c["id"]], items[k][3]); hit.add(c["id"])
        if len(hit) != 4: raise SystemExit(f"{t} {bi}: {len(hit)} of the 4 items found ({sorted(hit)})")
        mo, ms = put(man.build()); items[0] = (CAS_ID, mo, ms, items[0][3])
        tocs[t] = fbtoc.replace_block(toc(t), bi, items)
        report.append(f"{t} bundle {bi}: hair, its wrap ({D}'s), hair textures")
    # the superbundles' chunk tables
    for dp, _, fs in os.walk(rd):
        for fn in fs:
            if not fn.endswith(".toc") or fn == "layout.toc": continue
            t = os.path.relpath(os.path.join(dp, fn), rd).replace(os.sep, "/")
            if t.split("/")[0] not in tocsel: continue
            d = tocs.get(t) or open(os.path.join(dp, fn), "rb").read()
            if len(d) < fbtoc.BODY + 0x40: continue
            tab = fbtoc.chunk_table(d); hit = [g for g in chunk_new if g in tab]
            if not hit: continue
            d = bytearray(d)
            for g in hit: fbtoc.set_chunk(d, tab[g], CAS_ID, *chunk_new[g])
            tocs[t] = bytes(d); report.append(f"{t}: {len(hit)} chunk table records")
    root = f"{a.name}/romfs/"
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as o:
        o.writestr(root + CAS, bytes(cas))
        for t, b in sorted(tocs.items()): o.writestr(root + t, b)
    print(f"{D}'s hair -> {T}")
    for l in report: print("  " + l)
    print(a.out, len(cas), "bytes of cas")

    if a.preview:
        from PIL import Image
        import hairview
        hl, cl = mesh[(D, "hair_mesh")][0], mesh[(T, "haircap_mesh")][0]
        args = (hair_new[0], hl["tris"], hairmesh.uvs(hl), _with_cov(z, hn[D], tex), cap_new[0], cl["tris"], np.asarray(head, np.float64))
        img = hairview.render(*args)
        if a.scan and scan.get("paths"):
            import cv2, hairscan
            fr = hairscan.Frame(np.asarray(head, np.float64), scan["centre_y"])
            front = hairview.front_on_canvas(*args)
            row = [front]
            for p in scan["paths"]:
                if not os.path.exists(p + ".lm.npy"): continue
                ph = hairscan.warp_photo(p, np.array(scan["anchors"]), fr)[0][..., ::-1]
                row.append(ph); row.append((ph * .5 + front * .5).astype(np.uint8))
            strip = np.concatenate(row, 1)
            h = img.shape[0]; strip = np.asarray(Image.fromarray(strip).resize((int(strip.shape[1] * h / strip.shape[0]), h)))
            pad = np.full((h, max(0, strip.shape[1] - img.shape[1]), 3), 237, np.uint8)
            img = np.concatenate([np.concatenate([img, pad], 1)[:, :max(img.shape[1], strip.shape[1])],
                                  np.concatenate([strip, np.full((h, max(0, img.shape[1] - strip.shape[1]), 3), 237, np.uint8)], 1)], 0)
        Image.fromarray(img).save(a.preview); print(a.preview)


def _with_cov(z, names, tex):
    from PIL import Image
    t = tex.copy()
    c = hairmesh.read_texture(z, names["hair_coeff"])
    t[..., 3] = np.asarray(Image.fromarray(c[..., 0]).resize(t.shape[1::-1], Image.BILINEAR))
    return t


if __name__ == "__main__":
    main()
