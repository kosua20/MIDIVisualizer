"""Reference of the MIDIVisualizer 'Upright' mode: file loading, per-note physics, layout, camera, 2 passes.
The C++ code mirrors this file."""
import math, struct, sys
import numpy as np

RETURN_ACC = 30.0      # rad/s^2, hammer falling back (butt spring + gravity)
REBOUND = 0.55
JACK_RETURN = math.radians(400)   # rad/s, the jack spring snapping back under the butt


class Model:
    def __init__(self, path):
        b = open(path, 'rb').read(); o = 0
        def rd(fmt):
            nonlocal o; v = struct.unpack_from('<' + fmt, b, o); o += struct.calcsize('<' + fmt); return v
        assert b[:4] == b'UPRT'; o = 4; self.version, = rd('I')
        self.phiMax, self.chiString, self.chiSetoff = rd('3f')
        self.keyPivot, self.wippenPivot, self.jackPivot, self.hammerPivot, self.springBase, self.springTop = [rd('2f') for _ in range(6)]
        self.stringZ, self.stringBottom, self.stringTop, self.visibleEnd, self.railMargin = rd('5f')
        self.tailOffset = rd('12f')
        self.phiMaxBlack, = rd('f'); self.keyPivotBlack = rd('2f'); self.damperPivot = rd('2f')
        n, = rd('I'); self.psi = np.array(rd(f'{n}f')); self.push = np.array(rd(f'{n}f')); self.catch = np.array(rd(f'{n}f'))
        self.psiBlack = np.array(rd(f'{n}f')); self.damper = np.array(rd(f'{n}f'))
        ne, nc = rd('II'); self.escape = np.array(rd(f'{ne * nc}f')).reshape(ne, nc)
        nm, = rd('I')
        if self.version >= 4:   # 24.11: material texture (index or -1), contrast, normal strength; then PNG textures
            raw = [rd('5fi2f') for _ in range(nm)]
            self.mats = [r[:5] for r in raw]; self.matTex = [r[5:] for r in raw]
            nt, = rd('I'); self.textures = []
            for _ in range(nt):
                mean, = rd('f'); pngs = []
                for _ in range(2):
                    n, = rd('I'); pngs.append(b[o:o + n]); o += n
                self.textures.append(dict(mean=mean, color=pngs[0], normal=pngs[1]))
        else:
            self.mats = [rd('5f') for _ in range(nm)]; self.matTex = [(-1, 0.0, 0.0)] * nm; self.textures = []
        nmesh, = rd('I'); self.meshes = []
        for _ in range(nmesh):
            g, front, mask, mat = rd('4I'); lo, hi = rd('2I'); nv, = rd('I')
            uv = rd('I')[0] if self.version >= 4 else 0
            k = 12 if uv else 6
            A = np.frombuffer(b, '<f4', nv * k, o).reshape(nv, k).copy(); o += nv * 4 * k
            self.meshes.append(dict(group=g, front=front, mask=mask, mat=mat, v=A[:, :6].copy(), uvtan=A[:, 6:] if uv else None, lo=lo, hi=hi))

    def phi_of_psi(self, psi):
        if psi >= self.psi[0]: return 0.0
        n = len(self.psi)
        for i in range(n - 1):
            a, b = self.psi[i], self.psi[i + 1]
            if (a - psi) * (b - psi) <= 0 and a != b: return (i + (psi - a) / (b - a)) / (n - 1) * self.phiMax
        return self.phiMax

    def snap(self, m, travel):
        """Steady state of a key (as Upright::update with snap): (phi, psi, chi, zeta, damper)."""
        black = m % 12 in (1, 3, 6, 8, 10); t = min(max(travel, 0.0), 1.0)
        phiKey = t * (self.phiMaxBlack if black else self.phiMax)
        psi = np.interp(t, np.linspace(0, 1, len(self.psiBlack)), self.psiBlack) if black else self.tab(self.psi, phiKey)
        phi = self.phi_of_psi(psi) if black else phiKey
        dmp = self.tab(self.damper, phi); push = self.tab(self.push, phi)
        if t > 0.5:
            c = self.tab(self.catch, phi); chi = c if c < 0 else 0.0; zeta = self.esc(phi, chi)
        else:
            chi = min(0.0, push); zeta = 0.0
        return phiKey, psi, chi, zeta, dmp

    # tables are sampled on phi in [0, phiMax]; escape on phi x chi in [chiString, 0]
    def tab(self, t, phi):
        x = np.clip(phi / self.phiMax, 0, 1) * (len(t) - 1); i = min(int(x), len(t) - 2); f = x - i
        return t[i] * (1 - f) + t[i + 1] * f

    def esc(self, phi, chi):
        ne, nc = self.escape.shape
        x = np.clip(phi / self.phiMax, 0, 1) * (ne - 1); i = min(int(x), ne - 2); fx = x - i
        y = np.clip((chi - self.chiString) / (0 - self.chiString), 0, 1) * (nc - 1); j = min(int(y), nc - 2); fy = y - j
        e = self.escape
        return (e[i, j] * (1 - fx) + e[i + 1, j] * fx) * (1 - fy) + (e[i, j + 1] * (1 - fx) + e[i + 1, j + 1] * fx) * fy


