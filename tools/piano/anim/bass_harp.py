"""Bass section (A0..D3, MIDI 21..50) from the owner's model of 15.11: bent key levers, the action 15 left of the key tail,
shorter hammers and bent damper wires, overstrung strings in a plane 8 in front of the tenor's.

All 30 notes have the same hammer (shank + head), damper wire and damper head (checked 15.11: one shape, same place
relative to the action), so they are taken once, from A0. The levers, balance blocks, balance pins and strings are per note.
Model units, real MIDI notes, key_x as in tenor_harp.
"""
import math
import numpy as np
from action import load
from tenor_harp import key_x, name, axis_of

LO, HI = 21, 50
SHIFT = -15.0                       # action of the bass left of its key tail
STRING_FRONT = 674.45               # front of the bass strings (their tubes are 4 thick in the model, axis at 676.45)


def _note(x, lo=LO, hi=HI):
    m = min(range(lo, hi + 1), key=lambda n: abs(key_x(n) + SHIFT - x))
    return m, abs(key_x(m) + SHIFT - x)


def build():
    """Returns dict with: levers {m: T}, blocks {m: [T]}, pins {m: T}, strings {m: (lo, hi, y)},
    hammer [T, T] / wire T / head T of A0 (model coordinates)."""
    levers, blocks, pins, strings = {}, {}, {}, {}
    hammer, wire, head = [], None, None
    raw_blocks, raw_pins = [], []
    for T in load():
        v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0); cx = (mn[0] + mx[0]) / 2
        if mn[0] < -100 or mn[0] > 640: continue
        if mn[2] < -10 and mx[1] > 560:                                   # key with its lever
            back = v[v[:, 1] > 560][:, 0].mean(); m, d = _note(back)
            if d < 6: assert m not in levers, name(m); levers[m] = T
            continue
        if 279 < mn[1] < 280 and 318 < mx[1] < 321 and abs(mn[2] - 33) < 0.1 and mx[2] < 38.1: raw_blocks.append(T); continue
        if mx[0] - mn[0] < 4.1 and abs(mn[2] - 33) < 0.1 and 41 < mx[2] < 42.1 and 280 < mn[1] < 315 and cx < 548:
            raw_pins.append(T); continue
        if 670 < mn[1] < 676 and mx[2] - mn[2] > 300 and 5 < mx[0] - mn[0] < 300:     # string
            lo, hi, y = axis_of(T); d = hi - lo; xs = lo[0] + d[0] * (455 - lo[1]) / d[1]
            m, e = _note(xs); assert e < 0.5, name(m); strings[m] = (lo, hi, y); continue
        a0 = key_x(LO) + SHIFT
        if abs(cx - a0) < 9.5 and abs(mn[1] - 524) < 1.5 and abs(mn[2] - 238) < 1.5 and mx[2] < 430: hammer.append(T)   # shank
        elif abs(cx - a0) < 9.5 and abs(mn[1] - 505) < 1.5 and abs(mn[2] - 417) < 1.5: hammer.append(T)                 # head
        elif abs(mn[2] - 321.9) < 0.6 and mx[0] - mn[0] > 30 and mx[2] < 410:     # 15.11 evening: reshaped, 43 wide
            if abs(v[v[:, 2] < mn[2] + 0.5][:, 0].mean() - a0) < 1: wire = T
    assert sorted(levers) == list(range(LO, HI + 1)), sorted(set(range(LO, HI + 1)) - set(levers))
    assert sorted(strings) == list(range(LO, HI + 1)) and len(hammer) == 2 and wire is not None
    top = (lambda v: v[v[:, 2] > v[:, 2].max() - 0.5].mean(0))(wire.reshape(-1, 3))
    heads = [T for T in load() if (lambda v: abs(v[:, 1].min() - 628.4) < 0.6 and v[:, 1].max() < 675 and v[:, 2].min() > 340)(T.reshape(-1, 3))]
    head = min(heads, key=lambda T: np.linalg.norm(T.reshape(-1, 3).mean(0) - top))

    def lever_at(c):
        # the lever whose top face, cut at the y of c, holds c (a bent lever is slanted there: cut each top triangle)
        def gap(m):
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
        return min(levers, key=gap)
    for T in raw_blocks: blocks.setdefault(lever_at(T.reshape(-1, 3).mean(0)), []).append(T)
    for T in raw_pins:
        m = lever_at(T.reshape(-1, 3).mean(0)); assert m not in pins, name(m); pins[m] = T
    assert sorted(pins) == list(range(LO, HI + 1)), sorted(set(range(LO, HI + 1)) - set(pins))
    return dict(levers=levers, blocks=blocks, pins=pins, strings=strings, hammer=hammer, wire=wire, head=head)


if __name__ == '__main__':
    d = build()
    print('levers', len(d['levers']), 'blocks', sum(len(v) for v in d['blocks'].values()), sorted(name(m) for m in d['blocks']))
    print('pins', len(d['pins']), 'strings', len(d['strings']), 'hammer parts', [len(T) for T in d['hammer']], 'wire', len(d['wire']), 'head', len(d['head']))
    for m in (21, 35, 50):
        lo, hi, y = d['strings'][m]; dd = hi - lo
        print(name(m), 'string', lo.round(1), hi.round(1), 'y %.2f' % y, 'tilt %.1f' % math.degrees(math.atan2(-dd[0], dd[1])))
