import numpy as np, scene as S
from sampling import bilinear, nearest, catmull
SEQS = {'bayer': [(0, 0), (1, 1), (1, 0), (0, 1)], 'raster': [(0, 0), (1, 0), (0, 1), (1, 1)],
        'zig': [(0, 0), (1, 1), (0, 1), (1, 0)]}
YY, XX = np.mgrid[0:S.H, 0:S.W]

def sub(g, m):
    return {k: (v[m] if hasattr(v, 'shape') and v.shape[:2] == (S.H, S.W) else v) for k, v in g.items()}

def shade_mask(sc, cam, f, g, m):
    out = np.zeros((S.H, S.W, 3)); out[m] = S.shade(sc, cam, f, sub(g, m)); return out

def fill_from_fresh(fresh_img, fresh, oid):
    """Spatial fill of a pixel from the fresh samples of its 3x3 neighbourhood with the same surface id."""
    acc = np.zeros(fresh_img.shape); wsum = np.zeros(oid.shape); anyacc = np.zeros(fresh_img.shape); anyw = np.zeros(oid.shape)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            fr = np.roll(np.roll(fresh, dy, 0), dx, 1); im = np.roll(np.roll(fresh_img, dy, 0), dx, 1)
            oo = np.roll(np.roll(oid, dy, 0), dx, 1)
            w = fr * (1.0 if dx == 0 or dy == 0 else 0.7)
            same = w * (oo == oid)
            acc += im * same[..., None]; wsum += same
            anyacc += im * w[..., None]; anyw += w
    return np.where((wsum > 0)[..., None], acc / np.maximum(wsum, 1e-9)[..., None], anyacc / np.maximum(anyw, 1e-9)[..., None])

class Remanence:
    def __init__(self, sc, kind, seq='bayer', sampler='catmull', motion=True, clamp=False, ztol=0.02):
        self.sc, self.kind, self.seq, self.motion, self.clamp, self.ztol = sc, kind, SEQS[seq], motion, clamp, ztol
        self.sample = dict(bilinear=bilinear, nearest=nearest, catmull=catmull)[sampler]
        self.hist = None
    def validity(self, g, qx, qy, qz):
        # same surface (the driver knows the draw), and depth within the local depth slope of the history
        ho = nearest(self.hoid, qx, qy); hz = bilinear(self.hz, qx, qy)
        gx = np.abs(np.diff(self.hz, axis=1, append=self.hz[:, -1:])); gy = np.abs(np.diff(self.hz, axis=0, append=self.hz[-1:]))
        slope = nearest(np.maximum(gx, gy), qx, qy)
        onscreen = (qx >= 0) & (qx < S.W) & (qy >= 0) & (qy < S.H)
        sky = g['oid'] < 0
        return onscreen & (ho == g['oid']) & (sky | (np.abs(hz - qz) <= self.ztol * np.maximum(qz, 1e-3) + slope))
    def start(self, f):
        cam = S.path(self.kind, f)
        c, g = S.render_full(self.sc, cam, f)
        self.hist, self.hz, self.hoid = c, g['z'], g['oid']
    def frame(self, f):
        cam, camp = S.path(self.kind, f), S.path(self.kind, f - 1)
        g = S.geometry(self.sc, cam, f, XX + 0.5, YY + 0.5)       # cheap: depth, surface id, exact motion
        ox, oy = self.seq[f % len(self.seq)]
        fresh = ((XX % 2) == ox) & ((YY % 2) == oy)
        new = shade_mask(self.sc, cam, f, g, fresh)                  # expensive: 1 pixel in 4
        if self.motion:
            qx, qy, qz = S.project(camp, g['Xp'])
        else:
            qx, qy, qz = XX + 0.5, YY + 0.5, g['z']
        h = self.sample(self.hist, qx, qy)
        valid = self.validity(g, qx, qy, qz)
        fill = fill_from_fresh(new, fresh, g['oid'])
        if self.clamp:
            lo = np.full(new.shape, 9.0); hi = np.full(new.shape, -9.0)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    fr = np.roll(np.roll(fresh, dy, 0), dx, 1)[..., None]; im = np.roll(np.roll(new, dy, 0), dx, 1)
                    lo = np.where(fr, np.minimum(lo, im), lo); hi = np.where(fr, np.maximum(hi, im), hi)
            h = np.clip(h, lo, hi)
        out = np.where(fresh[..., None], new, np.where(valid[..., None], h, fill))
        self.hist, self.hz, self.hoid = out, g['z'], g['oid']
        return out, dict(valid=np.mean(valid & ~fresh) / max(np.mean(~fresh), 1e-9))