class NoteState:
    def __init__(self): self.chi = 0.0; self.omega = 0.0; self.escaped = False; self.caught = False; self.zeta = 0.0; self.prevPush = 0.0


def step(M, s, travel, h):
    """One physics substep for a note. Returns (phi, psi, chi, zeta)."""
    phi = travel * M.phiMax
    psi = M.tab(M.psi, phi); push = M.tab(M.push, phi); catch = M.tab(M.catch, phi)
    if not s.escaped:
        if push <= s.chi + 1e-6:                 # the jack is at the hammer or ahead of it: it carries it
            s.omega = (push - s.prevPush) / h; s.chi = push
        if push <= M.chiSetoff + 1e-4 and travel > 0.3:
            s.escaped = True
    s.prevPush = push
    free = s.escaped or s.chi < push - 1e-5
    if free:
        if s.caught:
            s.chi = catch if catch < 0 else s.chi
            if catch >= 0: s.caught = False
            s.omega = 0.0
        else:
            s.omega += RETURN_ACC * h
            s.chi += s.omega * h
            if s.chi <= M.chiString: s.chi = M.chiString; s.omega = -s.omega * REBOUND
            if s.escaped and catch < 0 and s.omega > 0 and s.chi >= catch: s.chi = catch; s.omega = 0.0; s.caught = True
        if not s.escaped and s.chi > push: s.chi = push; s.omega = 0.0     # lands on the jack
        if s.chi >= 0.0: s.chi = 0.0; s.omega = 0.0
    need = M.esc(phi, s.chi) if s.escaped else 0.0
    s.zeta = max(need, s.zeta - JACK_RETURN * h) if s.escaped else max(0.0, s.zeta - JACK_RETURN * h)
    if s.escaped and need <= 1e-4 and not s.caught and s.chi >= push - 1e-4 and travel < 0.6:
        s.escaped = False
    return phi, psi, s.chi, s.zeta


# ---------------- v2: springy action. Every contact is a felt (spring + damper), parts have inertia.
TAU = 2 * math.pi
DYN = dict(
    wippenGravity=90.0,                  # rad/s^2, wippen falling back onto the capstan
    wippenBounce=0.3,
    capstan=(TAU * 80, 0.4),             # natural frequency, damping ratio of each felt contact
    hammerReturn=30.0,                   # rad/s^2, butt spring + gravity
    jackFelt=(TAU * 60, 1.0),           # the hammer falling back on the jack does not bounce off it
    string=(TAU * 260, 0.1),
    strikeHold=0.03, strikeRelease=0.05,  # drawn held on the string after a strike (drawn_chi), s
    cushion=(TAU * 30, 1.5),            # the hammer rail felt: soft, the hammer does not bounce off it
    backcheck=(TAU * 25, 1.2),
    jackSpring=(TAU * 18, 0.35),
)


def drawn_chi(M, s):
    """Hammer angle to draw (Upright::drawnChi): held on the string a little after each strike."""
    chi = max(s.chi, M.chiString)
    t = min(max((s.strikeAge - DYN['strikeHold']) / DYN['strikeRelease'], 0.0), 1.0)
    return M.chiString + (chi - M.chiString) * t * t * (3 - 2 * t)


class DynState:
    def __init__(self):
        self.psi = 0.0; self.psiVel = 0.0
        self.chi = 0.0; self.omega = 0.0
        self.zeta = 0.0; self.zetaVel = 0.0
        self.strikeAge = 1e3
        self.escaped = False; self.armed = False; self.prevTarget = None; self.prevCatch = None; self.lastTravel = 0.0


