"""88 keys (A0..C8) built from the second octave of the owner's model; vertical strings; rails rebuilt full width."""
import math, sys, collections, subprocess
import numpy as np
from PIL import Image
import render as R
import solve as S
import anim
from action import load, rot, rot_pt, BACKCHECK_PIVOT, BACKCHECK_TILT
from keyboard3 import kind_of, clip_y, box, TAILS, OCT, VISIBLE_END

R.COL.update({'lever': (0.80, 0.68, 0.50), 'keybed': (0.22, 0.18, 0.15)})
LOW, HIGH = 21, 108
C4 = 60                       # the owner's first C (x 0) is taken as C4
TEMPLATE_C = 72               # second octave of the model: every note has its own flange and rail piece


def center(m):
    a, b = TAILS[m % 12]
    return (a + b) / 2 + OCT * ((m - C4) // 12) - 0  # floor division keeps octaves below C4 negative


def note_of_body(T):
    v = T.reshape(-1, 3); back = v[v[:, 1] > 300]
    c = back[:, 0].mean() if len(back) else (v[:, 0].min() + v[:, 0].max()) / 2
    ms = range(C4 - 3, C4 + 37)     # the model: 40 keys from x -70 (an A) to x 769
    return min(ms, key=lambda m: abs(center(m) - c))


def remap_x(T, a0, a1, b0, b1):
    T = T.copy(); T[..., 0] = b0 + (T[..., 0] - a0) * (b1 - b0) / (a1 - a0); return T


def extrude_cap(T, x0, x1):
    """Rebuild a straight rail from its end cap (the triangles lying in the plane x = max)."""
    xm = T[:, :, 0].max()
    cap = T[np.all(np.abs(T[:, :, 0] - xm) < 1e-3, axis=1)][:, :, 1:]
    e = collections.Counter()
    for t in np.round(cap, 3):
        for j in range(3):
            a, b = tuple(t[j]), tuple(t[(j + 1) % 3]); e[(a, b)] += 1
    border = [k for k in e if e.get((k[1], k[0]), 0) == 0]
    out = []
    for t in cap:
        out.append([[x1, *t[0]], [x1, *t[1]], [x1, *t[2]]])
        out.append([[x0, *t[0]], [x0, *t[2]], [x0, *t[1]]])
    for a, b in border:
        out.append([[x0, *a], [x0, *b], [x1, *b]]); out.append([[x0, *a], [x1, *b], [x1, *a]])
    return np.array(out, float)


def build():
    """15.11: from the frozen template (action of note C, balance pins per pitch class, rails), not from the model:
    no straight note is left in it. Same layout as before: per pitch class of the C5 octave (TEMPLATE_C) the action
    copied to its tail centre, with its balance pin."""
    from action import load_template
    tp = load_template()
    act = collections.defaultdict(list)
    for T in tp['action']:
        k = kind_of(T)
        if k == 'backcheck': T = rot(T, BACKCHECK_PIVOT, BACKCHECK_TILT)
        act[k].append(T)
    act = {k: np.concatenate(v) for k, v in act.items()}
    c_src = center(C4)                       # the frozen note is note C at x 0..20 (tail centre 10)
    templates = {}
    for m in range(TEMPLATE_C, TEMPLATE_C + 12):
        dx = np.array([center(m) - c_src, 0, 0])
        d = {k: T + dx for k, T in act.items()}
        d['pin'] = tp['pins'][m % 12] + np.array([center(m), 0, 0])
        templates[m % 12] = (d, center(m))
    x0 = center(LOW) - 20; x1 = center(HIGH) + 20
    rails = [extrude_cap(T, x0, x1) for T in tp['rails']]
    return templates, rails, (x0, x1)


TEMPLATES, RAILS, SPAN = build()
NOTES = list(range(LOW, HIGH + 1))
KEYBED = box(SPAN[0], SPAN[1], -20, 640, -26, -20)


def cylinder(cx, cy, r, z0, z1, seg=10):
    a = np.linspace(0, 2 * np.pi, seg + 1)
    p = [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in a]
    tris = []
    for i in range(seg):
        (xa, ya), (xb, yb) = p[i], p[i + 1]
        tris += [[[xa, ya, z0], [xb, yb, z0], [xb, yb, z1]], [[xa, ya, z0], [xb, yb, z1], [xa, ya, z1]]]
    return np.array(tris, float)


def string_radius(m):
    f = (m - LOW) / (HIGH - LOW)
    return 3.2 * (0.6 / 3.2) ** f        # wound bass ~4.3 mm, treble ~0.8 mm


STRINGS = np.concatenate([cylinder(center(m), S.STRING_C, string_radius(m), 230, 780) for m in NOTES])


def scene(states):
    acc = collections.defaultdict(list)
    acc['frame'] += RAILS; acc['keybed'].append(KEYBED); acc['string'].append(STRINGS)
    for m, (phi, psi, chi, zeta) in zip(NOTES, states):
        d, c0 = TEMPLATES[m % 12]
        dx = center(m) - c0
        sh = lambda T: T + np.array([dx, 0, 0])
        for k in ('white', 'black', 'lever', 'capstan'):
            if k in d and len(d[k]): acc[k].append(sh(rot(d[k], S.KEY_PIVOT, phi)))
        acc['frame'].append(sh(d['frame'])) if 'frame' in d else None
        acc['cushion'].append(sh(d['cushion']))
        acc['wippen'].append(sh(rot(d['wippen'], S.WIPPEN_PIVOT, psi)))
        acc['backcheck'].append(sh(rot(d['backcheck'], S.WIPPEN_PIVOT, psi)))
        acc['jack'].append(sh(rot(rot(d['jack'], S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi)))
        acc['hammer'].append(sh(rot(d['hammer'], S.HAMMER_PIVOT, chi)))
        base = rot_pt(R.SPRING_BASE, S.WIPPEN_PIVOT, psi)
        top = rot_pt(rot_pt(R.SPRING_TOP, S.JACK_PIVOT, zeta), S.WIPPEN_PIVOT, psi)
        acc['spring'].append(R.helix(base, top, x=center(m)))
    return {k: np.concatenate(v) for k, v in acc.items()}


def cam_overview(W, H):
    cx = (SPAN[0] + SPAN[1]) / 2
    V = R.look(np.array([cx, -1500.0, 1300.0]), (cx, 380, 230), np.array([0, 0, 1.0]))
    return R.persp(40, W / H) @ V


def cam_pianist(W, H):
    cx = center(C4)
    V = R.look(np.array([cx, -360.0, 560.0]), (cx, 330, 230), np.array([0, 0, 1.0]))
    return R.persp(60, W / H) @ V


if __name__ == '__main__':
    rest = [(0, 0, 0, 0)] * len(NOTES)
    sc = scene(rest)
    print({k: len(v) for k, v in sc.items()}, 'total tris', sum(len(v) for v in sc.values()))
    R.draw(sc, cam_overview(1920, 1080), 1920, 1080).save('k88-overview.png')
    R.draw(sc, cam_pianist(1920, 1080), 1920, 1080).save('k88-pianist.png')
