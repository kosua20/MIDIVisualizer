"""Tenor section (D#3..E5, MIDI 51..76) from the owner's model: bent key levers, balance pins, strings, tuning pins, frame.

Model units, real MIDI notes: the tail centre of note m is key_x(m) (C1 = 10, A0 = -50.5); x across, y back, z up.
The action of the tenor (hammer, wippen, jack, backcheck, damper, capstan) stands 34 to the right of its key tail.

Strings (owner, 14.11): the lower string of each note is drawn in the model from the strike point (z 455) to the middle
of the pressure bar; here it is prolonged down to z 230 along the same line. At its top a perpendicular to the string
carries the strings of the note: the middle one on the axis and two at OFFSET on each side (pairs at +-OFFSET/2);
each goes straight to the centre of its tuning pin.
"""
import math, collections
import numpy as np
from scipy.optimize import linear_sum_assignment
from action import load
from keyboard3 import kind_of, clip_y

LO, HI = 51, 76
SHIFT = 34.0                       # action of the tenor right of its key tail
STRING_R = 1.0                     # tubes of the model are 2 thick
OFFSET = 3.0                       # strings of a note on the perpendicular at the top of the lower string
BOTTOM = 230.0                     # strings go down to here (as the vertical ones of the bass)
TUNING_PIN = (2.0, 676.4, 686.4)   # radius, y from .. to: the flat circles of the model made round pins
TAILS = [(0, 20), (21, 41), (42, 62), (63, 83), (84, 104), (105, 124), (125, 144), (145, 164), (165, 184), (185, 204), (205, 224), (225, 244)]
NAMES = 'C C# D D# E F F# G G# A A# B'.split()