def halfres(sc, kind, f):
    cam = S.path(kind, f)
    px, py = np.mgrid[0:S.H // 2, 0:S.W // 2][::-1].astype(np.float64)
    px, py = px * 2 + 1.0, py * 2 + 1.0                       # block centres
    g = S.geometry(sc, cam, f, px, py); c = S.shade(sc, cam, f, g)
    # bilinear upsample of the half-res image (its texel centres at full-res 2i+1)
    return upsample(c, 2)

def upsample(c, k):
    h, w = c.shape[:2]
    fx = np.clip((XX + 0.5) / k - 0.5, 0, w - 1.001); fy = np.clip((YY + 0.5) / k - 0.5, 0, h - 1.001)
    x0 = np.floor(fx).astype(int); y0 = np.floor(fy).astype(int); ax = (fx - x0)[..., None]; ay = (fy - y0)[..., None]
    return (c[y0, x0] * (1 - ax) + c[y0, x0 + 1] * ax) * (1 - ay) + (c[y0 + 1, x0] * (1 - ax) + c[y0 + 1, x0 + 1] * ax) * ay

BIG = 1000
class AgeDirected(Remanence):
    """Each 2x2 block shades the pixel whose information is the oldest (a newly visible pixel counts as infinitely old)."""
    per_block = 1
    def start(self, f):
        super().start(f); self.age = np.zeros((S.H, S.W), int)
    def frame(self, f):
        cam, camp = S.path(self.kind, f), S.path(self.kind, f - 1)
        g = S.geometry(self.sc, cam, f, XX + 0.5, YY + 0.5)
        qx, qy, qz = S.project(camp, g['Xp'])
        valid = self.validity(g, qx, qy, qz)
        age = np.where(valid, nearest(self.age, qx, qy) + 1, BIG)
        # tie-break: the base rotating order gives each position a small bonus in turn
        ox, oy = self.seq[f % len(self.seq)]
        score = age * 4 + (((XX % 2) == ox) & ((YY % 2) == oy)) * 2 + (((XX + YY + f) % 2) == 0)
        blk = score.reshape(S.H // 2, 2, S.W // 2, 2).transpose(0, 2, 1, 3).reshape(S.H // 2, S.W // 2, 4)
        pick = np.argsort(-blk, -1)[..., :self.per_block]
        fresh = np.zeros((S.H // 2, S.W // 2, 4), bool)
        np.put_along_axis(fresh, pick, True, -1)
        fresh = fresh.reshape(S.H // 2, S.W // 2, 2, 2).transpose(0, 2, 1, 3).reshape(S.H, S.W)
        new = shade_mask(self.sc, cam, f, g, fresh)
        h = self.sample(self.hist, qx, qy)
        fill = fill_from_fresh(new, fresh, g['oid'])
        out = np.where(fresh[..., None], new, np.where(valid[..., None], h, fill))
        self.hist, self.hz, self.hoid = out, g['z'], g['oid']
        self.age = np.where(fresh, 0, np.where(valid, age, 50))
        return out, dict(valid=np.mean(valid & ~fresh) / max(np.mean(~fresh), 1e-9), maxage=np.percentile(self.age, 99))

def jitter_seq(kind, n, a1=None, a2=None):
    if kind == 'none': return 0.0, 0.0
    if kind == 'r2':   # additive recurrence; plastic-number constants unless given
        a1 = 0.7548776662466927 if a1 is None else a1; a2 = 0.5698402909980532 if a2 is None else a2
        return ((0.5 + n * a1) % 1) - 0.5, ((0.5 + n * a2) % 1) - 0.5
    if kind == 'halton':
        def hal(i, b):
            f, r = 1.0, 0.0
            while i > 0: f /= b; r += f * (i % b); i //= b
            return r
        return hal(n + 1, 2) - 0.5, hal(n + 1, 3) - 0.5
    raise ValueError(kind)

class AgeJitter(AgeDirected):
    """Age-directed refresh, fresh samples taken at a sub-pixel jittered point and blended into a valid history."""
    alpha, jit, a1, a2 = 0.5, 'r2', None, None
    def frame(self, f):
        cam, camp = S.path(self.kind, f), S.path(self.kind, f - 1)
        g = S.geometry(self.sc, cam, f, XX + 0.5, YY + 0.5)
        qx, qy, qz = S.project(camp, g['Xp'])
        valid = self.validity(g, qx, qy, qz)
        age = np.where(valid, nearest(self.age, qx, qy) + 1, BIG)
        ox, oy = self.seq[f % len(self.seq)]
        score = age * 4 + (((XX % 2) == ox) & ((YY % 2) == oy)) * 2 + (((XX + YY + f) % 2) == 0)
        blk = score.reshape(S.H // 2, 2, S.W // 2, 2).transpose(0, 2, 1, 3).reshape(S.H // 2, S.W // 2, 4)
        pick = np.argsort(-blk, -1)[..., :self.per_block]
        fresh = np.zeros((S.H // 2, S.W // 2, 4), bool); np.put_along_axis(fresh, pick, True, -1)
        fresh = fresh.reshape(S.H // 2, S.W // 2, 2, 2).transpose(0, 2, 1, 3).reshape(S.H, S.W)
        jx, jy = jitter_seq(self.jit, f, self.a1, self.a2)
        gj = S.geometry(self.sc, cam, f, XX[fresh] + 0.5 + jx, YY[fresh] + 0.5 + jy)
        new = np.zeros((S.H, S.W, 3)); new[fresh] = S.shade(self.sc, cam, f, gj)
        h = self.sample(self.hist, qx, qy)
        fill = fill_from_fresh(new, fresh, g['oid'])
        blend = np.where(valid[..., None], self.alpha * new + (1 - self.alpha) * h, new)
        out = np.where(fresh[..., None], blend, np.where(valid[..., None], h, fill))
        self.hist, self.hz, self.hoid = out, g['z'], g['oid']
        self.age = np.where(fresh, 0, np.where(valid, age, 50))
        return out, dict(valid=np.mean(valid & ~fresh) / max(np.mean(~fresh), 1e-9))

TS = 6   # tile size (VRS rate-image tile is 8 on hardware; 6 divides this 480x270 test image)
def tile_mean(v, m):
    a = (v * m).reshape(S.H // TS, TS, S.W // TS, TS).sum((1, 3)); n = m.reshape(S.H // TS, TS, S.W // TS, TS).sum((1, 3))
    return a, n
def tile_up(t):
    return np.repeat(np.repeat(t, TS, 0), TS, 1)

class Adaptive(AgeDirected):
    """Budgeted refresh: per 8x8 tile, 0, 1, 2 or 4 fresh pixels per 2x2 block, chosen from the reuse error that the
    fresh samples themselves measured; optional local drift correction of reused pixels (a Newton-like step)."""
    budget, amax, correct, lam_mult = 0.25, 6, False, 4.0   # amax 6 and lam_mult 4: best of the grid (grid.py)
    def start(self, f):
        super().start(f)
        self.R = np.full((S.H // TS, S.W // TS), 1.0); self.tage = np.zeros((S.H // TS, S.W // TS), int)
    def frame(self, f):
        cam, camp = S.path(self.kind, f), S.path(self.kind, f - 1)
        g = S.geometry(self.sc, cam, f, XX + 0.5, YY + 0.5)
        qx, qy, qz = S.project(camp, g['Xp'])
        valid = self.validity(g, qx, qy, qz)
        age = np.where(valid, nearest(self.age, qx, qy) + 1, BIG)
        inv_t = (~valid).reshape(S.H // TS, TS, S.W // TS, TS).any((1, 3))
        kmin = np.where(inv_t | (self.tage >= self.amax), 1, 0)
        def ks(lam):
            k = np.select([self.R < lam, self.R < self.lam_mult * lam, self.R < self.lam_mult ** 2 * lam], [0, 1, 2], 4)
            return np.maximum(k, kmin)
        lo, hi = 1e-6, 10.0
        for _ in range(40):                         # Lagrange multiplier that meets the budget
            mid = np.sqrt(lo * hi)
            if ks(mid).mean() / 4 > self.budget: lo = mid
            else: hi = mid
        k = ks(hi)
        ox, oy = self.seq[f % len(self.seq)]
        score = age * 4 + (((XX % 2) == ox) & ((YY % 2) == oy)) * 2 + (((XX + YY + f) % 2) == 0)
        blk = score.reshape(S.H // 2, 2, S.W // 2, 2).transpose(0, 2, 1, 3).reshape(S.H // 2, S.W // 2, 4)
        order = np.argsort(-blk, -1)
        kb = np.repeat(np.repeat(k, TS // 2, 0), TS // 2, 1)
        fresh = np.zeros((S.H // 2, S.W // 2, 4), bool)
        for j in range(4):
            np.put_along_axis(fresh, order[..., j:j + 1], (kb > j)[..., None], -1)
        fresh = fresh.reshape(S.H // 2, S.W // 2, 2, 2).transpose(0, 2, 1, 3).reshape(S.H, S.W)
        new = shade_mask(self.sc, cam, f, g, fresh)
        h = self.sample(self.hist, qx, qy)
        fill = fill_from_fresh(new, fresh, g['oid'])
        probe = fresh & valid
        if self.correct:
            d = fill_from_fresh(np.where(probe[..., None], new - h, 0), probe, g['oid'])
            has = fill_from_fresh(probe[..., None].astype(float) * np.ones(3), fresh, g['oid'])[..., 0] > 0
            h = np.where((has & valid)[..., None], np.clip(h + d, 0, 1), h)
        out = np.where(fresh[..., None], new, np.where(valid[..., None], h, fill))
        # measure the reuse error at the fresh pixels, per tile
        r = np.abs(new - self.sample(self.hist, qx, qy)).max(-1)
        a, n = tile_mean(r, probe)
        self.R = np.where(n > 0, a / np.maximum(n, 1), self.R)
        self.tage = np.where(k > 0, 0, self.tage + 1)
        self.hist, self.hz, self.hoid = out, g['z'], g['oid']
        self.age = np.where(fresh, 0, np.where(valid, age, 50))
        return out, dict(valid=np.mean(valid & ~fresh) / max(np.mean(~fresh), 1e-9), cost=fresh.mean())
