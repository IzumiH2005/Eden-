# VRS lab: per-tile shading rate chosen from the image the driver can see (the previous output), versus uniform rates.
# Run from this directory: reference frames are cached in cache/.
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scene as S, refcache as R
W, H, TS = S.W, S.H, 8
TH, TW = -(-H // TS), -(-W // TS)
YY, XX = np.mgrid[0:H, 0:W]
RATES = [(1, 1), (2, 1), (1, 2), (2, 2)]
NOM = np.array([1.0, 0.5, 0.5, 0.25])

def shade_fw(sc, cam, f, g, mul):
    h0 = S.H; S.H = h0 / mul           # texture footprint follows the coarse pixel (LOD from the largest derivative)
    try: return S.shade(sc, cam, f, g)
    finally: S.H = h0

def tile_sum(v):
    p = np.zeros((TH * TS, TW * TS) + v.shape[2:]); p[:H, :W] = v
    return p.reshape(TH, TS, TW, TS, *v.shape[2:]).sum((1, 3))
NPT = tile_sum(np.ones((H, W)))
def up(t): return np.repeat(np.repeat(t, TS, 0), TS, 1)[:H, :W]

def coarse(sc, cam, f, g, rx, ry, native):
    """One shading per (coarse pixel, surface) like hardware VRS; returns image and per-pixel invocation share."""
    if (rx, ry) == (1, 1): return native, np.ones((H, W))
    Hb, Wb = H // ry, W // rx
    by, bx = np.mgrid[0:Hb, 0:Wb]
    gc = S.geometry(sc, cam, f, bx * rx + rx / 2, by * ry + ry / 2)
    cc = shade_fw(sc, cam, f, gc, max(rx, ry))
    cup = np.repeat(np.repeat(cc, ry, 0), rx, 1); oup = np.repeat(np.repeat(gc['oid'], ry, 0), rx, 1)
    match = oup == g['oid']
    out = np.where(match[..., None], cup, 0.0)
    inv = np.zeros((H, W))
    blk = (YY // ry) * Wb + XX // rx
    # centre shading counted once per block that uses it
    used = np.zeros(Hb * Wb, bool); used[blk[match]] = True
    first = np.full(Hb * Wb, -1); lin = np.arange(H * W).reshape(H, W)
    order = np.argsort(np.where(match, blk, -1).ravel(), kind='stable')
    bm = blk.ravel()[order]; mm = match.ravel()[order]
    sel = order[mm]; bsel = bm[mm]; u, i0 = np.unique(bsel, return_index=True)
    inv.ravel()[sel[i0]] = 1
    nm = ~match
    if nm.any():
        key = blk[nm].astype(np.int64) * 64 + (g['oid'][nm] + 1)
        idx = lin[nm]
        uk, first_i, inv_k = np.unique(key, return_index=True, return_inverse=True)
        rep = idx[first_i]
        gr = {k: (v.reshape(H * W, *v.shape[2:])[rep] if hasattr(v, 'shape') and v.shape[:2] == (H, W) else v) for k, v in g.items()}
        cr = shade_fw(sc, cam, f, gr, max(rx, ry))
        out[nm] = cr[inv_k]
        inv.ravel()[rep] = 1
    return out, inv

def lum(img): return img @ np.array([0.2126, 0.7152, 0.0722])

def estimate(O, prev_rate, kx=0.0, k22=1.0):
    """Per-tile error of each rate from the previous output. Derivatives taken with the step of the rate that
    produced each tile (a coarse tile is flat inside its blocks, its detail shows between blocks)."""
    sx = np.where(np.isin(prev_rate, (1, 3)), 2, 1); sy = np.where(np.isin(prev_rate, (2, 3)), 2, 1)
    SX, SY = up(sx), up(sy)
    d1x = np.zeros((H, W, 3)); d1x[:, :-1] = O[:, 1:] - O[:, :-1]
    d2x = np.zeros((H, W, 3)); d2x[:, :-2] = (O[:, 2:] - O[:, :-2]) / 2
    d1y = np.zeros((H, W, 3)); d1y[:-1] = O[1:] - O[:-1]
    d2y = np.zeros((H, W, 3)); d2y[:-2] = (O[2:] - O[:-2]) / 2
    dx = np.where((SX == 2)[..., None], d2x, d1x); dy = np.where((SY == 2)[..., None], d2y, d1y)
    ex = tile_sum((dx ** 2).mean(-1)) / NPT / 4; ey = tile_sum((dy ** 2).mean(-1)) / NPT / 4
    return np.stack([np.zeros_like(ex), ex + kx * ey, ey + kx * ex, k22 * (ex + ey)], -1)

def dilate(E):
    P = np.pad(E, ((1, 1), (1, 1), (0, 0)), mode='edge'); out = E.copy()
    for dy in (0, 1, 2):
        for dx in (0, 1, 2): out = np.maximum(out, P[dy:dy + TH, dx:dx + TW])
    return out

def pick_budget(E, budget):
    lo, hi = 1e-9, 1.0
    def ch(l): return np.argmin(E + l * NOM, -1)
    for _ in range(50):
        mid = np.sqrt(lo * hi)
        if NOM[ch(mid)].mean() > budget: lo = mid
        else: hi = mid
    return ch(hi)

def pick_thresh(E, tau, O):
    Lm = tile_sum(lum(O)) / NPT
    lim = (tau * (Lm + 0.05)) ** 2                   # Weber-like: allowed error grows with tile brightness
    ok = E <= lim[..., None]
    c = np.where(ok, NOM, 9.0)
    return np.argmin(c, -1)

def tile_luma(O): return tile_sum(lum(O)) / NPT
def global_shift(L1, L2, R=4):
    """Integer tile shift s with L1(x) ~ L2(x - s), by least mean absolute difference over the overlap."""
    best = (1e9, 0, 0)
    for sy in range(-R, R + 1):
        for sx in range(-R, R + 1):
            a = L1[max(sy, 0):TH + min(sy, 0), max(sx, 0):TW + min(sx, 0)]
            b = L2[max(-sy, 0):TH + min(-sy, 0), max(-sx, 0):TW + min(-sx, 0)]
            d = np.mean(np.abs(a - b)) + 1e-4 * (abs(sx) + abs(sy))
            if d < best[0]: best = (d, sx, sy)
    return best[1], best[2]
def shift_map(E, sx, sy):
    """E(x - s), edges replicated."""
    iy = np.clip(np.arange(TH) - sy, 0, TH - 1); ix = np.clip(np.arange(TW) - sx, 0, TW - 1)
    return E[iy][:, ix]
