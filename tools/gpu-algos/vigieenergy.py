import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PKL = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "cache", "vigie_feat_D2-r1-k1-s1-R3-B4.pkl")
import pickle, numpy as np, collections
res = pickle.load(open(PKL, 'rb'))
# share of brightening mass
for name, rows in res['clean'].items():
    mp = sum(r[4] for r in rows); mn = sum(r[5] for r in rows)
    print('clean %-10s pos share %.2f  (mass %.0f)' % (name, mp / max(1e-9, mp + mn), mp + mn))
kp = collections.defaultdict(lambda: [0, 0])
for name, seed, evs, rows in res['faulty']:
    for r in rows:
        if r[4]: kp[r[4]][0] += r[5]; kp[r[4]][1] += r[6]
for k, (p, n) in kp.items(): print('fault %-10s pos share %.2f (mass %.0f)' % (k, p / max(1e-9, p + n), p + n))
print()
for pk in (0.05,):
  for m0 in (5.0, 10.0, 20.0):
    for c in (1.0, 0.5, 0.25, 0.0):
      w = lambda s, p, m, mp, mn: min(1.0, (mn + c * mp) / m0) if p > pk else 0.0
      per = {}
      for name, rows in res['clean'].items():
        n = 144 if name == 'walk_dup' else 72
        E = np.zeros(n)
        for r in rows: E[r[0]] += w(*r[1:6])
        per[name] = E
      contrib = collections.defaultdict(list)
      for name, seed, evs, rows in res['faulty']:
        for kind, p0, p1 in evs:
            contrib[kind].append(sum(w(r[1], r[2], r[3], r[5], r[6]) for r in rows if r[4] == kind and p0 - 1 <= r[0] <= p1 + 2))
      mu = np.mean([np.mean(v) for v in contrib.values()])
      line = 'pk %.2f m0 %4.1f c %.2f | per-glitch: %s | mu %.2f |' % (pk, m0, c, ' '.join('%s %.2f' % (k[:5], np.mean(v)) for k, v in contrib.items()), mu)
      for name in ('walk', 'fast', 'walk_shake', 'walk_fx'):
        s = per[name].std()
        line += ' %s %.0f' % (name, (3 * np.sqrt(2) * max(s, 0.05) / (mu / 30)) ** 2)
      print(line)
