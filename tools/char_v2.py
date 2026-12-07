# Second-generation fighters, built one at a time with more care than the kit in models_chars.py.
#   python3 tools/char_v2.py <name> [preview_dir]   -> renders previews; build_models.py picks the models up.
from bl_lib import *

def joints(name, hipx, thigh, shin, foot, shx, shy, uarm, farm, heady, hunch, hs=1.0, skin=0xf1c9a5):
    begin(name); hip = thigh + shin + foot
    J = dict(hipx=hipx, hip=round(hip, 4), thigh=thigh, heady=heady, shx=shx, shy=shy, uarm=uarm, handy=-(farm + .05), hand=-(farm + .02), hunch=hunch, hs=hs, skin=skin)
    part('torso', (0, 0, 0), ['upper']); part('head', (0, heady, 0), ['head'])
    part('armU', (-shx, shy, 0), ['arm0', 'arm1']); part('armF', (-shx, shy - uarm, 0), ['elb0', 'elb1'])
    part('ext0', (-shx, shy - uarm, 0), ['elb0']); part('ext1', (shx, shy - uarm, 0), ['elb1'])
    part('legU', (-hipx, hip, 0), ['leg0', 'leg1']); part('legF', (-hipx, hip - thigh, 0), ['knee0', 'knee1'])
    P = dict(J=J, H=lambda p: (p[0], heady + p[1], p[2]),
             U=lambda p: (-shx + p[0], shy + p[1], p[2]), F=lambda p: (-shx + p[0], shy - uarm + p[1], p[2]), F1=lambda p: (shx + p[0], shy - uarm + p[1], p[2]),
             L=lambda p: (-hipx + p[0], hip + p[1], p[2]), K=lambda p: (-hipx + p[0], hip - thigh + p[1], p[2]))
    return P

def eye(P, pn, c, r, R, col=0x15151c, hl=True):
    """3D eye: c is relative to the head joint. Blinks by scaling the part in y."""
    H = P['H']; p = H(c); part(pn, p, ['head'], c)
    add(pn, col, ell(p, r, 14, 10, R))
    if hl:
        q = lambda v: tuple(Vector(p) + (R @ Vector(v)))
        add(pn, B(0xffffff), ell(q((-r[0] * .3, r[1] * .35, r[2] * .85)), (r[0] * .36, r[0] * .38, .008), 6, 4, R))
        add(pn, B(0xffffff), ell(q((r[0] * .3, -r[1] * .35, r[2] * .9)), (r[0] * .16, r[0] * .16, .005), 5, 3, R))

def ribbed(pname, col, p0, p1, r0, r1, n=10, seg=14):
    """Knitted cuff/band: a stack of fat rings."""
    p0 = Vector(p0); p1 = Vector(p1)
    for i in range(n):
        t = i / max(1, n - 1); c = p0.lerp(p1, t); add(pname, col, tor(tuple(c), r0 + (r1 - r0) * t, (p1 - p0).length / n * .62, tuple(p1 - p0), seg, 5))

