"""Owner's two-octave model (24 notes), animated with the kinematics of note C. Pianist's-eye video."""
import math, subprocess, sys, collections
import numpy as np
from PIL import Image
import render as R
import solve as S
import anim
from action import load, rot, rot_pt

OCT = 245
TAILS = [(0, 20), (21, 41), (42, 62), (63, 83), (84, 104), (105, 124), (125, 144), (145, 164), (165, 184), (185, 204), (205, 224), (225, 244)]
CENTERS = [(a + b) / 2 + OCT * o for o in (0, 1) for a, b in TAILS]
N = 24
R.COL.update({'lever': (0.80, 0.68, 0.50), 'keybed': (0.22, 0.18, 0.15)})
VISIBLE_END = 222.0     # keys are white/black up to here, wooden levers behind


def kind_of(T):
    v = T.reshape(-1, 3); z0, z1 = v[:, 2].min(), v[:, 2].max(); w = v[:, 0].max() - v[:, 0].min()
    near = lambda a, b: abs(z0 - a) < 2 and abs(z1 - b) < 2
    if w > 100: return 'frame'
    if z0 < -10: return 'black' if z1 > 45 else 'white'
    for name, (a, b) in {'capstan': (38, 60), 'capstan2': (60, 91), 'wippen': (92, 172), 'backcheck': (127, 283), 'jack': (142, 253),
                         'hammer': (237, 482), 'cushion': (358, 399), 'damper': (152, 322), 'damper-wire': (322, 392),
                         'damper-head': (332, 422), 'damper-head2': (357, 422), 'string': (0, 492), 'pin': (33, 42)}.items():
        if near(a, b): return {'capstan2': 'capstan', 'damper-head2': 'damper-head'}.get(name, name)    # damper-head2: the frozen template's head (22.11, it was 'frame')
    return 'frame'


def note_of(T):
    v = T.reshape(-1, 3); back = v[v[:, 1] > 300]
    c = back[:, 0].mean() if len(back) else (v[:, 0].min() + v[:, 0].max()) / 2
    return int(np.argmin([abs(c - x) for x in CENTERS]))


def clip_y(T, y0):
    """Split triangles by the plane y = y0: returns (front part, back part)."""
    front, back = [], []
    for t in T:
        d = t[:, 1] - y0
        if (d <= 1e-9).all(): front.append(t); continue
        if (d >= -1e-9).all(): back.append(t); continue
        for sign, out in ((-1, front), (1, back)):
            poly = []
            for i in range(3):
                a, b = t[i], t[(i + 1) % 3]; da, db = d[i] * sign, d[(i + 1) % 3] * sign
                if da >= 0: poly.append(a)
                if (da < 0) != (db < 0) and da != db:
                    poly.append(a + (b - a) * (da / (da - db)))
            for k in range(1, len(poly) - 1):
                out.append((poly[0], poly[k], poly[k + 1]))
    f = np.array(front) if front else np.zeros((0, 3, 3)); b = np.array(back) if back else np.zeros((0, 3, 3))
    return f, b


def build():
    notes = [collections.defaultdict(list) for _ in range(N)]
    static = []
    for T in load():
        k = kind_of(T)
        if k in ('frame', 'cushion'): static.append((k, T)); continue
        notes[note_of(T)][k].append(T)
    out = []
    for n in range(N):
        d = {k: np.concatenate(v) for k, v in notes[n].items()}
        kc = 'black' if 'black' in d else 'white'
        front, back = clip_y(d[kc], VISIBLE_END)
        d[kc], d['lever'] = front, back
        d['dx'] = CENTERS[n] - CENTERS[0]
        out.append(d)
    return out, static


# the two-octave stand of the first model: built only when run itself (15.11: the model has no straight octave left)
NOTES, STATIC = build() if __name__ == '__main__' else ([], [])
KEYBED = None


def scene(states):
    acc = collections.defaultdict(list)
    for k, T in STATIC: acc[k].append(T)
    acc['keybed'].append(KEYBED)
    for n, (phi, psi, chi, zeta) in enumerate(states):
        d = NOTES[n]
        for k in ('white', 'black', 'lever', 'capstan'):
            if k in d and len(d[k]): acc[k].append(rot(d[k], S.KEY_PIVOT, phi))
        acc['wippen'].append(rot(d['wippen'], S.WIPPEN_PIVOT, psi))
        acc['backcheck'].append(rot(d['backcheck'], S.WIPPEN_PIVOT, psi))
        acc['jack'].append(rot(rot(d['jack'], S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi))
        acc['hammer'].append(rot(d['hammer'], S.HAMMER_PIVOT, chi))
        x = R.SPRING_X + d['dx']
        base = rot_pt(R.SPRING_BASE, S.WIPPEN_PIVOT, psi)
        top = rot_pt(rot_pt(R.SPRING_TOP, S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi)
        acc['spring'].append(R.helix(base, top, x=x))
        y = S.STRING_Y; c = CENTERS[n]
        acc['string'].append(box(c - 1, c + 1, y, y + 2, 290, 560))
    return {k: np.concatenate(v) for k, v in acc.items()}


def box(x0, x1, y0, y1, z0, z1):
    lo, hi = np.array([x0, y0, z0], float), np.array([x1, y1, z1], float)
    c = np.array([[lo[0] if i & 1 == 0 else hi[0], lo[1] if i & 2 == 0 else hi[1], lo[2] if i & 4 == 0 else hi[2]] for i in range(8)])
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return np.array([t for a, b, cc, d in faces for t in ((c[a], c[b], c[cc]), (c[a], c[cc], c[d]))])


KEYBED = box(-10, 2 * OCT + 10, -20, 640, -26, -20)


def camera(W, H):
    cx = OCT
    V = R.look(np.array([cx, -360.0, 560.0]), (cx, 330, 175), np.array([0, 0, 1.0]))
    return R.persp(50, W / H) @ V


def main(out='pianist-chromatic.mp4', step=0.2):
    single = anim.simulate()
    rest = (0.0, 0.0, 0.0, 0.0)
    FPS = anim.FPS; L = len(single)
    total = int(((N - 1) * step) * FPS) + L
    W, H, SS = 1920, 1080, 2
    M = camera(W, H)
    ff = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                           '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '17', out], stdin=subprocess.PIPE)
    for f in range(total):
        states = [single[f - int(n * step * FPS)][1:5] if 0 <= f - int(n * step * FPS) < L else rest for n in range(N)]
        img = R.draw(scene(states), M, W * SS, H * SS).resize((W, H), Image.LANCZOS)
        if f in (int(1.0 * FPS), int(2.5 * FPS), int(4.0 * FPS)): img.save(f'pianist-{f:03d}.png')
        ff.stdin.write(img.tobytes())
    ff.stdin.close(); ff.wait()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'still':
        print({n: sorted(k for k in NOTES[n] if k != 'dx') for n in (0, 1, 5, 23)})
        R.draw(scene([(0, 0, 0, 0)] * N), camera(1920, 1080), 1920, 1080).save('pianist-still.png')
    else:
        main()
