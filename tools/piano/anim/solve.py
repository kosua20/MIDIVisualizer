"""Solve the press: key angle -> wippen, hammer by contact; set-off, strike, backcheck catch."""
import math
import numpy as np
from action import *

P = classify(load_template()['action'])     # 15.11: no straight note is left in the model, the action is frozen
# the model may hold many notes: kinematics are computed on the first one (note C, x < 20.5)
for _k in ('capstan', 'wippen', 'backcheck', 'jack', 'hammer', 'cushion', 'damper', 'string'):
    if _k in P:
        P[_k] = P[_k][(P[_k][:, :, 0].max(1) <= 20.5) & (P[_k][:, :, 0].min(1) >= -0.5)]
PHI_MAX = math.asin(KEY_DIP / KEY_PIVOT[0])
# black keys: same capstan lift as the white ones (the capstan is the same, the lever is shorter)
_CAP_Y = 545.0
PHI_MAX_BLACK = math.asin((_CAP_Y - KEY_PIVOT[0]) / (_CAP_Y - KEY_PIVOT_BLACK[0]) * math.sin(PHI_MAX))
HEAD_Y0 = P['hammer'][:, :, 1].max()
# front of the string: the vertical string of note C is gone (14.11 night, the bass is slanted); its old place is kept
STRING_Y = P['string'][:, :, 1].min() if 'string' in P else 682.448
STRING_C = STRING_Y + 2.0                      # its axis (r 2 in the model)
BLOW = STRING_Y - HEAD_Y0

_w1 = Overlap(520, 640, 80, 170)
_cap = crop(P['capstan'], 520, 640, 80, 170); _wip = crop(P['wippen'], 520, 640, 80, 170)
_w2 = Overlap(560, 640, 200, 290)
_ham = crop(P['hammer'], 560, 640, 200, 290)
_w3 = Overlap(470, 560, 230, 300)
_catch = crop(P['hammer'], 470, 560, 230, 300); _bc = crop(P['backcheck'], 470, 560, 230, 300)


def bisect(clear, lo, hi, n=22):
    """clear(lo) is True, clear(hi) False: returns the last clear angle."""
    for _ in range(n):
        m = (lo + hi) / 2
        if clear(m): lo = m
        else: hi = m
    return lo


def wippen_angle(phi, kp=KEY_PIVOT):
    c = rot(_cap, kp, phi)
    if _w1.hits(c, _wip) == 0: return 0.0
    return bisect(lambda a: _w1.hits(c, rot(_wip, WIPPEN_PIVOT, a)) == 0, -0.6, 0.0)


def jack_tris(psi, zeta):
    return rot(rot(P['jack'], JACK_PIVOT, zeta), WIPPEN_PIVOT, psi)


def hammer_by_jack(psi, zeta=0.0):
    j = crop(jack_tris(psi, zeta), 560, 640, 200, 290)
    if _w2.hits(j, _ham) == 0: return 0.0
    # scan from rest towards the strings for the first angle that clears (the contact is not monotonic far away)
    a = 0.0
    while a > -0.8:
        a -= 0.005
        if _w2.hits(j, rot(_ham, HAMMER_PIVOT, a)) == 0:
            return bisect(lambda x: _w2.hits(j, rot(_ham, HAMMER_PIVOT, x)) == 0, a, a + 0.005)
    return None


def head_travel(chi):
    return rot(P['hammer'], HAMMER_PIVOT, chi)[:, :, 1].max() - HEAD_Y0


def hammer_at_travel(t):
    return bisect(lambda a: head_travel(a) <= t, 0.0, -0.8) if False else _solve_travel(t)


def _solve_travel(t):
    lo, hi = -0.8, 0.0       # head_travel decreasing in angle
    for _ in range(30):
        m = (lo + hi) / 2
        if head_travel(m) > t: lo = m
        else: hi = m
    return hi


def catch_angle(psi):
    """Hammer falling back from the string: first angle where the catcher meets the backcheck."""
    bc = rot(_bc, WIPPEN_PIVOT, psi)
    a0 = _solve_travel(BLOW)
    a = a0
    while a < 0:
        if _w3.hits(bc, rot(_catch, HAMMER_PIVOT, a)) > 0:
            return a - 0.003
        a += 0.004
    return 0.0


def set_off_phi():
    target = BLOW - SET_OFF
    lo, hi = 0.0, PHI_MAX
    for _ in range(20):
        m = (lo + hi) / 2
        ch = hammer_by_jack(wippen_angle(m))
        if ch is not None and head_travel(ch) < target: lo = m
        else: hi = m
    return hi


def escape_angle(psi, chi):
    """Jack tilts back (towards the player) about its axis until it clears the butt."""
    ham = rot(_ham, HAMMER_PIVOT, chi)
    z = 0.0
    while z < 0.6:
        j = crop(jack_tris(psi, z), 560, 640, 200, 290)
        if _w2.hits(j, ham) == 0: return z + 0.01
        z += 0.005
    return z


# ---- dampers: the spoon (top of the wippen, towards the strings) pushes the bottom of the damper lever
_w4 = Overlap(600, 660, 140, 200)
_spoon = crop(P['wippen'], 600, 660, 140, 200)
_lever = crop(P['damper'], 600, 660, 140, 200)
# the head moves away from the string for a positive or negative angle: find which, by the part above the pivot
# (21.11: the frozen template has the lever without its head; the max y of a near-vertical lever grows both ways)
_top = P['damper'][P['damper'][:, :, 2].min(1) > DAMPER_PIVOT[1] + 50]
_DSIGN = 1.0 if rot(_top, DAMPER_PIVOT, 0.05)[:, :, 1].mean() < _top[:, :, 1].mean() else -1.0


def damper_angle(psi):
    """Damper lever angle pushed by the spoon of a wippen at psi (0: on the string)."""
    s = rot(_spoon, WIPPEN_PIVOT, psi)
    if _w4.hits(s, _lever) == 0: return 0.0
    t = bisect(lambda a: _w4.hits(s, rot(_lever, DAMPER_PIVOT, _DSIGN * a)) > 0, 0.0, 0.4)
    return _DSIGN * (t + 0.002)
