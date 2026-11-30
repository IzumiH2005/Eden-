# Vigie detector: finds short-lived excursions in the presented images, the signature of flicker.
# A low-resolution copy of each distinct present is kept for the last few presents. After compensating the
# global image shift (camera rotation), a pixel of present B is suspect when it lies outside the local range
# (min..max over a small neighbourhood, which absorbs sub-pixel motion like a TAA clamp) of the present before
# AND of the present after, on the same side, while those two agree with each other.
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flicklab as F

LUMA = np.array([0.2126, 0.7152, 0.0722])

def lowres(img, D):
    h, w = img.shape[0] // D, img.shape[1] // D
    return img[:h * D, :w * D].reshape(h, D, w, D, -1).mean((1, 3))

def warp(L, g):
    """L(x - g), edges replicated. g = (gy, gx) integers."""
    h, w = L.shape[:2]
    iy = np.clip(np.arange(h) - g[0], 0, h - 1); ix = np.clip(np.arange(w) - g[1], 0, w - 1)
    return L[iy][:, ix]

def mad_shift(a, b, cy, cx, R):
    """Integer shift g near (cy, cx) minimising mean |b(x) - a(x - g)| over the overlap."""
    h, w = a.shape
    best = (1e9, cy, cx)
    for gy in range(cy - R, cy + R + 1):
        for gx in range(cx - R, cx + R + 1):
            if abs(gy) >= h // 2 or abs(gx) >= w // 2: continue
            bb = b[max(gy, 0):h + min(gy, 0), max(gx, 0):w + min(gx, 0)]
            aa = a[max(-gy, 0):h + min(-gy, 0), max(-gx, 0):w + min(-gx, 0)]
            d = np.mean(np.abs(bb - aa)) + 1e-4 * (abs(gy) + abs(gx))
            if d < best[0]: best = (d, gy, gx)
    return best[1], best[2]

def down2(a):
    h, w = a.shape[0] // 2, a.shape[1] // 2
    return a[:2 * h, :2 * w].reshape(h, 2, w, 2).mean((1, 3))

def global_shift(Lp, Lc, levels=2, R0=4):
    """Coarse to fine: +-R0 at the coarsest level (2^levels smaller), +-1 at each finer level."""
    a = [Lp @ LUMA]; b = [Lc @ LUMA]
    for _ in range(levels):
        a.append(down2(a[-1])); b.append(down2(b[-1]))
    gy, gx = mad_shift(a[-1], b[-1], 0, 0, R0)
    for lv in range(levels - 1, -1, -1):
        gy, gx = mad_shift(a[lv], b[lv], 2 * gy, 2 * gx, 1)
    return gy, gx

def minmax(L, r):
    if r == 0: return L, L
    P = np.pad(L, ((r, r), (r, r), (0, 0)), mode='edge')
    h, w = L.shape[:2]
    lo = L.copy(); hi = L.copy()
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            v = P[dy:dy + h, dx:dx + w]; lo = np.minimum(lo, v); hi = np.maximum(hi, v)
    return lo, hi

def violation(x, lo, hi):
    return np.where(x > hi, x - hi, np.where(x < lo, x - lo, 0.0))

