"""Export the upright model + kinematic tables for MIDIVisualizer (file format 'UPRT' v3: + black keys pivot/table, dampers; v3: note range per mesh).

Coordinates are those of the 3D keys mod: x across in white key widths, y up from the top of the white keys,
z towards the back from the front of the keys. 1 white key = 35 units of the SketchUp model.
Per-note meshes are relative to the note anchor: the centre of the key tail (the lever axis).
"""
import math, os, struct, sys
import numpy as np
import solve as S
import pretty as P
import keyboard88 as K
import render as R
import action as A

U = 35.0
KEY_TOP = 33.0
OUT = sys.argv[1] if len(sys.argv) > 1 else 'upright.piano'


def to_vis(T, anchor_x=0.0):
    """(x, y_back, z_up) model -> (x, y_up, z_back) mod, relative to anchor_x."""
    T = np.asarray(T, float)
    out = np.empty_like(T)
    out[..., 0] = (T[..., 0] - anchor_x) / U
    out[..., 1] = (T[..., 2] - KEY_TOP) / U
    out[..., 2] = T[..., 1] / U
    return out


def nrm_vis(N):
    out = np.empty_like(N); out[..., 0] = N[..., 0]; out[..., 1] = N[..., 2]; out[..., 2] = N[..., 1]; return out


def pt_vis(p):            # model (y_back, z_up) pivot -> mod (y_up, z_back)
    return ((p[1] - KEY_TOP) / U, p[0] / U)


GROUP = {'key': 0, 'capstan': 1, 'wippen': 2, 'jack': 3, 'hammer': 4, 'static': 5, 'rail': 6, 'spring': 7, 'string': 8, 'damper': 9}
MATS = list(P.MAT.keys())

meshes = []   # (group, front, pcmask, mat, tris(N,3,3), normals(N,3,3), notes, uvtan (N,3,6) or None)

# 24.11 (format v4): textured materials. name -> (texture, brightness contrast, normal strength).
# Textures: (color map, GL normal map), CC0, in ../textures (README there).
TEX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'textures')
TEXTURES = [('Metal029_Color.jpg', 'Metal029_NormalGL.jpg')]
TEXTURED = {'harp': (0, 0.8, 1.0)}
TEX_TILE = 8.0      # mod units (white key widths) covered by one tile


def planar_uv(T, uvx):
    """Per corner (u, v, tangent xyz, handedness) of triangles T (mod units): each triangle projected on the plane
    facing its normal the most, the texture in mod units / TEX_TILE. uvx: x of the mesh origin in the model, so
    that pieces carried by different notes continue the same texture."""
    out = np.zeros(T.shape[:2] + (6,))
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ax = np.argmax(np.abs(fn), 1)
    P = T + np.array([uvx, 0.0, 0.0])
    # (u axis, v axis): facing z -> (x, y), facing x -> (z, y), facing y -> (x, z); v is up or back
    axes = {2: (0, 1), 0: (2, 1), 1: (0, 2)}
    for a, (iu, iv) in axes.items():
        m = ax == a
        if not m.any(): continue
        out[m, :, 0] = P[m][:, :, iu] / TEX_TILE
        out[m, :, 1] = P[m][:, :, iv] / TEX_TILE
        t = np.zeros(3); t[iu] = 1.0; b = np.zeros(3); b[iv] = 1.0
        out[m, :, 2:5] = t
        nrm = fn[m] / (np.linalg.norm(fn[m], axis=1, keepdims=True) + 1e-12)
        out[m, :, 5] = np.sign(np.cross(nrm, t) @ b)[:, None]
    return out


SPLIT_ANGLE = 0.3  # 24.11: widest angle (rad) under which a triangle may be seen from the LED strip: see split_yz
STRIP_YZ = np.array([1.5, 222.0 / U - 0.8])   # the strip (y, z) in the mod: kStripHeight, visibleEnd - kStripBack


