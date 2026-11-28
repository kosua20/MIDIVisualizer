"""15.11: the model has no straight note left (the bass and tenor levers are bent, the treble will be too).
The parts every copied note is made of are frozen here once, so the export no longer depends on a straight note:
  - the action of one note (an untouched copy at x 1286 of the model of 15.11 14:24), moved to x 0..20 as note C
    was in the first model (the solver works there);
  - the balance pins per pitch class, relative to the key tail centre (from the export of 14.11 with straight keys);
  - the top of the black key (from the same export);
  - the long rails (frame bodies wider than 100, in front of the strings) of the current model.
Writes template.pkl next to this file."""
import pickle, sys, os
import numpy as np
from action import load
from read_piano import read

SRC_X = 1286.0            # centre of the untouched action copy
DST_X = 10.0              # note C of the first model: x 0..20
OLD = os.path.join(os.path.dirname(__file__), '..', 'upright.piano.bak-20261114-1string')
U, KEY_TOP = 35.0, 33.0

bodies = load()
action = []
for T in bodies:
    v = T.reshape(-1, 3); mn, mx = v.min(0), v.max(0)
    if abs((mn[0] + mx[0]) / 2 - SRC_X) < 9.5 and mn[2] > -1 and mx[1] > 480 and mx[1] - mn[1] < 200 and mn[1] < 670:
        action.append(T + np.array([DST_X - SRC_X, 0, 0]))
assert len(action) == 13, len(action)
rails = [T for T in bodies if (lambda v: v[:, 0].max() - v[:, 0].min() > 100 and v[:, 1].max() < 670 and v[:, 2].min() > -10)(T.reshape(-1, 3))]

TAILS = [(0, 20), (21, 41), (42, 62), (63, 83), (84, 104), (105, 124), (125, 144), (145, 164), (165, 184), (185, 204), (205, 224), (225, 244)]
pins = {}
for m in read(OLD):
    if m['g'] == 5 and m['mask'] != 0xFFF and m['rng'] == (0, 50) and (m['v'][:, 1] * U + KEY_TOP).max() < 45:
        pc = int(m['mask']).bit_length() - 1
        v = m['v']; X = np.stack([v[:, 0] * U, v[:, 2] * U, v[:, 1] * U + KEY_TOP], 1).reshape(-1, 3, 3)
        pins[pc] = X                                          # x relative to the tail centre of its pitch class
    # top of the black key (C#, tail 21..41), the visible bevelled part: the 12-triangle ebony mesh of the old export
    if m['g'] == 0 and m['mask'] == 2 and m['mat'] == 1 and m['rng'] == (0, 50) and len(m['v']) == 36:
        v = m['v']; black_top = np.stack([v[:, 0] * U + 31.0, v[:, 2] * U, v[:, 1] * U + KEY_TOP], 1).reshape(-1, 3, 3)
assert sorted(pins) == list(range(12)), sorted(pins)
pickle.dump({'action': action, 'pins': pins, 'rails': rails, 'black_top': black_top}, open(os.path.join(os.path.dirname(__file__), 'template.pkl'), 'wb'))
print('action parts', len(action), 'pins', len(pins), 'rails', len(rails), [tuple(np.round(r.reshape(-1, 3).min(0), 1)) for r in rails])