def key_x(m): return 245 * ((m - 24) // 12) + sum(TAILS[m % 12]) / 2
def name(m): return f'{NAMES[m % 12]}{m // 12 - 1}'
def strings_of(m): return 2 if m < 53 else 3


def clip_z(T, z0):
    """Keep the part of the triangles above the plane z = z0."""
    sw = T[..., [0, 2, 1]]
    _, back = clip_y(sw, z0)
    return back[..., [0, 2, 1]] if len(back) else back


def tube(a, b, r, seg=10):
    """Cylinder from a to b (3D), smooth sides, no caps."""
    a, b = np.asarray(a, float), np.asarray(b, float); d = b - a; d /= np.linalg.norm(d)
    u = np.cross(d, [0, 1.0, 0]); u = u / np.linalg.norm(u) if np.linalg.norm(u) > 1e-6 else np.array([1.0, 0, 0])
    v = np.cross(d, u); T, N = [], []
    for i in range(seg):
        t0, t1 = 2 * math.pi * i / seg, 2 * math.pi * (i + 1) / seg
        n0 = math.cos(t0) * u + math.sin(t0) * v; n1 = math.cos(t1) * u + math.sin(t1) * v
        A0, A1, B0, B1 = a + r * n0, a + r * n1, b + r * n0, b + r * n1
        T += [[A0, A1, B1], [A0, B1, B0]]; N += [[n0, n1, n1], [n0, n1, n0]]
    return np.array(T), np.array(N)


PIN_DOME = 1.2                     # 21.11: the front of the pin is a spherical cap this high (a flat face never caught the light)
COIL_TURNS, COIL_PITCH = 2.0, 2.1  # 21.11: the string wound on its pin, from the string's y towards the front
COIL_R = TUNING_PIN[0] + STRING_R  # axis of the wound string around the pin axis


def pin_mesh(x, z, seg=16, rings=5):
    """Tuning pin: a short round peg along y, its rounded front towards the hammers."""
    r, y0, y1 = TUNING_PIN; h = PIN_DOME; a = np.linspace(0, 2 * np.pi, seg + 1); T, N = [], []
    radial = lambda t: np.array([math.cos(t), 0, math.sin(t)])
    for i in range(seg):
        n0, n1 = radial(a[i]), radial(a[i + 1])
        A0, A1 = np.array([x, y0 + h, z]) + r * n0, np.array([x, y0 + h, z]) + r * n1
        B0, B1 = A0 + [0, y1 - y0 - h, 0], A1 + [0, y1 - y0 - h, 0]
        T += [[A0, B0, B1], [A0, B1, A1]]; N += [[n0, n0, n1], [n0, n1, n1]]
    # the cap: a part of the sphere through the rim of the side (y0 + h) and the apex (y0)
    R = (r * r + h * h) / (2 * h); c = np.array([x, y0 + R, z]); fmax = math.asin(r / R)
    pt = lambda f, t: c + R * np.array([math.sin(f) * math.cos(t), -math.cos(f), math.sin(f) * math.sin(t)])
    f = np.linspace(0, fmax, rings + 1)
    for j in range(rings):
        for i in range(seg):
            P = [pt(f[j], a[i]), pt(f[j], a[i + 1]), pt(f[j + 1], a[i + 1]), pt(f[j + 1], a[i])]
            Nq = [(p - c) / R for p in P]
            if j > 0: T.append([P[0], P[1], P[2]]); N.append([Nq[0], Nq[1], Nq[2]])
            T.append([P[0], P[2], P[3]]); N.append([Nq[0], Nq[2], Nq[3]])
    return np.array(T), np.array(N)


def coil_mesh(x, z, y, t0, sense=-1.0, seg=28, sides=8):
    """The string wound on the pin at (x, z): a helix of COIL_R from angle t0 (where the string comes on, tangent)
    at y towards the front (smaller y), COIL_TURNS turns; sense -1: the angle decreases (the string comes on the left)."""
    n = int(seg * COIL_TURNS); ts = t0 + sense * np.linspace(0, 2 * np.pi * COIL_TURNS, n + 1)
    ys = y - np.linspace(0, COIL_PITCH * COIL_TURNS, n + 1)
    C = np.stack([x + COIL_R * np.cos(ts), ys, z + COIL_R * np.sin(ts)], 1)
    T, N = [], []
    ring = []
    for k in range(n + 1):
        rad = np.array([math.cos(ts[k]), 0, math.sin(ts[k])])
        tg = np.array([-sense * math.sin(ts[k]) * COIL_R, -COIL_PITCH / (2 * np.pi), sense * math.cos(ts[k]) * COIL_R]); tg /= np.linalg.norm(tg)
        u = rad - (rad @ tg) * tg; u /= np.linalg.norm(u); v = np.cross(tg, u)
        ring.append([math.cos(2 * np.pi * s / sides) * u + math.sin(2 * np.pi * s / sides) * v for s in range(sides)])
    for k in range(n):
        for s in range(sides):
            s1 = (s + 1) % sides
            a0, a1, b0, b1 = ring[k][s], ring[k][s1], ring[k + 1][s], ring[k + 1][s1]
            A0, A1, B0, B1 = C[k] + STRING_R * a0, C[k] + STRING_R * a1, C[k + 1] + STRING_R * b0, C[k + 1] + STRING_R * b1
            T += [[A0, A1, B1], [A0, B1, B0]]; N += [[a0, a1, b1], [a0, b1, b0]]
    return np.array(T), np.array(N)


def axis_of(T):
    """Axis of a straight tube of the model: (bottom centre, top centre) in the x-z plane at the tube's y."""
    v = T.reshape(-1, 3); y = (v[:, 1].min() + v[:, 1].max()) / 2
    xz = v[:, [0, 2]]; c = xz.mean(0)
    w, V = np.linalg.eigh(np.cov((xz - c).T)); d = V[:, np.argmax(w)]
    if d[1] < 0: d = -d
    s = (xz - c) @ d
    lo = xz[s < s.min() + 0.5].mean(0); hi = xz[s > s.max() - 0.5].mean(0)
    return lo, hi, y


def build():
    bodies = load()
    levers, bal_pins, lower, tpins, frame = {}, {}, {}, [], []
    hammers = []
    for T in bodies:
        v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0); sz = mx - mn; k = kind_of(T)
        cx = (mn[0] + mx[0]) / 2
        # 24.11: the last six (D#6, E6) came with a depth of 10 instead of flat squares: same pins
        if np.allclose(sz[[0, 2]], [4, 4], atol=0.2) and sz[1] < 10.5 and mn[1] > 680:
            tpins.append(((mn[0] + mx[0]) / 2, (mn[2] + mx[2]) / 2)); continue
        if k == 'hammer': hammers.append(cx)
        if k in ('white', 'black'):
            back = v[v[:, 1] > 560][:, 0].mean()
            m = min(range(LO, HI + 1), key=lambda n: abs(key_x(n) + SHIFT - back))
            if abs(key_x(m) + SHIFT - back) < 12 and mx[0] - mn[0] > 40: levers[m] = T
            continue
        if k == 'pin' and mn[1] > 270 and 548 < cx < 1095:      # 15.11: the treble has its pins from F5 (x 1105) on
            m = min(range(LO, HI + 1), key=lambda n: abs(key_x(n) - cx))
            # the pin of a bent lever went with it: pick the lever whose balance part is right above
            bal_pins.setdefault('raw', []).append(T); continue
        if sz[1] <= 2.1 and mn[1] > 683 and mx[0] > 590 and mn[0] < 1112 and sz[2] > 50:
            # 14.11 evening: the owner drew them further down (to z ~260, E5 to 0): the note is by x on the strike line
            lo, hi, y = axis_of(T)
            xs = lo[0] + (hi[0] - lo[0]) * (455 - lo[1]) / (hi[1] - lo[1])
            m = min(range(LO, HI + 1), key=lambda n: abs(key_x(n) + SHIFT - xs))
            lower[m] = (lo, hi, y); continue
        if (abs(sz[0] - 5) < 0.1 and abs(sz[2] - 507) < 1) or (sz[0] > 400 and sz[0] < 600 and 676 < mn[1] < 680):
            frame.append(T)
    # balance pins: each to the lever that holds it (nearest lever at the pin)
    for T in bal_pins.pop('raw', []):
        c = T.reshape(-1, 3).mean(0)
        def gap(m):
            lv = levers[m].reshape(-1, 3); s = lv[np.abs(lv[:, 1] - c[1]) < 8]
            return abs((s[:, 0].min() + s[:, 0].max()) / 2 - c[0]) if len(s) else 1e9
        m = min(levers, key=gap); bal_pins[m] = T
    return levers, bal_pins, lower, np.array(tpins), frame, sorted(hammers)