def split_yz(T, N):
    """Halve triangles along their longest edge (in y, z) until each is seen from the LED strip under at most
    SPLIT_ANGLE. Its shadow map is laid out by angle around the strip (upright_strip.vert): a triangle seen under a
    wide angle from it (the bottom of the board above the keys) would be bent out of shape there."""
    T = np.asarray(T, float); N = np.asarray(N, float)
    for _ in range(40):
        e = np.stack([T[:, (i + 1) % 3, 1:] - T[:, i, 1:] for i in range(3)], 1)
        L = np.linalg.norm(e, axis=2); k = L.argmax(1)
        d = np.linalg.norm(np.concatenate([T[:, :, 1:], T[:, :, 1:].mean(1, keepdims=True)], 1) - STRIP_YZ, axis=2).min(1)
        big = L.max(1) > SPLIT_ANGLE * np.maximum(d, 0.2)
        if not big.any(): break
        Tb, Nb, kb = T[big], N[big], k[big]; r = np.arange(len(Tb))
        a, b, c = kb, (kb + 1) % 3, (kb + 2) % 3
        mT = (Tb[r, a] + Tb[r, b]) / 2; mN = Nb[r, a] + Nb[r, b]; mN /= np.linalg.norm(mN, axis=1, keepdims=True) + 1e-12
        T1 = np.stack([Tb[r, a], mT, Tb[r, c]], 1); T2 = np.stack([mT, Tb[r, b], Tb[r, c]], 1)
        N1 = np.stack([Nb[r, a], mN, Nb[r, c]], 1); N2 = np.stack([mN, Nb[r, b], Nb[r, c]], 1)
        T = np.concatenate([T[~big], T1, T2]); N = np.concatenate([N[~big], N1, N2])
    return T, N


SPLIT_MATS = ('case', 'harp')    # the big flat parts; the action's parts and the strings are small or thin


def add(group, front, pcmask, mat, T, N, notes=(0, 127), uvx=0.0):
    T, N = split_yz(T, N) if mat in SPLIT_MATS else (np.asarray(T, float), np.asarray(N, float))
    uv = planar_uv(T, uvx) if mat in TEXTURED else None
    meshes.append((GROUP[group], int(front), pcmask, MATS.index(mat), T, N, notes, uv))


# 14.11: the tenor (D#3..E5) is the owner's new model: bent levers, its action 34 right of the key tail, slanted strings
# with their tuning pins, frame cheeks and pressure bar. Above E5 only the keys for now (no action, no strings).
import tenor_harp as H
TLO, THI = H.LO, H.HI
BASS, TREBLE = (0, TLO - 1), (THI + 1, 127)


import treble_harp as TH
from action import load_template


def lever_middle(T, y):
    """x of the middle of a lever's top face (z >= 32.9) cut at y."""
    xs = []
    for t in T:
        if t[:, 2].min() < 32.9: continue
        for i in range(3):
            a, b = t[i], t[(i + 1) % 3]
            if (a[1] - y) * (b[1] - y) <= 0 and a[1] != b[1]: xs.append(a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]))
    return (min(xs) + max(xs)) / 2


TGLO, TGHI = TH.LO, TH.HI


def outside_tenor(rng):
    """15.11: the bass has its own levers and action too, and so has the first group of the treble (C6..E6):
    what is left for the copies is the rest of the treble."""
    lo, hi = rng
    return [(a, b) for a, b in ((max(lo, THI + 1), min(hi, TGLO - 1)), (max(lo, TGHI + 1), hi)) if a <= b]


TQ = TH.build()
TDLO, TDHI = TH.DAMPED                          # treble notes with a damper (F5..E6)
TENOR_HAMMERS = H.hammers()                       # 15.11 evening: D#3 and E3 have their own


# 15.11: the bass (A0..D3) is the owner's new model: bent levers, the action 15 left of the key tail, short hammers,
# bent damper wires, overstrung slanted strings in front of the tenor's
import bass_harp as BH
BQ = BH.build()
BLO, BHI = BH.LO, BH.HI


LEVERS, BALANCE, LOWER, TPINS, FRAME, _ = H.build()
PINS_OF, _ = H.assign_pins(LOWER, TPINS)
COILS = {}                                        # 21.11: strings wound on the pins
SEGS = H.strings(LOWER, PINS_OF, COILS)


