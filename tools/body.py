# Human body with a full skeleton (52 joints incl. fingers), skinned. Clothes come later as separate skinned meshes.
#   python3 tools/body.py <name> <out.js|-> [preview_prefix]
import bpy, bmesh, math, json, base64, struct, sys, os
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_lib import cap, ell, chain, tor, RY, RZ   # (importing bl_lib resets the scene, so do it first)
PI = math.pi
def g2b(v): return Vector((v[0], -v[2], v[1]))
def b2g(v): return (v[0], v[2], -v[1])
G2B = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))   # game -> Blender axes
MB_K = .555        # metaball surface radius / element radius (threshold .6, stiffness 2)

class Body:
    def __init__(self, name):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.name = name; self.J = {}; self.order = []; self.ends = {}; self.pieces = []; self.rigid = []; self.pivots = {}; self.springs = []
    # ---------------- skeleton ----------------
    def joint(self, n, par, p, end=None):
        self.J[n] = dict(n=n, par=par, p=tuple(p)); self.order.append(n)
        if end is not None: self.ends[n] = tuple(end)
    def seg(self, n):
        p = Vector(self.J[n]['p'])
        if n in self.ends: return p, Vector(self.ends[n])
        kids = [k for k in self.order if self.J[k]['par'] == n]
        if kids: return p, Vector(self.J[kids[0]]['p']) if len(kids) == 1 else p + (sum((Vector(self.J[k]['p']) for k in kids), Vector()) / len(kids) - p)
        return p, p + Vector((0, -.02, 0))
    # ---------------- skin pieces ----------------
    def metaball(self, allowed, col, res=.017, cloth=False, src=None):
        nm = 'piece%c' % (65 + len(self.pieces))   # distinct base names: Blender merges metaballs that share one
        mb = bpy.data.metaballs.new(nm); mb.resolution = res; mb.render_resolution = res; mb.threshold = .6
        ob = bpy.data.objects.new(nm, mb); bpy.context.scene.collection.objects.link(ob)
        P = dict(kind='mb', ob=ob, allowed=allowed, col=col, cloth=cloth, src=src or (self.cloth_src if cloth else None)); self.pieces.append(P); return P
    def ball(self, P, c, r, neg=False, st=2):
        e = P['ob'].data.elements.new(); e.type = 'BALL'; e.co = g2b(c); e.radius = r / MB_K; e.stiffness = st; e.use_negative = neg
    def ellip(self, P, c, r, rot=None, neg=False, st=2):
        e = P['ob'].data.elements.new(); e.type = 'ELLIPSOID'; e.co = g2b(c); m = max(r); e.radius = m / MB_K
        e.size_x, e.size_y, e.size_z = r[0] / m, r[2] / m, r[1] / m; e.stiffness = st; e.use_negative = neg
        if rot: e.rotation = (G2B @ rot.to_3x3() @ G2B.inverted()).to_quaternion()
    def capsule(self, P, a, b, r, neg=False, st=2):
        a = g2b(a); b = g2b(b); e = P['ob'].data.elements.new(); e.type = 'CAPSULE'; e.co = (a + b) / 2; e.radius = r / MB_K
        e.size_x = (b - a).length / 2; e.rotation = Vector((1, 0, 0)).rotation_difference(b - a); e.stiffness = st; e.use_negative = neg
    def taper(self, P, a, b, r0, r1, n=4):
        a = Vector(a); b = Vector(b)
        for i in range(n): t0, t1 = i / n, (i + 1) / n; self.capsule(P, a.lerp(b, t0), a.lerp(b, t1), r0 + (r1 - r0) * (i + .5) / n)
    def spring(self, n, par, p, end, stiff=.12, damp=.82, grav=.004):
        """A dangling joint simulated at runtime (hem, cuff...). Cloth near it is partly skinned to it."""
        self.joint(n, par, p, end); self.springs.append(dict(n=n, tail=[round(c, 4) for c in end], k=stiff, d=damp, g=grav))
    def surface(self, *Ps):
        """BVH of metaball pieces' real surface (same smoothing as the export), in game coordinates."""
        dg = bpy.context.evaluated_depsgraph_get(); vs, fs = [], []
        for P in Ps:
            src = P['ob'].evaluated_get(dg).to_mesh()
            bm = bmesh.new(); bm.from_mesh(src); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
            for _ in range(4): bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
            o = len(vs); vs += [Vector(b2g(v.co)) for v in bm.verts]; fs += [[o + v.index for v in f.verts] for f in bm.faces]; bm.free()
        return BVHTree.FromPolygons(vs, fs)
    def mesh(self, allowed, col, verts, faces, cloth=False):
        self.pieces.append(dict(kind='mesh', verts=verts, faces=faces, allowed=allowed, col=col, cloth=cloth))
    def cmesh(self, col, shape, src=None):   # clothing detail; weights come from the body
        self.mesh([], col, shape[0], shape[1], True); self.pieces[-1]['src'] = src or self.cloth_src
    cloth_src = None
    def part(self, joint, col, shape, name=None):   # rigid piece riding on a joint (face, hair...)
        self.rigid.append(dict(joint=joint, col=col, shape=shape, name=name or joint))

    # ---------------- weights + export ----------------
    def geom(self, pc, dg):
        if pc['kind'] == 'mb':
            src = pc['ob'].evaluated_get(dg).to_mesh(); me = bpy.data.meshes.new('mbm')
            bm = bmesh.new(); bm.from_mesh(src); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
            for _ in range(4): bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
            bm.to_mesh(me); bm.free(); me.update()
        else:
            me = bpy.data.meshes.new('m'); me.from_pydata([g2b(v) for v in pc['verts']], [], pc['faces']); me.update()
            bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free(); me.update()
        vs = [b2g(v.co) for v in me.vertices]; ns = [b2g(v.normal) for v in me.vertices]; me.calc_loop_triangles()
        return vs, ns, [tuple(t.vertices) for t in me.loop_triangles]

    def build(self):
        from mathutils.kdtree import KDTree
        dg = bpy.context.evaluated_depsgraph_get()
        P_, N_, C_, I_, SI, SW = [], [], [], [], [], []
        segs = {n: self.seg(n) for n in self.order}; idx = {n: i for i, n in enumerate(self.order)}
        body = [pc for pc in self.pieces if not pc.get('cloth')]; cloth = [pc for pc in self.pieces if pc.get('cloth')]
        NJ = len(self.order)
        def emit(arr, vs, ns, tris, col, wfn, smooth=0):
            P, N, C, I, S_, W = arr; base = len(P) // 3; n = len(vs)
            Wd = np.zeros((n, NJ), np.float32)
            for k, (v, nn) in enumerate(zip(vs, ns)):
                P += list(v); N += list(nn); c = col(v) if callable(col) else col; C += [(c >> 16) & 255, (c >> 8) & 255, c & 255]
                si, sw = wfn(Vector(v))
                for j, w in zip(si, sw): Wd[k, j] += w / 255
            if smooth and n and np.ptp(np.array(vs), axis=0).max() < .035:   # small detail (dot, button, eyelet): moves as one piece
                Wd[:] = Wd.mean(axis=0)
            elif smooth and len(tris):
                # weight smoothing over the piece's own surface: neighbouring vertices end up with close weights,
                # so no edge is pulled between two very different bone mixes (that is what tears the skin)
                T = np.array(tris); a = np.concatenate([T[:, 0], T[:, 1], T[:, 2], T[:, 1], T[:, 2], T[:, 0]]); b = np.concatenate([T[:, 1], T[:, 2], T[:, 0], T[:, 0], T[:, 1], T[:, 2]])
                deg = np.bincount(a, minlength=n).astype(np.float32); deg[deg == 0] = 1
                for _ in range(smooth):
                    acc = np.zeros_like(Wd); np.add.at(acc, a, Wd[b]); Wd = .5 * Wd + .5 * acc / deg[:, None]
            for k in range(n):
                top = np.argsort(-Wd[k])[:4]; w = Wd[k, top]; w = np.maximum(w, 0); t = w.sum() or 1
                q = [int(round(x / t * 255)) for x in w]; q[0] += 255 - sum(q); S_ += [int(j) for j in top]; W += q
            for t in tris: I += [base + t[0], base + t[1], base + t[2]]
        def bone_w(allowed):
            def f(pv):
                ws = []
                for bn in (allowed(pv) if callable(allowed) else allowed):
                    a, b = segs[bn]; ab = b - a; t = 0 if ab.length < 1e-6 else max(0, min(1, (pv - a).dot(ab) / ab.length_squared))
                    d = (a + ab * t - pv).length; ws.append((1 / (d + .012) ** 5, idx[bn]))
                ws.sort(reverse=True); ws = ws[:4]; tot = sum(w for w, _ in ws)
                q = [round(w / tot * 255) for w, _ in ws]; q[0] += 255 - sum(q)
                while len(ws) < 4: ws.append((0, 0)); q.append(0)
                return [i for _, i in ws], q
            return f
        A = [P_, N_, C_, I_, SI, SW]
        for pc in body:
            vs, ns, tris = self.geom(pc, dg); emit(A, vs, ns, tris, pc['col'], bone_w(pc['allowed']), smooth=pc.get('smooth', 12 if pc['kind'] == 'mb' else 0))
        # clothes: copy the skin weights of the nearest body vertex so cloth follows the body
        nb = len(P_) // 3; kds = {}
        def kd_for(src):
            key = tuple(sorted(src)) if src else None
            if key not in kds:
                ok = None if not src else {idx[n] for n in src}
                ids = [i for i in range(nb) if ok is None or SI[i * 4] in ok]
                t = KDTree(len(ids))
                for i in ids: t.insert(Vector(P_[i * 3:i * 3 + 3]), i)
                t.balance(); kds[key] = t
            return kds[key]
        cur_src = [None]
        def from_body(pv):
            acc = {}
            for _, i, d in kd_for(cur_src[0]).find_n(pv, 8):
                f = 1 / (d + .004) ** 2
                for j, w in zip(SI[i * 4:i * 4 + 4], SW[i * 4:i * 4 + 4]): acc[j] = acc.get(j, 0) + f * w
            top = sorted(acc.items(), key=lambda kv: -kv[1])[:4]; t = sum(w for _, w in top) or 1
            q = [round(w / t * 255) for _, w in top]; q[0] += 255 - sum(q)
            while len(top) < 4: top.append((0, 0)); q.append(0)
            return [j for j, _ in top], q
        CA = [[], [], [], [], [], []]; cl_bvh = []
        def mixed(mixf):
            def f(pv):
                si, sw = from_body(pv); w = {}
                for i, x in zip(si, sw): w[i] = w.get(i, 0) + x / 255
                extra = mixf(pv) if mixf else []
                tot = sum(a for _, a in extra)
                if tot > 0:
                    keep = max(0, 1 - tot)
                    w = {i: x * keep for i, x in w.items()}
                    for jn, a in extra: w[idx[jn]] = w.get(idx[jn], 0) + a
                top = sorted(w.items(), key=lambda kv: -kv[1])[:4]; t = sum(x for _, x in top) or 1
                q = [round(x / t * 255) for _, x in top]; q[0] += 255 - sum(q)
                while len(top) < 4: top.append((0, 0)); q.append(0)
                return [i for i, _ in top], q
            return f
        for pc in cloth:
            cur_src[0] = pc.get('src'); vs, ns, tris = self.geom(pc, dg); emit(CA, vs, ns, tris, pc['col'], mixed(pc.get('mix')), smooth=16 if pc['kind'] == 'mb' else 12)
            if pc['kind'] == 'mb': cl_bvh.append(BVHTree.FromPolygons([Vector(v) for v in vs], tris))
        # body triangles fully hidden under the clothes are dropped from the dressed index list
        hidden = [False] * nb
        for i in range(nb):
            v = Vector(P_[i * 3:i * 3 + 3])
            for t in cl_bvh:
                hit = t.find_nearest(v, .2)
                if hit[0] is None: continue
                loc, n = hit[0], Vector(hit[1])
                if (v - loc).dot(n) < -.003 and (loc - v).length < .12:
                    # make sure we are really inside: a ray along the normal must hit this garment
                    if t.ray_cast(v, n, .2)[0] is not None: hidden[i] = True; break
        I0 = list(I_); I_ = [x for k in range(0, len(I0), 3) for x in I0[k:k + 3] if not (hidden[I0[k]] and hidden[I0[k + 1]] and hidden[I0[k + 2]])]
        self.cloth_arr = CA; self.i_all = I0
        f = getattr(self, 'slim', 1.0)
        if f != 1.0:
            # Slimmer build: squeeze the torso, limbs and clothes towards the centre line (x and z). The head, hands
            # and feet keep their shape and only travel with their joint, so faces, fingers and shoes stay true.
            kids = {}
            for n in self.order: kids.setdefault(self.J[n]['par'], []).append(n)
            keep = set()
            def mark(n):
                keep.add(n)
                for k in kids.get(n, []): mark(k)
            for n in self.order:
                if n == 'head' or n.startswith('hand') or n.startswith('foot'): mark(n)
            sq = lambda v: (v[0] * f, v[1], v[2] * f)
            old = {n: self.J[n]['p'] for n in self.order}
            for n in self.order: self.J[n]['p'] = sq(old[n])
            dl = [Vector(self.J[n]['p']) - Vector(old[n]) for n in self.order]; kp = [n in keep for n in self.order]
            def squeeze(Pa, Na, Si, Sw):
                for v in range(len(Pa) // 3):
                    p = Vector(Pa[v * 3:v * 3 + 3]); acc = Vector(); tot = 0
                    for j, w in zip(Si[v * 4:v * 4 + 4], Sw[v * 4:v * 4 + 4]):
                        if not w: continue
                        acc += (p + dl[j] if kp[j] else Vector(sq(p))) * w; tot += w
                    q = acc / tot if tot else Vector(sq(p)); Pa[v * 3:v * 3 + 3] = list(q)
                    n = Vector((Na[v * 3] / f, Na[v * 3 + 1], Na[v * 3 + 2] / f)).normalized(); Na[v * 3:v * 3 + 3] = list(n)
            squeeze(P_, N_, SI, SW)
            if CA[0]: squeeze(CA[0], CA[1], CA[4], CA[5])
            for r in self.rigid:   # rigid parts ride their joint
                d = dl[self.order.index(r['joint'])]; vs, fs = r['shape']; r['shape'] = ([tuple(Vector(v) + d) for v in vs], fs)
            for k, pv in list(self.pivots.items()): self.pivots[k] = tuple(Vector(pv) + dl[self.order.index('head')])
        assert len(P_) // 3 < 65536, len(P_) // 3
        h = getattr(self, 'heel', 0.0)
        if h:
            # High heels: each foot pivots up about the ball of the foot (toes stay on the floor) and everything
            # above the ankle rises with it. Skin, clothes, joints and rigid parts all follow, blended by weight.
            frames = {L: heel_frame(self, L, h) for L in 'LR'}
            d = frames['L'][2]
            def xf(j, p):
                n = self.order[j]
                if n.startswith('toes'): return Vector(p)
                if n.startswith('foot'): Rm, T, _ = frames[n[-1]]; return Rm @ (Vector(p) - T) + T
                return Vector(p) + d
            def rot(j):
                n = self.order[j]; return frames[n[-1]][0] if n.startswith('foot') else Matrix.Identity(3)
            def lift(Pa, Na, Si, Sw):
                for v in range(len(Pa) // 3):
                    p = Vector(Pa[v * 3:v * 3 + 3]); nn = Vector(Na[v * 3:v * 3 + 3]); acc = Vector(); an = Vector(); tot = 0
                    for j, w in zip(Si[v * 4:v * 4 + 4], Sw[v * 4:v * 4 + 4]):
                        if not w: continue
                        acc += xf(j, p) * w; an += (rot(j) @ nn) * w; tot += w
                    if tot: Pa[v * 3:v * 3 + 3] = list(acc / tot); Na[v * 3:v * 3 + 3] = list(an.normalized())
            lift(P_, N_, SI, SW)
            if CA[0]: lift(CA[0], CA[1], CA[4], CA[5])
            newJ = {n: tuple(xf(i, self.J[n]['p'])) for i, n in enumerate(self.order)}
            for r in self.rigid:
                dj = Vector(newJ[r['joint']]) - Vector(self.J[r['joint']]['p']); vs, fs = r['shape']; r['shape'] = ([tuple(Vector(v) + dj) for v in vs], fs)
            for k2, pv in list(self.pivots.items()): self.pivots[k2] = tuple(Vector(pv) + d)
            for n in self.order: self.J[n]['p'] = newJ[n]
        S = math.ceil(max(abs(c) for c in P_ + CA[0]) * 1.1 * 2) / 2
        b64 = lambda fmt, a: base64.b64encode(struct.pack('<%d%s' % (len(a), fmt), *a)).decode()
        out = dict(type='skin', s=S, joints=[dict(n=n, par=self.J[n]['par'], p=[round(c, 4) for c in self.J[n]['p']]) for n in self.order],
                   skin=dict(p=b64('h', [round(c / S * 32767) for c in P_]), n=b64('b', [round(max(-1, min(1, c)) * 127) for c in N_]), c=b64('B', C_), i=b64('H', I_ if CA[0] else I0), i0=b64('H', I0), si=b64('B', SI), sw=b64('B', SW)),
                   cloth=None if not CA[0] else dict(p=b64('h', [round(c / S * 32767) for c in CA[0]]), n=b64('b', [round(max(-1, min(1, c)) * 127) for c in CA[1]]), c=b64('B', CA[2]), i=b64('I' if max(CA[3]) > 65535 else 'H', CA[3]), wide=int(max(CA[3]) > 65535), si=b64('B', CA[4]), sw=b64('B', CA[5])),
                   parts={}, att={}, pos={}, springs=self.springs, helpers=[dict(n=h, src=src_, k=kk) for h, src_, kk in getattr(self, 'helpers', [])])
        for r in self.rigid:   # rigid parts: positions relative to their joint (eyes and lids pivot on the eye centre)
            jp = self.J[r['joint']]['p']; vs, fs = r['shape']; key = r['name']
            if key in self.pivots: piv = self.pivots[key]; out['pos'][key] = [round(piv[k] - jp[k], 4) for k in range(3)]; jp = piv
            g = out['parts'].setdefault(key, []); out['att'][key] = [r['joint']]
            me = bpy.data.meshes.new('r'); me.from_pydata([g2b(v) for v in vs], [], fs); me.update()
            bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free()
            me.shade_smooth(); me.update(); me.calc_loop_triangles(); cn = me.corner_normals
            hx, kind, op = r['col'] if isinstance(r['col'], tuple) else (r['col'], 'l', 1.0)
            PP, NN, II, mp = [], [], [], {}
            for t in me.loop_triangles:
                for li in t.loops:
                    p = b2g(me.vertices[me.loops[li].vertex_index].co); n = b2g(cn[li].vector); p = tuple(round(p[k] - jp[k], 4) for k in range(3))
                    kk = (p, tuple(round(c, 1) for c in n)); ix = mp.get(kk)
                    if ix is None: ix = len(PP) // 3; mp[kk] = ix; PP += [round(c / S * 32767) for c in p]; NN += [round(max(-1, min(1, c)) * 127) for c in n]
                    II.append(ix)
            g.append(dict(c=hx, k=kind, o=op, p=b64('h', PP), n=b64('b', NN), i=b64('H', II)))
        print('%s: %d joints, %d skin verts (%d of %d tris shown dressed), %d cloth verts, %d KB' % (self.name, len(self.order), len(P_) // 3, len(I_) // 3, len(I0) // 3, len(CA[0]) // 3, len(json.dumps(out)) // 1024))
        return out

# ======================================================================
def head_piece(b, hc, hk, skin, lip=0xc98a78, iris=0x6b4a32, old=True):
    """Head with carved eye sockets, a nose with nostrils, lips, ears, cheeks and an old man's bags and folds."""
    C = Vector(hc); RAD = Vector((.152 * hk, .168 * hk, .158 * hk))
    def fz(x, y):   # front of the cranium ellipsoid
        q = 1 - (x / RAD.x) ** 2 - ((y - C.y) / RAD.y) ** 2; return C.z + RAD.z * math.sqrt(max(0, q))
    X = lambda x, y, dz=0: (x * hk, C.y + y * hk, fz(x * hk, C.y + y * hk) + dz * hk)
    mouth_y = -.068
    def col(v):
        x, y, z = v; ry = (y - C.y) / hk
        if abs(x) < .03 * hk and abs(ry - mouth_y) < .012 and z > C.z + .1 * hk: return lip
        return skin
    Hd = b.metaball(['head', 'neck'], col, res=.0075)
    b.ellip(Hd, hc, tuple(RAD)); b.ellip(Hd, (0, C.y - .075 * hk, C.z + .045 * hk), (.118 * hk, .085 * hk, .1 * hk))
    b.ellip(Hd, X(0, -.11, -.035), (.05 * hk, .035 * hk, .04 * hk))                                   # chin
    b.capsule(Hd, X(-.07, .062, -.01), X(.07, .062, -.01), .018 * hk)                                # brow ridge
    for s in (-1, 1):
        b.ellip(Hd, X(s * .085, -.018, -.03), (.042 * hk, .03 * hk, .03 * hk))                         # cheekbones
        b.ellip(Hd, X(s * .1, -.07, -.045), (.05 * hk, .045 * hk, .04 * hk))                           # sagging cheeks
        b.ellip(Hd, X(s * .062, .03, -.004), (.026 * hk, .02 * hk, .02 * hk), neg=True)                # eye sockets
        if old: b.ellip(Hd, X(s * .062, -.0, -.006), (.022 * hk, .009 * hk, .012 * hk))               # bags under the eyes
        b.capsule(Hd, X(s * .03, -.03, .0), X(s * .055, -.08, -.012), .005 * hk, neg=True)             # nasolabial folds
    # nose: bridge, tip, wings, nostrils
    b.capsule(Hd, X(0, .045, -.012), X(0, -.0, .012), .011 * hk)
    b.ball(Hd, X(0, -.012, .03), .024 * hk); b.ball(Hd, X(0, -.025, .02), .016 * hk)
    for s in (-1, 1):
        b.ball(Hd, X(s * .022, -.024, .008), .014 * hk); b.ellip(Hd, X(s * .011, -.034, .02), (.006 * hk, .004 * hk, .007 * hk), neg=True, st=3)
    # lips and mouth line
    b.capsule(Hd, X(-.026, mouth_y + .007, .004), X(.026, mouth_y + .007, .004), .007 * hk)
    b.capsule(Hd, X(-.024, mouth_y - .008, .002), X(.024, mouth_y - .008, .002), .0085 * hk)
    b.capsule(Hd, X(-.03, mouth_y, .01), X(.03, mouth_y, .01), .0028 * hk, neg=True, st=3)
    b.ellip(Hd, X(0, mouth_y + .02, .004), (.006 * hk, .01 * hk, .004 * hk), neg=True, st=3)          # philtrum
    # ears: helix rim, antihelix, bowl, long lobe
    ears = []
    for s in (-1, 1):
        ec = Vector((s * (RAD.x - .006 * hk), C.y + .0 * hk, C.z - .012 * hk)); ears.append(ec)
        nrm = Vector((s, 0, .3)).normalized(); fwd = Vector((0, 0, 1)) - nrm * nrm.z; fwd.normalize(); up = Vector((0, 1, 0))
        E = lambda u, v, w=0: tuple(ec + fwd * u * hk + up * v * hk + nrm * w * hk)
        rim = [E(math.cos(t) * .02 - .004, math.sin(t) * .034 + .004, .012 + .006 * math.sin(t)) for t in [math.radians(a) for a in range(-80, 200, 20)]]
        for a, e in zip(rim, rim[1:]): b.capsule(Hd, a, e, .0055 * hk)
        anti = [E(math.cos(t) * .01 - .004, math.sin(t) * .02 + .006, .011) for t in [math.radians(a) for a in range(-40, 140, 30)]]
        for a, e in zip(anti, anti[1:]): b.capsule(Hd, a, e, .0035 * hk)
        b.ellip(Hd, E(-.004, -.002, .004), (.014 * hk, .018 * hk, .008 * hk)); b.ellip(Hd, E(-.006, -.004, .012), (.008 * hk, .01 * hk, .006 * hk), neg=True, st=3)
        b.ellip(Hd, E(-.006, -.038, .008), (.01 * hk, .014 * hk, .006 * hk)); b.ball(Hd, E(.012, -.004, .008), .005 * hk)   # lobe, tragus
    # eyeballs and lids are rigid parts on the head bone (the lids blink)
    eyes = []
    for s, L in ((-1, 'L'), (1, 'R')):
        c = Vector(X(s * .062, .03, -.011)); eyes.append(c); r = .0155 * hk; R = RY(s * .12)
        b.part('head', 0xf3efe6, ell(tuple(c), r, 16, 12), 'eye' + L)
        q = lambda v: tuple(c + R @ Vector(v))
        b.part('head', iris, ell(q((0, 0, r * .93)), (r * .55, r * .55, r * .14), 14, 6, R), 'eye' + L)
        b.part('head', 0x0c0c10, ell(q((0, 0, r * 1.02)), (r * .24, r * .24, r * .08), 10, 4, R), 'eye' + L)
        b.part('head', (0xffffff, 'b', 1.0), ell(q((-r * .25, r * .28, r * 1.07)), (r * .12, r * .12, r * .04), 6, 3, R), 'eye' + L)
        # upper lid: a cap of a slightly bigger sphere over the top of the eyeball, tilted so it covers the top 40%
        lid = []
        for i in range(9):
            el = math.radians(20 + i * 10)
            for k in range(17):
                az = math.radians(-100 + k * 12.5); lid.append(tuple(c + R @ Vector((r * 1.12 * math.cos(el) * math.sin(az), r * 1.12 * math.sin(el), r * 1.12 * math.cos(el) * math.cos(az)))))
        lf = [(i * 17 + k, i * 17 + k + 1, (i + 1) * 17 + k + 1, (i + 1) * 17 + k) for i in range(8) for k in range(16)]
        b.part('head', skin, (lid, lf), 'lid' + L)
        lash = [tuple(c + R @ Vector((r * 1.15 * math.cos(math.radians(22)) * math.sin(math.radians(a)), r * 1.15 * math.sin(math.radians(22)), r * 1.15 * math.cos(math.radians(22)) * math.cos(math.radians(a))))) for a in range(-95, 96, 19)]
        for a2, e2 in zip(lash, lash[1:]): b.part('head', 0x6a5a50, cap(a2, e2, .0011 * hk, .0011 * hk, 5, 1), 'lid' + L)
        low = []
        for i in range(4):
            el = math.radians(-20 - i * 10)
            for k in range(13):
                az = math.radians(-75 + k * 12.5); low.append(tuple(c + R @ Vector((r * 1.1 * math.cos(el) * math.sin(az), r * 1.1 * math.sin(el), r * 1.1 * math.cos(el) * math.cos(az)))))
        b.part('head', skin, (low, [(i * 13 + k, i * 13 + k + 1, (i + 1) * 13 + k + 1, (i + 1) * 13 + k) for i in range(3) for k in range(12)]), 'head')
    for e, L in zip(eyes, 'LR'): b.pivots['eye' + L] = tuple(e); b.pivots['lid' + L] = tuple(e)
    b.headp = Hd; b.ears = ears; b.eyes_c = eyes; b.RAD = RAD

def dark(c, f=.8): return (int((c >> 16 & 255) * f) << 16) | (int((c >> 8 & 255) * f) << 8) | int((c & 255) * f)

def human(name, H=1.0, skin=0xf0c4a0, under=0x4a5260, belly=1.0, hunch=.0, head=1.0, bust=0.0, lip=0xc98a78, iris=0x6b4a32, legcol=None):
    """Generic adult body. Coordinates in metres, feet at y=0, facing +z, arms hanging at the sides."""
    b = Body(name); k = H
    J = lambda x, y, z: (x * k, y * k, z * k)
    b.joint('hips', None, J(0, .92, 0)); b.joint('spine1', 'hips', J(0, 1.0, -.005)); b.joint('spine2', 'spine1', J(0, 1.12, -.012)); b.joint('chest', 'spine2', J(0, 1.24, -.018))
    b.joint('neck', 'chest', J(0, 1.39, -.012)); b.joint('head', 'neck', J(0, 1.47, 0), end=J(0, 1.8, .02))
    for s, L in ((-1, 'L'), (1, 'R')):
        b.joint('clav' + L, 'chest', J(s * .03, 1.36, .01)); b.joint('uparm' + L, 'clav' + L, J(s * .19, 1.35, -.02)); b.joint('farm' + L, 'uparm' + L, J(s * .215, 1.08, -.03))
        b.joint('hand' + L, 'farm' + L, J(s * .23, .83, -.012), end=J(s * .234, .748, 0))
        for f, z, lens in (('idx', .027, (.04, .026, .02)), ('mid', .009, (.044, .028, .021)), ('rng', -.01, (.04, .026, .02)), ('pnk', -.027, (.032, .02, .017))):
            y = .748; par = 'hand' + L
            for i, ln in enumerate(lens):
                n = '%s%d%s' % (f, i, L); b.joint(n, par, J(s * .235, y, z), end=J(s * .236, y - ln, z) if i == 2 else None); par = n; y -= ln
        par = 'hand' + L
        for i, p in enumerate(((.222, .802, .026), (.226, .773, .05), (.23, .748, .064))):
            n = 'thb%d%s' % (i, L); b.joint(n, par, J(s * p[0], p[1], p[2]), end=J(s * .233, .73, .072) if i == 2 else None); par = n
        b.joint('thigh' + L, 'hips', J(s * .09, .88, 0)); b.joint('shin' + L, 'thigh' + L, J(s * .095, .48, .012)); b.joint('foot' + L, 'shin' + L, J(s * .1, .09, -.008))
        b.joint('toes' + L, 'foot' + L, J(s * .1, .028, .12), end=J(s * .1, .025, .19))
        # shoulder helper: sits on the shoulder joint and turns half as far as the upper arm, so the skin around
        # the shoulder and armpit shares the rotation instead of being torn between chest and arm
        up_, fa_ = Vector(J(s * .19, 1.35, -.02)), Vector(J(s * .215, 1.08, -.03))
        b.joint('shh' + L, 'clav' + L, tuple(up_), end=tuple(up_ + (fa_ - up_) * .3)); b.helpers = getattr(b, 'helpers', []) + [('shh' + L, 'uparm' + L, .5)]
    under_c = lambda v: under if (.8 * k < v[1] < .975 * k) else (legcol if legcol and v[1] < .8 * k else skin)
    # trunk + head
    def trunk_bones(pv):   # the torso only listens to the arms near the shoulders and to the thighs near the hips
        out = ['hips', 'spine1', 'spine2', 'chest', 'neck', 'head', 'clavL', 'clavR']
        if pv.y > 1.22 * k and os.environ.get('TRUNK_ARM', '0') == '1': out += ['uparmL', 'uparmR', 'shhL', 'shhR']
        if pv.y < .9 * k: out += ['thighL', 'thighR']
        return out
    T = b.metaball(trunk_bones, under_c)
    b.ellip(T, J(0, .9, 0), (.165 * k, .11 * k, .12 * k)); b.ellip(T, J(0, 1.03, .02 + .02 * belly), (.158 * k, .14 * k, (.13 + .03 * belly) * k)); b.ellip(T, J(0, 1.1, -.03), (.148 * k, .12 * k, .1 * k))
    b.ellip(T, J(0, 1.245, -.012), (.172 * k, .13 * k, .118 * k)); b.ellip(T, J(0, 1.2, .07), (.13 * k, .08 * k, .06 * k))
    for s in (-1, 1):
        b.ball(T, J(s * .066, .86, -.06), .086 * k); b.ellip(T, J(s * .09, 1.365, -.02), (.085 * k, .042 * k, .06 * k))
        b.ellip(T, J(s * .085, 1.27, .06), (.075 * k, .06 * k, .04 * k))
    b.capsule(T, J(0, 1.3, -.012), J(0, 1.52, .0), .056 * k)
    b.belly = belly; b.bust = []
    if bust:
        for s in (-1, 1): c = J(s * .068, 1.215, .065 + .01 * bust); r = .058 * bust * k; b.ball(T, c, r); b.bust.append((c, r))
    hk = k * head
    hc = (0, 1.47 * k + .14 * hk, .02 * k)
    b.hc = hc; b.hk = hk; b.trunk = T
    head_piece(b, hc, hk, skin, lip=lip, iris=iris)
    for s, L in ((-1, 'L'), (1, 'R')):
        P = lambda n: b.J[n + L]['p']
        A = b.metaball(['clav' + L, 'shh' + L, 'uparm' + L, 'farm' + L, 'hand' + L], skin)
        b.ball(A, J(s * .188, 1.33, -.02), .064 * k)   # the shoulder cap belongs to the arm, so it turns with it
        b.taper(A, P('uparm'), P('farm'), .05 * k, .042 * k, 3); b.ellip(A, Vector(P('uparm')).lerp(Vector(P('farm')), .45), (.05 * k, .08 * k, .052 * k)); b.ball(A, P('farm'), .041 * k)
        b.taper(A, P('farm'), P('hand'), .043 * k, .03 * k, 3); b.ellip(A, Vector(P('farm')).lerp(Vector(P('hand')), .3), (.045 * k, .07 * k, .046 * k)); b.ball(A, P('hand'), .03 * k)
        b.ellip(A, (s * .233 * k, .79 * k, -.002 * k), (.021 * k, .046 * k, .043 * k))
        for f in ('idx', 'mid', 'rng', 'pnk', 'thb'):
            names = ['%s%d%s' % (f, i, L) for i in range(3)]; r = (.012 if f == 'thb' else .0105) * k
            for nm in names:
                a, e = b.seg(nm); v, fc = cap(tuple(a), tuple(e), r, r * .93, 8, 2); b.mesh(names + ['hand' + L], skin, v, fc)
        G = b.metaball(['hips', 'thigh' + L, 'shin' + L, 'foot' + L, 'toes' + L], under_c)
        b.taper(G, P('thigh'), P('shin'), .078 * k, .055 * k, 4); b.ellip(G, Vector(P('thigh')).lerp(Vector(P('shin')), .3), (.08 * k, .13 * k, .085 * k)); b.ball(G, P('shin'), .052 * k)
        b.taper(G, P('shin'), P('foot'), .05 * k, .034 * k, 4); b.ellip(G, (s * .096 * k, .34 * k, -.012 * k), (.05 * k, .1 * k, .055 * k)); b.ball(G, P('foot'), .036 * k)
        b.ellip(G, (s * .1 * k, .045 * k, .045 * k), (.046 * k, .036 * k, .1 * k)); b.ball(G, (s * .1 * k, .045 * k, -.025 * k), .036 * k); b.ellip(G, (s * .1 * k, .028 * k, .145 * k), (.045 * k, .024 * k, .05 * k))
    return b

# ---------------- hair: thousands of thin tapered strands ----------------
import random
def strands_mesh(lines, r0):
    """lines: list of point lists. Each strand is a 3-sided tube that tapers to a point."""
    V, F = [], []
    for pts in lines:
        pts = [Vector(p) for p in pts]; n = len(pts); base = len(V)
        for i in range(n - 1):
            t = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
            a = t.cross(Vector((0, 1, 0))) if abs(t.y) < .9 else t.cross(Vector((1, 0, 0))); a.normalize(); c = t.cross(a)
            r = r0 * (1 - i / (n - 1) * .85)
            for k in range(3):
                ang = 2 * PI * k / 3; V.append(tuple(pts[i] + (a * math.cos(ang) + c * math.sin(ang)) * r))
        V.append(tuple(pts[-1])); tip = len(V) - 1
        for i in range(n - 2):
            for k in range(3):
                k2 = (k + 1) % 3; F.append((base + i * 3 + k, base + i * 3 + k2, base + (i + 1) * 3 + k2, base + (i + 1) * 3 + k))
        for k in range(3): F.append((base + (n - 2) * 3 + k, base + (n - 2) * 3 + (k + 1) % 3, tip))
    return V, F

def grow(root, d, L, surf, steps=5, gravity=.35, curl=Vector((0, 0, 0)), R=None):
    """Grow a strand from root in direction d, bending with gravity, kept outside the surface (surf(p) -> pushed point)."""
    p = Vector(root); d = Vector(d).normalized(); out = [tuple(p)]
    for i in range(steps):
        d = (d + Vector((0, -gravity / steps, 0)) + curl / steps + (Vector((R.uniform(-1, 1), R.uniform(-1, 1), R.uniform(-1, 1))) * .12 if R else Vector())).normalized()
        p = surf(p + d * L / steps); out.append(tuple(p))
    return out

def jiji_body():
    b = human('jiji_body', 1.0, skin=0xf0c4a0, under=0x5a6470, belly=1.4, head=1.25)
    hc, hk = b.hc, b.hk; R = random.Random(7); C = Vector(hc)
    E = lambda x, y, z: (x * hk, hc[1] + y * hk, hc[2] + z * hk)
    bvh = b.surface(b.headp)
    def near(p):
        loc, n, _, _ = bvh.find_nearest(Vector(p)); n = Vector(n)
        if n.dot(loc - C) < 0: n = -n
        return loc, n
    def keep(pad):
        def f(p):
            loc, n = near(p); h = (p - loc).dot(n)
            return p if h >= pad else p + n * (pad - h)
        return f
    def front(x, y):
        hit = bvh.ray_cast(Vector((x, y, hc[2] + 1)), Vector((0, 0, -1)))
        return None if hit[0] is None else (Vector(hit[0]), near(hit[0])[1])
    SH = (0xf7f6f0, 0xeceae2, 0xdcd9d0, 0xc6c2b8)
    buckets = {c: [] for c in SH}
    def put(line): buckets[R.choice(SH[:3] if R.random() < .85 else SH)].append(line)
    RAD = Vector((.152 * hk, .168 * hk, .158 * hk))
    # fringe: back and sides, lying on the scalp, bald on top
    for i in range(2600):
        az = math.radians(R.uniform(60, 300)); el = R.uniform(-.45, .22) + .1 * math.cos(az)
        d0 = Vector((math.cos(el) * math.sin(az) * RAD.x, math.sin(el) * RAD.y, math.cos(el) * math.cos(az) * RAD.z))
        loc, n = near(C + d0); root = loc + n * .0015
        if min((loc - e).length for e in b.ears) < .056 * hk: continue
        down = (Vector((0, -1, 0)) - n * n.dot(Vector((0, -1, 0)))).normalized(); back = (Vector((0, 0, -1)) - n * n.dot(Vector((0, 0, -1))))
        d = (down + back * .25 + n * R.uniform(.12, .3)).normalized()
        L = R.uniform(.03, .058) * hk * (1.2 if el < -.15 else 1)
        put(grow(root, d, L, keep(.002 + R.uniform(0, .004)), 5, .35, n * .15, R))
    for i in range(0 if 'all' in WEAR else 45):   # a few wispy flyaways on the crown (hidden when the cap is on)
        az = math.radians(R.uniform(0, 360)); el = R.uniform(.6, 1.25)
        loc, n = near(C + Vector((math.cos(el) * math.sin(az) * RAD.x, math.sin(el) * RAD.y, math.cos(el) * math.cos(az) * RAD.z)))
        put(grow(loc + n * .001, n * .3 + Vector((R.uniform(-.8, .8), -.2, R.uniform(-.8, .8))), R.uniform(.012, .022) * hk, keep(.0015), 4, .5, Vector(), R))
    # bushy brows, drooping at the outer ends
    for s in (-1, 1):
        for i in range(240):
            t = R.random(); x = s * (.02 + t * .088) * hk; y = hc[1] + (.064 + .016 * math.sin(t * PI * .9) - .022 * t * t + R.uniform(-.007, .007)) * hk
            h = front(x, y)
            if not h: continue
            loc, n = h; side = Vector((s, 0, 0)); side = (side - n * n.dot(side)).normalized(); up = (Vector((0, 1, 0)) - n * n.dot(Vector((0, 1, 0)))).normalized()
            d = (side * (.7 + t * .5) + up * (.5 - t * 1.0) + n * .35).normalized()
            put(grow(loc + n * .001, d, R.uniform(.018, .034) * hk * (1 + t * .5), keep(.002), 4, .2 + t * .45, side * .2, R))
    # walrus moustache under the nose
    for i in range(1100):
        t = R.uniform(-1, 1); x = t * .062 * hk; y = hc[1] + (-.03 - R.random() * .022 + .008 * (1 - abs(t))) * hk
        h = front(x, y)
        if not h: continue
        loc, n = h; side = Vector((1 if t > 0 else -1, 0, 0))
        d = (Vector((0, -1, 0)) + side * abs(t) * .7 + n * .45).normalized()
        L = (.03 + .036 * abs(t) ** 1.4) * hk * R.uniform(.85, 1.1)
        put(grow(loc + n * .002, d, L, keep(.004), 6, .55 + .4 * abs(t), side * .1 + n * .1, R))
    for c, lines in buckets.items():
        if lines: b.part('head', c, strands_mesh(lines, .0017 * hk), 'hair')
    jiji_wear(b, WEAR)
    return b

def jiji_clothes(b):
    """Flat cap, white shirt, olive cable-knit cardigan, baggy trousers, leather shoes and a cane."""
    from bl_lib import box, lat, frame, RX
    J = lambda n: Vector(b.J[n]['p']); hc, hk = b.hc, b.hk; C = Vector(hc); RAD = b.RAD
    CARD, CARDD, SHIRT, PANTS, SHOE, SOLE, BTN = 0x7d8f5a, 0x67784a, 0xf6f2e8, 0x6a5440, 0x6a4428, 0x2a1d14, 0x5a3a24
    # shirt under the cardigan (shows in the V and at the collar)
    Sh = b.metaball([], SHIRT, res=.016, cloth=True)
    b.ellip(Sh, (0, 1.245, -.012), (.182, .138, .128)); b.ellip(Sh, (0, 1.2, .07), (.14, .088, .07)); b.capsule(Sh, (0, 1.33, -.012), (0, 1.405, -.008), .066)
    for s in (-1, 1): b.ellip(Sh, (s * .09, 1.365, -.02), (.093, .05, .068)); b.ellip(Sh, (s * .085, 1.27, .06), (.083, .068, .048))
    # spring joints for the loose parts
    for n, d in (('hemF', (0, 0, 1)), ('hemB', (0, 0, -1)), ('hemL', (-1, 0, 0)), ('hemR', (1, 0, 0))):
        rx = .2 if d[0] else .2; rz = .21 if d[2] > 0 else .15
        b.spring(n, 'spine1', (d[0] * rx * .8, 1.02, d[2] * rz * .8), (d[0] * (rx + .025), .8, d[2] * (rz + .03)), .2, .8, .002)
    for L in 'LR':
        e, w = J('farm' + L), J('hand' + L); b.spring('cuff' + L, 'farm' + L, tuple(e.lerp(w, .45)), tuple(e.lerp(w, 1.0) + Vector((0, -.01, .005))), .3, .75, .001)
        k, a = J('shin' + L), J('foot' + L); b.spring('pant' + L, 'shin' + L, tuple(k.lerp(a, .3)), tuple(a + Vector((0, .05, .01))), .35, .7, .001)
    def near_arm(pv):
        for L in 'LR':
            for a0, a1 in ((J('uparm' + L), J('farm' + L)), (J('farm' + L), J('hand' + L))):
                ax = a1 - a0; tt = max(0, min(1, (pv - a0).dot(ax) / ax.length_squared))
                if (pv - (a0 + ax * tt)).length < .1: return True
        return False
    def hem_mix(pv):
        if pv.y > 1.0 or near_arm(pv): return []
        amt = min(1, (1.0 - pv.y) / .17) ** 1.4 * .6; ang = math.atan2(pv.x, pv.z)
        ws = [('hemF', max(0, math.cos(ang))), ('hemB', max(0, -math.cos(ang))), ('hemR', max(0, math.sin(ang))), ('hemL', max(0, -math.sin(ang)))]
        t = sum(w for _, w in ws); out = [(n, w / t * amt) for n, w in ws if w > .01]
        for L in 'LR':   # sleeve ends
            e, w = J('farm' + L), J('hand' + L); ax = w - e; tt = (pv - e).dot(ax) / ax.length_squared
            if tt > .3 and (pv - (e + ax * max(0, min(1, tt)))).length < .09: return [('cuff' + L, min(1, (tt - .3) / .55) * .45)]
        return out
    def sleeve_mix(pv):
        for L in 'LR':
            e, w = J('farm' + L), J('hand' + L); ax = w - e; tt = (pv - e).dot(ax) / ax.length_squared
            if tt > .3 and (pv - (e + ax * max(0, min(1, tt)))).length < .09: return [('cuff' + L, min(1, (tt - .3) / .55) * .45)]
        return hem_mix(pv)
    def pant_mix(pv):
        for L in 'LR':
            k, a = J('shin' + L), J('foot' + L); ax = a - k; tt = (pv - k).dot(ax) / ax.length_squared
            if tt > .2 and (pv - (k + ax * max(0, min(1, tt)))).length < .12: return [('pant' + L, min(1, (tt - .2) / .7) * .35)]
        return []
    # cardigan: a looser cut that hangs off the belly and flares at the hem
    Cd = b.metaball([], CARD, res=.016, cloth=True); Cd['mix'] = sleeve_mix
    b.ellip(Cd, (0, 1.03, .052), (.19, .17, .205)); b.ellip(Cd, (0, 1.1, -.03), (.18, .15, .13)); b.ellip(Cd, (0, 1.245, -.012), (.198, .155, .145))
    b.ellip(Cd, (0, 1.2, .07), (.156, .104, .086)); b.ellip(Cd, (0, .89, .012), (.2, .08, .19))
    for s in (-1, 1):   # creases: folds at the waist and under the belly
        b.capsule(Cd, (s * .19, .97, -.02), (s * .12, .95, .17), .006, neg=True, st=3); b.capsule(Cd, (s * .17, .9, -.05), (s * .18, .88, .12), .005, neg=True, st=3)
    for s in (-1, 1):
        b.ellip(Cd, (s * .09, 1.36, -.02), (.1, .052, .074)); b.ellip(Cd, (s * .085, 1.27, .06), (.095, .08, .06)); b.ball(Cd, (s * .188, 1.33, -.02), .084); b.ball(Cd, (s * .066, .88, -.06), .092)
    cuffs = []
    for L in 'LR':
        a, e, w = J('uparm' + L), J('farm' + L), J('hand' + L); we = e.lerp(w, .86)
        b.taper(Cd, a, e, .07, .062, 3); b.ellip(Cd, a.lerp(e, .45), (.07, .095, .072)); b.ball(Cd, e, .062); b.taper(Cd, e, we, .062, .056, 3); cuffs.append((we, (w - e).normalized()))
        for k in range(3):   # bunching folds at the inner elbow and along the forearm
            c = e.lerp(we, .15 + k * .25); b.capsule(Cd, tuple(c + Vector((0, .0, .055))), tuple(c + Vector((s * .03 if False else 0, -.02, .03))), .006, neg=True, st=3)
    b.capsule(Cd, (0, 1.3, -.012), (0, 1.52, 0), .074, neg=True, st=3)                 # neck opening
    b.capsule(Cd, (0, 1.37, .11), (0, 1.15, .175), .034, neg=True, st=3)                # V-neck
    # trousers
    Tr = b.metaball([], PANTS, res=.016, cloth=True); Tr['mix'] = pant_mix
    b.ellip(Tr, (0, .96, 0), (.184, .1, .142))
    for L, s in (('L', -1), ('R', 1)):
        th, kn, an = J('thigh' + L), J('shin' + L), J('foot' + L); hem = an + Vector((0, .055, .005))
        b.ball(Tr, (s * .066, .87, -.06), .1); b.taper(Tr, th + Vector((0, .04, 0)), kn, .104, .082, 4); b.ball(Tr, kn, .08); b.taper(Tr, kn, hem, .078, .072, 4)
        for k in range(4): c = kn.lerp(hem, .7 + k * .08); b.capsule(Tr, tuple(c + Vector((-.08, 0, 0))), tuple(c + Vector((.08, -.012, .0))), .005, neg=True, st=3)   # ankle bunching
        b.capsule(Tr, tuple(kn + Vector((-.07, .03, -.06))), tuple(kn + Vector((.07, .03, -.06))), .006, neg=True, st=3)   # back of the knee
    b.capsule(Tr, (0, .8, .0), (0, .05, .0), .03, neg=True, st=3)                    # keep the legs apart below the crotch
    # shoes and soles
    Sho = b.metaball([], SHOE, res=.011, cloth=True); Sol = b.metaball([], SOLE, res=.011, cloth=True)
    for s in (-1, 1):
        b.ellip(Sho, (s * .1, .052, .045), (.058, .048, .12)); b.ball(Sho, (s * .1, .052, -.025), .05); b.ellip(Sho, (s * .1, .036, .152), (.056, .034, .066)); b.ball(Sho, (s * .1, .09, -.008), .047)
        b.ellip(Sol, (s * .1, .012, .062), (.062, .014, .142))
    # surface details
    cb = b.surface(Cd)
    def on(x, y, zmin=.08):
        hit = cb.ray_cast(Vector((x, y, 1.0)), Vector((0, 0, -1)))
        return None if hit[0] is None or hit[0].z < zmin else (Vector(hit[0]), Vector(hit[1]))
    al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    for y in (1.1, 1.02, .94, .87):
        h = on(.0, y)
        if h: b.cmesh(BTN, ell(tuple(h[0] + h[1] * .005), (.015, .015, .006), 10, 4, al(h[1])))
    for x in (-.135, -.08, .08, .135):
        pts = [on(x * (1 - .1 * ((y - .98) / .15) ** 2), y) for y in (.86, .93, 1.0, 1.07, 1.13)]
        pts = [tuple(p[0] + p[1] * .004) for p in pts if p]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(CARDD, cap(a2, e2, .0055, .0055, 6, 1))
    for s in (-1, 1):
        h = on(s * .115, .935)
        if h: b.cmesh(CARDD, box(tuple(h[0] + h[1] * .002), (.09, .08, .006), al(h[1])))
        b.cmesh(SHIRT, box((s * .036, 1.392, .095), (.06, .012, .06), RY(s * .55) @ RX(-.5) @ RZ(s * .4)))
    b.cmesh(CARDD, tor((0, .835, 0), .178, .016, (0, 1, 0), 28, 5, sz=.9))
    b.cmesh(CARDD, tor((0, 1.395, -.01), .078, .014, (0, 1, .05), 22, 5))
    for we, d in cuffs: b.cmesh(CARDD, tor(tuple(we - d * .01), .05, .013, tuple(d), 16, 5))
    # flat cap (rides on the head bone)
    y0 = .075 * hk
    prof = [(y0, .178 * hk / 1.25 * 1.25), (y0 + .05 * hk, .182 * hk / 1.25 * 1.25), (y0 + .1 * hk, .168 * hk / 1.25 * 1.25), (y0 + .14 * hk, .13 * hk / 1.25 * 1.25), (y0 + .163 * hk, .07 * hk / 1.25 * 1.25), (y0 + .17 * hk, 0)]
    prof = [(y0 - .002, 0)] + [(y, r * RAD.x / (.152 * hk)) for y, r in prof]
    b.part('head', 0x7a5a3a, lat(prof, 26, frame((0, C.y, C.z - .006)), 1, 1.06), 'cap')
    b.part('head', 0x5e4429, tor((0, C.y + y0 + .006, C.z - .006), .178 * RAD.x / (.152 * hk), .007, (0, 1, 0), 26, 4, sz=1.06), 'cap')
    b.part('head', 0x7a5a3a, ell((0, C.y + y0 + .008, C.z + RAD.z * 1.04 + .045), (.125, .011, .07), 14, 4, RX(.18)), 'cap')
    b.part('head', 0x5e4429, ell((0, C.y + y0 + .17 * hk, C.z - .006), (.016, .008, .016), 8, 3), 'cap')
    # cane in the right hand
    hp = J('handR'); top = Vector((hp.x + .006, .8, .022))
    b.part('handR', 0x8a5a2a, cap(tuple(top), (top.x, .015, top.z + .03), .012, .011, 8, 1), 'cane')
    b.part('handR', 0x8a5a2a, tor(tuple(top + Vector((0, .0, -.04))), .04, .012, (1, 0, 0), 14, 6, arc=.5), 'cane')
    b.part('handR', 0x2a2a2a, cap((top.x, .03, top.z + .029), (top.x, -.0, top.z + .03), .014, .014, 8, 1), 'cane')
    b.part('handR', 0xe8c55a, tor((top.x, .7, top.z + .004), .013, .004, (0, 1, 0), 10, 4), 'cane')

WEAR = os.environ.get('WEAR', 'pants,shirt,shoes,cardigan,cap,cane').split(',')

def wear_pants(b, PANTS=0x6a5440, BELT=0x3a2a1e, GOLD=0xe8c55a):
    """High-waisted wool trousers with a belt, fly, pockets, front creases and turn-ups."""
    from bl_lib import box, RX
    J = lambda n: Vector(b.J[n]['p'])
    SEAM = dark(PANTS, .8)
    WAIST = 1.0
    def pant_mix(pv):
        for L in 'LR':
            k, a = J('shin' + L), J('foot' + L); ax = a - k; tt = (pv - k).dot(ax) / ax.length_squared
            if tt > .2 and (pv - (k + ax * max(0, min(1, tt)))).length < .12: return [('pant' + L, min(1, (tt - .2) / .7) * .35)]
        return []
    b.cloth_src = ['hips', 'spine1', 'thighL', 'thighR']
    Tr = b.metaball([], PANTS, res=.013, cloth=True)
    bf = (.15 + .05 * getattr(b, 'belly', 1.4)) / .22   # 1.0 for Grandpa's belly, smaller for a flat one
    b.ellip(Tr, (0, .94, .035 * bf), (.188, .11, .2 * bf)); b.ellip(Tr, (0, .885, -.02), (.18, .085, .16))
    for s in (-1, 1): b.ball(Tr, (s * .066, .875, -.065), .1)
    b.capsule(Tr, (0, .80, .0), (0, .7, .0), .05, neg=True, st=3)
    b.ellip(Tr, (0, WAIST + .26, .02), (.42, .25, .42), neg=True, st=4)          # cut the top off at the waist
    hems = []; legs = []
    for L, s in (('L', -1), ('R', 1)):
        b.cloth_src = ['thigh' + L, 'shin' + L, 'foot' + L]
        Lg = b.metaball([], PANTS, res=.013, cloth=True); legs.append(Lg)   # no sway below the knee
        th, kn, an = J('thigh' + L), J('shin' + L), J('foot' + L); hem = an + Vector((0, .06, .005)); hems.append((hem, (an - kn).normalized(), s))
        top = th + Vector((s * .008, .02, -.005))
        b.taper(Lg, top, kn, .092, .08, 4); b.ball(Lg, kn, .078); b.taper(Lg, kn, hem, .076, .07, 4)
        for k in range(4): c = kn.lerp(hem, .72 + k * .08); b.capsule(Lg, tuple(c + Vector((-.08, 0, 0))), tuple(c + Vector((.08, -.012, .0))), .0045, neg=True, st=3)
        b.capsule(Lg, tuple(kn + Vector((-.07, .03, -.06))), tuple(kn + Vector((.07, .03, -.06))), .006, neg=True, st=3)
        b.capsule(Lg, tuple(th.lerp(kn, .35) + Vector((s * .02, 0, .09))), tuple(th.lerp(kn, .55) + Vector((-s * .03, -.03, .085))), .004, neg=True, st=3)
    b.cloth_src = ['hips', 'spine1']   # belt, loops, fly and pockets follow the pelvis only
    # details on the real trouser surface
    tb = b.surface(Tr, *legs)
    def hit(x, y, back=False):
        h = tb.ray_cast(Vector((x, y, -1.0 if back else 1.0)), Vector((0, 0, 1 if back else -1)))
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    def ring_pt(a, y):
        o = Vector((math.sin(a) * .6, y, math.cos(a) * .6)); h = tb.ray_cast(o, (Vector((0, y, .02)) - o).normalized())
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    def line(pts, r, col):
        pts = [tuple(p) for p in pts if p is not None]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
    by = WAIST - .03
    ring = [ring_pt(math.radians(a), by) for a in range(0, 361, 10)]
    line([h[0] + h[1] * .006 for h in ring if h], .016, BELT)
    for a in (40, 110, 180, 250, 320):
        h = ring_pt(math.radians(a), by)
        if h: b.cmesh(PANTS, box(tuple(h[0] + h[1] * .02), (.014, .05, .006), al(h[1])))
    h = ring_pt(0, by)
    if h: b.cmesh(GOLD, box(tuple(h[0] + h[1] * .022), (.056, .042, .008), al(h[1]))); b.cmesh(BELT, box(tuple(h[0] + h[1] * .026), (.034, .022, .004), al(h[1])))
    line([(lambda q: q[0] + q[1] * .0025 if q else None)(hit(.014 - .01 * max(0, (y - .86) / -.04), y)) for y in (by - .04, .96, .92, .89, .87, .855)], .0028, SEAM)
    for s in (-1, 1):
        line([(lambda q: q[0] + q[1] * .0025 if q else None)(hit(s * x, y)) for x, y in ((.115, by - .035), (.13, .97), (.145, .935), (.16, .9))], .0028, SEAM)
        for x0, y0 in ((.06, .9),):
            pts = [hit(s * (x0 + dx), y0 + dy, True) for dx, dy in ((-.04, .04), (.04, .04), (.04, -.04), (-.04, -.04), (-.04, .04))]
            line([q[0] + q[1] * .0025 for q in pts if q], .0024, SEAM)
            q = hit(s * x0, y0 + .025, True)
            if q: b.cmesh(SEAM, ell(tuple(q[0] + q[1] * .004), (.007, .007, .003), 8, 3, al(q[1])))
    for L, s in (('L', -1), ('R', 1)):
        b.cloth_src = ['thigh' + L, 'shin' + L]
        th, kn = J('thigh' + L), J('shin' + L)
        pts = [hit(p.x, p.y) for p in [th.lerp(kn, t) for t in (.25, .45, .65, .85, 1.0)] + [kn.lerp(hems[0 if s < 0 else 1][0], t) for t in (.2, .45, .7, .9)]]
        line([q[0] + q[1] * .002 for q in pts if q and q[0].z > .0], .0026, SEAM)
    for (hem, d, s), L in zip(hems, 'LR'): b.cloth_src = ['shin' + L, 'foot' + L]; b.cmesh(SEAM, tor(tuple(hem - d * .005), .074, .012, tuple(d), 18, 5))
    b.cloth_src = None

def wear_shirt(b, SHIRT=0xf4f2ec, dots=None, pocket=True):
    """Long-sleeved white dress shirt, tucked into the trousers: collar, button placket, chest pocket, cuffs."""
    from bl_lib import box
    J = lambda n: Vector(b.J[n]['p'])
    SEAM, BTN = dark(SHIRT, .88), (0xf2efe6 if dots else dark(SHIRT, .95))
    E = .014; bz, brz = .02 + .02 * b.belly, .13 + .03 * b.belly                                                  # ease over the skin
    b.cloth_src = ['hips', 'spine1', 'spine2', 'chest', 'neck', 'clavL', 'clavR']
    Sh = b.metaball([], SHIRT, res=.013, cloth=True)
    b.ellip(Sh, (0, 1.03, bz), (.158 + E, .14 + E, brz + E))           # over the belly
    for c, r in b.bust: b.ball(Sh, c, r + E)
    b.ellip(Sh, (0, 1.1, -.03), (.148 + E, .12 + E, .1 + E))
    b.ellip(Sh, (0, 1.245, -.012), (.172 + E, .13 + E, .118 + E))
    b.ellip(Sh, (0, 1.2, .07), (.13 + E, .08 + E, .06 + E))
    bf = (.15 + .05 * b.belly) / .22
    b.ellip(Sh, (0, .955, .03 * bf), (.176, .07, .185 * bf))                       # tucked part, hidden by the trousers
    b.ellip(Sh, (0, .995, .035 * bf), (.18, .035, .2 * bf))                        # a little blousing over the belt
    for s in (-1, 1):
        b.ellip(Sh, (s * .09, 1.365, -.02), (.085 + E, .042 + E, .06 + E))   # over the traps
        b.ellip(Sh, (s * .085, 1.27, .06), (.075 + E, .06 + E, .04 + E))      # over the pecs
    b.capsule(Sh, (0, 1.37, -.012), (0, 1.6, .0), .061, neg=True, st=3)    # neck opening
    b.ellip(Sh, (0, .62, 0), (.4, .3, .4), neg=True, st=4)                 # nothing below the hips
    cuffs = []; sleeves = []
    for L, s in (('L', -1), ('R', 1)):
        b.cloth_src = ['shh' + L, 'uparm' + L, 'farm' + L, 'hand' + L]   # not clav: torso skin near the armpit must not pull the sleeve
        Sl = b.metaball([], SHIRT, res=.013, cloth=True); sleeves.append(Sl)
        a, e, w = J('uparm' + L), J('farm' + L), J('hand' + L); we = e.lerp(w, .88)
        b.ball(Sl, (s * .188, 1.33, -.02), .064 + E)
        b.taper(Sl, a, e, .05 + E, .042 + E, 3); b.ellip(Sl, a.lerp(e, .45), (.05 + E, .08 + E, .052 + E)); b.ball(Sl, e, .041 + E)
        b.taper(Sl, e, we, .043 + E, .036 + E, 3); b.ellip(Sl, e.lerp(w, .3), (.045 + E, .07 + E, .046 + E))
        for k in range(3):   # bunching at the inner elbow
            c = e.lerp(we, .08 + k * .12); b.capsule(Sl, tuple(c + Vector((-.05, .01, .05))), tuple(c + Vector((.05, -.01, .05))), .004, neg=True, st=3)
        b.capsule(Sl, tuple(a.lerp(e, .6) + Vector((-.05, 0, -.05))), tuple(a.lerp(e, .75) + Vector((.05, 0, -.05))), .004, neg=True, st=3)
        cuffs.append((L, we, (w - e).normalized()))
    tb = b.surface(Sh); b.shirt_bvh = tb
    al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    def hit(x, y, back=False):
        h = tb.ray_cast(Vector((x, y, -1.0 if back else 1.0)), Vector((0, 0, 1 if back else -1)))
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    def line(pts, r, col):
        pts = [tuple(p) for p in pts if p is not None]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
    b.cloth_src = ['spine1', 'spine2', 'chest', 'neck']
    # button placket down the front
    for x in (-.016, .016):
        line([(lambda q: q[0] + q[1] * .002 if q else None)(hit(x, y)) for y in (1.36, 1.3, 1.22, 1.14, 1.07, 1.01)], .0022, SEAM)
    for y in (() if getattr(b, 'tie', False) else (1.33, 1.25, 1.17, 1.09, 1.025)):
        q = hit(0, y)
        if q: b.cmesh(BTN, ell(tuple(q[0] + q[1] * .004), (.008, .008, .0035), 10, 4, al(q[1])))
    if dots:   # polka dots all over, sleeves included
        rnd = random.Random(3); sb = b.surface(*sleeves); b.cloth_src = ['spine1', 'spine2', 'chest']
        for y in [.99 + .042 * i for i in range(10)]:
            for a in range(0, 360, 22):
                aa = math.radians(a + rnd.uniform(-6, 6) + (11 if int(y * 100) % 2 else 0)); yy = y + rnd.uniform(-.008, .008)
                o = Vector((math.sin(aa) * .6, yy, math.cos(aa) * .6)); h = tb.ray_cast(o, (Vector((0, yy, .02)) - o).normalized())
                if h[0] is not None and abs(h[0].x) > .025: b.cmesh(dots, ell(tuple(Vector(h[0]) + Vector(h[1]) * .0006), (.009, .009, .0011), 16, 6, al(Vector(h[1]))))
        for L, s2 in (('L', -1), ('R', 1)):
            b.cloth_src = ['uparm' + L, 'farm' + L]; a0, e0, w0 = J('uparm' + L), J('farm' + L), J('hand' + L)
            for t in [i / 7 for i in range(1, 14)]:
                c = a0.lerp(e0, t) if t <= 1 else e0.lerp(w0, (t - 1) * .8)
                for a in range(0, 360, 60):
                    aa = math.radians(a + 30 * (int(t * 7) % 2)); o = c + Vector((math.sin(aa), 0, math.cos(aa))) * .3
                    h = sb.ray_cast(o, (c - o).normalized())
                    if h[0] is not None: b.cmesh(dots, ell(tuple(Vector(h[0]) + Vector(h[1]) * .0006), (.0075, .0075, .0011), 16, 6, al(Vector(h[1]))))
        b.cloth_src = ['spine1', 'spine2', 'chest', 'neck']
    # chest pocket on the left
    pts = [] if not pocket else [hit(.085 + dx, 1.25 + dy) for dx, dy in ((-.035, .035), (-.035, -.04), (.035, -.04), (.035, .035))]
    line([q[0] + q[1] * .002 for q in pts if q], .0022, SEAM)
    q = hit(.085, 1.285) if pocket else None
    if q: b.cmesh(SHIRT, box(tuple(q[0] + q[1] * .003), (.072, .006, .004), al(q[1])))
    # collar: a stand around the neck and two points lying on the chest
    b.cloth_src = ['neck', 'chest']
    for y, R in ((1.384, .072), (1.402, .07), (1.418, .068)):
        b.cmesh(SHIRT, tor((0, y, -.006), R, .011, (0, 1, .12), 26, 6, sz=.98))
    b.cmesh(SEAM, tor((0, 1.372, -.006), .08, .0028, (0, 1, .12), 26, 4))
    for s in (-1, 1):
        q = hit(s * .032, 1.37)
        if q:
            n = q[1]; c = q[0] + n * .009 + Vector((s * .012, .004, 0))
            rot = al(n) @ Matrix.Rotation(-s * .5, 4, 'Z')
            b.cmesh(SHIRT, box(tuple(c), (.04, .064, .007), rot))
    # cuffs
    for L, we, d in cuffs:
        b.cloth_src = ['farm' + L, 'hand' + L]
        b.cmesh(SHIRT, tor(tuple(we - d * .012), .044, .012, tuple(d), 18, 6))
        b.cmesh(BTN, ell(tuple(we - d * .012 + Vector((0, 0, .056))), (.006, .006, .003), 8, 3))
    b.cloth_src = None

def wear_shoes(b, SHOE=0x5e3b22, laces=True):
    """Brown leather lace-up shoes: toe cap, laces with eyelets, welt stitching, dark sole and heel."""
    SHOED, SOLE, LACE, EYE = dark(SHOE, .78), 0x231811, dark(SHOE, .45), 0xb89a5a
    ups = []
    for L, s in (('L', -1), ('R', 1)):
        x = s * .1
        b.cloth_src = ['foot' + L, 'toes' + L]
        U = b.metaball([], SHOE, res=.01, cloth=True); ups.append((L, x, U))
        b.ellip(U, (x, .05, .045), (.058, .046, .112)); b.ball(U, (x, .052, -.03), .05)
        b.ellip(U, (x, .036, .152), (.055, .032, .072)); b.ball(U, (x, .086, -.012), .045)
        b.capsule(U, (x, .135, -.012), (x, .2, -.01), .041, neg=True, st=3)     # ankle opening
        for k in range(2):   # creases where the toes bend
            z = .105 + k * .018; b.capsule(U, (x - .06, .07, z), (x + .06, .07, z + .006), .0035, neg=True, st=3)
        So = b.metaball([], SOLE, res=.01, cloth=True)
        b.ellip(So, (x, .011, .07), (.063, .011, .15)); b.ellip(So, (x, .014, -.035), (.053, .014, .052))
    for L, x, U in ups:
        b.cloth_src = ['foot' + L, 'toes' + L]
        tb = b.surface(U)
        def top(xx, z):
            h = tb.ray_cast(Vector((xx, .5, z)), Vector((0, -1, 0)))
            return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
        def side(a, y):
            d = Vector((math.sin(a), 0, math.cos(a))); o = Vector((x, y, .055)) + d * .4
            h = tb.ray_cast(o, -d); return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
        def line(pts, r, col):
            pts = [tuple(p) for p in pts if p is not None]
            for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
        if not laces:   # comfort shoe: a strap across the instep with a buckle
            line([(lambda h: h[0] + h[1] * .003 if h else None)(top(x + dx, .03 + .012 * (dx / .05) ** 2)) for dx in (-.05, -.035, -.02, -.005, .01, .025, .04, .055)], .007, SHOED)
            q = top(x + .035, .035)
            if q: b.cmesh(EYE, tor(tuple(q[0] + q[1] * .008), .008, .002, tuple(q[1]), 10, 3))
        else:   # laces: eyelets either side of the tongue, criss-crossed, bow at the top
            zs = (.035, .055, .075, .095)
            eL = [top(x - .018, z) for z in zs]; eR = [top(x + .018, z) for z in zs]
            for q in eL + eR:
                if q: b.cmesh(EYE, tor(tuple(q[0] + q[1] * .002), .004, .0015, tuple(q[1]), 8, 3))
            for i2 in range(len(zs) - 1):
                for a2, e2 in ((eL[i2], eR[i2 + 1]), (eR[i2], eL[i2 + 1])):
                    if a2 and e2: line([a2[0] + a2[1] * .004, e2[0] + e2[1] * .004], .0022, LACE)
            if eL[0] and eR[0]: line([eL[0][0] + eL[0][1] * .004, eR[0][0] + eR[0][1] * .004], .0022, LACE)
            q = top(x, .026)
            if q:
                c = q[0] + q[1] * .006
                for d in (-1, 1): b.cmesh(LACE, tor(tuple(c + Vector((d * .012, 0, 0))), .009, .0022, (0, 1, .5), 10, 3))
        # toe cap seam and welt stitching
        line([(lambda h: h[0] + h[1] * .0015 if h else None)(top(x + dx, .118 + .02 * (dx / .055) ** 2)) for dx in (-.05, -.03, -.01, .01, .03, .05)], .0018, SHOED)
        line([(lambda h: h[0] + h[1] * .0015 if h else None)(side(math.radians(a), .026)) for a in range(0, 361, 15)], .0016, SHOED)
    b.cloth_src = None

def wear_cardigan(b, CARD=0x7d8f5a, buttons=0x5a3a24):
    """Olive cable-knit cardigan over the shirt: V-neck, buttoned front, patch pockets, ribbed hem and cuffs."""
    from bl_lib import box
    J = lambda n: Vector(b.J[n]['p'])
    CARDD, BTN = dark(CARD, .83), buttons
    E = .03; bz, brz = .02 + .02 * b.belly, .13 + .03 * b.belly                                                   # ease over the skin (the shirt has .014)
    b.cloth_src = ['hips', 'spine1', 'spine2', 'chest', 'neck', 'clavL', 'clavR']
    Cd = b.metaball([], CARD, res=.013, cloth=True)
    b.ellip(Cd, (0, 1.03, bz + .002), (.158 + E, .14 + E, brz + E + .004))
    for c, r in b.bust: b.ball(Cd, c, r + E)
    b.ellip(Cd, (0, 1.1, -.03), (.148 + E, .12 + E, .1 + E))
    b.ellip(Cd, (0, 1.245, -.012), (.172 + E, .13 + E, .118 + E))
    b.ellip(Cd, (0, 1.2, .07), (.13 + E, .08 + E, .06 + E))
    b.ellip(Cd, (0, .9, .02), (.205, .08, .215))                         # hangs over the belt
    b.ellip(Cd, (0, .985, .035), (.205, .07, .235))                      # room for the bloused shirt
    for s in (-1, 1):
        b.ellip(Cd, (s * .09, 1.365, -.02), (.085 + E, .042 + E, .06 + E))
        b.ellip(Cd, (s * .085, 1.27, .06), (.075 + E, .06 + E, .04 + E))
        b.ball(Cd, (s * .066, .9, -.06), .095)
    b.capsule(Cd, (0, 1.33, -.012), (0, 1.6, 0), .078, neg=True, st=3)      # neck opening
    b.capsule(Cd, (0, 1.42, .1), (0, 1.13, .2), .036, neg=True, st=3)        # V-neck
    b.ellip(Cd, (0, .6, 0), (.4, .25, .4), neg=True, st=4)                  # hem
    cuffs = []
    for L, s in (('L', -1), ('R', 1)):
        b.cloth_src = ['shh' + L, 'uparm' + L, 'farm' + L, 'hand' + L]
        Sl = b.metaball([], CARD, res=.013, cloth=True)
        a, e, w = J('uparm' + L), J('farm' + L), J('hand' + L); we = e.lerp(w, .8)
        b.ball(Sl, (s * .188, 1.33, -.02), .064 + E)
        b.taper(Sl, a, e, .05 + E, .042 + E, 3); b.ellip(Sl, a.lerp(e, .45), (.05 + E, .08 + E, .052 + E)); b.ball(Sl, e, .041 + E)
        b.taper(Sl, e, we, .043 + E, .038 + E, 3); b.ellip(Sl, e.lerp(w, .3), (.045 + E, .07 + E, .046 + E))
        for k in range(3):
            c = e.lerp(we, .08 + k * .14); b.capsule(Sl, tuple(c + Vector((-.06, .01, .065))), tuple(c + Vector((.06, -.01, .065))), .005, neg=True, st=3)
        cuffs.append((L, we, (w - e).normalized()))
    tb = b.surface(Cd)
    al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    def hit(x, y, zmin=.06):
        h = tb.ray_cast(Vector((x, y, 1.0)), Vector((0, 0, -1)))
        return None if h[0] is None or h[0].z < zmin else (Vector(h[0]), Vector(h[1]))
    def ring_pt(a, y):
        o = Vector((math.sin(a) * .6, y, math.cos(a) * .6)); h = tb.ray_cast(o, (Vector((0, y, .02)) - o).normalized())
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    def line(pts, r, col):
        pts = [tuple(p) for p in pts if p is not None]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
    b.cloth_src = ['hips', 'spine1', 'spine2', 'chest']
    for y in (1.1, 1.03, .96, .89):                          # buttons down the front
        q = hit(0, y)
        if q: b.cmesh(BTN, ell(tuple(q[0] + q[1] * .005), (.012, .012, .005), 10, 4, al(q[1])))
    for x in (-.014, .014):                                   # front bands
        line([(lambda q: q[0] + q[1] * .003 if q else None)(hit(x, y)) for y in [1.14 - .015 * i for i in range(19)]], .0045, CARDD)
    for x in (-.13, -.075, .075, .13):                        # cable-knit ribs
        line([(lambda q: q[0] + q[1] * .0015 if q else None)(hit(x * (1 - .08 * ((y - 1.0) / .15) ** 2), y)) for y in [.9 + .015 * i for i in range(21)]], .0035, CARDD)
    for s in (-1, 1):                                         # patch pockets
        q = hit(s * .12, .955)
        if q: b.cmesh(CARDD, box(tuple(q[0] + q[1] * .004), (.085, .07, .007), al(q[1])))
    line([(lambda q: q[0] + q[1] * .004 if q else None)(ring_pt(math.radians(a), .865)) for a in range(0, 361, 10)], .011, CARDD)   # ribbed hem
    for L, we, d in cuffs:
        b.cloth_src = ['farm' + L, 'hand' + L]
        b.cmesh(CARDD, tor(tuple(we - d * .012), .056, .014, tuple(d), 18, 6))
    b.cloth_src = None

def wear_cap(b):
    """Tweed flat cap riding on the head bone."""
    hk = b.hk; C = Vector(b.hc); RAD = b.RAD; from bl_lib import lat, frame, RX
    y0 = .075 * hk; sc = RAD.x / (.152 * hk)
    prof = [(y0, .178 * hk), (y0 + .05 * hk, .182 * hk), (y0 + .1 * hk, .168 * hk), (y0 + .14 * hk, .13 * hk), (y0 + .163 * hk, .07 * hk), (y0 + .17 * hk, 0)]
    prof = [(y0 - .002, 0)] + [(y, r * sc) for y, r in prof]
    b.part('head', 0x7a5a3a, lat(prof, 32, frame((0, C.y, C.z - .006)), 1, 1.06), 'cap')
    b.part('head', 0x5e4429, tor((0, C.y + y0 + .006, C.z - .006), .178 * hk * sc, .007, (0, 1, 0), 32, 4, sz=1.06), 'cap')
    b.part('head', 0x7a5a3a, ell((0, C.y + y0 + .01, C.z + RAD.z * 1.04 + .045), (.125, .011, .07), 16, 4, RX(.18)), 'cap')
    b.part('head', 0x5e4429, ell((0, C.y + y0 + .17 * hk, C.z - .006), (.016, .008, .016), 8, 3), 'cap')
    for a in range(-60, 61, 30):   # stitched panels
        r = math.radians(a); b.part('head', 0x5e4429, tor((0, C.y + y0 + .118 * hk, C.z - .006), .15 * hk * sc, .003, (math.sin(r) * .0, 1, 0), 28, 3, sz=1.06, arc=.5), 'cap') if a == 0 else None

def wear_cane(b):
    """Wooden crook-handled cane in the right hand."""
    hp = Vector(b.J['handR']['p']); top = Vector((hp.x + .006, .8, .022))
    b.part('handR', 0x8a5a2a, cap(tuple(top), (top.x, .015, top.z + .03), .012, .011, 8, 1), 'cane')
    b.part('handR', 0x8a5a2a, tor(tuple(top + Vector((0, .0, -.04))), .04, .012, (1, 0, 0), 14, 6, arc=.5), 'cane')
    b.part('handR', 0x2a2a2a, cap((top.x, .03, top.z + .029), (top.x, -.0, top.z + .03), .014, .014, 8, 1), 'cane')
    b.part('handR', 0xe8c55a, tor((top.x, .7, top.z + .004), .013, .004, (0, 1, 0), 10, 4), 'cane')

def head_tools(b):
    hc, hk = b.hc, b.hk; C = Vector(hc); bvh = b.surface(b.headp)
    def near(p):
        loc, n, _, _ = bvh.find_nearest(Vector(p)); n = Vector(n)
        if n.dot(loc - C) < 0: n = -n
        return loc, n
    def keep(pad):
        def f(p):
            loc, n = near(p); h = (p - loc).dot(n)
            return p if h >= pad else p + n * (pad - h)
        return f
    def front(x, y):
        hit = bvh.ray_cast(Vector((x, y, hc[2] + 1)), Vector((0, 0, -1)))
        return None if hit[0] is None else (Vector(hit[0]), near(hit[0])[1])
    return C, near, keep, front

def perm_hair(b, cols, seed=11, bun=True, hairline=.5):
    """Short permed curls over the whole scalp, a padded under-layer so no scalp shows, and a bun."""
    hk = b.hk; RAD = b.RAD; C, near, keep, front = head_tools(b); R = random.Random(seed)
    buckets = {c: [] for c in cols}
    # under-layer: the skull pushed out a little, open over the face and below the ears
    sh_v, sh_f = ell(tuple(C), (RAD.x * 1.07, RAD.y * 1.07, RAD.z * 1.07), 40, 24)
    def inside(v):
        d = (Vector(v) - C); el = math.asin(max(-1, min(1, d.y / d.length))); az = math.atan2(d.x, d.z)
        hl = hairline + .25 * (abs(az) / 1.2) ** 2 - (.9 if abs(az) > 1.25 else 0)     # forehead line, lower at the temples
        lim = -.6 if abs(az) > 2.0 else (-.15 if abs(az) > 1.25 else hl)
        return el > lim and not (abs(az) < 1.25 and el < hl)
    keepf = [f for f in sh_f if all(inside(sh_v[i]) for i in f)]
    sh_v = [tuple((lambda ln: ln[0] + ln[1] * .011 * hk)(near(Vector(v)))) for v in sh_v]   # sit on the real skull
    b.part('head', cols[1], (sh_v, keepf), 'hair')
    def curl_at(root, n, L):
        t1 = (n.cross(Vector((0, 1, 0))) if abs(n.y) < .9 else n.cross(Vector((1, 0, 0)))).normalized(); t2 = n.cross(t1)
        ph = R.uniform(0, 6.28); rr = R.uniform(.004, .007) * hk; pts = []
        for k in range(10):
            a = ph + k * .9; h = L * k / 9
            pts.append(root + n * h + (t1 * math.cos(a) + t2 * math.sin(a)) * rr)
        return pts
    for i in range(5200):
        az = R.uniform(-math.pi, math.pi); el = R.uniform(-.7, 1.5)
        d0 = Vector((math.cos(el) * math.sin(az) * RAD.x, math.sin(el) * RAD.y, math.cos(el) * math.cos(az) * RAD.z)) * 1.07
        if not inside(C + d0): continue
        loc, n = near(C + d0); root = loc + n * .008 * hk
        if min((loc - e).length for e in b.ears) < .05 * hk: continue
        buckets[R.choice(cols)].append(curl_at(root, n, R.uniform(.008, .02) * hk))
    if bun:
        loc, n = near(C + Vector((0, RAD.y * .55, -RAD.z))); br = .066 * hk; bc = loc + n * (br * .9 + .008 * hk); b.bun = (bc, br)
        b.part('head', cols[1], ell(tuple(bc), (br, br * .85, br * .9), 18, 12), 'hair')
        for i in range(1500):
            u = R.uniform(-1, 1); a = R.uniform(0, 6.28); n = Vector((math.sqrt(1 - u * u) * math.cos(a), u * .85, math.sqrt(1 - u * u) * math.sin(a) * .9)).normalized()
            if n.z > .55: continue
            root = bc + Vector((n.x * br, n.y * br * .85, n.z * br * .9))
            buckets[R.choice(cols)].append(curl_at(root - n * .003, n, R.uniform(.006, .012) * hk))
    for c, lines in buckets.items():
        if lines: b.part('head', c, strands_mesh(lines, .0014 * hk), 'hair')

def glasses(b, col=0x3a2a2a, r=.027, lens=0xdfe8ee, rect=False):
    hk = b.hk; C = Vector(b.hc)
    cs = []
    for e in b.eyes_c:
        c = Vector(e) + Vector((0, .002, .03 * hk)); cs.append(c)
        if not rect: b.part('head', col, tor(tuple(c), r * hk, .0028 * hk, (0, .05, 1), 24, 5), 'glasses'); continue
        w, h, rr = r * hk * 1.15, r * hk * .72, .006 * hk     # rounded rectangle rim
        pts = []
        for cx, cy, a0 in ((w - rr, h - rr, 0), (-(w - rr), h - rr, 90), (-(w - rr), -(h - rr), 180), (w - rr, -(h - rr), 270)):
            for k in range(4): a = math.radians(a0 + k * 30); pts.append(c + Vector((cx + math.cos(a) * rr, cy + math.sin(a) * rr, -abs(cx) * .12)))
        pts.append(pts[0])
        for p0, p1 in zip(pts, pts[1:]): b.part('head', col, cap(tuple(p0), tuple(p1), .0032 * hk, .0032 * hk, 6, 1), 'glasses')
    r = r * (1.15 if rect else 1)
    a, e2 = cs
    b.part('head', col, cap(tuple(a + Vector((r * hk, .004, 0))), tuple(e2 - Vector((r * hk, -.004, 0))), .0026 * hk, .0026 * hk, 6, 1), 'glasses')
    for c, s in zip(cs, (-1, 1)):
        p0 = c + Vector((s * r * hk, 0, 0)); p1 = Vector((s * b.RAD.x * 1.0, p0.y + .004, C.z + .01 * hk))
        p2 = p1 + Vector((0, -.02 * hk, -.03 * hk))
        b.part('head', col, cap(tuple(p0), tuple(p1), .0024 * hk, .0024 * hk, 6, 1), 'glasses')
        b.part('head', col, cap(tuple(p1), tuple(p2), .0024 * hk, .0024 * hk, 6, 1), 'glasses')

def wear_scarf(b, COL=0x2f8a4a):
    """Knitted scarf wrapped once round the neck, the ends tucked in front."""
    b.cloth_src = ['chest']   # one bone: the wrap must not shear between neck and chest
    for y, R2 in ((1.37, .09), (1.395, .085)):
        b.cmesh(COL, tor((0, y, -.004), R2, .02, (0, 1, .15), 28, 8, sz=.97))
    for s, dy in ((-1, 0), (1, -.02)):
        a = Vector((s * .035, 1.36, .08)); e = Vector((s * .055, 1.2 + dy, .135))
        b.cmesh(COL, cap(tuple(a), tuple(e), .026, .03, 10, 2))
        b.cmesh(dark(COL, .8), tor(tuple(e + Vector((0, -.022, .004))), .026, .004, (0, 1, .2), 12, 3))
    b.cloth_src = None

def wear_furoshiki(b, COL=0x6e4f7a, PAT=0xd8cde0, PATCH=0x5b5f73, seed=5):
    """Faded, saggy furoshiki bundle slung on the back, corners twisted over the shoulders and knotted on the chest."""
    R = random.Random(seed); b.cloth_src = ['chest']      # rides on one bone: no shearing
    c = Vector((0, 1.12, -.25))
    Bn = b.metaball([], COL, res=.011, cloth=True)
    b.ellip(Bn, tuple(c), (.17, .135, .11)); b.ellip(Bn, tuple(c + Vector((0, -.07, -.015))), (.19, .095, .12))   # sags at the bottom
    for i in range(9):   # lumpy contents
        q = c + Vector((R.uniform(-.13, .13), R.uniform(-.09, .08), -R.uniform(.02, .06))); b.ball(Bn, tuple(q), R.uniform(.05, .075))
    for i in range(14):  # creases where the old cloth gives way
        q = c + Vector((R.uniform(-.16, .16), R.uniform(-.12, .1), -.12)); d = Vector((R.uniform(-1, 1), R.uniform(-1, 1), 0)).normalized() * R.uniform(.04, .09)
        b.capsule(Bn, tuple(q - d), tuple(q + d), R.uniform(.004, .007), neg=True, st=3)
    for s2 in (-1, 1):   # pull wrinkles fanning out from where the corners are tied
        root = c + Vector((s2 * .1, .12, -.03))
        for k in range(5):
            a = math.radians(-90 + s2 * (-20 + k * 22)); d = Vector((math.cos(a), math.sin(a), 0))
            b.capsule(Bn, tuple(root + d * .03 + Vector((0, 0, -.06))), tuple(root + d * (.1 + .02 * k) + Vector((0, 0, -.09))), .0065, neg=True, st=3)
    # a loose corner hanging down at the bottom
    Fl = b.metaball([], COL, res=.009, cloth=True)
    b.capsule(Fl, tuple(c + Vector((.1, -.13, -.07))), tuple(c + Vector((.13, -.22, -.09))), .022, st=2)
    b.ellip(Fl, tuple(c + Vector((.135, -.24, -.09))), (.03, .02, .012))
    # corners twisted into ropes over the shoulders, down to the knot
    knot = Vector((0, 1.14, .2))
    for s in (-1, 1):
        Rp = b.metaball([], COL, res=.009, cloth=True)
        pts = [c + Vector((s * .1, .12, .02)), Vector((s * .1, 1.33, -.13)), Vector((s * .105, 1.415, -.06)), Vector((s * .11, 1.425, .02)),
               Vector((s * .11, 1.36, .11)), Vector((s * .085, 1.24, .17)), knot + Vector((s * .03, .02, -.01))]
        for a, e in zip(pts, pts[1:]): b.taper(Rp, a, e, .022, .02, 3)
        for k in range(len(pts) - 1):   # twist grooves along the rope
            m = pts[k].lerp(pts[k + 1], .5); d = (pts[k + 1] - pts[k]).normalized(); side = d.cross(Vector((0, 0, 1))).normalized() if abs(d.z) < .9 else Vector((1, 0, 0))
            b.capsule(Rp, tuple(m + side * .022 - d * .012), tuple(m - side * .022 + d * .012), .004, neg=True, st=3)
    Kn = b.metaball([], COL, res=.008, cloth=True)
    b.ball(Kn, tuple(knot), .03); b.ball(Kn, tuple(knot + Vector((0, -.012, .012))), .024)
    for s in (-1, 1):   # the knot's two ears, flopping
        b.ellip(Kn, tuple(knot + Vector((s * .045, .015, .01))), (.035, .018, .01), Matrix.Rotation(s * .5, 3, 'Z').to_4x4())
        b.ellip(Kn, tuple(knot + Vector((s * .03, -.05, .015))), (.016, .03, .009), Matrix.Rotation(-s * .25, 3, 'Z').to_4x4())
    # faded arabesque swirls printed on the cloth, a patch with big stitches
    tb = b.surface(Bn); al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    def on(x, y):
        h = tb.ray_cast(Vector((x, y, -1.0)), Vector((0, 0, 1)))
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    def line(pts, r, col):
        pts = [tuple(p) for p in pts if p is not None]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
    for cx, cy, turn in ((-.1, 1.17, 1), (.07, 1.2, -1), (.03, 1.03, 1), (.12, 1.07, -1), (-.15, 1.02, -1), (.02, 1.27, 1)):
        pts = []
        for k in range(22):
            a = turn * k * .42; r = .008 + k * .0024
            q = on(cx + math.cos(a) * r, cy + math.sin(a) * r)
            pts.append(q[0] + q[1] * .0015 if q else None)
        line(pts, .0028, PAT)
        for k in (8, 14, 20):   # little leaves on the vine
            q = on(cx + math.cos(turn * k * .42) * (.008 + k * .0024) * 1.25, cy + math.sin(turn * k * .42) * (.008 + k * .0024) * 1.25)
            if q: b.cmesh(PAT, ell(tuple(q[0] + q[1] * .0015), (.008, .0045, .0012), 10, 4, al(q[1]) @ Matrix.Rotation(turn * k * .42, 4, 'Z')))
    q = on(-.075, 1.13)
    if q:
        from bl_lib import box
        b.cmesh(PATCH, box(tuple(q[0] + q[1] * .003), (.06, .05, .004), al(q[1]) @ Matrix.Rotation(.12, 4, 'Z')))
        for k in range(10):
            a = k / 10 * 6.283; p0 = on(-.075 + max(-1, min(1, 1.4 * math.cos(a))) * .03, 1.13 + max(-1, min(1, 1.4 * math.sin(a))) * .025)
            if p0: b.cmesh(0xe8dcc0, cap(tuple(p0[0] + p0[1] * .006 - Vector((.004, .003, 0))), tuple(p0[0] + p0[1] * .006 + Vector((.004, .003, 0))), .0016, .0016, 5, 1))
    b.cloth_src = None

def wear_backpack(b, COL=0x2f8a4a, TRIM=0xe8f0d8):
    """Small round rucksack riding on the chest bone, straps over the shoulders."""
    from bl_lib import box
    c = Vector((0, 1.15, -.21))
    b.part('chest', COL, ell(tuple(c), (.17, .17, .1), 20, 12), 'pack')
    b.part('chest', dark(COL, .85), ell(tuple(c + Vector((0, -.04, -.08))), (.11, .08, .045), 14, 8), 'pack')
    b.part('chest', TRIM, tor(tuple(c + Vector((0, -.04, -.12))), .05, .008, (0, 0, 1), 14, 4), 'pack')
    b.part('chest', TRIM, ell(tuple(c + Vector((0, .0, -.125))), .014, 8, 5), 'pack')
    b.part('chest', dark(COL, .7), tor(tuple(c + Vector((0, .17, -.0))), .025, .007, (0, 0, 1), 12, 4), 'pack')
    for s in (-1, 1):
        pts = [Vector((s * .085, 1.27, -.14)), Vector((s * .1, 1.38, -.075)), Vector((s * .11, 1.405, .01)), Vector((s * .12, 1.36, .095)), Vector((s * .14, 1.27, .12)), Vector((s * .175, 1.19, .06)), Vector((s * .175, 1.14, -.04)), Vector((s * .12, 1.06, -.13))]
        for a, e in zip(pts, pts[1:]): b.part('chest', dark(COL, .7), cap(tuple(a), tuple(e), .009, .009, 6, 1), 'pack')

def baba_body():
    b = human('baba_body', 1.0, skin=0xf1c9a5, under=0x8a6a7a, belly=1.15, head=1.25, bust=.85, lip=0xc06a62)
    perm_hair(b, (0xe8e8ec, 0xd6d8dd, 0xc4c7cd, 0xf4f3ef))
    hk, C = b.hk, Vector(b.hc); RAD = b.RAD
    tilt = math.radians(28)   # Alice band from ear to ear over the crown, leaning back
    band = [C + Vector((math.sin(a) * RAD.x * 1.16, math.cos(a) * RAD.y * 1.13 * math.cos(tilt), -math.cos(a) * RAD.z * 1.13 * math.sin(tilt) + .01 * hk)) for a in [math.radians(d) for d in range(-96, 97, 8)]]
    for a, e in zip(band, band[1:]): b.part('head', 0x2f5fb0, cap(tuple(a), tuple(e), .011 * hk, .011 * hk, 8, 1), 'hairband')
    glasses(b)
    wear_pants(b, PANTS=0x39455f, BELT=0xc8372d, GOLD=0xe8c55a)
    wear_shirt(b, SHIRT=0x2f3f6a, dots=0xf2efe6, pocket=False)
    wear_shoes(b, SHOE=0x3a2e28, laces=False)
    wear_scarf(b)
    wear_furoshiki(b)
    return b

def short_hair(b, cols, part=.045, seed=21, hairline=.42):
    """Short men's cut combed from a side parting, on a dark under-layer that hides the scalp."""
    hk = b.hk; RAD = b.RAD; C, near, keep, front = head_tools(b); R = random.Random(seed)
    def inside(v):
        d = (Vector(v) - C); el = math.asin(max(-1, min(1, d.y / d.length))); az = math.atan2(d.x, d.z)
        if abs(az) < 1.3: return el > hairline + .12 * (abs(az) / 1.3) ** 2
        if abs(az) < 2.0: return el > -.12            # temples and above the ears
        return el > -.78                              # nape
    sh_v, sh_f = ell(tuple(C), (RAD.x * 1.07, RAD.y * 1.07, RAD.z * 1.07), 44, 26)
    keepf = [f for f in sh_f if all(inside(sh_v[i]) for i in f)]
    sh_v = [tuple((lambda ln: ln[0] + ln[1] * .005 * hk)(near(Vector(v)))) for v in sh_v]
    b.part('head', cols[0], (sh_v, keepf), 'hair')
    buckets = {c: [] for c in cols}
    for i in range(10000):
        az = R.uniform(-math.pi, math.pi); el = R.uniform(-.85, 1.5)
        d0 = Vector((math.cos(el) * math.sin(az) * RAD.x, math.sin(el) * RAD.y, math.cos(el) * math.cos(az) * RAD.z))
        if not inside(C + d0): continue
        loc, n = near(C + d0)
        if min((loc - e).length for e in b.ears) < .052 * hk: continue
        x = loc.x - C.x
        side = Vector((-1 if x < part * hk else 1, 0, 0))
        if el > .9: want = side * .8 + Vector((0, 0, -.35))                  # crown: away from the parting
        elif abs(az) > 2.0: want = Vector((0, -1, 0))                         # back: down to the nape
        elif abs(az) > 1.2: want = Vector((0, -.6, -.6))                      # sides: back and down
        else: want = side * .9 + Vector((0, .15, .25))                        # front: swept across the forehead
        t = (want - n * n.dot(want)).normalized()
        L = R.uniform(.03, .05) * hk * (.55 if abs(az) > 1.2 and el < .3 else 1)
        buckets[R.choice(cols)].append(grow(loc + n * .003 * hk, t + n * .06, L, keep(.0035 * hk), 6, .02, Vector(), None))
    for c, lines in buckets.items():
        if lines: b.part('head', c, strands_mesh(lines, .0013 * hk), 'hair')

def brows(b, col, n=200, lift=.0, thick=1.0, seed=8):
    hk, hc = b.hk, b.hc; C, near, keep, front = head_tools(b); R = random.Random(seed); lines = []
    for s in (-1, 1):
        for i in range(n):
            t = R.random(); x = s * (.02 + t * .082) * hk; y = hc[1] + (.066 + lift + .014 * math.sin(t * PI) - .01 * t * t + R.uniform(-.005, .005) * thick) * hk
            h = front(x, y)
            if not h: continue
            loc, nn = h; side = Vector((s, 0, 0)); side = (side - nn * nn.dot(side)).normalized(); up = (Vector((0, 1, 0)) - nn * nn.dot(Vector((0, 1, 0)))).normalized()
            d = (side * 1.0 + up * (.3 - t * .5) + nn * .15).normalized()
            lines.append(grow(loc + nn * .001, d, R.uniform(.012, .02) * hk, keep(.0015), 3, .05, Vector(), R))
    b.part('head', col, strands_mesh(lines, .0013 * hk), 'brows')

def ribbon(rows, th):
    """rows: [(left, right, normal)] -> a thin closed strip mesh, th thick."""
    V, F = [], []
    for l, r, n in rows:
        V += [tuple(l + n * th / 2), tuple(r + n * th / 2), tuple(r - n * th / 2), tuple(l - n * th / 2)]
    for i in range(len(rows) - 1):
        a, c = i * 4, (i + 1) * 4
        for k in range(4): k2 = (k + 1) % 4; F.append((a + k, a + k2, c + k2, c + k))
    F.append((0, 1, 2, 3)); n = len(rows) * 4 - 4; F.append((n + 3, n + 2, n + 1, n))
    return V, F

def wear_tie(b, COL=0xc8372d, STRIPE=0x8a1f1a):
    """Necktie on the shirt: knot under the collar, blade widening to a point above the belt."""
    b.cloth_src = ['spine2', 'chest']
    tb = b.shirt_bvh
    def hit(x, y):
        h = tb.ray_cast(Vector((x, y, 1.0)), Vector((0, 0, -1)))
        return None if h[0] is None else (Vector(h[0]), Vector(h[1]))
    rows = []
    ys = [1.35 - i * .02 for i in range(18)]
    for y in ys:
        w = .016 + (1.35 - y) / .35 * .02
        l, r = hit(-w, y), hit(w, y)
        if l and r: rows.append((l[0] + l[1] * .007, r[0] + r[1] * .007, (l[1] + r[1]).normalized()))
    tip = hit(0, ys[-1] - .035)
    if tip: p = tip[0] + tip[1] * .007; rows.append((p - Vector((.001, 0, 0)), p + Vector((.001, 0, 0)), tip[1]))
    b.cmesh(COL, ribbon(rows, .004))
    for k in range(2, len(rows) - 2, 3):   # diagonal stripes
        l, r, n = rows[k]; l2, r2, _ = rows[k + 1]
        b.cmesh(STRIPE, cap(tuple(l + n * .0025), tuple(r2 + n * .0025), .0022, .0022, 5, 1))
    k0 = hit(0, 1.37)
    if k0: b.cmesh(COL, ell(tuple(k0[0] + k0[1] * .012), (.019, .02, .011), 12, 6, Vector((0, 0, 1)).rotation_difference(k0[1]).to_matrix().to_4x4()))
    b.cloth_src = None

def wear_jacket(b, COL=0x24304a, LINING=0x8a2a2a, SQUARE=0xf2f2f2):
    """Single-breasted suit jacket: lapels, two buttons, flap pockets, breast pocket with a square, cuff buttons."""
    from bl_lib import box
    J = lambda n: Vector(b.J[n]['p'])
    DK, BTN = dark(COL, .72), 0x1a1a1e
    E = .03; bz, brz = .02 + .02 * b.belly, .13 + .03 * b.belly
    b.cloth_src = ['hips', 'spine1', 'spine2', 'chest', 'neck', 'clavL', 'clavR']
    Jk = b.metaball([], COL, res=.013, cloth=True)
    b.ellip(Jk, (0, 1.03, bz + .002), (.158 + E, .14 + E, brz + E + .004))
    for c, r in b.bust: b.ball(Jk, c, r + E)
    b.ellip(Jk, (0, 1.1, -.03), (.148 + E, .12 + E, .1 + E)); b.ellip(Jk, (0, 1.245, -.012), (.172 + E + .006, .13 + E, .118 + E))
    bf = (.15 + .05 * b.belly) / .22
    b.ellip(Jk, (0, 1.2, .07), (.13 + E, .08 + E, .06 + E)); b.ellip(Jk, (0, .9, .02 * bf), (.205, .09, .215 * bf)); b.ellip(Jk, (0, .985, .035 * bf), (.205, .07, .235 * bf))
    for s in (-1, 1):
        b.ellip(Jk, (s * .095, 1.365, -.02), (.09 + E, .042 + E, .06 + E))     # padded shoulders
        b.ellip(Jk, (s * .085, 1.27, .06), (.075 + E, .06 + E, .04 + E)); b.ball(Jk, (s * .066, .87, -.065), .108)
    b.capsule(Jk, (0, 1.33, -.012), (0, 1.6, 0), .072, neg=True, st=3)
    vtop, vbot = Vector((0, 1.40, .09)), Vector((0, 1.06, bz + brz + .03))
    for k in range(9):   # V opening narrowing to the top button
        t = k / 8; b.ball(Jk, tuple(vtop.lerp(vbot, t)), .085 - .062 * t, neg=True, st=3)
    b.ellip(Jk, (0, .55, 0), (.4, .25, .4), neg=True, st=4)                    # hem over the seat
    cuffs = []
    for L, s in (('L', -1), ('R', 1)):
        b.cloth_src = ['shh' + L, 'uparm' + L, 'farm' + L, 'hand' + L]
        Sl = b.metaball([], COL, res=.013, cloth=True)
        a, e, w = J('uparm' + L), J('farm' + L), J('hand' + L); we = e.lerp(w, .82)
        b.ball(Sl, (s * .19, 1.335, -.02), .064 + E + .004)
        b.taper(Sl, a, e, .05 + E, .042 + E, 3); b.ellip(Sl, a.lerp(e, .45), (.05 + E, .08 + E, .052 + E)); b.ball(Sl, e, .041 + E)
        b.taper(Sl, e, we, .043 + E, .037 + E, 3); b.ellip(Sl, e.lerp(w, .3), (.045 + E, .07 + E, .046 + E))
        for k in range(2):
            c = e.lerp(we, .06 + k * .14); b.capsule(Sl, tuple(c + Vector((-.06, .01, .066))), tuple(c + Vector((.06, -.01, .066))), .004, neg=True, st=3)
        cuffs.append((L, s, we, (w - e).normalized()))
    tb = b.surface(Jk); al = lambda n: Vector((0, 0, 1)).rotation_difference(n).to_matrix().to_4x4()
    def hit(x, y, zmin=-1):
        h = tb.ray_cast(Vector((x, y, 1.0)), Vector((0, 0, -1)))
        return None if h[0] is None or h[0].z < zmin else (Vector(h[0]), Vector(h[1]))
    def line(pts, r, col):
        pts = [tuple(p) for p in pts if p is not None]
        for a2, e2 in zip(pts, pts[1:]): b.cmesh(col, cap(a2, e2, r, r, 5, 1))
    b.cloth_src = ['spine1', 'spine2', 'chest']
    for s in (-1, 1):   # lapels: a folded-back strip along each side of the V, notched near the collar
        rows = []
        for k in range(13):
            t = k / 12; y = 1.385 - t * .32; vr = .085 - .062 * ((1.40 - y) / .34)
            wdt = .052 - .035 * t if t > .12 else .03 + .17 * t
            l, r = hit(s * (vr + .006), y), hit(s * (vr + .006 + wdt), y)
            if l and r: rows.append((l[0] + l[1] * .006, r[0] + r[1] * .006, (l[1] + r[1]).normalized()))
        if s > 0: rows = [(r2, l2, n) for l2, r2, n in rows]
        if len(rows) > 2: b.cmesh(dark(COL, .86), ribbon(rows, .006)); line([((l + r) / 2) + n * .0035 for l, r, n in rows[1:]], .0012, DK)
    line([(lambda q: q[0] + q[1] * .002 if q else None)(hit(.004, y, .1)) for y in [1.04 - .02 * i for i in range(10)]], .0022, DK)   # front edge
    for y in (1.0, .925):
        q = hit(-.004, y)
        if q: b.cmesh(BTN, ell(tuple(q[0] + q[1] * .004), (.011, .011, .004), 12, 4, al(q[1])))
    for s in (-1, 1):   # flap pockets
        q = hit(s * .12, .9, .1)
        if q: b.cmesh(COL, box(tuple(q[0] + q[1] * .005), (.1, .034, .006), al(q[1]))); line([q[0] + q[1] * .008 + Vector((-.05, .017, 0)), q[0] + q[1] * .008 + Vector((.05, .017, 0))], .0015, DK)
    q = hit(-.1, 1.22)   # breast welt pocket with a white pocket square
    if q:
        b.cmesh(DK, box(tuple(q[0] + q[1] * .003), (.07, .01, .005), al(q[1])))
        for dx in (-.014, .0, .014): b.cmesh(SQUARE, ell(tuple(q[0] + q[1] * .004 + Vector((dx, .013, 0))), (.009, .014, .003), 8, 4, al(q[1])))
    b.cloth_src = ['neck', 'chest']
    b.cmesh(COL, tor((0, 1.392, -.018), .084, .014, (0, 1, -.05), 26, 6, sz=1.0, arc=.5))
    for L, s, we, d in cuffs:   # three buttons on the outer side of each cuff
        b.cloth_src = ['farm' + L, 'hand' + L]
        for k in range(3):
            c = we - d * (.02 + k * .016) + Vector((s * .046, 0, -.012)); b.cmesh(BTN, ell(tuple(c), (.0055, .0055, .0055), 8, 4))
    b.cloth_src = None

def briefcase(b, COL=0x5a3a1c, TRIM=0xe8c55a):
    """Leather briefcase hanging from the right hand."""
    from bl_lib import box
    hp = Vector(b.J['handR']['p']); top = Vector((hp.x + .03, .735, hp.z + .01))
    c = top + Vector((0, -.15, 0))
    b.part('handR', COL, box(tuple(c), (.085, .26, .36)), 'case')
    b.part('handR', dark(COL, .75), box(tuple(c + Vector((0, .118, 0))), (.09, .024, .365)), 'case')
    b.part('handR', dark(COL, .6), tor(tuple(top + Vector((0, .02, 0))), .045, .011, (1, 0, 0), 14, 6, arc=.5), 'case')
    for z in (-.12, .12):
        b.part('handR', TRIM, box(tuple(c + Vector((0, .09, z))), (.092, .04, .03)), 'case')
    b.part('handR', dark(COL, .7), box(tuple(c + Vector((0, -.129, 0))), (.09, .006, .365)), 'case')

def salary_body():
    b = human('salary_body', 1.0, skin=0xf1c9a5, under=0x40485a, belly=-.5, head=1.2, lip=0xc08a7a, iris=0x3a2a20)
    b.slim = .8   # a thin office worker
    short_hair(b, (0x1a1612, 0x241e18, 0x120e0b, 0x2e2620))
    brows(b, 0x1a1612)
    glasses(b, col=0x22252e, rect=True)
    wear_pants(b, PANTS=0x2a3346, BELT=0x151515, GOLD=0xb8b8c0)
    b.tie = True; wear_shirt(b, SHIRT=0xf4f4f0, pocket=False)
    wear_tie(b)
    wear_shoes(b, SHOE=0x151515)
    wear_jacket(b)
    briefcase(b)
    return b

def heel_frame(b, L, h):
    """Rotation about the ball of the foot that lifts the ankle by h; returns (R, pivot, ankle shift)."""
    F, T = Vector(b.J['foot' + L]['p']), Vector(b.J['toes' + L]['p']); v = F - T
    Lv = math.hypot(v.y, v.z); a0 = math.atan2(v.y, -v.z); a1 = math.asin(min(.99, (v.y + h) / Lv))
    Rm = Matrix.Rotation(-(a1 - a0), 3, 'X')
    if (Rm @ v).y < v.y: Rm = Matrix.Rotation(a1 - a0, 3, 'X')
    return Rm, T, Rm @ v + T - F

def wear_pumps(b, COL=0xc02a2a, SOLE=0x3a1010):
    """Pointed court shoes with a slim stiletto that reaches the floor once the heels are raised."""
    h = b.heel
    for L, s in (('L', -1), ('R', 1)):
        x = s * .1; b.cloth_src = ['foot' + L, 'toes' + L]
        U = b.metaball([], COL, res=.009, cloth=True)
        b.ellip(U, (x, .04, .05), (.052, .04, .112)); b.ball(U, (x, .046, -.03), .046)
        b.ellip(U, (x, .03, .17), (.043, .024, .085)); b.ellip(U, (x, .027, .23), (.02, .016, .04))   # pointed toe
        b.ellip(U, (x, .092, .05), (.05, .04, .085), neg=True, st=3)                                      # low-cut opening
        b.capsule(U, (x, .1, -.03), (x, .2, -.03), .038, neg=True, st=3)
        So = b.metaball([], SOLE, res=.009, cloth=True)
        b.ellip(So, (x, .004, .09), (.05, .005, .16))
        # stiletto: drawn in final (heeled) space under the heel, mapped back into the flat foot's frame
        Rm, T, _ = heel_frame(b, L, h); inv = Rm.inverted(); b.cloth_src = ['foot' + L]
        top = Rm @ (Vector((x, .004, -.045)) - T) + T
        fl = lambda p: tuple(inv @ (Vector(p) - T) + T)
        St = b.metaball([], SOLE, res=.006, cloth=True)
        for k in range(5):
            t0, t1 = k / 5, (k + 1) / 5; p0 = top.lerp(Vector((top.x, .0, top.z - .01)), t0); p1 = top.lerp(Vector((top.x, .0, top.z - .01)), t1)
            b.capsule(St, fl(p0), fl(p1), .013 - .007 * (k + .5) / 5)
        b.ellip(St, fl(top + Vector((0, .004, .008))), (.03, .008, .035))
    b.cloth_src = None

def wear_skirt(b, COL=0x2a2a34, hem=.57):
    """Knee-length pencil skirt with a waistband and a back slit."""
    b.cloth_src = ['hips', 'spine1', 'thighL', 'thighR']
    Sk = b.metaball([], COL, res=.012, cloth=True)
    def skirt_mix(pv):   # smooth hips -> thighs blend, split softly left/right: no seam between the legs
        a = max(0., min(1., (.86 - pv.y) / .3)) * .55
        wl = max(0., min(1., .5 - pv.x / .16))
        if pv.y > .95: return [('hips', .7), ('spine1', .3)]
        return [('hips', 1 - a), ('thighL', a * wl), ('thighR', a * (1 - wl))]
    Sk['mix'] = skirt_mix
    bf = (.15 + .05 * b.belly) / .22
    b.ellip(Sk, (0, .95, .02 * bf), (.178, .1, .16 * bf)); b.ellip(Sk, (0, .88, -.01), (.185, .09, .145))
    for s in (-1, 1): b.ball(Sk, (s * .066, .86, -.062), .1)
    b.ellip(Sk, (0, .74, -.01), (.188, .2, .135)); b.ellip(Sk, (0, .6, -.005), (.17, .08, .118))
    b.ellip(Sk, (0, 1.26, .02), (.42, .25, .42), neg=True, st=4)              # waist
    b.ellip(Sk, (0, hem - .25, 0), (.42, .25, .42), neg=True, st=4)           # hem
    b.capsule(Sk, (0, hem - .02, -.14), (0, hem + .1, -.14), .012, neg=True, st=3)   # back slit
    tb = b.surface(Sk)
    def ring(y):
        out = []
        for a in range(0, 361, 10):
            r = math.radians(a); o = Vector((math.sin(r) * .6, y, math.cos(r) * .6)); hh = tb.ray_cast(o, (Vector((0, y, 0)) - o).normalized())
            if hh[0] is not None: out.append(tuple(Vector(hh[0]) + Vector(hh[1]) * .003))
        return out
    b.cloth_src = ['hips', 'spine1']
    pts = ring(.985)
    for a2, e2 in zip(pts, pts[1:]): b.cmesh(dark(COL, .8), cap(a2, e2, .009, .009, 6, 1))
    b.cloth_src = None

def bob_hair(b, cols, end=-.2, part=-.05, seed=31, hairline=.42):
    """Chin-length bob with side-swept bangs, strands falling from the crown over a dark under-layer."""
    hk = b.hk; RAD = b.RAD; C, near, keep, front = head_tools(b); R = random.Random(seed)
    def inside(v):
        d = (Vector(v) - C); el = math.asin(max(-1, min(1, d.y / d.length))); az = math.atan2(d.x, d.z)
        if abs(az) < 1.3: return el > hairline + .12 * (abs(az) / 1.3) ** 2
        return el > -.2
    sh_v, sh_f = ell(tuple(C), (RAD.x * 1.07, RAD.y * 1.07, RAD.z * 1.07), 44, 26)
    keepf = [f for f in sh_f if all(inside(sh_v[i]) for i in f)]
    sh_v = [tuple((lambda ln: ln[0] + ln[1] * .006 * hk)(near(Vector(v)))) for v in sh_v]
    b.part('head', cols[0], (sh_v, keepf), 'hair')
    endy = C.y + end * hk; buckets = {c: [] for c in cols}
    def shell(pad):   # keep strands outside the head and a cylinder round the neck
        kh = keep(pad)
        def f(p):
            p = kh(p); q = Vector((p.x, 0, p.z - C.z)); rr = .075 * hk
            if p.y < C.y - .1 * hk and q.length < rr: p = Vector((0, p.y, C.z)) + q.normalized() * rr
            return p
        return f
    neckf = shell(.006 * hk)
    def strand(root, d, L, layer, brow=None, steps=10):
        p = Vector(root); pts = [tuple(p)]; st = L / steps
        for k in range(steps):
            p = p + d * st
            if p.y > C.y - .03 * hk:            # lie on the head
                loc, n = near(p); p = loc + n * layer
                d = (d + Vector((0, -.25, 0))); d = (d - n * n.dot(d)).normalized()
            else:                               # fall freely, kept clear of the neck; ends turn under
                d = (d + Vector((0, -.5, 0))).normalized(); p = neckf(p)
                if k >= steps - 2: q = Vector((-(p.x - C.x), 0, -(p.z - C.z))); d = (d + q.normalized() * .6).normalized() if q.length > 1e-4 else d
            fx = p.x - C.x
            if p.z - C.z > .05 * hk and abs(fx) < .13 * hk and p.y < C.y + .075 * hk and brow is None:   # keep the face clear: part like curtains
                p = Vector((math.copysign(.13 * hk, fx if abs(fx) > 1e-4 else 1), p.y, p.z)); p = neckf(keep(layer)(p)); d = Vector((math.copysign(.3, fx), -1, -.2)).normalized()
            if brow is not None and p.y < brow: break
            if p.y < endy: break
            pts.append(tuple(p))
        return pts if len(pts) > 2 else None
    for i in range(10000):
        az = R.uniform(-math.pi, math.pi); el = R.uniform(-.2, 1.5)
        d0 = Vector((math.cos(el) * math.sin(az) * RAD.x, math.sin(el) * RAD.y, math.cos(el) * math.cos(az) * RAD.z))
        if not inside(C + d0): continue
        loc, n = near(C + d0); layer = R.uniform(.004, .016) * hk
        if abs(az) < 1.0 and el < 1.0:       # bangs: swept sideways across the forehead, stop above the brows
            sd = Vector((1 if loc.x > part * hk else -1, 0, 0)); t = sd * 1.0 + Vector((0, -.45, 0))
            ln = strand(loc + n * layer, (t - n * n.dot(t)).normalized(), R.uniform(.08, .14) * hk, layer, brow=C.y + .082 * hk)
        else:
            out = Vector((loc.x - C.x, 0, loc.z - C.z)); out = out.normalized() if out.length > 1e-4 else Vector((0, 0, -1))
            t = Vector((0, -1, 0)) + out * .1
            if abs(az) < 1.3: t = Vector((math.copysign(.9, loc.x - part * hk), -.4, -.7))   # front of the crown: combed back and to the side
            ln = strand(loc + n * layer, (t - n * n.dot(t)).normalized(), (loc.y - endy) * 1.6 + .02 * hk, layer)
        if ln: buckets[R.choice(cols)].append(ln)
    for c, ls in buckets.items():
        if ls: b.part('head', c, strands_mesh(ls, .0014 * hk), 'hair')

def earrings(b, col=0xe8c55a):
    hk = b.hk
    for e in b.ears:
        c = Vector(e) + Vector((0, -.045 * hk, .008 * hk))
        b.part('head', col, ell(tuple(c), .009 * hk, 10, 6), 'earring')
        b.part('head', col, tor(tuple(c + Vector((0, .012 * hk, 0))), .004 * hk, .0012 * hk, (1, 0, 0), 8, 3), 'earring')

def career_body():
    b = human('career_body', 1.0, skin=0xf5d3b3, under=0x2a2a34, belly=-.4, head=1.18, bust=.9, lip=0xc4505a, iris=0x4a3020, legcol=0xd8b49a)
    b.slim = .86; b.heel = .05
    bob_hair(b, (0x4a2c1a, 0x55331e, 0x3e2414, 0x60402a))
    brows(b, 0x3a2418, n=150, lift=.006, thick=.7)
    earrings(b)
    wear_shirt(b, SHIRT=0xf8f6f2, pocket=False)
    wear_skirt(b)
    wear_pumps(b)
    wear_jacket(b, COL=0x8a8a94, SQUARE=0xc8303a)
    return b

def jiji_wear(b, items):
    if 'pants' in items: wear_pants(b)
    if 'shirt' in items: wear_shirt(b)
    if 'shoes' in items: wear_shoes(b)
    if 'cardigan' in items: wear_cardigan(b)
    if 'cap' in items: wear_cap(b)
    if 'cane' in items: wear_cane(b)
    if 'all' in items: jiji_clothes(b)

def preview(b, prefix):
    """Build a Blender armature + skinned mesh from the data, pose it a little, render with Cycles."""
    pass

if __name__ == '__main__':
    name = sys.argv[1]; out = sys.argv[2]
    b = {'jiji': jiji_body, 'baba': baba_body, 'salary': salary_body, 'career': career_body}[name]()
    D = b.build()
    if out != '-': open(out, 'w').write('var BODY=window.BODY||{};BODY[' + json.dumps(name + '_body') + ']=' + json.dumps(D, separators=(',', ':')) + ';\n')