def dampers():
    """14.11 evening: the tenor dampers of the owner lie on the slanted strings. The lever is the same for all notes
    (it comes with the action template); the wire is bent one of 9 ways, the head is turned for its own note.
    Returns {note: (wire, head)} in model coordinates."""
    wires, heads = [], []
    for T in load():
        v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0)
        if mx[0] < 560 or mn[0] > 1130: continue
        # 15.11: the first four (D#3..F#3) redone against the bass: wires up to z 411, heads from z 341 to 402
        if 638 < mn[1] < 643 and abs(mn[2] - 321.9) < 0.5 and mx[2] < 415 and mx[0] - mn[0] < 40: wires.append(T)
        elif 630 < mn[1] < 640 and mx[1] > 678 and 325 < mn[2] < 410 and mx[2] < 445: heads.append(T)
    bottom = lambda T: (lambda v: v[v[:, 2] < v[:, 2].min() + 0.5][:, 0].mean())(T.reshape(-1, 3))
    out = {}
    for m in range(LO, HI + 1):
        w = min(wires, key=lambda T: abs(bottom(T) - key_x(m) - SHIFT))
        assert abs(bottom(w) - key_x(m) - SHIFT) < 2, name(m)
        v = w.reshape(-1, 3); top = v[v[:, 2] > v[:, 2].max() - 0.5].mean(0)
        h = min(heads, key=lambda T: np.linalg.norm(T.reshape(-1, 3).mean(0) - top))
        out[m] = (w, h)
    return out


def hammers():
    """15.11 evening: the first tenor hammers (D#3, E3) are the owner's own, shank and head apart. Returns {note: (shank, head)}."""
    out = {}
    bodies = load()
    for m in (LO, LO + 1):
        x = key_x(m) + SHIFT
        parts = [T for T in bodies if (lambda v: abs((v[:, 0].min() + v[:, 0].max()) / 2 - x) < 0.6 and 237 < v[:, 2].min() < 431
                                       and v[:, 1].min() > 505 and v[:, 1].max() < 625 and v[:, 2].max() > 425)(T.reshape(-1, 3))]
        assert len(parts) == 2, (name(m), len(parts))
        shank, head = sorted(parts, key=lambda T: T[:, :, 2].min())
        out[m] = (shank, head)
    return out