# keys: one per pitch class, taken from the C4 octave, relative to the tail centre
# the two ends (A0 and C8) have their own shape: no black key beside them
ENDS = {K.LOW % 12: K.LOW, K.HIGH % 12: K.HIGH}
for pc in range(12):
    m = K.C4 + pc
    anchor = K.center(m)
    rng = (0, 127)
    if pc in ENDS: rng = (ENDS[pc] + 1, 127) if ENDS[pc] == K.LOW else (0, ENDS[pc] - 1)
    for mat, (T, N) in P.KEYS[m]:
        front = mat in ('ivory', 'ebony')
        for r in outside_tenor(rng):
            add('key', front, 1 << pc, mat, to_vis(T, anchor), nrm_vis(N), r)
for m in ENDS.values():
    if m < THI or m >= TGLO: continue                  # A0 is in the bass, C8 in the treble (below)
    for mat, (T, N) in P.KEYS[m]:
        add('key', mat in ('ivory', 'ebony'), 1 << (m % 12), mat, to_vis(T, K.center(m)), nrm_vis(N), (m, m))

# tenor keys: the visible part as everywhere, the lever (behind the visible end) from the owner's model, bent
for m in range(TLO, THI + 1):
    pc = m % 12; k = K.C4 + pc
    for mat, (T, N) in P.KEYS[k]:
        if mat in ('ivory', 'ebony'): add('key', True, 1 << pc, mat, to_vis(T, K.center(k)), nrm_vis(N), (m, m))
    _, lever = H.clip_y(LEVERS[m], K.VISIBLE_END)
    lever = H.clip_z(lever, 0.0)                      # the block under the balance rail is not drawn in the bass either
    top = lever.mean(1)[:, 2] > 33.02
    for mat, T in (('lever', lever[~top]), ('wood', lever[top])):
        if len(T): add('key', False, 1 << pc, mat, to_vis(T, H.key_x(m)), nrm_vis(P.auto_normals(T)), (m, m))
    bp = BALANCE.get(m)
    if bp is None:                                     # 15.11 evening: C4 and C5 have no pin in the model: the template's, on the lever
        tpin = load_template()['pins'][pc]; bp = tpin + np.array([lever_middle(LEVERS[m], tpin.reshape(-1, 3)[:, 1].mean()), 0, 0])
        print('tenor balance pin from the template:', H.name(m), file=sys.stderr)
    add('static', False, 1 << pc, 'steel', to_vis(bp, H.key_x(m)), nrm_vis(P.auto_normals(bp)), (m, m))

# bass keys: the visible part as everywhere (A0 full width on its left), the lever bent, from the owner's model
for m in range(BLO, BHI + 1):
    pc = m % 12; k = K.LOW if m == K.LOW else K.C4 + pc
    for mat, (T, N) in P.KEYS[k]:
        if mat in ('ivory', 'ebony'): add('key', True, 1 << pc, mat, to_vis(T, K.center(k)), nrm_vis(N), (m, m))
    _, lever = H.clip_y(BQ['levers'][m], K.VISIBLE_END)
    lever = H.clip_z(lever, 0.0)
    top = lever.mean(1)[:, 2] > 33.02
    wood = [lever[top]] + BQ['blocks'].get(m, [])
    for mat, T in (('lever', lever[~top]), ('wood', np.concatenate(wood))):
        if len(T): add('key', False, 1 << pc, mat, to_vis(T, H.key_x(m)), nrm_vis(P.auto_normals(T)), (m, m))
    add('static', False, 1 << pc, 'steel', to_vis(BQ['pins'][m], H.key_x(m)), nrm_vis(P.auto_normals(BQ['pins'][m])), (m, m))

