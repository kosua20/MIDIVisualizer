"""Stills of the action: side (orthographic) and 3/4 (perspective) views, moderngl on EGL."""
import math, sys
import numpy as np
import moderngl
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, '.')
import solve as S
from action import rot, rot_pt

COL = {'key': (0.93, 0.90, 0.84), 'white': (0.93, 0.90, 0.84), 'white-flat': (0.93, 0.90, 0.84),
       'black': (0.08, 0.08, 0.09), 'black-flat': (0.08, 0.08, 0.09), 'capstan': (0.62, 0.62, 0.64),
       'wippen': (0.86, 0.72, 0.50), 'jack': (0.80, 0.55, 0.32), 'backcheck': (0.45, 0.68, 0.42),
       'hammer': (0.82, 0.70, 0.52), 'cushion': (0.25, 0.50, 0.28), 'frame': (0.72, 0.68, 0.30), 'string': (0.75, 0.75, 0.78), 'spring': (0.70, 0.70, 0.74)}

VS = '''#version 330
uniform mat4 mvp; in vec3 pos; in vec3 nrm; in vec3 col; out vec3 vn; out vec3 vc;
void main(){ gl_Position = mvp * vec4(pos, 1.0); vn = nrm; vc = col; }'''
FS = '''#version 330
in vec3 vn; in vec3 vc; out vec4 o;
void main(){ vec3 n = normalize(vn); if(!gl_FrontFacing) n = -n;
 float l = 0.35 + 0.5*max(dot(n, normalize(vec3(-0.4, -0.6, 0.8))), 0.0) + 0.2*max(dot(n, normalize(vec3(-0.8, 0.3, 0.3))), 0.0);
 o = vec4(vc * l, 1.0); }'''


SPRING_BASE = (536.0, 128.0)   # on top of the wippen
SPRING_TOP = (536.0, 148.0)    # under the toe of the jack
SPRING_X, SPRING_R, SPRING_WIRE, SPRING_TURNS = 10.0, 3.2, 0.7, 7


def helix(a, b, x=SPRING_X, r=SPRING_R, w=SPRING_WIRE, turns=SPRING_TURNS, seg=10):
    """Coil from point a to point b (y, z), axis in the y-z plane, as a tube of triangles."""
    a, b = np.array([x, *a]), np.array([x, *b])
    ax = b - a; L = np.linalg.norm(ax); ax /= L
    u = np.array([1.0, 0, 0]); v = np.cross(ax, u)
    n = turns * 24
    t = np.linspace(0, 1, n + 1)
    ang = t * turns * 2 * np.pi
    C = a + np.outer(t * L, ax) + r * (np.outer(np.cos(ang), u) + np.outer(np.sin(ang), v))
    tris = []
    for i in range(n):
        d = C[i + 1] - C[i]; d /= np.linalg.norm(d)
        p = np.cross(d, ax); p /= np.linalg.norm(p); q = np.cross(d, p)
        ring = lambda c: [c + w * (math.cos(k * 2 * math.pi / seg) * p + math.sin(k * 2 * math.pi / seg) * q) for k in range(seg)]
        r0, r1 = ring(C[i]), ring(C[i + 1])
        for k in range(seg):
            k2 = (k + 1) % seg
            tris += [(r0[k], r0[k2], r1[k2]), (r0[k], r1[k2], r1[k])]
    return np.array(tris)