def block_vectors(B, A, g, R, BS):
    """Per BS x BS block of B, the integer vector v (around the global shift g) minimising the block's
    mean |luma B(x) - luma A(x - v)|. A periodic texture may match an alias: that still explains B."""
    lb, la = B @ LUMA, A @ LUMA
    h, w = lb.shape; bh, bw = -(-h // BS), -(-w // BS)
    best = np.full((bh, bw), np.inf); V = np.zeros((bh, bw, 2), int)
    for dy in range(-R, R + 1):
        for dx in range(-R, R + 1):
            v = (g[0] + dy, g[1] + dx)
            e = np.abs(lb - warp(la, v))
            p = np.zeros((bh * BS, bw * BS)); p[:h, :w] = e
            c = p.reshape(bh, BS, bw, BS).sum((1, 3)) + 1e-3 * (abs(dy) + abs(dx))
            m = c < best; best[m] = c[m]; V[m] = v
    return V

def mc_violation(B, A, V, BS, r):
    """Signed per-channel distance of B to the local range of A, A displaced by the vector of the pixel's
    block or of one of its 8 neighbour blocks, whichever explains B best. Returns (violation, lo, hi)."""
    h, w = B.shape[:2]; bh, bw = V.shape[:2]
    lo, hi = minmax(A, r)
    yy, xx = np.mgrid[0:h, 0:w]
    by, bx = yy // BS, xx // BS
    bestd = np.full((h, w), np.inf); out = np.zeros_like(B); olo = np.zeros_like(B); ohi = np.zeros_like(B)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            vb = V[np.clip(by + oy, 0, bh - 1), np.clip(bx + ox, 0, bw - 1)]
            sy = np.clip(yy - vb[..., 0], 0, h - 1); sx = np.clip(xx - vb[..., 1], 0, w - 1)
            l, u = lo[sy, sx], hi[sy, sx]
            vi = violation(B, l, u); d = np.abs(vi).mean(-1)
            m = d < bestd
            bestd[m] = d[m]; out[m] = vi[m]; olo[m] = l[m]; ohi[m] = u[m]
    return out, olo, ohi

class Vigie:
    def __init__(self, D=2, r=1, kappa=1.0, delta=0.05, spans=1, delta2=None, minpix=1, dup=0.002, photo=False,
                 R=0, BS=8):
        self.D, self.r, self.kappa, self.delta, self.spans = D, r, kappa, delta, spans
        self.R, self.BS = R, BS
        self.delta2 = delta if delta2 is None else delta2
        self.minpix, self.dup, self.photo = minpix, dup, photo
        self.hist = []          # (present index, low-res image, shift from the previous kept image)
        self.out = {}           # present index -> flag mask (low-res)
    def _score(self, B, A, C, loA, hiA, loC, hiC):
        vA = violation(B, loA, hiA); vC = violation(B, loC, hiC)
        same = (np.sign(vA) == np.sign(vC)) & (vA != 0)
        return np.where(same, np.minimum(np.abs(vA), np.abs(vC)), 0.0).mean(-1)
    def step(self, p, img):
        L = lowres(img, self.D)
        if self.hist and np.abs(L - self.hist[-1][1]).max() < self.dup:
            return                                   # same image presented again: history unchanged
        g = global_shift(self.hist[-1][1], L) if self.hist else (0, 0)
        if self.hist and self.photo:
            pass
        self.hist.append((p, L, g)); self.hist = self.hist[-(self.spans + 2):]
        n = len(self.hist)
        for k in range(1, self.spans + 1):
            if n < k + 2: break
            # align A (oldest), B_1..B_k, C (newest) to the frame of B_k
            frames = self.hist[n - k - 2:]
            Cn = frames[-1]; Bk = frames[-2]
            C = warp(Cn[1], (-Cn[2][0], -Cn[2][1]))
            al = [None] * (k + 1)                     # al[j]: frame j aligned to B_k
            acc = (0, 0)
            for j in range(k, -1, -1):
                al[j] = warp(frames[j][1], acc)
                acc = (acc[0] + frames[j][2][0], acc[1] + frames[j][2][1])
            A = al[0]
            if self.R > 0:                            # local motion: vectors per block, on top of the global shift
                B = al[k]
                VA = block_vectors(B, A, (0, 0), self.R, self.BS); VC = block_vectors(B, C, (0, 0), self.R, self.BS)
                score = None
                for j in range(1, k + 1):
                    vA, loA, hiA = mc_violation(al[j], A, VA, self.BS, self.r)
                    vC, loC, hiC = mc_violation(al[j], C, VC, self.BS, self.r)
                    same = (np.sign(vA) == np.sign(vC)) & (vA != 0)
                    s = np.where(same, np.minimum(np.abs(vA), np.abs(vC)), 0.0).mean(-1)
                    sg = np.where(same, np.sign(vA) * np.minimum(np.abs(vA), np.abs(vC)), 0.0).mean(-1)
                    score = s if score is None else np.minimum(score, s)
                    self.sign = np.sign(sg)        # +1: the excursion adds light, -1: it removes light
                # A and C agree: A's displaced range against C's displaced range
                dAC = np.maximum(0, np.maximum(loA - hiC, loC - hiA)).mean(-1)
            else:
                loA, hiA = minmax(A, self.r); loC, hiC = minmax(C, self.r)
                score = None
                for j in range(1, k + 1):
                    s = self._score(al[j], A, C, loA, hiA, loC, hiC)
                    score = s if score is None else np.minimum(score, s)
                dAC = np.minimum(np.abs(violation(C, loA, hiA)).mean(-1), np.abs(violation(A, loC, hiC)).mean(-1))
            marg = score - self.kappa * dAC
            flag = marg > (self.delta if k == 1 else self.delta2)
            if getattr(self, 'keep', False):
                self.marg = getattr(self, 'marg', {}); self.sgn = getattr(self, 'sgn', {})
                self.marg[Bk[0]] = np.maximum(self.marg.get(Bk[0], marg), marg); self.sgn[Bk[0]] = getattr(self, 'sign', np.zeros_like(marg))
            if self.minpix > 1: flag = drop_small(flag, self.minpix)
            # flags are expressed in the frame of B_k, i.e. the present before the newest one
            pk = Bk[0]
            self.out[pk] = self.out.get(pk, np.zeros_like(flag)) | flag
    def cost(self):
        return 1.0

def label(m):
    """8-connected labels (flood fill)."""
    lab = np.zeros(m.shape, np.int32); n = 0
    h, w = m.shape
    for y0, x0 in zip(*np.nonzero(m)):
        if lab[y0, x0]: continue
        n += 1; st = [(y0, x0)]; lab[y0, x0] = n
        while st:
            y, x = st.pop()
            for yy in (y - 1, y, y + 1):
                for xx in (x - 1, x, x + 1):
                    if 0 <= yy < h and 0 <= xx < w and m[yy, xx] and not lab[yy, xx]:
                        lab[yy, xx] = n; st.append((yy, xx))
    return lab, n

def drop_small(m, k):
    lab, n = label(m)
    if n == 0: return m
    cnt = np.bincount(lab.ravel())
    keep = cnt >= k; keep[0] = False
    return keep[lab]

def clusters(m):
    return label(m)[1]

def to_tiles(m, D, T):
    """Low-res mask (D px per cell) to T px tiles of the lab image."""
    k = T // D
    th, tw = F.H // T, F.W // T
    return m[:th * k, :tw * k].reshape(th, k, tw, k).any((1, 3))
