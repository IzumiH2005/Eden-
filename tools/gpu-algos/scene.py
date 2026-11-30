# Small ray-cast scene: geometry (cheap, like rasterization + depth) and shading (expensive, like the
# pixel shader) are separate, so a method can shade only some pixels while knowing every pixel's surface.
import numpy as np
W, H = 480, 270
FOV = np.radians(60.0); TANF = np.tan(FOV / 2); ASPECT = W / H
SUN = np.array([0.45, 0.8, 0.35]); SUN /= np.linalg.norm(SUN)

def rot_y(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float64)

def cam_rot(yaw, pitch):
    cp, sp = np.cos(pitch), np.sin(pitch)
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    return rot_y(yaw) @ rx

# static spheres: center, radius, base colour A, colour B, specular
STATIC = [((-2.5, 1.0, -8.0), 1.0, (0.85, 0.25, 0.2), (0.95, 0.85, 0.3), 0.6),
          ((2.2, 0.7, -6.0), 0.7, (0.2, 0.5, 0.9), (0.9, 0.9, 0.95), 0.8),
          ((0.0, 1.5, -13.0), 1.5, (0.3, 0.8, 0.35), (0.1, 0.25, 0.1), 0.3),
          ((4.5, 1.2, -11.0), 1.2, (0.9, 0.6, 0.2), (0.4, 0.2, 0.1), 0.5),
          ((-5.0, 0.8, -4.5), 0.8, (0.7, 0.7, 0.75), (0.15, 0.15, 0.2), 0.9)]

class Scene:
    def __init__(self, spin_deg=2.0, move_amp=2.0):
        self.spin = np.radians(spin_deg); self.move_amp = move_amp
    def spinner(self, f):   # rotating sphere: (center, radius, angle)
        return np.array([0.6, 0.9, -4.0]), 0.9, self.spin * f
    def mover(self, f):     # translating sphere
        return np.array([-0.8 + self.move_amp * np.sin(f * 0.06), 0.5, -2.8]), 0.5
    def spheres(self, f):
        out = [(np.array(c), r) for c, r, *_ in STATIC]
        c, r, _ = self.spinner(f); out.append((c, r))
        c, r = self.mover(f); out.append((c, r))
        return out

def rays(cam, px, py):
    C, R = cam
    x = (2 * px / W - 1) * ASPECT * TANF
    y = (1 - 2 * py / H) * TANF
    d = np.stack([x, y, -np.ones_like(x)], -1)
    d /= np.linalg.norm(d, axis=-1, keepdims=True)
    return np.broadcast_to(C, d.shape).astype(np.float64), d @ R.T

def project(cam, X):
    C, R = cam
    v = (X - C) @ R           # camera space
    z = -v[..., 2]
    px = ((v[..., 0] / np.maximum(z, 1e-6)) / (ASPECT * TANF) + 1) * W / 2
    py = (1 - (v[..., 1] / np.maximum(z, 1e-6)) / TANF) * H / 2
    return px, py, z

def hit_spheres(O, D, sph):
    tbest = np.full(O.shape[:-1], np.inf); idx = np.full(O.shape[:-1], -1)
    for i, (c, r) in enumerate(sph):
        oc = O - c
        b = np.einsum('...i,...i', oc, D); cc = np.einsum('...i,...i', oc, oc) - r * r
        disc = b * b - cc
        ok = disc > 0
        t = -b - np.sqrt(np.where(ok, disc, 0))
        ok &= t > 1e-4
        better = ok & (t < tbest)
        tbest = np.where(better, t, tbest); idx = np.where(better, i, idx)
    return tbest, idx

def geometry(scene, cam, f, px, py):
    """Cheap pass: surface id, depth, world position, and the same surface point's world position one frame earlier."""
    O, D = rays(cam, px, py)
    sph = scene.spheres(f)
    ts, si = hit_spheres(O, D, sph)
    tp = np.where(D[..., 1] < -1e-6, -O[..., 1] / np.where(D[..., 1] < -1e-6, D[..., 1], -1), np.inf)
    use_plane = tp < ts
    t = np.where(use_plane, tp, ts)
    oid = np.where(use_plane, 0, si + 1); oid = np.where(np.isinf(t), -1, oid)   # -1 sky, 0 ground, 1.. spheres
    X = O + D * np.where(np.isinf(t), 1e4, t)[..., None]
    Xp = X.copy()
    nS = len(STATIC)
    cs, rs, a = scene.spinner(f); cs0, _, a0 = scene.spinner(f - 1)
    m = oid == nS + 1
    if m.any(): Xp[m] = cs0 + (X[m] - cs) @ (rot_y(a0) @ rot_y(-a)).T
    cm, _ = scene.mover(f); cm0, _ = scene.mover(f - 1)
    m = oid == nS + 2
    if m.any(): Xp[m] = X[m] - (cm - cm0)
    _, _, z = project(cam, X)
    return dict(O=O, D=D, t=t, oid=oid, X=X, Xp=Xp, z=np.where(oid < 0, 1e4, z))

