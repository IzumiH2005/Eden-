import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PKL = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "cache", "vigie_feat_D2-r1-k1-s1-R3-B4.pkl")
import pickle, numpy as np, collections
res = pickle.load(open(PKL, 'rb'))
def dil(m):
    P = np.pad(m, 1); h, w = m.shape; o = np.zeros_like(m)
    for dy in range(3):
        for dx in range(3): o = np.maximum(o, P[dy:dy+h, dx:dx+w])
    return o
def rec_events(tiles, n, ti, decay, theta, frac):
    c = None; ev = {}
    for p in range(n):
        if p not in tiles: continue
        h = (tiles[p][ti] > frac).astype(float)
        h = dil(h)                                   # neighbour tiles: content moves a little
        c = h if c is None else decay * c + h
        prev = getattr(rec_events, 'prev', None)
        ev[p] = c >= theta
    # rising edges
    out = {}; last = None
    for p in sorted(ev):
        e = ev[p] & (~last if last is not None else True); out[p] = e; last = ev[p]
    return out
for ti, th in enumerate((0.02, 0.03, 0.05)):
    for decay, theta in ((0.5, 1.75), (0.6, 2.0), (0.7, 2.5), (0.7, 3.0), (0.8, 3.5)):
        for frac in (0.0, 0.05):
            fp = {}
            for name, tl in res['ctiles'].items():
                n = 144 if name == 'walk_dup' else 72
                ev = rec_events(tl, n, ti, decay, theta, frac)
                fp[name] = 100.0 * sum(e.sum() for e in ev.values()) / n
            det = collections.defaultdict(lambda: [0, 0])
            for (tl, evs), (name, seed, _, _) in zip(res['ftiles'], res['faulty']):
                n = 144 if name == 'walk_dup' else 72
                ev = rec_events(tl, n, ti, decay, theta, frac)
                for kind, p0, p1, fpt in evs:
                    hit = any((ev[p] & dil(fpt.astype(float)).astype(bool)).any() for p in ev if p0 <= p <= p1 + 2)
                    det[kind][0] += hit; det[kind][1] += 1
            print('th %.2f decay %.1f theta %.2f frac %.2f fp/100 %.1f [%s] | %s' % (th, decay, theta, frac, np.mean(list(fp.values())),
                  ' '.join('%s %.0f' % (k[:6], v) for k, v in fp.items()), ' '.join('%s %d/%d' % (k[:5], v[0], v[1]) for k, v in det.items())))