# treble (15.11 evening): the visible part as everywhere (C8 full width on its right), the lever bent, from the owner's model
for m in range(TGLO, TGHI + 1):
    pc = m % 12; k = K.HIGH if m == K.HIGH else K.C4 + pc
    for mat, (T, N) in P.KEYS[k]:
        if mat in ('ivory', 'ebony'): add('key', True, 1 << pc, mat, to_vis(T, K.center(k)), nrm_vis(N), (m, m))
    _, lever = H.clip_y(TQ['levers'][m], K.VISIBLE_END)
    lever = H.clip_z(lever, 0.0)
    top = lever.mean(1)[:, 2] > 33.02
    for mat, T in (('lever', lever[~top]), ('wood', lever[top])):
        if len(T): add('key', False, 1 << pc, mat, to_vis(T, H.key_x(m)), nrm_vis(P.auto_normals(T)), (m, m))
    add('static', False, 1 << pc, 'steel', to_vis(TQ['pins'][m], H.key_x(m)), nrm_vis(P.auto_normals(TQ['pins'][m])), (m, m))

# action: the parts of note C (all notes of the model are copies of it)
tp = P.TPL[0]; c0 = tp['c0']
kind_group = {'capstan': 'capstan', 'wippen': 'wippen', 'backcheck': 'wippen', 'jack': 'jack', 'hammer': 'hammer', 'cushion': 'static', 'frame': 'static',
              'damper': 'damper', 'damper-wire': 'damper', 'damper-head': 'damper'}
for kind, lst in tp.items():
    if kind in ('c0', 'pin'): continue
    for mat, T, N in lst:
        if kind not in ('hammer', 'damper-wire', 'damper-head'):    # the bass has its own (below)
            add(kind_group[kind], False, 0xFFF, mat, to_vis(T, c0 - BH.SHIFT), nrm_vis(N), BASS)
        # treble: dampers (lever, wire; the head is its own, below) only on F5..E6, nothing of them higher up
        if kind in ('damper', 'damper-wire'):
            add(kind_group[kind], False, 0xFFF, mat, to_vis(T, c0 - TH.SHIFT), nrm_vis(N), (TDLO, TDHI))
        elif kind == 'frame':
            fl = (T.mean(1)[:, 1] > 618) & (np.abs(T.mean(1)[:, 2] - 234) < 8)      # the damper flange
            add('static', False, 0xFFF, mat, to_vis(T[fl], c0 - TH.SHIFT), nrm_vis(N[fl]), (TDLO, TDHI))
            add('static', False, 0xFFF, mat, to_vis(T[~fl], c0 - TH.SHIFT), nrm_vis(N[~fl]), (TGLO, TGHI))
        elif kind != 'damper-head':
            add(kind_group[kind], False, 0xFFF, mat, to_vis(T, c0 - TH.SHIFT), nrm_vis(N), (TGLO, TGHI))
        if kind in ('damper-wire', 'damper-head'): continue        # the tenor has its own, per note (below)
        rng = (TLO + len(TENOR_HAMMERS), THI) if kind == 'hammer' else (TLO, THI)     # the first tenor hammers are their own
        add(kind_group[kind], False, 0xFFF, mat, to_vis(T, c0 - H.SHIFT), nrm_vis(N), rng)
# tenor hammers of their own (D#3, E3: shank and head), felt as on every hammer
for m, (shank, head) in TENOR_HAMMERS.items():
    x, pc = H.key_x(m), 1 << (m % 12)
    for mat, T in P.material_split('hammer', np.concatenate([shank, head])):
        add('hammer', False, pc, mat, to_vis(T, x), nrm_vis(P.auto_normals(T)), (m, m))
# treble damper head (F5..E6): one shape, shorter at the bottom than the template's
Hd = TQ['head']; felt = Hd.mean(1)[:, 1] > Hd[:, :, 1].max() - 0.4
for mat, T in (('felt', Hd[felt]), ('wood', Hd[~felt])):
    add('damper', False, 0xFFF, mat, to_vis(T, H.key_x(TGLO)), nrm_vis(P.auto_normals(T)), (TDLO, TDHI))
# bass hammer and damper (wire + head): one shape for all 30 notes, from A0, relative to its key tail
xa = H.key_x(BLO)
# felt from the edge the owner drew where the head tapers out of the neck (15.11), as on every hammer
for mat, T in P.material_split('hammer', np.concatenate(BQ['hammer'])):
    if len(T): add('hammer', False, 0xFFF, mat, to_vis(T, xa), nrm_vis(P.auto_normals(T)), BASS)
