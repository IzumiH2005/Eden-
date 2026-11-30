import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vrslab import *
sc = S.Scene(); kind = sys.argv[1]
E_all, A_all = [], []
for f in range(14, 20):
    cam = S.path(kind, f); g = S.geometry(sc, cam, f, XX + 0.5, YY + 0.5)
    nat = R.native('base', sc, kind, f).astype(np.float64)
    E = estimate(nat, np.zeros((TH, TW), int))
    A = []
    for (rx, ry) in RATES:
        im, _ = coarse(sc, cam, f, g, rx, ry, nat); A.append(tile_sum(((im - nat) ** 2).mean(-1)) / NPT)
    E_all.append(E); A_all.append(np.stack(A, -1))
E = np.concatenate([e.reshape(-1, 4) for e in E_all]); A = np.concatenate([a.reshape(-1, 4) for a in A_all])
for i, n in enumerate(['2x1', '1x2', '2x2'], 1):
    e, a = E[:, i], A[:, i]; m = e > 1e-7
    k = np.median(a[m] / e[m]); c = np.corrcoef(np.log(e[m] + 1e-9), np.log(a[m] + 1e-9))[0, 1]
    print("%s ratio reel/estime median %.2f  p10 %.2f p90 %.2f  corr(log) %.2f  tuiles nulles estimees %.1f%% (reel moyen %.2e)" %
          (n, k, np.percentile(a[m] / e[m], 10), np.percentile(a[m] / e[m], 90), c, 100 * (~m).mean(), a[~m].mean() if (~m).any() else 0))
ex, ey = E[:, 1], E[:, 2]

G = [0] + list(np.geomspace(0.05, 8, 40))
def fit(X1, X2, y):
    m = y > 1e-6; best = None
    for a in G:
        for b in G:
            p = a * X1[m] + b * X2[m]
            if (p <= 0).any(): continue
            r = np.log(y[m] / p); sc = np.mean(np.abs(r - np.median(r)))
            if best is None or sc < best[0]: best = (sc, a * np.exp(np.median(r)), b * np.exp(np.median(r)))
    return best
for n, i, X1, X2 in (('2x1', 1, ex, ey), ('1x2', 2, ey, ex), ('2x2', 3, ex, ey)):
    sc, a, b = fit(X1 + 1e-7, X2 + 1e-7, A[:, i])
    print("%s = %.2f*dir + %.2f*autre   ecart log moyen %.2f (x%.2f)" % (n, a, b, sc, np.exp(sc)))
