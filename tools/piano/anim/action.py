"""Kinematics of one upright key + action from keyboard.stl (owner's SketchUp model).

STL axes: x across the keyboard, y along the key (0 = front, grows towards the strings), z up.
Pivots are the centers of the round ends found in the model.
"""
import os, struct, collections, math
import numpy as np
from PIL import Image, ImageDraw

STL = os.environ.get('PIANO_STL') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model', 'keyboard.stl')   # the owner's SketchUp export (Upright-Piano repo: model/keyboard.stl)

KEY_PIVOT = (288.0, 0.0)          # white keys: balance pin (owner's model, 12.11), on the balance rail
KEY_PIVOT_BLACK = (311.0, 0.0)    # black keys: their balance pin is further back
DAMPER_PIVOT = (646.44, 234.0)    # round end of the damper flange, r 6
# 12.11 (model of 16:20): the backcheck caught the hammer at the string with the key down. Tilted 4 degrees more
# towards the player about the bottom of its wire, it catches it at ~54% of its way back from the string.
BACKCHECK_PIVOT = (518.57, 126.74)
BACKCHECK_TILT = math.radians(4.0)
WIPPEN_PIVOT = (615.45, 122.0)    # round end of the wippen flange, r 6
JACK_PIVOT = (557.45, 149.0)      # round top of the jack axis, r 6
HAMMER_PIVOT = (608.52, 245.14)   # round top of the butt flange rail, r 7.1
KEY_DIP = 15.0                    # front of the key goes down by 15 units (~10 mm)
SET_OFF = 4.0                     # jack escapes this far before the string (~3 mm, assumption)


CASE_WIDTH = 2100.0               # 22.11: the owner's case is wider than the keyboard with its cheeks (-85..1794)
CASE_LEFT, CASE_RIGHT = -150.0, 1850.0   # 24.11: case parts reach past both cheeks (back board -192..1871)
PARKED_X = 2250.0                 # 24.11: front panels moved past the reference action (x 2120..2170)


def load(case=False):
    """Bodies of the STL. The case (wider than CASE_WIDTH) is left out: the builders find their parts by position and
    would take it for a lever or a string. case=True: only the case."""
    b = open(STL, 'rb').read(); n = struct.unpack('<I', b[80:84])[0]
    V = np.frombuffer(b[84:84 + 50 * n], dtype=np.dtype([('n', '<3f4'), ('v', '<9f4'), ('a', '<u2')]))['v'].reshape(-1, 3, 3).astype(np.float64)
    P = np.round(V.reshape(-1, 3), 2); keys = {}
    idx = np.array([keys.setdefault(tuple(p), len(keys)) for p in P]).reshape(-1, 3)
    par = list(range(len(keys)))
    def f(a):
        while par[a] != a:
            par[a] = par[par[a]]; a = par[a]
        return a
    for t in idx:
        for j in (1, 2):
            ra, rb = f(t[0]), f(t[j])
            if ra != rb: par[ra] = rb
    comp = collections.defaultdict(list)
    for k, t in enumerate(idx): comp[f(t[0])].append(k)
    bodies = [V[ts] for ts in comp.values()]
    def wide(T):
        # 24.11: the case and its back board, wider than the keyboard with its cheeks on both sides
        x = T.reshape(-1, 3)[:, 0]
        return np.ptp(x) > CASE_WIDTH or (x.min() < CASE_LEFT and x.max() > CASE_RIGHT)
    # 24.11: the two front panels are parked right of the reference action (x > PARKED_X): taken by nobody
    parked = lambda T: T.reshape(-1, 3)[:, 0].min() > PARKED_X
    return [T for T in bodies if not parked(T) and wide(T) == case]


def load_template():
    """The frozen parts of one note (freeze_template.py, 15.11): the action as note C at x 0..20, pins, rails."""
    import pickle, os
    return pickle.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'template.pkl'), 'rb'))


def classify(bodies):
    """Name each body by its bounding box (the model has one action, on the leftmost C)."""
    named = collections.defaultdict(list)
    for T in bodies:
        v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0)
        def near(a, b, tol=1.5): return all(abs(p - q) < tol for p, q in zip(a, b))
        flat = mx[2] - mn[2] < 1e-3
        if flat:
            named['black-flat' if mx[0] - mn[0] < 25 else 'white-flat'].append(T)
        elif mn[0] < 1 and mx[0] < 35 and mn[2] < -10:
            named['key'].append(T)
        elif mn[2] < -10:
            named['black' if mx[0] - mn[0] < 25 else 'white'].append(T)
        elif near((mn[2], mx[2]), (38, 60)) or near((mn[2], mx[2]), (60, 91)):
            named['capstan'].append(T)
        elif near((mn[2], mx[2]), (92, 172)):
            named['wippen'].append(T)
        elif mn[1] < 500 and mn[2] < 130 and mx[2] > 270:
            named['backcheck'].append(T)
        elif near((mn[2], mx[2]), (142, 253)):
            named['jack'].append(T)
        elif near((mn[2], mx[2]), (238, 482)):
            named['hammer'].append(T)
        elif near((mn[2], mx[2]), (358, 399)):
            named['cushion'].append(T)
        elif near((mn[2], mx[2]), (152, 322)):
            named['damper'].append(T)
        elif near((mn[2], mx[2]), (322, 392)) or near((mn[2], mx[2]), (332, 422)):
            named['damper'].append(T)
        elif near((mn[2], mx[2]), (0, 492.1)):
            named['string'].append(T)
        else:
            named['frame'].append(T)
    out = {k: np.concatenate(v) for k, v in named.items()}
    if 'backcheck' in out: out['backcheck'] = rot(out['backcheck'], BACKCHECK_PIVOT, BACKCHECK_TILT)
    return out


def rot(T, pivot, a):
    """Rotate triangles about the x axis through pivot (y, z) by angle a (positive: +y towards +z)."""
    y = T[..., 1] - pivot[0]; z = T[..., 2] - pivot[1]
    c, s = math.cos(a), math.sin(a)
    R = T.copy()
    R[..., 1] = pivot[0] + y * c - z * s
    R[..., 2] = pivot[1] + y * s + z * c
    return R


def rot_pt(p, pivot, a):
    y, z = p[0] - pivot[0], p[1] - pivot[1]; c, s = math.cos(a), math.sin(a)
    return (pivot[0] + y * c - z * s, pivot[1] + y * s + z * c)


class Overlap:
    """Side silhouettes (y, z) rasterized at RES px per unit inside a window."""
    RES = 4

    def __init__(self, y0, y1, z0, z1):
        self.y0, self.z1 = y0, z1
        self.W, self.H = int((y1 - y0) * self.RES), int((z1 - z0) * self.RES)

    def mask(self, T):
        im = Image.new('1', (self.W, self.H), 0); d = ImageDraw.Draw(im)
        for t in T:
            d.polygon([((p[1] - self.y0) * self.RES, (self.z1 - p[2]) * self.RES) for p in t], fill=1)
        return np.array(im)

    def hits(self, A, B):
        return int((self.mask(A) & self.mask(B)).sum())


def crop(T, y0, y1, z0, z1):
    v = T
    keep = (v[:, :, 1].max(1) >= y0) & (v[:, :, 1].min(1) <= y1) & (v[:, :, 2].max(1) >= z0) & (v[:, :, 2].min(1) <= z1)
    return T[keep]


def first_contact(fixed, moving, angles, win):
    """First angle in the list at which the moving part touches the fixed one (None: never)."""
    for a in angles:
        if win.hits(fixed, moving(a)) > 0:
            return a
    return None
