"""Stage 2: neat look. Auto-smooth normals, rounded keys, materials, brass pins, shadow-mapped lighting."""
import math, sys, collections, subprocess
import numpy as np
import moderngl
from PIL import Image
import solve as S
import anim
import keyboard88 as K
from action import rot, rot_pt
import render as R

# ---------------- materials: color, specular, gloss
MAT = {
    'ivory':   ((0.94, 0.92, 0.86), 0.12, 24), 'ebony': ((0.035, 0.035, 0.04), 0.55, 90),
    'wood':    ((0.78, 0.64, 0.45), 0.10, 20), 'lever': ((0.72, 0.58, 0.40), 0.06, 12),
    'rail':    ((0.42, 0.30, 0.20), 0.12, 24), 'felt': ((0.93, 0.91, 0.84), 0.02, 4),
    'underfelt': ((0.78, 0.18, 0.16), 0.02, 4), 'green': ((0.16, 0.36, 0.20), 0.03, 6),
    'brass':   ((0.80, 0.62, 0.30), 0.80, 80), 'steel': ((0.62, 0.63, 0.66), 0.90, 90),
    'copper':  ((0.72, 0.42, 0.24), 0.80, 70), 'keybed': ((0.16, 0.12, 0.10), 0.05, 8),
    'red':     ((0.62, 0.10, 0.10), 0.03, 6),
    'iron':    ((0.66, 0.53, 0.30), 0.45, 40),    # cast iron frame, gold paint
    'case':    ((0.40, 0.0, 0.0), 0.55, 90),      # 24.11: the owner's case, #660000 lacquer (#990000 = 0.60 was too bright)
    'harp':    ((0.66, 0.53, 0.30), 0.45, 40),    # 24.11: the harp plate behind the pins, gold cast iron (as 'iron')
}


