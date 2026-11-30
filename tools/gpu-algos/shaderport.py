# Bit-for-bit structure of the GPU analysis shader (radv_meta_xclipse_cvrs.c) in numpy, float32,
# compared with the lab estimator vrslab.estimate + pick_thresh (kx=0.5, k22=1.1).
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vrslab import *
f32 = np.float32
LW = np.array([0.2126, 0.7152, 0.0722], f32)

def shader(img, prev_vk, tau, have_prev):
    h, w = img.shape[:2]; th, tw = -(-h // 8), -(-w // 8)
    img = img.astype(f32); out = np.zeros((th, tw), int)
    sq = lambda d: (d * d).sum(-1) * f32(1 / 3)
    for ty in range(th):
        for tx in range(tw):
            x0, y0 = tx * 8, ty * 8
            mx = np.array([1 if x0 + i < w else 0 for i in range(10)], f32)
            my = np.array([1 if y0 + i < h else 0 for i in range(10)], f32)
            cx = np.minimum(np.arange(10) + x0, w - 1); cy = np.minimum(np.arange(10) + y0, h - 1)
            P = img[cy][:, cx]                                    # 10x10x3
            s1x = s2x = s1y = s2y = ls = f32(0)
            for r in range(10):
                cur = P[r]
                if r < 8:
                    a1 = (sq(cur[1:9] - cur[0:8]) * mx[1:9]).sum(dtype=f32)
                    a2 = (sq((cur[2:10] - cur[0:8]) * f32(.5)) * mx[2:10]).sum(dtype=f32)
                    al = ((cur[0:8] @ LW) * mx[0:8]).sum(dtype=f32)
                    s1x += a1 * my[r]; s2x += a2 * my[r]; ls += al * my[r]
                if 1 <= r <= 8: s1y += (sq(cur[0:8] - P[r - 1][0:8]) * mx[0:8]).sum(dtype=f32) * my[r]
                if r >= 2:      s2y += (sq((cur[0:8] - P[r - 2][0:8]) * f32(.5)) * mx[0:8]).sum(dtype=f32) * my[r]
            n = mx[:8].sum() * my[:8].sum(); inv4 = f32(1) / (n * 4)
            p = prev_vk[ty, tx] if have_prev else 0
            ex = (s2x if p & 4 else s1x) * inv4; ey = (s2y if p & 1 else s1y) * inv4
            lim = (f32(tau) * (ls / n + f32(.05))) ** 2
            rate = 0
            if lim >= ey + f32(.5) * ex: rate = 1
            if lim >= ex + f32(.5) * ey: rate = 4
            if lim >= f32(1.1) * (ex + ey): rate = 5
            out[ty, tx] = rate
    return out

VK = np.array([0, 4, 1, 5]); PY = {0: 0, 4: 1, 1: 2, 5: 3}
sc = S.Scene(); rng = np.random.default_rng(1)
tot = mism = edge_m = 0
for kind in ('walk', 'fast'):
    for f in (14, 17):
        nat = R.native('base', sc, kind, f).astype(np.float64)
        prev_py = rng.integers(0, 4, (TH, TW))
        for tau in (0.01, 0.02, 0.04):
            ref = pick_thresh(estimate(nat, prev_py, 0.5, 1.1), tau, nat)
            got = np.vectorize(PY.get)(shader(nat, VK[prev_py], tau, True))
            d = ref != got; tot += d.size; mism += d.sum()
            interior = np.zeros_like(d); interior[:-1, :-1] = True   # last row/col of tiles are the partial ones
            edge_m += (d & ~interior).sum()
            print(kind, f, tau, 'taux identiques %.2f%%' % (100 - 100 * d.mean()), 'diff interieures', (d & interior).sum(), 'bord', (d & ~interior).sum())
print('image %dx%d, tuiles %d, ecarts %d dont bord %d' % (W, H, tot, mism, edge_m))