def phi_of_psi(M, psi):
    """Key angle that would put the wippen at psi (the tables are indexed by the key angle)."""
    t = M.psi; n = len(t)
    if psi >= t[0]: return 0.0 if psi > t[1] - 1e-9 else 0.0
    for i in range(n - 1):
        a, b = t[i], t[i + 1]
        if (a - psi) * (b - psi) <= 0 and a != b:
            return (i + (psi - a) / (b - a)) / (n - 1) * M.phiMax
    return M.phiMax


def felt(x, v, rest, w_z, side):
    """Contact force (as an angular acceleration) of a felt at 'rest'; side=+1 pushes towards +, only when penetrating."""
    w, z = w_z
    pen = (rest - x) * side
    if pen <= 0: return 0.0
    return side * (w * w * pen) - 2 * z * w * v * (1 if v * side < 0 else 0.3)


def step_dyn(M, s, travel, h):
    phiKey = travel * M.phiMax
    psiTarget = M.tab(M.psi, phiKey)
    # wippen: carried by the capstan while it pushes; when the key falls faster than the wippen, it falls freely
    # under its weight (and the hammer's), lands on the capstan felt and bounces a little.
    if s.psi >= psiTarget - 1e-7:
        s.psiVel = (psiTarget - s.prevTarget) / h if s.prevTarget is not None else 0.0
        s.psi = psiTarget
    else:
        s.psiVel += DYN['wippenGravity'] * h; s.psi += s.psiVel * h
        if s.psi >= psiTarget:
            land = s.psiVel - (psiTarget - s.prevTarget) / h if s.prevTarget is not None else 0.0
            s.psi = psiTarget
            s.psiVel = (psiTarget - s.prevTarget) / h - land * DYN['wippenBounce'] if s.prevTarget is not None else 0.0
            if s.psiVel < (psiTarget - (s.prevTarget or 0)) / h - 1e-6: s.psi = psiTarget + s.psiVel * h
    s.prevTarget = psiTarget
    if s.psi > 0.0: s.psi = 0.0; s.psiVel = min(s.psiVel, 0.0)
    phi = phi_of_psi(M, min(s.psi, psiTarget + 0.0)) if s.psi < -1e-6 else 0.0
    phi = max(phi, 0.0)
    push = M.tab(M.push, phi); catch = M.tab(M.catch, phi)
    # set-off
    if not s.escaped and push <= M.chiSetoff + 1e-4 and travel > 0.3:
        s.escaped = True
    # hammer
    a = DYN['hammerReturn']
    if not s.escaped: a += felt(s.chi, s.omega, push, DYN['jackFelt'], -1)
    a += felt(s.chi, s.omega, M.chiString, DYN['string'], +1)
    a += felt(s.chi, s.omega, 0.0, DYN['cushion'], -1)
    catchVel = (catch - s.prevCatch) / h if s.prevCatch is not None else 0.0
    s.prevCatch = catch
    behind = False
    # armed as soon as the hammer comes back after the set-off (from the string, or short of it on a very soft
    # note): the backcheck catches it, even if the key reaches the bottom after the hammer came back
    if s.escaped and s.omega > 0: s.armed = True
    if s.escaped and catch < 0:
        if s.chi < catch - 0.01: s.armed = True
        if s.armed:
            a += felt(s.chi, s.omega, catch, DYN['backcheck'], -1); behind = s.chi > catch
    s.omega += a * h
    s.chi += s.omega * h
    s.strikeAge = 0.0 if s.chi <= M.chiString else s.strikeAge + h
    # the backcheck coming up behind a hammer that is already back carries it, it does not throw it at the string
    if behind and catchVel < 0.0 and s.chi > catch:
        s.chi = catch; s.omega = 0.0     # pushed by it, held against it: not thrown at the string
    # jack: spring towards where it must be, never into the butt
    need = M.esc(phi, s.chi) if s.escaped else 0.0
    w, z = DYN['jackSpring']
    s.zetaVel += (w * w * (need - s.zeta) - 2 * z * w * s.zetaVel) * h; s.zeta += s.zetaVel * h
    if s.zeta < need: s.zeta = need; s.zetaVel = max(s.zetaVel, 0.0)
    if s.zeta < 0: s.zeta = 0.0; s.zetaVel = max(s.zetaVel, 0.0)
    # the jack gets back under the butt only once it is not ahead of the hammer: else it would throw it again
    # and only while the key is not going down (its toe is still on the set-off button)
    rising = travel <= s.lastTravel + 1e-7; s.lastTravel = travel
    if s.escaped and need <= 1e-4 and push >= s.chi - 0.02 and travel < 0.6 and rising:
        s.escaped = False; s.armed = False
    return phiKey, s.psi, s.chi, s.zeta


M_DYN = DYN