add('damper', False, 0xFFF, 'steel', to_vis(BQ['wire'], xa), nrm_vis(P.auto_normals(BQ['wire'])), BASS)
Hd = BQ['head']; felt = Hd.mean(1)[:, 1] > Hd[:, :, 1].max() - 0.4
for mat, T in (('felt', Hd[felt]), ('wood', Hd[~felt])):
    add('damper', False, 0xFFF, mat, to_vis(T, xa), nrm_vis(P.auto_normals(T)), BASS)
# tenor dampers (14.11 evening): wire and head of each note from the owner's model, they turn with the common lever
for m, (W, Hd) in H.dampers().items():
    x, pc = H.key_x(m), 1 << (m % 12)
    add('damper', False, pc, 'steel', to_vis(W, x), nrm_vis(P.auto_normals(W)), (m, m))
    felt = Hd.mean(1)[:, 1] > Hd[:, :, 1].max() - 0.4         # the pad against the string, as in pretty.material_split
    for mat, T in (('felt', Hd[felt]), ('wood', Hd[~felt])):
        add('damper', False, pc, mat, to_vis(T, x), nrm_vis(P.auto_normals(T)), (m, m))
for (py, pz), kind in P.PINS:
    T, N = P.cylinder_x((c0 - 8.5, c0 + 8.5), py, pz, P.PIN_R)
    g = {'wippen': 'static', 'jack': 'wippen', 'hammer': 'static', 'damper': 'static'}[kind]
    add(g, False, 0xFFF, 'brass', to_vis(T, c0 - BH.SHIFT), nrm_vis(N), BASS)
    add(g, False, 0xFFF, 'brass', to_vis(T, c0 - H.SHIFT), nrm_vis(N), (TLO, THI))
    add(g, False, 0xFFF, 'brass', to_vis(T, c0 - TH.SHIFT), nrm_vis(N), (TDLO, TDHI) if kind == 'damper' else (TGLO, TGHI))
# balance pins: white and black keys have them at different places, one mesh per pitch class
for pc in range(12):
    for mat, T, N in P.TPL[pc].get('pin', []):
        for r in outside_tenor((0, 127)):
            add('static', False, 1 << pc, mat, to_vis(T, P.TPL[pc]['c0']), nrm_vis(N), r)

# rails: x stored as a fraction of their length, stretched by the mod over the piano
# 15.11: they go from cheek to cheek as in the owner's model (x -85..1794), the mod's 0..1 being A0 - 20 .. C8 + 20:
# so the fraction is below 0 and above 1 at the ends
RAIL_X = (-85.0, 1794.0)
F0, F1 = H.key_x(21) - 20.0, H.key_x(108) + 20.0
for T0 in load_template()['rails']:
    T = K.extrude_cap(T0, *RAIL_X); N = P.auto_normals(T)
    V = to_vis(T, 0.0); V[..., 0] = (T[..., 0] - F0) / (F1 - F0)
    add('rail', False, 0xFFF, 'rail', V, nrm_vis(N))
kb = K.KEYBED
V = to_vis(kb, 0.0); x0, x1 = V[..., 0].min(), V[..., 0].max(); V[..., 0] = (V[..., 0] - x0) / (x1 - x0)
# normals in the model's axes, as every other part (to_vis swaps y and z: a normal from the winding of V points in;
# the keybed was inside out, black in Cycles; 24.11)
n = np.cross(kb[:, 1] - kb[:, 0], kb[:, 2] - kb[:, 0]); n /= np.linalg.norm(n, axis=1, keepdims=True)
add('rail', False, 0xFFF, 'keybed', V, nrm_vis(np.repeat(n[:, None, :], 3, 1)))