# ======================================================================
def jiji():
    SK = 0xf0c4a0; NOSE = 0xe8a484; BL = 0xf09a8c; HAIR = 0xf6f5ef; CAP = 0x7a5a3a; CAPD = 0x5e4429
    CARD = 0x7d8f5a; CARDD = 0x67784a; SHIRT = 0xf6f2e8; BTN = 0x5a3a24; PANTS = 0x6a5440; BELT = 0x33261b; GOLD = 0xe8c55a
    SHOE = 0x6a4428; SOLE = 0x2a1d14; SOCK = 0x8a8f9a; CANE = 0x8a5a2a
    P = joints('jiji', hipx=.11, thigh=.27, shin=.25, foot=.11, shx=.235, shy=1.13, uarm=.2, farm=.24, heady=1.24, hunch=.32, hs=1.25, skin=SK)
    H, U, F, L, K = P['H'], P['U'], P['F'], P['L'], P['K']; hip = P['J']['hip']
    # ---------------- torso: pear-shaped cardigan over a shirt ----------------
    prof = [(.56, 0), (.56, .17), (.62, .21), (.72, .245), (.84, .255), (.96, .235), (1.06, .2), (1.13, .155), (1.18, .09), (1.2, 0)]
    add('torso', CARD, lat(prof, 22, sz=.9))
    def front(y, k=1.0):    # z of the cardigan surface at the front
        for (y0, r0), (y1, r1) in zip(prof, prof[1:]):
            if y0 <= y <= y1: return (r0 + (r1 - r0) * (y - y0) / max(1e-6, y1 - y0)) * .9 * k
        return .15
    for x in (-.15, -.1, .1, .15):   # cable-knit ridges
        pts = [(x * (1 - .25 * ((y - .85) / .35) ** 2), y, front(y) * math.cos(math.asin(min(.95, abs(x) / .26))) + .004) for y in (.74, .84, .94, 1.03)]
        chain('torso', CARDD, pts, .012, .012, 6)
    add('torso', SHIRT, lat([(.9, 0), (.9, .075), (1.08, .06), (1.17, .05), (1.19, 0)], 12, frame((0, 0, front(1.0) - .045)), 1, .5))
    for y in (.93, 1.0, 1.07): add('torso', 0xd8d2c4, ell((0, y, front(y) + .014), .009, 5, 3))
    for s in (-1, 1):
        add('torso', SHIRT, box((s * .045, 1.17, front(1.14) - .02), (.07, .015, .07), RY(s * .5) @ RX(-.4) @ RZ(s * .35)), bevel=.006)
        add('torso', CARDD, cap((s * .07, .74, front(.74) + .005), (s * .085, 1.12, front(1.12) + .003), .016, .014, 6, 1))
        for y in (.8, .9, 1.0): add('torso', BTN, ell((s * .062, y, front(y) + .018), (.016, .016, .008), 8, 3))
        add('torso', CARDD, box((s * .15, .76, front(.76) * .93), (.11, .1, .02), RY(s * .42)), bevel=.008)
    add('torso', 0x3a6ad0, cap((-.165, .8, front(.8) * .93 + .015), (-.16, .86, front(.86) * .93 + .015), .007, .007, 4, 1))
    ribbed('torso', CARDD, (0, 1.12, 0), (0, 1.19, 0), .16, .11, 4, 18)
    # trousers + belt
    add('torso', PANTS, lat([(.52, 0), (.52, .2), (.58, .215), (.64, .225), (.66, 0)], 20, sz=.9))
    add('torso', BELT, tor((0, .655, 0), .222, .02, (0, 1, 0), 22, 5, sz=.9)); add('torso', GOLD, box((0, .655, .205), (.05, .04, .015)), bevel=.004)
    # ---------------- head ----------------
    add('head', SK, cap(H((0, -.06, -.01)), H((0, .08, .01)), .07, .08, 10, 2))
    add('head', SK, ell(H((0, .25, .01)), (.25, .26, .25), 24, 14))
    for s in (-1, 1):
        add('head', SK, ell(H((s * .11, .15, .12)), (.12, .1, .11), 12, 8))          # jowls
        add('head', SK, ell(H((s * .25, .24, -.01)), (.04, .085, .055), 10, 6)); add('head', 0xd89a7a, ell(H((s * .262, .24, .0)), (.02, .055, .035), 8, 5))
        add('head', BL, ell(H((s * .15, .18, .2)), (.045, .03, .015), 8, 4, RY(s * .6)))
    add('head', NOSE, ell(H((0, .205, .255)), (.058, .056, .058), 12, 8)); add('head', 0xd8907a, ell(H((0, .17, .27)), (.03, .014, .03), 8, 4))
    # white fringe of hair, back and sides
    for row, (y, R, r) in enumerate(((.25, .225, .062), (.17, .215, .058))):
        pts = []
        for k in range(15):
            t = math.radians(-25 + k * 230 / 14); pts.append(H((math.cos(t) * R, y + .012 * math.sin(k * 2.1 + row), -math.sin(t) * R * 1.02 - .01)))
        chain('head', HAIR, pts, r, r, 10)
    for k in range(7):
        t = math.radians(10 + k * 160 / 6); add('head', HAIR, ell(H((math.cos(t) * .2, .31, -math.sin(t) * .205 - .01)), (.055, .04, .05), 8, 5))
    # cap
    add('head', CAP, lat([(.34, 0), (.34, .262), (.4, .265), (.46, .24), (.5, .18), (.52, .08), (.525, 0)], 22, frame(H((0, 0, -.02))), 1, 1.05))
    add('head', CAPD, tor(H((0, .345, -.02)), .262, .012, (0, 1, 0), 22, 4, sz=1.05))
    add('head', CAP, ell(H((0, .37, .24)), (.21, .022, .12), 14, 4, RX(.22)))
    add('head', CAPD, ell(H((0, .525, -.02)), (.03, .015, .03), 8, 3))
    for k in range(5): add('head', CAPD, cap(H((-.2 + k * .1, .36, -.25 + abs(k - 2) * .03)), H((-.2 + k * .1, .49, -.12 + abs(k - 2) * .02)), .005, .005, 3, 1))
    # face: bushy brows, kind eyes, walrus moustache
    for s, pn in ((-1, 'eyeL'), (1, 'eyeR')):
        add('head', HAIR, ell(H((s * .095, .325, .225)), (.075, .03, .035), 10, 6, RY(s * .45) @ RZ(-s * .3)))
        add('head', HAIR, ell(H((s * .14, .31, .205)), (.045, .022, .03), 8, 5, RY(s * .6) @ RZ(-s * .6)))
        eye(P, pn, (s * .088, .272, .232), (.026, .032, .014), RY(s * .42))
        add('head', 0xd8a080, ell(H((s * .088, .245, .236)), (.03, .008, .01), 8, 3, RY(s * .42)))
        add('head', HAIR, ell(H((s * .07, .145, .245)), (.085, .04, .045), 12, 6, RY(s * .35) @ RZ(s * .35)))
        add('head', HAIR, ell(H((s * .13, .115, .215)), (.045, .03, .035), 8, 5, RY(s * .6) @ RZ(s * .7)))
    add('head', HAIR, ell(H((0, .155, .262)), (.05, .035, .035), 10, 5))
    # ---------------- arms ----------------
    add('armU', CARD, ell(U((.02, -.005, 0)), .066, 12, 8)); add('armU', CARD, cap(U((0, -.03, 0)), U((0, -.2, 0)), .062, .06, 12, 2))
    add('armF', CARD, cap(F((0, 0, 0)), F((0, -.2, 0)), .06, .066, 12, 2)); ribbed('armF', CARDD, F((0, -.19, 0)), F((0, -.24, 0)), .062, .055, 3, 12)
    hy = -.29
    add('armF', SK, ell(F((0, hy, .0)), (.062, .068, .06), 12, 8)); add('armF', SK, ell(F((.0, hy - .01, .055)), (.022, .04, .024), 8, 5, RX(-.5)))
    for dx in (-.03, 0, .03): add('armF', SK, cap(F((dx * 1.2, hy - .04, -.005)), F((dx * 1.3, hy - .085, .01)), .021, .02, 6, 1))
    # cane (right hand, swung on attack; hidden while holding an item)
    E = P['F1']; add('ext1', CANE, cap(E((0, hy + .02, .07)), E((0, hy - .74, .07)), .022, .02, 8, 1))
    add('ext1', CANE, tor(E((0, hy + .02, 0)), .07, .022, (1, 0, 0), 14, 6, arc=.5))
    add('ext1', CANE, ell(E((0, hy + .02, -.07)), .023, 6, 4)); add('ext1', 0x2a2a2a, cap(E((0, hy - .72, .07)), E((0, hy - .78, .07)), .026, .026, 8, 1))
    add('ext1', GOLD, tor(E((0, hy - .03, .07)), .024, .006, (0, 1, 0), 10, 4))
    # ---------------- legs ----------------
    add('legU', PANTS, cap(L((0, -.02, 0)), L((0, -.25, .0)), .085, .078, 12, 2))
    add('legF', PANTS, lat([(0, .078), (-.1, .08), (-.2, .086), (-.23, .088), (-.235, 0)], 12, frame(K((0, 0, 0)))))
    add('legF', 0x5a4636, tor(K((0, -.225, 0)), .084, .012, (0, 1, 0), 12, 4))
    add('legF', SOCK, cap(K((0, -.23, 0)), K((0, -.27, .0)), .05, .05, 10, 1))
    add('legF', SHOE, ell(K((0, -.3, .05)), (.085, .06, .15), 14, 8)); add('legF', SOLE, ell(K((0, -.345, .05)), (.09, .02, .158), 14, 4))
    add('legF', 0x4a2e1a, cap(K((-.02, -.27, .13)), K((.02, -.27, .13)), .006, .006, 4, 1))
    return end(P['J'])

