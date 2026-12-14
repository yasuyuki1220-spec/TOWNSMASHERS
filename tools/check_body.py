# Numeric check of a skinned character from body.js (the same skinning the viewer/game does): for each pose,
# edges stretched over 2x, the largest stretch in metres, and how high the feet are (min / max sole height).
#   python3 tools/check_body.py body.js [key] [--json out.json]
import sys, json, base64, math
import numpy as np
src = sys.argv[1]; key = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else None
txt = open(src).read()
if txt.startswith('var BODY=window.BODY'):   # one character per file: BODY["name"]={...};
    k0 = json.loads(txt[txt.index('BODY[') + 5:txt.index(']=')]); D_all = {k0: json.loads(txt[txt.index(']=') + 2:txt.rindex(';')])}
else: D_all = json.loads(txt[txt.index('=') + 1:txt.rindex(';')])
key = key or next(iter(D_all)); D = D_all[key]
def buf(s, dt): return np.frombuffer(base64.b64decode(s), dtype=dt)
J = D['joints']; names = [j['n'] for j in J]; idx = {n: i for i, n in enumerate(names)}
par = [idx[j['par']] if j['par'] else -1 for j in J]; P0 = np.array([j['p'] for j in J])
def geo(K):
    p = buf(K['p'], '<i2').reshape(-1, 3) * D['s'] / 32767; si = buf(K['si'], 'u1').reshape(-1, 4); sw = buf(K['sw'], 'u1').reshape(-1, 4) / 255
    return p, si, sw
bp, bsi, bsw = geo(D['skin']); bi = buf(D['skin']['i'], '<u2').reshape(-1, 3)
cl = D.get('cloth'); cp, csi, csw = geo(cl) if cl else (np.zeros((0, 3)), np.zeros((0, 4), int), np.zeros((0, 4))); ci = buf(cl['i'], '<u4' if cl.get('wide') else '<u2').reshape(-1, 3) if cl else np.zeros((0, 3), int)
def edges(T):
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); e.sort(1); return np.unique(e, axis=0)
BE, CE = edges(bi), edges(ci)
def Rx(a): c, s = math.cos(a), math.sin(a); return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
def Ry(a): c, s = math.cos(a), math.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
def Rz(a): c, s = math.cos(a), math.sin(a); return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
def euler(x=0, y=0, z=0): return Rx(x) @ Ry(y) @ Rz(z)     # three.js 'XYZ'
def frac_rot(M, k):
    ang = math.acos(max(-1, min(1, (np.trace(M) - 1) / 2)))
    if ang < 1e-8: return np.eye(3)
    ax = np.array([M[2, 1] - M[1, 2], M[0, 2] - M[2, 0], M[1, 0] - M[0, 1]]) / (2 * math.sin(ang)); a = ang * k
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]]); return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K
import os
CLAV = float(os.environ.get('CLAV', .2))
HUNCH = .24
GROUND = '--noground' not in sys.argv
def pose(name, t):
    """Port of the viewer's animate() for the skinned body: returns {joint: 3x3 local rotation}, body y offset."""
    r = {n: [0, 0, 0] for n in names}; mv = 1 if name in ('walk', 'twirl') else 0; g = t * 7.5; s = math.sin(g) * mv
    r['thighL'][0] = s * .6; r['thighR'][0] = -s * .6
    r['shinL'][0] = (max(0, -math.cos(g)) * .85 + .08) * mv; r['shinR'][0] = (max(0, math.cos(g)) * .85 + .08) * mv
    r['uparmL'] = [-s * .5, 0, -.07]; r['uparmR'] = [s * .5, 0, .07]; r['farmL'][0] = -.2; r['farmR'][0] = -.2
    if not mv: r['uparmL'][0] = .25; r['farmL'][0] = -.45
    by = abs(math.cos(g)) * .05 * mv + math.sin(t * 2) * .008 * (1 - mv)
    lean = HUNCH + mv * .04 + math.sin(t * 1.8) * .015 * (1 - mv); r['chest'][1] = s * .1
    hx = -HUNCH * .8; hy = math.sin(t * .8) * .25 * (1 - mv)
    if name == 'attack':
        ap = (t % 1.1) / 1.1; k = math.sin(min(1, ap / .45) * math.pi); r['uparmR'][0] = -1.6 * k; r['farmR'][0] = -.1; r['chest'][1] = -.35 * k; lean += .12 * k
    r['spine1'][0] = lean * .45; r['spine2'][0] = lean * .3; r['chest'][0] = lean * .25
    r['neck'][0] = hx * .4; r['head'][0] = hx * .6; r['neck'][1] = hy * .4; r['head'][1] = hy * .6
    r['footL'][0] = -r['thighL'][0] * .5 - r['shinL'][0] * .45; r['footR'][0] = -r['thighR'][0] * .5 - r['shinR'][0] * .45
    curl = 1.25 if name == 'attack' else (.35 if name == 'walk' else .25)
    for L, sg in (('L', 1), ('R', -1)):
        for fi, f in enumerate(('idx', 'mid', 'rng', 'pnk')):
            c = (.6 + .6 * math.sin(t * 5 - fi * .8)) if name == 'hands' else curl
            for k in range(3): r['%s%d%s' % (f, k, L)][2] = sg * c * (1.1 if k else .9)
        tc = (.4 + .4 * math.sin(t * 5 + 1)) if name == 'hands' else curl * .6
        for k in range(3): r['thb%d%s' % (k, L)][0] = -tc * .5; r['thb%d%s' % (k, L)][2] = sg * tc * .4
        if name == 'hands': r['hand' + L][2] = sg * .25 * math.sin(t * 2.5)
    if name == 'hands': r['uparmL'] = [-.9, 0, -.3]; r['farmL'][0] = -1.2; r['uparmR'] = [-.9, 0, .3]; r['farmR'][0] = -1.2
    for L in 'LR':
        if r['uparm' + L][0] < 0: r['clav' + L][0] = r['uparm' + L][0] * CLAV; r['uparm' + L][0] *= 1 - CLAV
    yaw = math.sin(t * 2.6) * 1.3 if name == 'twirl' else 0
    R = {n: euler(*v) for n, v in r.items()}
    for h in D.get('helpers', []):   # helper joints turn a fraction of their source joint (slerp from identity)
        R[h['n']] = frac_rot(R[h['src']], float(os.environ.get('HELPER_K', h['k'])))
    if GROUND:   # same as the viewer: shift the body so the lowest foot joint is back at its rest height
        M = skin_mats(R, by, yaw); low = 1e9
        for n in ('footL', 'footR', 'toesL', 'toesR'):
            i = idx[n]; Rw, tw = M[i]; low = min(low, (Rw @ P0[i] + tw)[1] - P0[i][1])
        by -= low
    return R, by, yaw