# jack spring: unit helix along +z_local from (0,0,0) to (0,0,1); the mod stretches it between its two ends
sp = R.helix((0.0, 0.0), (0.0, 1.0), x=0.0, r=R.SPRING_R / U, w=R.SPRING_WIRE / U, turns=7, seg=6)
spn = P.auto_normals(sp, 80)
swap = lambda A: np.stack([A[..., 0], A[..., 2], A[..., 1]], -1)   # helix axis is the model z (up): make it the mod y (up)
sp, spn = swap(sp), swap(spn)
add('spring', False, 0xFFF, 'steel', sp + np.array([BH.SHIFT / U, 0, 0]), spn, BASS)
add('spring', False, 0xFFF, 'steel', sp + np.array([H.SHIFT / U, 0, 0]), spn, (TLO, THI))
add('spring', False, 0xFFF, 'steel', sp + np.array([TH.SHIFT / U, 0, 0]), spn, (TGLO, TGHI))

# string: unit cylinder (radius 1, height 1 along y_up), scaled per note by the mod
a = np.linspace(0, 2 * np.pi, 13); T, N = [], []
for i in range(12):
    p0 = np.array([math.cos(a[i]), 0, math.sin(a[i])]); p1 = np.array([math.cos(a[i + 1]), 0, math.sin(a[i + 1])])
    A0, A1, B0, B1 = p0, p1, p0 + [0, 1, 0], p1 + [0, 1, 0]
    T += [[A0, B0, B1], [A0, B1, A1]]; N += [[p0, p0, p1], [p0, p1, p1]]
# vertical strings of the mod: none left (15.11, the bass is slanted); the unit mesh stays in the file for the format
add('string', False, 0xFFF, 'steel', T, N, (0, 20))
# bass strings (15.11): the owner's slanted strings, one per note; thicker down the bass, the front stays where the
# hammers and dampers meet it
bass_r = lambda m: 3.2 * (0.6 / 3.2) ** ((m - 21) / 87.0)
for m in range(BLO, BHI + 1):
    lo, hi, _ = BQ['strings'][m]; r = bass_r(m); y = BH.STRING_FRONT + r
    Tc, Nc = H.tube((lo[0], y, lo[1]), (hi[0], y, hi[1]), r, seg=12)
    add('static', False, 1 << (m % 12), 'copper', to_vis(Tc, H.key_x(m)), nrm_vis(Nc), (m, m))

# treble strings (15.11 evening): one vertical string per note, at the action, as the owner drew them
for m in range(TGLO, TGHI + 1):
    x, z0, z1, y = TQ['strings'][m]
    Tc, Nc = H.tube((x, y, z0), (x, y, z1), TH.STRING_R)
    add('static', False, 1 << (m % 12), 'steel', to_vis(Tc, H.key_x(m)), nrm_vis(Nc), (m, m))

# tenor strings (lower string + one branch per string of the note) and tuning pins, one mesh per note
for m in range(TLO, THI + 1):
    TT, NN = [], []
    for a, b in SEGS[m]:
        t, n = H.tube(a, b, H.STRING_R); TT.append(t); NN.append(n)
    for x, z in PINS_OF[m]:
        t, n = H.pin_mesh(x, z); TT.append(t); NN.append(n)
    for c in COILS.get(m, []):
        t, n = H.coil_mesh(*c); TT.append(t); NN.append(n)
    add('static', False, 1 << (m % 12), 'steel', to_vis(np.concatenate(TT), H.key_x(m)), nrm_vis(np.concatenate(NN)), (m, m))

# frame of the tenor: cheeks and pressure bar, each carried by a note near it
for Tf in FRAME:
    cx = Tf.reshape(-1, 3)[:, 0].mean()
    m = 21 if cx < 0 else (TLO if cx < 600 else (108 if cx > 1700 else (THI if cx > 1120 else 63)))
    add('static', False, 1 << (m % 12), 'iron', to_vis(Tf, H.key_x(m)), nrm_vis(P.auto_normals(Tf)), (m, m))