# ---------------- geometry helpers
def auto_normals(T, angle=35.0):
    """Per-corner normals: average of neighbouring faces within the angle (Blender-like auto smooth)."""
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    area = np.linalg.norm(fn, axis=1, keepdims=True); fu = fn / (area + 1e-12)
    keys = np.round(T.reshape(-1, 3), 3)
    groups = collections.defaultdict(list)
    for i, k in enumerate(map(tuple, keys)): groups[k].append(i // 3)
    cos_lim = math.cos(math.radians(angle))
    N = np.zeros((len(T), 3, 3))
    for i, k in enumerate(map(tuple, keys)):
        f = i // 3; nb = groups[k]
        w = [fn[g] for g in nb if fu[g] @ fu[f] >= cos_lim]
        n = np.sum(w, axis=0); N[f, i % 3] = n / (np.linalg.norm(n) + 1e-12)
    return N


def rot_n(N, a):
    return rot(N, (0.0, 0.0), a)


def rounded_box(x0, x1, y0, y1, z0, z1, r=1.2, seg=3):
    """Box with edges and corners rounded by r: a sphere split into 8 octants pushed out to the box corners."""
    r = min(r, (x1 - x0) / 2 - 1e-3, (y1 - y0) / 2 - 1e-3, (z1 - z0) / 2 - 1e-3)
    c = np.array([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
    hx = np.array([(x1 - x0) / 2 - r, (y1 - y0) / 2 - r, (z1 - z0) / 2 - r])
    quads = [(1, 1), (-1, 1), (-1, -1), (1, -1)]
    th = [(t, 1) for t in np.linspace(0, np.pi / 2, seg + 1)] + [(t, -1) for t in np.linspace(np.pi / 2, np.pi, seg + 1)]
    ph = [(p, k) for k in range(4) for p in np.linspace(k * np.pi / 2, (k + 1) * np.pi / 2, seg + 1)]
    P = np.zeros((len(th), len(ph), 3)); Nn = np.zeros_like(P)
    for i, (t, sz) in enumerate(th):
        for j, (p, k) in enumerate(ph):
            n = np.array([math.sin(t) * math.cos(p), math.sin(t) * math.sin(p), math.cos(t)])
            sx, sy = quads[k]
            P[i, j] = c + np.array([sx, sy, sz]) * hx + r * n; Nn[i, j] = n
    tris, nors = [], []
    def quad(a, b, cc, d, na, nb, nc, nd):
        tris.extend([[a, b, cc], [a, cc, d]]); nors.extend([[na, nb, nc], [na, nc, nd]])
    for i in range(len(th) - 1):
        for j in range(len(ph)):
            j2 = (j + 1) % len(ph)
            quad(P[i, j], P[i + 1, j], P[i + 1, j2], P[i, j2], Nn[i, j], Nn[i + 1, j], Nn[i + 1, j2], Nn[i, j2])
    up, dn = np.array([0, 0, 1.0]), np.array([0, 0, -1.0])
    top = [P[0, k * (seg + 1)] for k in range(4)]; bot = [P[-1, k * (seg + 1)] for k in range(4)]
    quad(top[0], top[1], top[2], top[3], up, up, up, up)
    quad(bot[0], bot[3], bot[2], bot[1], dn, dn, dn, dn)
    return np.array(tris), np.array(nors)


def cylinder_x(cx_range, y, z, r, seg=12):
    """Cylinder along x (pins), with smooth side normals and flat caps."""
    x0, x1 = cx_range; a = np.linspace(0, 2 * np.pi, seg + 1)
    T, N = [], []
    for i in range(seg):
        p0 = np.array([0, math.cos(a[i]), math.sin(a[i])]); p1 = np.array([0, math.cos(a[i + 1]), math.sin(a[i + 1])])
        A0, A1, B0, B1 = [np.array([x, y, z]) + r * p for x, p in ((x0, p0), (x0, p1), (x1, p0), (x1, p1))]
        T += [[A0, B0, B1], [A0, B1, A1]]; N += [[p0, p0, p1], [p0, p1, p1]]
        for x, s in ((x0, -1), (x1, 1)):
            C = np.array([x, y, z]); e = np.array([s, 0, 0.0])
            T.append([C, C + r * p1, C + r * p0] if s < 0 else [C, C + r * p0, C + r * p1]); N.append([e, e, e])
    return np.array(T), np.array(N)


from action import load_template
BLACK_TOP = load_template()['black_top']      # 15.11: frozen (freeze_template.py), C# between x 21 and 41
# ---------------- keys rebuilt with rounded edges (shapes from the scheme 1/34/20/19)
LEVER_INSET = 1.6
WHITE_FRONT = {0: 0, 2: 35, 4: 70, 5: 105, 7: 140, 9: 175, 11: 210}


def wedge(tri, z0, z1):
    """Triangular prism (flat shaded): a triangle in the x-y plane, from z0 to z1."""
    p = [np.array([x, y]) for x, y in tri]
    if np.cross(p[1] - p[0], p[2] - p[0]) < 0: p = [p[0], p[2], p[1]]      # counter-clockwise from above
    top = [[*q, z1] for q in p]; bot = [[*q, z0] for q in p]
    T = [top, [bot[0], bot[2], bot[1]]]
    for i in range(3):
        j = (i + 1) % 3; T += [[bot[i], bot[j], top[j]], [bot[i], top[j], top[i]]]
    T = np.array(T, float)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.linalg.norm(n, axis=1, keepdims=True)
    return T, np.repeat(n[:, None, :], 3, 1)


def union(parts):
    """One solid from overlapping closed meshes [(T, N)] (exact boolean, manifold3d), smooth normals by angle.
    None when manifold3d is missing or a part is not closed."""
    try:
        import manifold3d as mf
    except ImportError:
        return None
    acc = None
    for T, _ in parts:
        V, idx = np.unique(np.round(T.reshape(-1, 3), 6), axis=0, return_inverse=True)
        F = idx.reshape(-1, 3)
        F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]      # the poles of rounded_box
        M = mf.Manifold(mf.Mesh(vert_properties=V.astype(np.float32), tri_verts=F.astype(np.uint32)))
        if M.status() != mf.Error.NoError or M.is_empty() or M.volume() <= 0: return None
        acc = M if acc is None else acc + M
    out = acc.to_mesh(); V = np.asarray(out.vert_properties)[:, :3]; F = np.asarray(out.tri_verts)
    T = V[F].astype(float)
    return T, auto_normals(T, 35)


def key_meshes(m):
    pc = m % 12; o = K.OCT * ((m - K.C4) // 12)
    t0, t1 = K.TAILS[pc][0] + o, K.TAILS[pc][1] + o
    parts = []
    if pc in WHITE_FRONT:
        f0 = WHITE_FRONT[pc] + o
        parts.append(('ivory', rounded_box(f0 + 0.25, f0 + 33.75, -2, 77.5, 0, 33, r=1.6)))
        # the ends of the keyboard have no black key beside them: A0 is full width on its left, C8 on its right
        b0 = f0 + 0.25 if m == K.LOW else t0 + 0.25
        b1 = f0 + 33.75 if m == K.HIGH else t1 - 0.25
        parts.append(('ivory', rounded_box(b0, b1, 70, 222, 0, 33, r=1.6)))
        # 24.11: one solid, as in the owner's model. As two boxes overlapping over 70..77.5 with their tops in one
        # plane, a ray tracer drew a dark line across the white keys in front of the black ones.
        u = union([parts[-2][1], parts[-1][1]])
        if u is not None: parts[-2:] = [('ivory', u)]
    else:
        top = K.remap_x(BLACK_TOP, 21, 41, t0, t1)
        parts.append(('ebony', (top, auto_normals(top, 25))))
        parts.append(('ebony', rounded_box(t0 + 0.3, t1 - 0.3, 78, 222, 0, 34, r=0.8)))
    # levers narrower than the tails: the dark keybed shows between them, each lever reads on its own
    parts.append(('lever', rounded_box(t0 + LEVER_INSET, t1 - LEVER_INSET, 222, 590, 0, 33, r=1.4)))
    parts.append(('wood', rounded_box(t0 + LEVER_INSET, t1 - LEVER_INSET, 530, 590, 33, 38, r=0.6)))
    # balance block on the lever, the balance pin goes through it (pin from the model)
    parts.append(('wood', rounded_box(t0 + LEVER_INSET, t1 - LEVER_INSET, 280, 320, 33, 38, r=0.6)))
    return parts


def key_pivot(m):
    return S.KEY_PIVOT_BLACK if m % 12 in (1, 3, 6, 8, 10) else S.KEY_PIVOT


# ---------------- action templates with materials and normals
def hammer_felt(T):
    """Felt triangles of a hammer (rest pose, any x): 15.11 the owner drew an edge where the felt starts, at the kink
    where the head tapers out of the neck. In side view (y, z) the two long straight edges of the taper start there:
    the felt is beyond the line through their starting points (no triangle crosses that edge any more)."""
    x0 = T[:, :, 0].min()
    side = T[np.all(np.abs(T[:, :, 0] - x0) < 1e-3, axis=1)][:, :, 1:]          # side face (y, z)
    e = collections.Counter()
    for t in np.round(side, 3):
        for j in range(3):
            a, b = tuple(t[j]), tuple(t[(j + 1) % 3]); e[tuple(sorted((a, b)))] += 1
    outline = [(np.array(a), np.array(b)) for (a, b), n in e.items() if n == 1 and min(a[1], b[1]) > 300]
    up = lambda s: abs(s[1][1] - s[0][1]) > 0.5 * abs(s[1][0] - s[0][0])             # the top edge of the taper rises steeply
    top = max((s for s in outline if up(s)), key=lambda s: np.linalg.norm(s[1] - s[0]))
    bot = max((s for s in outline if not up(s)), key=lambda s: np.linalg.norm(s[1] - s[0]))
    p, q = min(top, key=lambda v: v[0]), min(bot, key=lambda v: v[0])                 # their ends towards the neck
    n = np.array([q[1] - p[1], -(q[0] - p[0])])                                       # normal of the line p-q
    if n @ (top[0] + top[1] - 2 * p) < 0: n = -n                                      # pointing into the head
    c = T.mean(1)[:, 1:]
    return (c - p) @ n > 1e-6


def material_split(kind, T):
    """Material per triangle of the owner's parts, by region (rest pose, note C coordinates)."""
    c = T.mean(1)
    if kind == 'hammer':
        felt = hammer_felt(T)
        return [('felt', T[felt]), ('wood', T[~felt])]
    if kind == 'backcheck':
        head = c[:, 2] > 238
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        felt = head & (n[:, 1] > 0.5)           # faces towards the strings, where the catcher comes
        return [('green', T[felt]), ('wood', T[head & ~felt]), ('steel', T[~head])]
    if kind == 'capstan': return [('brass', T)]
    if kind == 'cushion': return [('green', T)]
    if kind == 'damper-wire': return [('steel', T)]
    if kind == 'pin': return [('steel', T)]
    if kind == 'damper-head':
        felt = c[:, 1] > 682                    # the pad against the string
        return [('felt', T[felt]), ('wood', T[~felt])]
    if kind == 'frame': return [('rail', T)]
    return [('wood', T)]


ACTION_KINDS = ('capstan', 'wippen', 'backcheck', 'jack', 'hammer', 'cushion', 'frame', 'damper', 'damper-wire', 'damper-head', 'pin')
DAMPER_KINDS = ('damper', 'damper-wire', 'damper-head')
TPL = {}
for pc, (d, c0) in K.TEMPLATES.items():
    TPL[pc] = {}
    for kind in ACTION_KINDS:
        if kind in d and len(d[kind]):
            TPL[pc][kind] = [(mat, T, auto_normals(T)) for mat, T in material_split(kind, d[kind]) if len(T)]
    TPL[pc]['c0'] = c0
RAILS = [(T, auto_normals(T)) for T in K.RAILS]
KEYS = {m: key_meshes(m) for m in K.NOTES}
PIN_R = 1.1
PINS = [(S.WIPPEN_PIVOT, 'wippen'), (S.JACK_PIVOT, 'jack'), (S.HAMMER_PIVOT, 'hammer'), (S.DAMPER_PIVOT, 'damper')]


def note_center(m): return K.center(m)


def bass_copper(m): return m < 21 + 30


def string_mesh():
    out = collections.defaultdict(lambda: ([], []))
    for m in K.NOTES:
        r = K.string_radius(m); x = K.center(m); y = S.STRING_C
        a = np.linspace(0, 2 * np.pi, 13)
        T, N = [], []
        for i in range(12):
            p0 = np.array([math.cos(a[i]), math.sin(a[i]), 0]); p1 = np.array([math.cos(a[i + 1]), math.sin(a[i + 1]), 0])
            b = np.array([x, y, 0.0])
            A0, A1 = b + r * p0 + [0, 0, 230], b + r * p1 + [0, 0, 230]; B0, B1 = A0 + [0, 0, 550], A1 + [0, 0, 550]
            T += [[A0, A1, B1], [A0, B1, B0]]; N += [[p0, p1, p1], [p0, p1, p0]]
        mat = 'copper' if bass_copper(m) else 'steel'
        out[mat][0].extend(T); out[mat][1].extend(N)
    return {k: (np.array(v[0]), np.array(v[1])) for k, v in out.items()}


STRINGS = string_mesh()
KEYBED = K.KEYBED


def scene(states):
    acc = collections.defaultdict(lambda: ([], []))
    def add(mat, T, N): acc[mat][0].append(T); acc[mat][1].append(N)
    for T, N in RAILS: add('rail', T, N)
    kb = KEYBED; add('keybed', kb, np.repeat(np.cross(kb[:, 1] - kb[:, 0], kb[:, 2] - kb[:, 0])[:, None, :], 3, 1))
    for mat, (T, N) in STRINGS.items(): add(mat, T, N)
    for m, st in zip(K.NOTES, states):
        phi, psi, chi, zeta = st[:4]
        dmp = st[4] if len(st) > 4 else S.damper_angle(psi)
        kp = key_pivot(m)
        if kp is S.KEY_PIVOT_BLACK: phi = phi * S.PHI_MAX_BLACK / S.PHI_MAX   # same capstan lift
        tp = TPL[m % 12]; dx = np.array([K.center(m) - tp['c0'], 0, 0])
        for mat, (T, N) in KEYS[m]: add(mat, rot(T, kp, phi), rot_n(N, phi))
        for kind, lst in tp.items():
            if kind == 'c0': continue
            for mat, T, N in lst:
                if kind == 'capstan': T, N = rot(T, kp, phi), rot_n(N, phi)
                elif kind in ('wippen', 'backcheck'): T, N = rot(T, S.WIPPEN_PIVOT, psi), rot_n(N, psi)
                elif kind in DAMPER_KINDS: T, N = rot(T, S.DAMPER_PIVOT, dmp), rot_n(N, dmp)
                elif kind == 'jack': T, N = rot(rot(T, S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi), rot_n(N, zeta + psi)
                elif kind == 'hammer': T, N = rot(T, S.HAMMER_PIVOT, chi), rot_n(N, chi)
                add(mat, T + dx, N)
        x = K.center(m)
        for (py, pz), kind in PINS:
            T, N = cylinder_x((x - 8.5, x + 8.5), py, pz, PIN_R)
            if kind == 'wippen': pass
            elif kind == 'jack': T, N = rot(T, S.WIPPEN_PIVOT, psi), rot_n(N, psi)
            add('brass', T, N)
        base = rot_pt(R.SPRING_BASE, S.WIPPEN_PIVOT, psi)
        top = rot_pt(rot_pt(R.SPRING_TOP, S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi)
        sp = R.helix(base, top, x=x, turns=7, seg=6)
        add('steel', sp, auto_normals(sp, 80))
    return {k: (np.concatenate(v[0]), np.concatenate(v[1])) for k, v in acc.items()}


# ---------------- renderer with shadow map
ctx = moderngl.create_standalone_context(backend='egl')
VS = '''#version 330
uniform mat4 mvp; uniform mat4 lmvp; in vec3 pos; in vec3 nrm;
out vec3 vp; out vec3 vn; out vec4 ls;
void main(){ gl_Position = mvp*vec4(pos,1); vp = pos; vn = nrm; ls = lmvp*vec4(pos,1); }'''
FS = '''#version 330
uniform vec3 col; uniform float spec; uniform float gloss; uniform vec3 eye; uniform vec3 ldir;
uniform sampler2D shadow; uniform vec2 texel;
in vec3 vp; in vec3 vn; in vec4 ls; out vec4 o;
float sh(){ vec3 p = ls.xyz/ls.w*0.5+0.5; if(p.x<0||p.x>1||p.y<0||p.y>1) return 1.0;
  float s=0.0; for(int i=-2;i<=2;i++) for(int j=-2;j<=2;j++){ float d=texture(shadow,p.xy+vec2(i,j)*texel).r; s += (p.z-0.0015 > d) ? 0.0 : 1.0; }
  return s/25.0; }
void main(){ vec3 n = normalize(vn); vec3 v = normalize(eye - vp); if(dot(n,v)<0.0) n=-n;
  vec3 l = normalize(ldir); float nd = max(dot(n,l),0.0); float s = sh();
  vec3 h = normalize(l+v); float sp = pow(max(dot(n,h),0.0), gloss)*spec;
  vec3 sky = mix(vec3(0.30,0.28,0.26), vec3(0.62,0.64,0.70), n.z*0.5+0.5);
  vec3 fill = vec3(0.25,0.22,0.18)*max(dot(n, normalize(vec3(0.6,-0.5,0.3))),0.0);
  vec3 c = col*(sky*0.55 + fill*0.8 + vec3(1.0,0.94,0.84)*nd*0.85*s) + vec3(1.0,0.97,0.9)*sp*s*0.8;
  o = vec4(pow(c, vec3(1.0/1.05)),1); }'''
DVS = '''#version 330
uniform mat4 lmvp; in vec3 pos; void main(){ gl_Position = lmvp*vec4(pos,1); }'''
DFS = '''#version 330
void main(){}'''
prog = ctx.program(vertex_shader=VS, fragment_shader=FS)
dprog = ctx.program(vertex_shader=DVS, fragment_shader=DFS)
SHADOW = 4096
dtex = ctx.depth_texture((SHADOW, SHADOW)); dtex.compare_func = ''; dtex.repeat_x = dtex.repeat_y = False
dfbo = ctx.framebuffer(depth_attachment=dtex)
_fbos = {}
LDIR = np.array([-0.35, -0.75, 0.9]); LDIR = LDIR / np.linalg.norm(LDIR)


def light_matrix():
    cx = (K.SPAN[0] + K.SPAN[1]) / 2; target = np.array([cx, 330, 220.0])
    V = R.look(target + LDIR * 2500, target, np.array([0, 0, 1.0]))
    w = (K.SPAN[1] - K.SPAN[0]) * 0.6 + 200
    M = np.eye(4); M[0, 0], M[1, 1], M[2, 2], M[2, 3] = 1 / w, 1 / w, -2 / 5000, -(5000 + 0) / 5000
    return M @ V


def draw(sc, mvp, eye, W, H):
    L = light_matrix().T.astype('f4').tobytes()
    vaos = []
    for mat, (T, N) in sc.items():
        vbo = ctx.buffer(np.hstack([T.reshape(-1, 3), N.reshape(-1, 3)]).astype('f4').tobytes())
        vaos.append((mat, vbo, ctx.vertex_array(prog, [(vbo, '3f 3f', 'pos', 'nrm')]), ctx.vertex_array(dprog, [(vbo, '3f 12x', 'pos')])))
    dfbo.use(); ctx.enable(moderngl.DEPTH_TEST); ctx.clear(depth=1.0)
    dprog['lmvp'].write(L)
    for _, _, _, dv in vaos: dv.render()
    if (W, H) not in _fbos: _fbos[(W, H)] = ctx.simple_framebuffer((W, H))
    fbo = _fbos[(W, H)]; fbo.use(); ctx.clear(0.93, 0.92, 0.90, 1.0, depth=1.0)
    prog['mvp'].write(mvp.T.astype('f4').tobytes()); prog['lmvp'].write(L)
    prog['eye'].value = tuple(map(float, eye)); prog['ldir'].value = tuple(map(float, LDIR))
    dtex.use(0); prog['shadow'].value = 0; prog['texel'].value = (1 / SHADOW, 1 / SHADOW)
    for mat, vbo, va, dv in vaos:
        c, s, g = MAT[mat]; prog['col'].value = c; prog['spec'].value = s; prog['gloss'].value = float(g)
        va.render()
    img = Image.frombytes('RGB', (W, H), fbo.read(components=3)).transpose(Image.FLIP_TOP_BOTTOM)
    for _, vbo, va, dv in vaos: va.release(); dv.release(); vbo.release()
    return img


def cam(kind, W, H):
    if kind == 'pianist':
        cx = K.center(K.C4); eye = np.array([cx, -420.0, 640.0]); V = R.look(eye, (cx, 300, 200), np.array([0, 0, 1.0])); fov = 62
    elif kind == 'close':
        cx = K.center(K.C4); eye = np.array([cx - 150, 120.0, 520.0]); V = R.look(eye, (cx - 40, 560, 300), np.array([0, 0, 1.0])); fov = 40
    else:
        cx = (K.SPAN[0] + K.SPAN[1]) / 2; eye = np.array([cx, -1500.0, 1300.0]); V = R.look(eye, (cx, 380, 230), np.array([0, 0, 1.0])); fov = 40
    return R.persp(fov, W / H) @ V, eye


if __name__ == '__main__':
    st = [(0, 0, 0, 0)] * len(K.NOTES)
    single = anim.simulate()
    # a chord pressed in the middle for the stills: C4 E4 G4 caught, D4 at the string
    idx = {m: i for i, m in enumerate(K.NOTES)}
    st[idx[60]] = st[idx[64]] = st[idx[67]] = single[int(1.2 * anim.FPS)][1:5]
    st[idx[62]] = single[int(0.64 * anim.FPS)][1:5]
    sc = scene(st)
    print('tris', sum(len(T) for T, _ in sc.values()))
    for kind in ('pianist', 'close', 'overview'):
        M, eye = cam(kind, 1920, 1080)
        draw(sc, M, eye, 3840, 2160).resize((1920, 1080), Image.LANCZOS).save(f'pretty-{kind}.png')
