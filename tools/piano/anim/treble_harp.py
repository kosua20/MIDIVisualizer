"""Treble (F5..C8, MIDI 77..108) from the owner's model of 15.11 16:52: bent key levers with their balance pins, the action
51 right of the key tail (template parts), one vertical string per note at the action. Dampers only on F5..E6: the template
lever and wire with a head shorter at the bottom (one shape for all of them); above E6 no damper at all.
The straight C8 right of the keyboard (x > 1800) is the owner's reference, left out.
Model units, real MIDI notes, key_x as in tenor_harp.
"""
import numpy as np
from action import load
from tenor_harp import key_x, name

LO, HI = 77, 108
SHIFT = 51.0                      # action right of its key tail
DAMPED = (77, 88)                 # notes with a damper
STRING_R = 1.0


def build():
    """Returns dict: levers {m: T}, pins {m: T}, strings {m: (x, z0, z1, y)}, head (damper head of F5)."""
    levers, pins, strings, raw_pins, heads = {}, {}, {}, [], []
    for T in load():
        v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0); cx = (mn[0] + mx[0]) / 2
        if mx[0] < 1080 or mn[0] > 1800: continue
        if mn[2] < -10 and mx[1] > 580:
            tail = v[np.abs(v[:, 1] - 222) < 3][:, 0]; c = (tail.min() + tail.max()) / 2
            m = min(range(LO, HI + 1), key=lambda n: abs(key_x(n) - c))
            if abs(key_x(m) - c) < 8:                      # C8 is full width on its right: its tail centre is 7 off
                assert m not in levers, name(m); levers[m] = T
            continue
        if abs(mn[2] - 33) < 0.1 and 41 < mx[2] < 42.1 and mx[0] - mn[0] < 4.1 and mn[0] > 1095: raw_pins.append(T); continue
        if 682 < mn[1] < 684 and mx[0] - mn[0] < 2.1 and mx[2] > 500:
            m = min(range(LO, HI + 1), key=lambda n: abs(key_x(n) + SHIFT - cx))
            if abs(key_x(m) + SHIFT - cx) < 0.5: strings[m] = (cx, mn[2], mx[2], (mn[1] + mx[1]) / 2)
            continue
        if abs(mn[2] - 357) < 1 and mx[1] > 681 and mn[0] > 1130: heads.append(T)
    assert sorted(levers) == list(range(LO, HI + 1)), sorted(set(range(LO, HI + 1)) - set(levers))
    assert sorted(strings) == list(range(LO, HI + 1)), sorted(set(range(LO, HI + 1)) - set(strings))

    def gap(m, c):
        best = 1e9
        for t in levers[m]:
            if t[:, 2].min() < 32.9 or not (t[:, 1].min() <= c[1] <= t[:, 1].max()): continue
            xs = []
            for i in range(3):
                a, b = t[i], t[(i + 1) % 3]
                if (a[1] - c[1]) * (b[1] - c[1]) <= 0 and a[1] != b[1]: xs.append(a[0] + (b[0] - a[0]) * (c[1] - a[1]) / (b[1] - a[1]))
            if len(xs) >= 2:
                x0, x1 = min(xs), max(xs); best = min(best, 0.0 if x0 <= c[0] <= x1 else min(abs(c[0] - x0), abs(c[0] - x1)))
        return best
    for T in raw_pins:
        c = T.reshape(-1, 3).mean(0); m = min(levers, key=lambda n: gap(n, c))
        if gap(m, c) < 1.0: assert m not in pins, name(m); pins[m] = T
    assert sorted(pins) == list(range(LO, HI + 1)), sorted(set(range(LO, HI + 1)) - set(pins))
    f5 = key_x(LO) + SHIFT
    head = min(heads, key=lambda T: abs(T.reshape(-1, 3)[:, 0].mean() - f5))
    assert abs((head.reshape(-1, 3)[:, 0].min() + head.reshape(-1, 3)[:, 0].max()) / 2 - f5) < 0.5
    return dict(levers=levers, pins=pins, strings=strings, head=head)


if __name__ == '__main__':
    d = build()
    print('levers', len(d['levers']), 'pins', len(d['pins']), 'strings', len(d['strings']), 'head', len(d['head']))
    for m in (77, 88, 89, 108):
        print(name(m), 'string', np.round(d['strings'][m], 1), 'pin x %.1f tail %.1f' % (d['pins'][m].reshape(-1, 3)[:, 0].mean(), key_x(m)))