def checker2(u, v, w):   # box-filtered checkerboard (analytic), footprint w
    w = np.maximum(w, 1e-4)
    def tri(x): return np.abs((x / 2) % 1.0 - 0.5)
    iu = 2 * (tri(u + 0.5 * w) - tri(u - 0.5 * w)) / w
    iv = 2 * (tri(v + 0.5 * w) - tri(v - 0.5 * w)) / w
    return np.clip(0.5 - 0.5 * iu * iv, 0, 1)

def shade(scene, cam, f, g):
    """Expensive pass: textures, lighting, shadows, view-dependent highlights."""
    D, X, oid, t = g['D'], g['X'], g['oid'], g['t']
    col = np.zeros(X.shape)
    pix = 2 * TANF / H
    sky = oid < 0
    col[sky] = (np.array([0.55, 0.7, 0.95]) * (0.6 + 0.4 * np.clip(D[sky][:, 1:2], 0, 1)))
    sph = scene.spheres(f)
    N = np.zeros(X.shape); alb = np.zeros(X.shape); spec = np.zeros(X.shape[:-1])
    gr = oid == 0
    if gr.any():
        Xg = X[gr]; fw = t[gr] * pix / np.maximum(np.abs(D[gr][:, 1]), 0.08)
        c1 = checker2(Xg[:, 0], Xg[:, 2], fw)
        c2 = checker2(Xg[:, 0] * 4, Xg[:, 2] * 4, fw * 4)
        a = 0.25 + 0.5 * c1[:, None] * np.array([0.9, 0.85, 0.75]) + 0.25 * c2[:, None]
        alb[gr] = a; N[gr] = (0, 1, 0); spec[gr] = 0.15
    nS = len(STATIC)
    for i, (c, r) in enumerate(sph):
        m = oid == i + 1
        if not m.any(): continue
        n = (X[m] - c) / r; N[m] = n
        if i < nS:
            ca, cb, sp = np.array(STATIC[i][2]), np.array(STATIC[i][3]), STATIC[i][4]; lp = n
        elif i == nS:
            ca, cb, sp = np.array([0.95, 0.95, 0.9]), np.array([0.6, 0.1, 0.5]), 0.7
            lp = n @ rot_y(-scene.spinner(f)[2]).T          # object space follows the spin
        else:
            ca, cb, sp = np.array([0.1, 0.1, 0.12]), np.array([0.95, 0.75, 0.1]), 0.9; lp = n
        u = np.arctan2(lp[:, 2], lp[:, 0]) / (2 * np.pi) * 12
        v = np.arccos(np.clip(lp[:, 1], -1, 1)) / np.pi * 6
        fw = t[m] * pix / r * 2.5
        k = checker2(u, v, fw)[:, None]
        alb[m] = ca * k + cb * (1 - k); spec[m] = sp
    geo = ~sky
    if geo.any():
        Xs, Ns = X[geo], N[geo]
        O2 = Xs + Ns * 1e-3; D2 = np.broadcast_to(SUN, O2.shape)
        tsh, _ = hit_spheres(O2, D2, sph)
        lit = np.isinf(tsh).astype(np.float64)
        ndl = np.clip(Ns @ SUN, 0, 1)
        Hh = SUN - D[geo]; Hh /= np.linalg.norm(Hh, axis=-1, keepdims=True)
        ndh = np.clip(np.einsum('ij,ij->i', Ns, Hh), 0, 1)
        sun = np.array([1.0, 0.95, 0.85])
        c = alb[geo] * (0.18 + 0.82 * (lit * ndl)[:, None] * sun) + (spec[geo] * lit * ndh ** 64)[:, None] * sun
        fog = np.exp(-t[geo] * 0.015)[:, None]
        col[geo] = c * fog + np.array([0.55, 0.7, 0.95]) * 0.75 * (1 - fog)
    return np.clip(col, 0, 1) ** (1 / 2.2)

def path(kind, f):
    """Camera paths, one frame = 1/60 s."""
    if kind == 'pan':    return np.array([0, 1.6, 2.0]), cam_rot(np.radians(0.5 * f), -0.12)
    if kind == 'walk':   return np.array([0.02 * f, 1.6, 2.0 - 0.06 * f]), cam_rot(np.radians(0.35 * f), -0.12)
    if kind == 'fast':   return np.array([0, 1.6, 2.0]), cam_rot(np.radians(2.5 * f), -0.12)
    if kind == 'strafe': return np.array([0.08 * f - 2, 1.6, 2.0]), cam_rot(0.0, -0.12)
    raise ValueError(kind)

def grid(ox=0.5, oy=0.5):
    y, x = np.mgrid[0:H, 0:W].astype(np.float64)
    return x + ox, y + oy

def render_full(scene, cam, f, ox=0.5, oy=0.5):
    px, py = grid(ox, oy)
    g = geometry(scene, cam, f, px, py)
    return shade(scene, cam, f, g), g

def render_ref(scene, cam, f, n=4):
    acc = 0
    for i in range(n):
        for j in range(n):
            c, _ = render_full(scene, cam, f, (i + 0.5) / n, (j + 0.5) / n); acc = acc + c
    return acc / (n * n)

def psnr(a, b):
    return 10 * np.log10(1.0 / np.mean((a - b) ** 2))
