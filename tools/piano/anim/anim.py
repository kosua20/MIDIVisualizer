"""Side-view video of one key: press 1 s, hold, release. Kinematics from solve.py, render from render.py."""
import math, subprocess, sys
import numpy as np
from PIL import Image
import render as R
import solve as S
from action import rot, crop, Overlap

FPS = 60
T_PRESS, T_HOLD, T_REL, T_TAIL = 1.0, 0.5, 0.6, 0.4
REBOUND = 0.55          # share of the speed the hammer keeps after the string
RETURN_SPEED = 2.5      # rad/s, hammer falling back when nothing holds it

W2 = Overlap(470, 640, 180, 320)
HAM = crop(S.P['hammer'], 470, 640, 180, 320)


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def key_phi(t):
    if t < T_PRESS: return S.PHI_MAX * ease(t / T_PRESS)
    t -= T_PRESS
    if t < T_HOLD: return S.PHI_MAX
    t -= T_HOLD
    if t < T_REL: return S.PHI_MAX * (1 - ease(t / T_REL))
    return 0.0


def blockers(psi, zeta):
    bc = crop(rot(S.P['backcheck'], S.WIPPEN_PIVOT, psi), 470, 640, 180, 320)
    jk = crop(S.jack_tris(psi, zeta), 470, 640, 180, 320)
    return np.concatenate([bc, jk])


def free(chi, obst):
    return W2.hits(obst, rot(HAM, S.HAMMER_PIVOT, chi)) == 0


def fall_towards_rest(chi, step, obst):
    """Move the hammer towards rest (0) by at most step, stopping before obstacles."""
    target = min(chi + step, 0.0)
    if free(target, obst): return target
    lo, hi = chi, target
    for _ in range(18):
        m = (lo + hi) / 2
        if free(m, obst): lo = m
        else: hi = m
    return lo


def simulate():
    n = int((T_PRESS + T_HOLD + T_REL + T_TAIL) * FPS)
    dt = 1 / FPS
    chi_s = S._solve_travel(S.BLOW)
    state, chi, omega, zeta = 'pushed', 0.0, 0.0, 0.0
    out = []
    for i in range(n):
        t = i * dt
        phi = key_phi(t); psi = S.wippen_angle(phi)
        if state == 'pushed':
            c = S.hammer_by_jack(psi, 0.0)
            if c is None or S.head_travel(c) >= S.BLOW - S.SET_OFF:
                state = 'flight'          # set-off: the jack escapes, the hammer keeps its speed
            else:
                omega = (c - chi) / dt; chi = c
        if state == 'flight':
            chi += omega * dt
            if chi <= chi_s:
                chi = chi_s; omega = -omega * REBOUND; state = 'rebound'
        elif state == 'rebound':
            nxt = chi + omega * dt
            obst = crop(rot(S.P['backcheck'], S.WIPPEN_PIVOT, psi), 470, 640, 180, 320)
            if free(nxt, obst) and nxt < 0: chi = nxt
            else: chi = fall_towards_rest(chi, omega * dt, obst); state = 'caught'
        if state == 'caught':
            # the backcheck keeps rising with the wippen: it pushes the catcher towards the strings
            obst = crop(rot(S.P['backcheck'], S.WIPPEN_PIVOT, psi), 470, 640, 180, 320)
            if not free(chi, obst):
                lo = chi
                while not free(lo, obst): lo -= 0.004
                hi = lo + 0.004
                for _ in range(14):
                    m = (lo + hi) / 2
                    if free(m, obst): lo = m
                    else: hi = m
                chi = lo
        if state in ('flight', 'rebound', 'caught'):
            # the spring keeps the jack against the butt: the smallest tilt that clears it
            zeta = S.escape_angle(psi, chi) if S.hammer_by_jack(psi, 0.0) is None or state != 'released' else 0.0
            zeta = max(zeta - 0.01, 0.0) if zeta > 0.01 else 0.0
        if state == 'caught' and t > T_PRESS + T_HOLD:
            state = 'released'
        if state == 'released':
            obst = blockers(psi, zeta)
            chi = fall_towards_rest(chi, RETURN_SPEED * dt, obst)
            need = S.escape_angle(psi, chi)
            need = need if need > 0.011 else 0.0
            zeta = max(need, zeta - math.radians(4))   # the spring snaps the jack back over a few frames
            if chi > -1e-4 and zeta < 1e-6:
                chi = 0.0
        out.append((t, phi, psi, chi, zeta, state))
        print(f'{t:5.2f}s {state:8s} key {100*phi/S.PHI_MAX:5.1f}% hammer {math.degrees(chi):6.2f} jack {math.degrees(zeta):5.2f}', file=sys.stderr)
    return out


def main():
    frames = simulate()
    W, H, SS = 1080, 1350, 2
    V = R.look(np.array([-500, 560, 250.0]), (0, 560, 265), np.array([0, 0, 1.0]))
    M = R.ortho(400, 400 * H / W) @ V
    ff = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                           '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '16', 'press-side.mp4'], stdin=subprocess.PIPE)
    for k, (t, phi, psi, chi, zeta, st) in enumerate(frames):
        img = R.draw(R.pose(phi, psi, chi, zeta), M, W * SS, H * SS).resize((W, H), Image.LANCZOS)
        if k in (0, int(0.69 * FPS), int(0.85 * FPS), int(1.3 * FPS)): img.save(f'frame-{k:03d}.png')
        ff.stdin.write(img.tobytes())
    ff.stdin.close(); ff.wait()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'sim':
        simulate()
    else:
        main()