# 24.11: the owner's case without its front panel (sides, keybed, cheeks, key slip, top, back board), several bodies
# in keyboard.stl. What lies in front of the strings' depth and low (y <= CASE_FRONT_Y everywhere) is drawn with the
# visible part of the keys (front), the rest with the action, behind the notes; left half on A0, right half on C8.
# The front panels are parked right of the reference action and not taken (action.PARKED_X).
CASE_FRONT_Y = 300.0
CASE = A.load(case=True)
assert CASE, 'case not found'
mid = (H.key_x(21) + H.key_x(108)) / 2
# 24.11: the harp (cast iron plate behind the tuning pins, between them and the back of the case) has its own material
HARP_Y = (650.0, 740.0)
is_harp = lambda T: HARP_Y[0] < T[:, :, 1].min() and T[:, :, 1].max() < HARP_Y[1]
for T in CASE:
    c = T.mean(1)[:, 0]
    if is_harp(T):
        for m, side in ((21, c < mid), (108, c >= mid)):
            Tc = T[side]
            if len(Tc):
                add('static', False, 1 << (m % 12), 'harp', to_vis(Tc, H.key_x(m)), nrm_vis(P.auto_normals(Tc)), (m, m), uvx=H.key_x(m) / U)
        continue
    front = T[:, :, 1].max(1) <= CASE_FRONT_Y
    for m, side in ((21, c < mid), (108, c >= mid)):
        for fr in (True, False):
            Tc = T[side & (front if fr else ~front)]
            if len(Tc):
                add('static', fr, 1 << (m % 12), 'case', to_vis(Tc, H.key_x(m)), nrm_vis(P.auto_normals(Tc)), (m, m))

# ---------------- kinematic tables
NPHI = 65
phis = np.linspace(0, S.PHI_MAX * 1.0, NPHI)
psi = np.array([S.wippen_angle(p) for p in phis])
psi_black = np.array([S.wippen_angle(p, S.KEY_PIVOT_BLACK) for p in np.linspace(0, S.PHI_MAX_BLACK, NPHI)])
damper = np.array([S.damper_angle(ps) for ps in psi])
push = []
for ps in psi:
    c = S.hammer_by_jack(ps)
    push.append(np.nan if c is None else c)
push = np.array(push)
chi_string = S._solve_travel(S.BLOW)
chi_setoff = S._solve_travel(S.BLOW - S.SET_OFF)
# beyond the jump the jack has escaped in reality: keep the last pushed value, the mod switches to free flight
last = 0.0
for i in range(NPHI):
    if np.isnan(push[i]) or push[i] < chi_setoff: push[i] = chi_setoff     # escaped: never past the set-off
    last = push[i]
# The jack slides off the corner of the butt: by contact alone the hammer would cover most of its way in the last
# few percent of the key travel, in one frame. The hammer goes ahead of the jack instead (never into it), evenly
# from where the jack starts to push it to the set-off.
i0 = int(np.argmax(push < -1e-4)) - 1
i1 = int(np.argmax(push <= chi_setoff + 1e-6))
if 0 <= i0 < i1:
    line = chi_setoff * (np.arange(NPHI) - i0) / (i1 - i0)
    push_geo = push.copy()
    push[i0:i1 + 1] = np.minimum(push[i0:i1 + 1], line[i0:i1 + 1])
    print('push smoothed between %d%% and %d%% of the key travel' % (100 * i0 / (NPHI - 1), 100 * i1 / (NPHI - 1)), file=sys.stderr)
catch = np.array([S.catch_angle(ps) for ps in psi])
NCHI = 17
chis = np.linspace(chi_string, 0.0, NCHI)
ESC_PHI = 17
ephis = np.linspace(0, S.PHI_MAX, ESC_PHI)
escape = np.zeros((ESC_PHI, NCHI))
for i, p in enumerate(ephis):
    ps = S.wippen_angle(p)
    for j, c in enumerate(chis):
        e = S.escape_angle(ps, c); escape[i, j] = 0.0 if e <= 0.0105 else e
    print(f'escape row {i + 1}/{ESC_PHI}', file=sys.stderr)

consts = dict(
    phiMax=S.PHI_MAX, chiString=chi_string, chiSetoff=chi_setoff,
    keyPivot=pt_vis(S.KEY_PIVOT), wippenPivot=pt_vis(S.WIPPEN_PIVOT), jackPivot=pt_vis(S.JACK_PIVOT), hammerPivot=pt_vis(S.HAMMER_PIVOT),
    springBase=pt_vis(R.SPRING_BASE), springTop=pt_vis(R.SPRING_TOP), stringZ=S.STRING_C / U,
    stringBottom=(230 - KEY_TOP) / U, stringTop=(780 - KEY_TOP) / U, visibleEnd=222.0 / U,
    railMargin=20.0 / U,
)
# black keys: from the left edge of the white key on their left (one consistent layout, even steps)
tail_offset = [((K.TAILS[pc][0] + K.TAILS[pc][1]) / 2 - P.WHITE_FRONT[pc if pc in P.WHITE_FRONT else pc - 1]) / U for pc in range(12)]
radii = [K.string_radius(m) / U for m in range(128)] if False else None