def skin_mats(R, by, yaw):
    W = [None] * len(J); M = []
    for i in range(len(J)):
        loc = P0[i] - (P0[par[i]] if par[i] >= 0 else 0)
        if par[i] < 0: Rw = Ry(yaw) @ R[names[i]]; tw = Ry(yaw) @ (loc + np.array([0, by, 0]))
        else: pr, pt = W[par[i]]; Rw = pr @ R[names[i]]; tw = pt + pr @ loc
        W[i] = (Rw, tw); M.append((Rw, tw - Rw @ P0[i]))      # skin matrix = world * inverse(bind)
    return M
def deform(p, si, sw, M):
    out = np.zeros_like(p)
    for k in range(4):
        Rk = np.stack([M[j][0] for j in si[:, k]]); tk = np.stack([M[j][1] for j in si[:, k]])
        out += sw[:, k:k + 1] * (np.einsum('nij,nj->ni', Rk, p) + tk)
    return out
feet = [idx[n] for n in ('footL', 'footR', 'toesL', 'toesR')]
foot_v = np.where(np.isin(bsi[:, 0], feet) & (bsw[:, 0] > .5))[0]
def rest_len(p, E): return np.linalg.norm(p[E[:, 0]] - p[E[:, 1]], axis=1)
bl, cll = rest_len(bp, BE), rest_len(cp, CE)
bsl = bl < .15 * np.median(bl); csl = cll < .15 * np.median(cll) if len(cll) else np.zeros(0, bool)
report = {}
for name in os.environ.get('POSES', 'idle,walk,twirl,attack,hands').split(','):
    wb = np.ones(len(BE)); wc = np.ones(len(CE)); sb = np.zeros(len(BE)); sc_ = np.zeros(len(CE)); fz = []
    for f in range(66):
        t = f / 30; R, by, yaw = pose(name, t); M = skin_mats(R, by, yaw)
        q = deform(bp, bsi, bsw, M); L = rest_len(q, BE); wb = np.maximum(wb, np.where(bsl, 1, L / bl)); sb = np.maximum(sb, L - bl)
        if len(cp): qc = deform(cp, csi, csw, M); Lc = rest_len(qc, CE); wc = np.maximum(wc, np.where(csl, 1, Lc / cll)); sc_ = np.maximum(sc_, Lc - cll)
        fz.append(float(q[foot_v, 1].min()))
    report[name] = dict(body_edges_over_2x=int((wb > 2).sum()), body_max_ratio=round(float(wb.max()), 3), body_max_stretch_m=round(float(sb.max()), 4),
                        cloth_edges_over_2x=int((wc > 2).sum()) if len(cp) else 0, cloth_max_ratio=round(float(wc.max()), 3) if len(cp) else 0, cloth_max_stretch_m=round(float(sc_.max()), 4) if len(cp) else 0,
                        foot_min_y_m=round(min(fz), 4), foot_max_of_lowest_m=round(max(fz), 4))
    print(name, report[name])
    if '--where' in sys.argv:
        import collections
        bad = np.where(wb > 2)[0]; dom = bsi[:, 0]
        c = collections.Counter(tuple(sorted((names[dom[BE[i, 0]]], names[dom[BE[i, 1]]]))) for i in bad)
        print('   body tears by main bones:', c.most_common(6))
        if len(cp):
            badc = np.where(wc > 2)[0]; domc = csi[:, 0]
            print('   cloth tears by main bones:', collections.Counter(tuple(sorted((names[domc[CE[i, 0]]], names[domc[CE[i, 1]]]))) for i in badc).most_common(5))
            if len(badc): mid = (cp[CE[badc, 0]] + cp[CE[badc, 1]]) / 2; print('   cloth tear spots (x,y,z):', [tuple(round(float(v), 2) for v in m) for m in mid[::max(1, len(mid) // 6)][:6]])
if '--json' in sys.argv: json.dump(report, open(sys.argv[sys.argv.index('--json') + 1], 'w'), indent=2)