def pose(phi, psi, chi, zeta):
    out = {}
    for k, T in S.P.items():
        if k in ('key', 'capstan'): T = rot(T, S.KEY_PIVOT, phi)
        elif k in ('wippen', 'backcheck'): T = rot(T, S.WIPPEN_PIVOT, psi)
        elif k == 'jack': T = S.jack_tris(psi, zeta)
        elif k == 'hammer': T = rot(T, S.HAMMER_PIVOT, chi)
        out[k] = T
    base = rot_pt(SPRING_BASE, S.WIPPEN_PIVOT, psi)
    top = rot_pt(rot_pt(SPRING_TOP, S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi)
    out['spring'] = helix(base, top)
    # the string: a thin vertical bar in front of the head (not in the model)
    y = S.STRING_Y
    lo, hi = np.array([8.0, y, 290.0]), np.array([12.0, y + 2.0, 540.0])
    c = np.array([[lo[0] if i & 1 == 0 else hi[0], lo[1] if i & 2 == 0 else hi[1], lo[2] if i & 4 == 0 else hi[2]] for i in range(8)])
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    q = np.array([tri for a, b, cc, d in faces for tri in ((c[a], c[b], c[cc]), (c[a], c[cc], c[d]))], float)
    out['string'] = q
    return out


def look(eye, target, up):
    f = np.array(target, float) - eye; f /= np.linalg.norm(f)
    r = np.cross(f, up); r /= np.linalg.norm(r); u = np.cross(r, f)
    M = np.eye(4); M[0, :3], M[1, :3], M[2, :3] = r, u, -f
    M[:3, 3] = -M[:3, :3] @ eye
    return M


def ortho(w, h, n=-2000, f=2000):
    M = np.eye(4); M[0, 0], M[1, 1], M[2, 2], M[2, 3] = 2 / w, 2 / h, -2 / (f - n), -(f + n) / (f - n); return M


def persp(fov, aspect, n=10, f=5000):
    t = 1 / math.tan(math.radians(fov) / 2)
    M = np.zeros((4, 4)); M[0, 0], M[1, 1] = t / aspect, t
    M[2, 2], M[2, 3], M[3, 2] = (f + n) / (n - f), 2 * f * n / (n - f), -1; return M


ctx = moderngl.create_standalone_context(backend='egl')
prog = ctx.program(vertex_shader=VS, fragment_shader=FS)


_fbos = {}


def draw(parts, mvp, W, H):
    if (W, H) not in _fbos:
        _fbos[(W, H)] = ctx.simple_framebuffer((W, H))
    fbo = _fbos[(W, H)]
    fbo.use(); ctx.enable(moderngl.DEPTH_TEST); ctx.clear(1, 1, 1, 1)
    prog['mvp'].write(mvp.T.astype('f4').tobytes())
    for k, T in parts.items():
        if isinstance(T, tuple):          # (triangles, per-vertex normals) for smooth meshes
            T, N = T
            v = T.reshape(-1, 3).astype('f4'); n = N.reshape(-1, 3).astype('f4')
        else:
            v = T.reshape(-1, 3).astype('f4')
            n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
            n = np.repeat(n, 3, axis=0).astype('f4')
        k = k.split('#')[0]
        c = np.tile(np.array(COL[k], 'f4'), (len(v), 1))
        vbo = ctx.buffer(np.hstack([v, n, c]).tobytes())
        vao = ctx.vertex_array(prog, [(vbo, '3f 3f 3f', 'pos', 'nrm', 'col')])
        vao.render(); vao.release(); vbo.release()
    img = Image.frombytes('RGB', (W, H), fbo.read(components=3)).transpose(Image.FLIP_TOP_BOTTOM)
    return img


def side(parts, W=760, H=900):
    # looking along +x from the left side; strings on the left, the player on the right (as on the picture)
    V = look(np.array([-500, 560, 250.0]), (0, 560, 250), np.array([0, 0, 1.0]))
    return draw(parts, ortho(W / 1.4, H / 1.4) @ V, W, H)


def three_quarter(parts, W=760, H=900):
    V = look(np.array([-520, 330, 560.0]), (10, 575, 290), np.array([0, 0, 1.0]))
    return draw(parts, persp(38, W / H) @ V, W, H)


if __name__ == '__main__':
    F = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 22)
    pso = S.set_off_phi() * 0.995
    psi_so = S.wippen_angle(pso); chi_so = S.hammer_by_jack(psi_so)
    half = 0.5 * S.PHI_MAX; psi_h = S.wippen_angle(half); chi_h = S.hammer_by_jack(psi_h)
    chi_s = S._solve_travel(S.BLOW)
    ph_s = pso + 0.35 * (S.PHI_MAX - pso); psi_s = S.wippen_angle(ph_s)
    psi_f = S.wippen_angle(S.PHI_MAX); chi_c = S.catch_angle(psi_f)
    pct = lambda p: 100 * p / S.PHI_MAX
    frames = [
        ('1. покой', (0, 0, 0, 0)),
        (f'2. клавиша {pct(half):.0f}%', (half, psi_h, chi_h, 0)),
        (f'3. set-off: клавиша {pct(pso):.0f}%', (pso, psi_so, chi_so, 0)),
        (f'4. удар по струне: клавиша {pct(ph_s):.0f}%', (ph_s, psi_s, chi_s, S.escape_angle(psi_s, chi_s))),
        ('5. клавиша до дна, молоток пойман', (S.PHI_MAX, psi_f, chi_c, S.escape_angle(psi_f, chi_c))),
    ]
    tiles = []
    for name, (phi, psi, chi, zeta) in frames:
        parts = pose(phi, psi, chi, zeta)
        a, b = side(parts), three_quarter(parts)
        t = Image.new('RGB', (a.width + b.width, a.height + 40), 'white')
        t.paste(a, (0, 40)); t.paste(b, (a.width, 40))
        ImageDraw.Draw(t).text((12, 8), name, fill='black', font=F)
        t.save(f'still-{len(tiles)+1}.png'); tiles.append(t)
        print(name, 'phi %.2f psi %.2f chi %.2f zeta %.2f' % tuple(map(math.degrees, (phi, psi, chi, zeta))))