with open(OUT, 'wb') as f:
    f.write(b'UPRT'); f.write(struct.pack('<I', 4))
    f.write(struct.pack('<3f', consts['phiMax'], consts['chiString'], consts['chiSetoff']))
    for k in ('keyPivot', 'wippenPivot', 'jackPivot', 'hammerPivot', 'springBase', 'springTop'):
        f.write(struct.pack('<2f', *consts[k]))
    f.write(struct.pack('<5f', consts['stringZ'], consts['stringBottom'], consts['stringTop'], consts['visibleEnd'], consts['railMargin']))
    f.write(struct.pack('<12f', *tail_offset))
    f.write(struct.pack('<f', S.PHI_MAX_BLACK)); f.write(struct.pack('<2f', *pt_vis(S.KEY_PIVOT_BLACK))); f.write(struct.pack('<2f', *pt_vis(S.DAMPER_PIVOT)))
    f.write(struct.pack('<I', NPHI)); f.write(psi.astype('<f4').tobytes()); f.write(push.astype('<f4').tobytes()); f.write(catch.astype('<f4').tobytes())
    f.write(psi_black.astype('<f4').tobytes()); f.write(damper.astype('<f4').tobytes())
    f.write(struct.pack('<II', ESC_PHI, NCHI)); f.write(escape.astype('<f4').tobytes())
    f.write(struct.pack('<I', len(MATS)))
    for m in MATS:
        c, s, g = P.MAT[m]; tex, contrast, strength = TEXTURED.get(m, (-1, 0.0, 0.0))
        f.write(struct.pack('<5fi2f', *c, s, float(g), tex, contrast, strength))
    # v4: textures, PNG in the file. Color as brightness (L) with its mean; both flipped so that GL's first row
    # is the bottom of the picture (v up, the normal map's green along v).
    import io
    from PIL import Image
    f.write(struct.pack('<I', len(TEXTURES)))
    for cfile, nfile in TEXTURES:
        lum = Image.open(os.path.join(TEX_DIR, cfile)).convert('L').transpose(Image.FLIP_TOP_BOTTOM)
        nor = Image.open(os.path.join(TEX_DIR, nfile)).convert('RGB').transpose(Image.FLIP_TOP_BOTTOM)
        f.write(struct.pack('<f', np.asarray(lum, float).mean() / 255.0))
        for im in (lum, nor):
            buf = io.BytesIO(); im.save(buf, 'PNG', optimize=True); data = buf.getvalue()
            f.write(struct.pack('<I', len(data))); f.write(data)
    f.write(struct.pack('<I', len(meshes)))
    for g, front, mask, mat, T, N, rng, uv in meshes:
        f.write(struct.pack('<IIII', g, front, mask, mat)); f.write(struct.pack('<II', *rng)); f.write(struct.pack('<II', len(T) * 3, uv is not None))
        cols = [T.reshape(-1, 3), N.reshape(-1, 3)] + ([uv.reshape(-1, 6)] if uv is not None else [])
        f.write(np.hstack(cols).astype('<f4').tobytes())
print('meshes', len(meshes), 'tris', sum(len(m[4]) for m in meshes))
print('phiMax %.4f chiString %.3f chiSetoff %.3f' % (S.PHI_MAX, chi_string, chi_setoff))
print('psi', np.round(psi[::8], 3)); print('psi black', np.round(psi_black[::8], 3)); print('damper', np.round(damper[::8], 3)); print('phiMaxBlack %.4f blow %.1f' % (S.PHI_MAX_BLACK, S.BLOW)); print('push', np.round(push[::8], 3)); print('catch', np.round(catch[::8], 3))
