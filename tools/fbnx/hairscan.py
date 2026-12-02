#!/usr/bin/env python3
"""hairscan: measure a haircut on photos, in the game head's frame, for hairswap.py --scan.

Each photo is brought into the frame of the player's base head (basemesh subset0 of his head, its eyes subset1, mouth subset2) by a
similarity transform on three MediaPipe landmarks (both iris centres, the mouth centre: facelm.py's .lm.npy).  The hair is then found
in the head's frontal view: dark, textured (local deviation of the luminance), not the backdrop's blue, within `--reach` mm of the
head's outline, above the brows, and touching the head.  Per frontal angle (0: up, +-90: level with the eyes' centre, the sign the
viewer's side), the 97th percentile of how far the hair stands out of the head's outline is the haircut's thickness there; the lowest
hair over the middle of the forehead is its fringe.  Several photos: their per angle median, the weights of --weights.

  python hairscan.py <items.zip> <target id> <out.json> photo.jpg [photo.jpg ...] [--weights 1,1] [--check scan.jpg]
                     [--dark 0.22] [--texture 0.03]
  (each photo's <name>.lm.npy, from facelm.py, next to it)
"""
import argparse, json, os, re, struct, sys, zipfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbblocks

S = 2000                      # pixels per metre of the frontal canvas
X0, X1, YTOP, YBOT = -.15, .15, 1.98, 1.48
ANGLES = list(range(-100, 101, 10))


def base_head(z, pid):
    """the player's base head subsets 0 (head), 1 (eyes), 2 (mouth): positions (n, 3) each"""
    out = {}
    for n in z.namelist():
        m = re.search(rf"[/~][a-z_]*{pid}~var_0~head_{pid}_0_0_mesh~.*_basemesh_lod0_subset([012])\.blocks$", n)
        if m:
            b = fbblocks.decode(z.read(n))[0]; k, = struct.unpack_from("<I", b, 0)
            out[int(m.group(1))] = np.frombuffer(b, "<f4", 3 * k, 16).reshape(-1, 3).astype(np.float64)
    if set(out) != {0, 1, 2}: raise SystemExit(f"{pid}: his base head subsets 0-2 are not in items.zip ({sorted(out)})")
    return out[0], out[1], out[2]


def anchors(eyes, mouth):
    """the eyes' centres (viewer's left first: the head's -x) and the mouth's centre, (x, y)"""
    l, r = eyes[eyes[:, 0] < 0], eyes[eyes[:, 0] > 0]
    return np.array([l[:, :2].mean(0), r[:, :2].mean(0), mouth[:, :2].mean(0)])


def canvas(x, y):
    return np.stack([(np.asarray(x) - X0) * S, (YTOP - np.asarray(y)) * S], -1)


def similarity(src, dst):
    A, b = [], []
    for (x, y), (u, v) in zip(src, dst): A += [[x, -y, 1, 0], [y, x, 0, 1]]; b += [u, v]
    a, c, tx, ty = np.linalg.lstsq(np.array(A, float), np.array(b, float), rcond=None)[0]
    return np.array([[a, -c, tx], [c, a, ty]])


class Frame:
    """the frontal canvas of the head: its outline, the distance out of it (mm), each pixel's frontal angle"""
    def __init__(self, head, centre_y=1.75):
        import cv2
        self.W, self.H = int((X1 - X0) * S), int((YTOP - YBOT) * S)
        self.inside = np.zeros((self.H, self.W), np.uint8)
        cv2.fillPoly(self.inside, [cv2.convexHull(canvas(head[:, 0], head[:, 1]).astype(np.int32))], 1)
        self.dist = cv2.distanceTransform(1 - self.inside, cv2.DIST_L2, 5) / S * 1000
        self.c = canvas(0, centre_y)
        self.ang = np.degrees(np.arctan2(np.arange(self.W)[None] - self.c[0], self.c[1] - np.arange(self.H)[:, None]))

    def row(self, y): return int(round((YTOP - y) * S))

    def profile(self, mask, min_px=30):
        out = []
        for a in ANGLES:
            sel = mask & (np.abs(self.ang - a) < 3)
            out.append(float(np.percentile(self.dist[sel], 97)) if sel.sum() > min_px else 0.0)
        return np.array(out)

    def fringe(self, mask, half_width=.015):
        """the lowest hair over the middle of the forehead (y, metres), the 10th percentile of its columns' lowest pixel"""
        x0, x1 = int((-half_width - X0) * S), int((half_width - X0) * S)
        low = [np.nonzero(mask[:, x])[0].max() for x in range(x0, x1) if mask[:, x].any()]
        return YTOP - np.percentile(low, 90) / S if low else None