def preview(model_fn, out, cam=None):
    """Cycles render of the model in a neutral studio, two angles."""
    import bl_lib
    bl_lib.KEEP = True; m = model_fn()
    return m

def render_current(out_prefix, views=(((1.9, 1.5, 3.9), (0, .95, 0)), ((-3.2, 1.4, -2.4), (0, .95, 0)))):
    import bl_lib
    for ob, pn in list(bl_lib.CUR['objs']):   # the game uses the left limb mesh on both sides; mirror it for the preview
        if pn in ('armU', 'armF', 'legU', 'legF'):
            c = ob.copy(); c.data = ob.data; c.scale = (-1, 1, 1); bpy.context.scene.collection.objects.link(c)
    for ob in bpy.data.objects:
        if ob.type == 'MESH':
            for mt in ob.data.materials:
                if mt is None or mt.get('done'): continue
                try: mt.use_nodes = True
                except Exception: pass
                hx = mt['hex']; lin = lambda c: c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                rgb = [lin(((hx >> s) & 255) / 255) for s in (16, 8, 0)]; b = mt.node_tree.nodes.get('Principled BSDF')
                b.inputs['Base Color'].default_value = (*rgb, 1); b.inputs['Roughness'].default_value = .55
                if mt['kind'] == 'b': b.inputs['Emission Color'].default_value = (*rgb, 1); b.inputs['Emission Strength'].default_value = 1.4
                if mt['op'] < 1: b.inputs['Alpha'].default_value = mt['op'] * 1.3; b.inputs['Roughness'].default_value = .05
                mt['done'] = 1
    sc = bpy.context.scene
    if 'floor' not in bpy.data.objects:
        me = bpy.data.meshes.new('floor'); me.from_pydata([(-6, -6, 0), (6, -6, 0), (6, 6, 0), (-6, 6, 0)], [], [(0, 1, 2, 3)]); fl = bpy.data.objects.new('floor', me); sc.collection.objects.link(fl)
        fm = bpy.data.materials.new('fm'); fm.use_nodes = True; fm.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (.62, .55, .45, 1); me.materials.append(fm)
        w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (.6, .72, .88, 1); w.node_tree.nodes['Background'].inputs[1].default_value = .9
        sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sun.data.energy = 3.2; sun.data.angle = .25; sun.rotation_euler = (math.radians(50), 0, math.radians(30)); sc.collection.objects.link(sun)
        cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam; cam.data.lens = 60
        sc.render.engine = 'CYCLES'; sc.cycles.samples = 48; sc.cycles.device = 'CPU'; sc.render.resolution_x = 640; sc.render.resolution_y = 860; sc.render.image_settings.file_format = 'PNG'
        try: sc.cycles.use_denoising = True
        except Exception: pass
    cam = sc.camera
    for i, (pos, tgt) in enumerate(views):
        cam.location = g2b(pos); d = g2b(tgt) - cam.location; cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
        sc.render.filepath = '%s_%d.png' % (out_prefix, i); bpy.ops.render.render(write_still=True)

ALL = [jiji]

if __name__ == '__main__':
    import sys
    name = sys.argv[1]; out = sys.argv[2]
    fn = {f.__name__: f for f in ALL}[name]
    # build, render before end() removes the objects
    import bl_lib
    _end = bl_lib.end
    def end_and_render(j=None, a=None, scale=None):
        render_current(out + '/' + name); return _end(j, a, scale)
    globals()['end'] = end_and_render
    fn()
