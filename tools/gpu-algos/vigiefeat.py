import sys, os, numpy as np, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import vigielab as V, runvigie as R, flicklab as F
cfg = sys.argv[1]; a = R.parse(cfg); a['delta'] = 0.02; a['delta2'] = 0.02
def dil(m, r):
    P = np.pad(m, r); h, w = m.shape; o = np.zeros_like(m)
    for dy in range(2*r+1):
        for dx in range(2*r+1): o |= P[dy:dy+h, dx:dx+w]
    return o
def feats(pres, mask_fn=None):
    d = V.Vigie(**a); d.keep = True
    for p, img in enumerate(pres): d.step(p, img)
    out = []
    for p, mg in d.marg.items():
        fl = mg > 0.02
        lab, n = V.label(dil(fl, 2))
        for i in range(1, n + 1):
            m = (lab == i) & fl
            if not m.any(): continue
            sg = d.sgn[p]
            out.append((p, m.sum(), mg[m].max(), mg[m].sum(), m, mg[m & (sg > 0)].sum(), mg[m & (sg <= 0)].sum()))
    tiles = {p: [V.lowres(((mg > th)[..., None]).astype(float), 8)[..., 0] for th in (0.02, 0.03, 0.05)] for p, mg in d.marg.items()}
    return out, tiles
res = {'clean': {}, 'faulty': []}
for name in R.CLEAN:
    pres, _, _, _ = R.seq(name, False, 1)
    fs, tl = feats(pres)
    res['clean'][name] = [(f[0], f[1], f[2], f[3], f[5], f[6]) for f in fs]
    res.setdefault('ctiles', {})[name] = tl
for si, name in enumerate(R.FAULTY):
    for seed in (11, 12):
        pres, clean, fids, flt = R.seq(name, True, seed + 10 * si)
        fs, tl = feats(pres)
        k = R.T // a['D']
        evs = []
        for i, ft in enumerate(flt):
            ps = [p for p, ids in enumerate(fids) if i in ids]
            if not ps: continue
            fpt = np.zeros((F.H // R.T, F.W // R.T), bool)
            for p in ps: fpt |= F.footprint(pres[p], clean[p], R.T)
            if not fpt.any(): continue
            up = np.zeros(fs[0][4].shape if fs else (135, 240), bool)
            u = np.repeat(np.repeat(fpt, k, 0), k, 1); up[:u.shape[0], :u.shape[1]] = u
            evs.append((ft.kind, ps[0], ps[-1], up))
        rows = []
        for f in fs:
            lab = None
            for kind, p0, p1, up in evs:
                if p0 - 1 <= f[0] <= p1 + 2 and (f[4] & up).any(): lab = kind
            rows.append((f[0], f[1], f[2], f[3], lab, f[5], f[6]))
        res['faulty'].append((name, seed + 10 * si, [(e[0], e[1], e[2]) for e in evs], rows))
        res.setdefault('ftiles', []).append((tl, [(e[0], e[1], e[2], V.lowres(e[3][..., None].astype(float), 8)[..., 0] > 0) for e in evs]))
pickle.dump(res, open(os.path.join(HERE, 'cache', 'vigie_feat_%s.pkl' % cfg), 'wb'))
print('done')