def assign_pins(lower, tpins):
    """Tuning pins to notes: least total distance of each pin to the prolonged lower string of its note."""
    slots = [m for m in range(LO, HI + 1) for _ in range(strings_of(m))]
    cost = np.zeros((len(slots), len(tpins)))
    for i, m in enumerate(slots):
        lo, hi, _ = lower[m]; d = (hi - lo) / np.linalg.norm(hi - lo); nrm = np.array([d[1], -d[0]])
        q = tpins - hi
        along = q @ d
        cost[i] = np.abs(q @ nrm) + np.where(along < 0, 1e3, 0)
    r, c = linear_sum_assignment(cost)
    out = collections.defaultdict(list)
    for i, j in zip(r, c): out[slots[i]].append(tuple(tpins[j]))
    return out, cost[r, c]


def strings(lower, pins_of, coils=None):
    """Per note: list of 3D segments (a, b): first the strings_of(m) parallel strings from BOTTOM to the bar, then their branches to the pins. y of the tubes = the model's.
    With a dict coils (21.11): each branch ends on the side of its pin (tangent to the coil), coils[m] gets (x, z, y, t0) for coil_mesh."""
    segs = {}
    for m in range(LO, HI + 1):
        lo, hi, y = lower[m]
        d = (hi - lo) / np.linalg.norm(hi - lo)
        bottom = hi - d * ((hi[1] - BOTTOM) / d[1])          # same line down to z BOTTOM
        nrm = np.array([d[1], -d[0]])                          # perpendicular, pointing right
        n = strings_of(m)
        offs = [-OFFSET, 0.0, OFFSET] if n == 3 else [-OFFSET / 2, OFFSET / 2]
        pins = sorted(pins_of[m], key=lambda p: (np.array(p) - hi) @ nrm)   # left to right across the string: no crossing
        S, B = [], []                                          # n parallel strings below the bar, then n branches
        for o, p in zip(offs, pins):
            s, b = hi + o * nrm, bottom + o * nrm
            S.append(((b[0], y, b[1]), (s[0], y, s[1])))
            if coils is None:
                B.append(((s[0], y, s[1]), (p[0], y, p[1]))); continue
            db = np.array(p) - s; db /= np.linalg.norm(db); nb = np.array([-db[1], db[0]])   # left of the branch (owner 21.11: the strings come on the left)
            e = np.array(p) + COIL_R * nb                    # tangent point: the coil goes on along the branch
            B.append(((s[0], y, s[1]), (e[0], y, e[1])))
            coils.setdefault(m, []).append((p[0], p[1], y, math.atan2(nb[1], nb[0])))
        S += B
        segs[m] = S
    return segs


if __name__ == '__main__':
    from PIL import Image, ImageDraw
    levers, bal, lower, tpins, frame, hammers = build()
    print('levers', sorted(levers) == list(range(LO, HI + 1)), len(levers), 'balance pins', len(bal), 'lower strings', len(lower), 'tuning pins', len(tpins), 'frame', len(frame))
    pins_of, c = assign_pins(lower, tpins)
    print('pin -> string distance max %.1f mean %.1f' % (c.max(), c.mean()))
    segs = strings(lower, pins_of)
    for m in (51, 52, 53, 63, 76):
        lo, hi, y = lower[m]; d = hi - lo
        print(name(m), 'bottom', lo.round(1), 'top', hi.round(1), 'angle %.1f' % math.degrees(math.atan2(d[0], d[1])), 'len %.0f' % np.linalg.norm(d), 'hammer gap %.1f' % (lo[0] - key_x(m) - SHIFT))
    S, x0, z1 = 2.0, 480, 730
    img = Image.new('RGB', (int(700 * S), int(520 * S)), 'white'); dr = ImageDraw.Draw(img)
    P = lambda x, z: ((x - x0) * S, (z1 - z) * S)
    for T in frame:
        for t in T: dr.polygon([P(p[0], p[2]) for p in t], fill=(225, 205, 160))
    for m, Sg in segs.items():
        for a, b in Sg: dr.line([P(a[0], a[2]), P(b[0], b[2])], fill=(40, 40, 40), width=2)
    for x, z in tpins: dr.ellipse([P(x - 2, z + 2), P(x + 2, z - 2)], outline=(200, 30, 30), width=2)
    dr.line([P(x0, 455), P(x0 + 700, 455)], fill=(0, 150, 0))
    img.save('tenor-strings.png'); print('tenor-strings.png')
