import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PKL = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "cache", "vigie_feat_D2-r1-k1-s1-R3-B4.pkl")
import pickle, sys, numpy as np, collections
res = pickle.load(open(PKL, 'rb'))
NP = 72
def evaluate(rule):
    fp = {n: sum(1 for r in rows if rule(r[1], r[2], r[3])) * 100.0 / NP for n, rows in res['clean'].items()}
    det = collections.defaultdict(lambda: [0, 0]); fpf = 0; npres = 0
    for name, seed, evs, rows in res['faulty']:
        for kind, p0, p1 in evs:
            hit = any(r[4] == kind and p0 - 1 <= r[0] <= p1 + 2 and rule(r[1], r[2], r[3]) for r in rows)
            det[kind][0] += hit; det[kind][1] += 1
        fpf += sum(1 for r in rows if r[4] is None and rule(r[1], r[2], r[3])); npres += 72 * (2 if name == 'walk_dup' else 1)
    tot = sum(v[0] for v in det.values()), sum(v[1] for v in det.values())
    return tot, np.mean(list(fp.values())), 100.0 * fpf / npres, fp, dict(det)
# distributions
cl = [r for rows in res['clean'].values() for r in rows]
tp = [r for _, _, _, rows in res['faulty'] for r in rows if r[4]]
print('clean events', len(cl), 'peak q', np.percentile([r[2] for r in cl], [50, 90, 99]).round(3), 'mass q', np.percentile([r[3] for r in cl], [50, 90, 99]).round(2), 'size q', np.percentile([r[1] for r in cl], [50, 90, 99]))
byk = collections.defaultdict(list)
for r in tp: byk[r[4]].append(r)
for k, v in byk.items():
    print('%-9s n %3d peak max %.3f mass max %.2f size max %d' % (k, len(v), max(x[2] for x in v), max(x[3] for x in v), max(x[1] for x in v)))
for name, rows in res['clean'].items():
    big = sorted(rows, key=lambda r: -r[3])[:3]
    print(' %-10s n %3d top mass %s' % (name, len(rows), [(r[0], r[1], round(r[2], 2), round(r[3], 2)) for r in big]))
for th in [(0.05, 0), (0.08, 0), (0.1, 0), (0.05, 0.5), (0.05, 1.0), (0.08, 1.0), (0.1, 1.0), (0.05, 2.0), (0.1, 2.0), (0.15, 2.0)]:
    pk, ms = th
    t, fpm, fpf, fp, det = evaluate(lambda s, p, m: p > pk and m > ms)
    print('peak>%.2f mass>%.1f detect %d/%d fp/100 %.1f in-faulty %.1f | %s | %s' % (pk, ms, t[0], t[1], fpm, fpf,
          ' '.join('%s %.0f' % (k, v) for k, v in fp.items()), ' '.join('%s %d/%d' % (k, v[0], v[1]) for k, v in det.items())))