def warp_photo(path, A, frame):
    """the photo (BGR) in the frame's canvas: its irises and mouth centre (facelm.py's landmarks) on the head's eyes and mouth A;
    and the similarity used"""
    import cv2
    L = np.load(path + ".lm.npy")[:, :2]
    e1, e2 = L[468], L[473]; el, er = (e1, e2) if e1[0] < e2[0] else (e2, e1)
    M = similarity(np.array([el, er, (L[13] + L[14]) / 2]), canvas(A[:, 0], A[:, 1]))
    return cv2.warpAffine(cv2.imread(path), M, (frame.W, frame.H), flags=cv2.INTER_CUBIC, borderValue=(0, 0, 0)), M


def mesh_mask(frame, pos, tris, brow_y=None):
    """a hair mesh's frontal silhouette on the canvas (its triangles filled), above brow_y"""
    import cv2
    m = np.zeros((frame.H, frame.W), np.uint8); q = np.round(canvas(pos[:, 0], pos[:, 1])).astype(np.int32)
    cv2.fillPoly(m, list(q[tris]), 1)
    if brow_y is not None: m[frame.row(brow_y):] = 0
    return m > 0


def hair_mask(img, frame, brow_y, dark=.22, texture=.03, reach=70):
    import cv2
    w = img.astype(np.float32) / 255
    b, g, r = w[..., 0], w[..., 1], w[..., 2]
    lum = .299 * r + .587 * g + .114 * b
    mu = cv2.blur(lum, (9, 9)); sd = np.sqrt(np.maximum(cv2.blur(lum * lum, (9, 9)) - mu * mu, 0))
    m = (lum < dark) & ((b - r) < .06) & ((sd > texture) | (frame.dist < 20)) & (frame.dist < reach)
    m &= np.arange(frame.H)[:, None] < frame.row(brow_y)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    _, lab = cv2.connectedComponents(m | frame.inside)
    cx, cy = int(frame.c[0]), frame.row(brow_y + .06)
    return (lab == lab[cy, cx]) & (m > 0)


def main():
    import cv2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items"); ap.add_argument("target"); ap.add_argument("out"); ap.add_argument("photos", nargs="+")
    ap.add_argument("--weights", default=""); ap.add_argument("--check")
    ap.add_argument("--dark", type=float, default=.22, help="luminance under which a pixel may be hair (0-1)")
    ap.add_argument("--texture", type=float, default=.03, help="local luminance deviation over which a dark pixel is hair, not a shadow")
    ap.add_argument("--reach", type=float, default=70, help="mm out of the head's outline the hair may go")
    a = ap.parse_args()
    head, eyes, mouth = base_head(zipfile.ZipFile(a.items), a.target)
    A = anchors(eyes, mouth); brow = A[:2, 1].mean() + .026
    fr = Frame(head, centre_y=A[:2, 1].mean() + .022)
    wts = np.array([float(x) for x in a.weights.split(",")]) if a.weights else np.ones(len(a.photos))
    profs, fringes, vis = [], [], []
    for p in a.photos:
        img, M = warp_photo(p, A, fr)
        m = hair_mask(img, fr, brow, a.dark, a.texture, a.reach)
        pr = fr.profile(m); fy = fr.fringe(m)
        profs.append(pr); fringes.append(fy)
        print(os.path.basename(p), "scale", round(1000 / S / np.hypot(*M[:, 0]), 3), "mm/px; fringe", None if fy is None else round(fy, 4))
        print("  ", pr.round(1).tolist())
        v = img.copy(); v[m] = (v[m] * .5 + np.array([0, 0, 255]) * .5).astype(np.uint8)
        v[cv2.Canny(fr.inside * 255, 50, 150) > 0] = (0, 255, 0); vis.append(v)
    P = np.array(profs)
    # a weighted median per angle
    med = []
    for k in range(P.shape[1]):
        o = np.argsort(P[:, k]); cw = np.cumsum(wts[o]); med.append(P[o, k][np.searchsorted(cw, cw[-1] / 2)])
    med = np.array(med); sym = (med + med[::-1]) / 2
    fy = [f for f in fringes if f is not None]
    res = dict(angles=ANGLES, mm=sym.round(1).tolist(), mm_raw=med.round(1).tolist(), fringe_y=float(np.median(fy)) if fy else None,
               brow_y=round(float(brow), 4), centre_y=round(float(A[:2, 1].mean() + .022), 4),
               anchors=A.round(5).tolist(), paths=[os.path.abspath(p) for p in a.photos], photos={os.path.basename(p): pr.round(1).tolist() for p, pr in zip(a.photos, profs)})
    json.dump(res, open(a.out, "w"), indent=1)
    print("profile", res["mm"], "fringe", res["fringe_y"]); print(a.out)
    if a.check: cv2.imwrite(a.check, np.hstack(vis)); print(a.check)


if __name__ == "__main__":
    main()
