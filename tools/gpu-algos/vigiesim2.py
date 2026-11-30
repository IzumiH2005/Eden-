# Second design of the Vigie controller (see vigiesim.py): python3 vigiesim2.py
import vigiesim as S
print('Remedy search v2: signed-rank test at every step (looks every 10 quads, up to 120 = 64 s), kept remedy confirmed')
for name in ('walk', 'fast', 'walk_shake', 'walk_fx'):
    for lam in (1 / 8, 1 / 30, 1 / 120):
        for conf in (False, True):
            ok, med, p90 = S.search2(name, lam, confirm=conf)
            print('%-10s lam 1/%-3d  confirm %-5s  right %3.0f%%  median %5.1fs  90%% %5.1fs' % (name, round(1 / lam), conf, 100 * ok, med, p90), flush=True)
