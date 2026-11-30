# Frame generation at t+1/2 from the rendered frames t and t+1.
import sys, numpy as np, scene as S
from scene import rot_y
from sampling import bilinear, nearest
sc = S.Scene(); kind = sys.argv[1]
YY, XX = np.mgrid[0:S.H, 0:S.W]; nS = len(S.STATIC)

def move(X, oid, ta, tb):
    """Position at time tb of the surface point that is at X at time ta (what the remembered vertices give the driver)."""
    Y = X.copy()
    m = oid == nS + 1
    if m.any():
        c, _, a = sc.spinner(ta); c2, _, b = sc.spinner(tb); Y[m] = c2 + (X[m] - c) @ (rot_y(b) @ rot_y(-a)).T
    m = oid == nS + 2
    if m.any():
        c, _ = sc.mover(ta); c2, _ = sc.mover(tb); Y[m] = X[m] + (c2 - c)
    return Y

def cam_at(t):
    return S.path(kind, t)

def fetch(frame, g, X, oid, t):
    qx, qy, qz = S.project(cam_at(t), X)
    col = bilinear(frame, qx, qy)
    ok = (qx >= 0) & (qx < S.W) & (qy >= 0) & (qy < S.H) & (nearest(g['oid'], qx, qy) == oid)
    ok &= np.abs(bilinear(g['z'], qx, qy) - qz) <= 0.02 * qz + 0.05
    return col, ok

res = {k: [] for k in ('duplication', 'fondu', 'vecteurs_classiques', 'sommets_exacts')}
cover = []
for t in range(12, 30):
    A, gA = S.render_full(sc, cam_at(t), t)
    B, gB = S.render_full(sc, cam_at(t + 1), t + 1)
    truth, gM = S.render_full(sc, cam_at(t + 0.5), t + 0.5)
    res['duplication'].append(S.psnr(A, truth))
    res['fondu'].append(S.psnr(0.5 * A + 0.5 * B, truth))
    # classic: motion vectors of frame t+1, halved, followed backwards
    pxA, pyA, _ = S.project(cam_at(t), move(gB['X'], gB['oid'], t + 1, t))
    mvx, mvy = pxA - (XX + 0.5), pyA - (YY + 0.5)
    res['vecteurs_classiques'].append(S.psnr(bilinear(B, XX + 0.5 - 0.5 * mvx, YY + 0.5 - 0.5 * mvy), truth))
    # new: re-rasterise the interpolated vertices (geometry only), then fetch colours where the point is visible
    X, oid = gM['X'], gM['oid']
    ca, oka = fetch(A, gA, move(X, oid, t + 0.5, t), oid, t)
    cb, okb = fetch(B, gB, move(X, oid, t + 0.5, t + 1), oid, t + 1)
    wa = oka.astype(float); wb = okb.astype(float)
    out = (ca * wa[..., None] + cb * wb[..., None]) / np.maximum(wa + wb, 1)[..., None]
    none = (wa + wb) == 0
    out[none] = (0.5 * A + 0.5 * B)[none]
    cover.append(np.mean(~none))
    res['sommets_exacts'].append(S.psnr(out, truth))
print(kind, "  ".join("%s %.2f dB" % (k, np.mean(v)) for k, v in res.items()), "  pixels couverts %.2f%%" % (100 * np.mean(cover)))
