"""final_geometry.py leaves a finished board's tracks clean: a grid staircase
becomes the 45-degree run it approximates, a track end that stops just
outside a via lands on the via centre, a sub-0.1 mm sliver between two
(almost) collinear pieces merges into one track, a sub-0.1 mm width step
joins a neighbour, a fan-out's via nothing goes on from is taken out with its
stub, a branch leaves a joint where its corners are of 45 or 90 degrees, and
a detour between a via and a track that runs over it goes, and two parallel
runs a short jog joins in a narrow passage come to lie on one line, and a track
that landed on the body of one as drawn goes on from that one's loose end.
What the board --given has as well stays as it was drawn.

    python3 tests/test_final_track_geometry.py
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.join(REPO, 'py_router'))
import run_utils  # noqa: E402
from final_geometry import joint_ok  # noqa: E402

PY = [sys.executable, '-B', '-X', 'utf8']
failures = []


def check(label, ok, detail=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {label}{(': ' + detail) if detail and not ok else ''}")
    if not ok:
        failures.append(label)


def pad_fp(ref, x, y, net, name, layer='F.Cu'):
    side = 'B' if layer == 'B.Cu' else 'F'
    return (f'  (footprint "T:P" (layer "{layer}") (at {x} {y})\n'
            f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "{side}.SilkS") '
            f'(effects (font (size 1 1))))\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "{layer}" "{side}.Paste" '
            f'"{side}.Mask") (net {net} "{name}")))\n')


def seg(a, b, net, layer='F.Cu', w=0.2):
    seg.n += 1
    return (f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {w}) '
            f'(layer "{layer}") (net {net}) (uuid "11111111-0000-0000-0000-{seg.n:012d}"))\n')


seg.n = 0

STAIR_START, STAIR_END = (5.0, 5.0), (6.0, 6.0)


def staircase():
    pts = [STAIR_START]
    x, y = STAIR_START
    for _ in range(20):
        x = round(x + 0.05, 4)
        pts.append((x, y))
        y = round(y + 0.05, 4)
        pts.append((x, y))
    return pts


def board_text():
    out = ['(kicad_pcb (version 20241229) (generator "pcbnew") (generator_version "9.0")\n'
           '  (general (thickness 1.6) (legacy_teardrops no))\n  (paper "A4")\n'
           '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user) '
           '(5 "F.SilkS" user "F.Silkscreen") (1 "F.Mask" user) (13 "F.Paste" user) '
           '(7 "B.SilkS" user "B.Silkscreen") (3 "B.Mask" user) (15 "B.Paste" user))\n'
           '  (setup (pad_to_mask_clearance 0))\n'
           '  (net 0 "") (net 1 "STAIR") (net 2 "LAND") (net 3 "SLIVER") (net 4 "STEP") (net 5 "STUB") (net 6 "JOINT") (net 7 "BESIDE") (net 8 "INSIDE") (net 9 "MIDWAY") (net 10 "NECK") '
           '(net 11 "W1") (net 12 "W2") (net 13 "W3") (net 14 "W4") (net 15 "LOOSE")\n']
    out.append(pad_fp('J1', 3, 5, 1, 'STAIR'))
    out.append(pad_fp('J2', 10, 6, 1, 'STAIR'))
    out.append(seg((3, 5), STAIR_START, 1))
    pts = staircase()
    for a, b in zip(pts, pts[1:]):
        out.append(seg(a, b, 1))
    out.append(seg(STAIR_END, (10, 6), 1))
    # LAND: an F.Cu track stopping 0.255 mm from a 0.5 mm via's centre
    out.append(pad_fp('J3', 3, 12, 2, 'LAND'))
    out.append(pad_fp('J4', 12, 12, 2, 'LAND', layer='B.Cu'))
    out.append(seg((3, 12), (8.0, 12), 2))
    out.append('  (via (at 8.255 12) (size 0.5) (drill 0.25) (layers "F.Cu" "B.Cu") (net 2) '
               '(uuid "44444444-0000-0000-0000-000000000001"))\n')
    out.append(seg((8.255, 12), (12, 12), 2, layer='B.Cu'))
    # SLIVER: a 0.05 mm piece between two runs it is collinear with to 0.5 um
    out.append(pad_fp('J5', 3, 16, 3, 'SLIVER'))
    out.append(pad_fp('J6', 10, 16, 3, 'SLIVER'))
    out.append(seg((3, 16), (6, 16), 3))
    out.append(seg((6, 16), (6.05, 16.0005), 3))
    out.append(seg((6.05, 16.0005), (10, 16), 3))
    # STEP: a 0.05 mm, 0.4 mm wide step between a 0.5 mm and a 0.25 mm track
    out.append(pad_fp('J7', 3, 18.5, 4, 'STEP'))
    out.append(pad_fp('J8', 10, 18.5, 4, 'STEP'))
    out.append(seg((3, 18.5), (6, 18.5), 4, w=0.5))
    out.append(seg((6, 18.5), (6.05, 18.5), 4, w=0.4))
    out.append(seg((6.05, 18.5), (10, 18.5), 4, w=0.25))
    # STUB: a fan-out's via with a stub on B.Cu, the track joined before it
    out.append(pad_fp('J9', 14, 3, 5, 'STUB'))
    out.append(pad_fp('J10', 20, 4, 5, 'STUB'))
    for a, b in (((14, 3), (15, 3)), ((15, 3), (15.5, 3.5)), ((15.5, 3.5), (15.8, 3.5)), ((15.5, 3.5), (16, 4)), ((16, 4), (20, 4))):
        out.append(seg(a, b, 5))
    out.append('  (via (at 15.8 3.5) (size 0.5) (drill 0.25) (layers "F.Cu" "B.Cu") (net 5) (uuid "44444444-0000-0000-0000-000000000002"))\n')
    out.append(seg((15.8, 3.5), (15.8, 3.25), 5, layer='B.Cu'))
    # JOINT: three 0.5 mm tracks from one point, the middle one at 45 degrees to both others
    for ref, x, y in (('J11', 14, 10), ('J12', 21, 10), ('J13', 20, 15)):
        out.append(pad_fp(ref, x, y, 6, 'JOINT'))
    for a, b in (((14, 10), (17, 10)), ((17, 10), (17.2, 9.8)), ((17.2, 9.8), (17.2, 10.4)), ((17.2, 10.4), (20, 13.2)), ((20, 13.2), (20, 15)),
                 ((17.2, 9.8), (17.4, 10)), ((17.4, 10), (21, 10))):
        out.append(seg(a, b, 6, w=0.5))
    # BESIDE: a via 0.0625 mm beside a track, joined by a detour that ends in a 0.088 mm piece
    out.append(pad_fp('J14', 25, 3, 7, 'BESIDE'))
    out.append(pad_fp('J15', 25, 12, 7, 'BESIDE'))
    out.append(pad_fp('J16', 28, 7, 7, 'BESIDE', layer='B.Cu'))
    for a, b in (((25, 3), (25, 7.2375)), ((25, 7.2375), (25, 12)), ((25, 7.2375), (24.9375, 7.175)), ((24.9375, 7.175), (24.9375, 7))):
        out.append(seg(a, b, 7))
    out.append('  (via (at 24.9375 7) (size 0.5) (drill 0.25) (layers "F.Cu" "B.Cu") (net 7) (uuid "44444444-0000-0000-0000-000000000003"))\n')
    out.append(seg((24.9375, 7), (28, 7), 7, layer='B.Cu'))
    # INSIDE: a track that comes to its via's middle by a 0.071 mm piece, all in the via's disc
    out.append(pad_fp('J17', 27, 15, 8, 'INSIDE'))
    out.append(pad_fp('J18', 22, 17, 8, 'INSIDE', layer='B.Cu'))
    out.append(pad_fp('J19', 24, 15.9, 8, 'INSIDE'))
    for a, b in (((24, 15.9), (27, 15.9)), ((27, 15), (27, 16.8)), ((27, 16.8), (27.05, 16.85)), ((27.05, 16.85), (27.05, 17))):
        out.append(seg(a, b, 8))
    out.append('  (via (at 27.05 17) (size 0.5) (drill 0.25) (layers "F.Cu" "B.Cu") (net 8) (uuid "44444444-0000-0000-0000-000000000004"))\n')
    out.append(seg((27.05, 17), (22, 17), 8, layer='B.Cu'))
    # MIDWAY: a 0.05 mm jog between two 45-degree runs, in a passage neither's line goes through whole
    out.append(pad_fp('J20', 5, 28, 9, 'MIDWAY'))
    out.append(pad_fp('J21', 6.15, 22, 9, 'MIDWAY'))
    its = (5, 28), (5, 25.1), (5.1, 25), (5.1, 24.95), (6.15, 23.9), (6.15, 22)
    for a, b in zip(its, its[1:]):
        out.append(seg(a, b, 9))
    n = (0.1 + GAP + 0.01) / math.sqrt(2)
    out.append(pad_fp('W1', round(5.05 - n - 0.5, 4), round(25.025 - n - 0.5, 4), 11, 'W1'))
    out.append(pad_fp('W2', round(5.15 + n + 0.5, 4), round(24.925 + n + 0.5, 4), 12, 'W2'))
    # NECK: a 0.425 mm neck with a 0.071 mm jog to a 0.5 mm track, which fits on neither's line
    out.append(pad_fp('J22', 12.5, 28.2, 10, 'NECK'))
    out.append(pad_fp('J23', 10, 22.4, 10, 'NECK'))
    its = (12.5, 28.2), (13.4, 28.2), (14, 27.6), (14, 27), (14, 24.6), (14.05, 24.55), (14.05, 24.15), (12.3, 22.4), (10, 22.4)
    for (a, b), w in zip(zip(its, its[1:]), (0.5, 0.5, 0.5, 0.425, 0.425, 0.5, 0.5, 0.5)):
        out.append(seg(a, b, 10, w=w))
    out.append(pad_fp('W3', round(14.265 + GAP + 0.5, 4), 27.4, 13, 'W3'))
    out.append(pad_fp('W4', round(13.78 - GAP - 0.5, 4), 24.95, 14, 'W4'))
    # LOOSE: a track the board came with, its end drawn loose at 31 degrees, joined 0.58 mm before that end
    out.append(pad_fp('J24', 20, 23, 15, 'LOOSE'))
    out.append(pad_fp('J25', 22.5, 27, 15, 'LOOSE'))
    for a, b in DRAWN:
        out.append(seg(a, b, 15, w=0.25))
    out.append(seg((22.5, 23.3), (22.5, 27), 15))
    out.append('  (gr_rect (start 0 0) (end 30 30) (stroke (width 0.1) (type default)) '
               '(fill no) (layer "Edge.Cuts") (uuid "22222222-0000-0000-0000-000000000001"))\n)\n')
    return ''.join(out)


def tracks(path):
    text = open(path, encoding='utf-8').read()
    found = {}
    for m in re.finditer(r'\(segment\s+\(start ([-\d.]+) ([-\d.]+)\)\s+\(end ([-\d.]+) ([-\d.]+)\)'
                         r'\s+\(width ([\d.]+)\)\s+\(layer "([^"]+)"\)\s+\(net (\d+)', text, re.S):
        a = (round(float(m.group(1)), 6), round(float(m.group(2)), 6))
        b = (round(float(m.group(3)), 6), round(float(m.group(4)), 6))
        found.setdefault(int(m.group(7)), set()).add((m.group(6), frozenset((a, b))))
        widths[(int(m.group(7)), frozenset((a, b)))] = float(m.group(5))
    return found


widths = {}
DRAWN = ((20, 23), (22, 23)), ((22, 23), (23, 23.6))
GAP = 0.2       # the clearance of the project


def as_set(*pairs, layer='F.Cu'):
    return {(layer, frozenset(p)) for p in pairs}


def main():
    td = tempfile.mkdtemp(prefix='krt_geom_')
    try:
        src = os.path.join(td, 'in.kicad_pcb')
        open(src, 'w', encoding='utf-8').write(board_text())
        shutil.copy(os.path.join(TESTS, 'fixtures', 'sense_branch', 'sense_star.kicad_pro'),
                    os.path.join(td, 'in.kicad_pro'))
        pro = json.load(open(os.path.join(td, 'in.kicad_pro'), encoding='utf-8'))
        pro['board']['design_settings']['rules']['min_track_width'] = 0.2
        json.dump(pro, open(os.path.join(td, 'in.kicad_pro'), 'w', encoding='utf-8'))
        start = os.path.join(td, 'start.kicad_pcb')
        open(start, 'w', encoding='utf-8').write(''.join(
            ln for ln in board_text().splitlines(True)
            if not ln.lstrip().startswith(('(segment', '(via')) or '(net 15) (uuid' in ln and '(width 0.25)' in ln))
        human, out = os.path.join(td, 'human.kicad_pcb'), os.path.join(td, 'out.kicad_pcb')

        def ran(to, given):
            r = subprocess.run(PY + [os.path.join('py_router', 'final_geometry.py'), src, to, '--given', given],
                               capture_output=True, text=True, cwd=REPO)
            run_utils.evidence(to)
            check('it ran', r.returncode == 0, r.stdout[-600:] + r.stderr[-600:])
        ran(human, src)
        print('(f) the same copper on the board as the human drew it')
        check('ships as it was drawn', tracks(human) == tracks(src), f'{sorted(tracks(human).items())}')
        ran(out, start)
        got = tracks(out)

        print('(a) a 0.05 mm grid staircase from (5,5) to (6,6)')
        check('ships as the one 45-degree track it approximates',
              got.get(1) == as_set(((3, 5), STAIR_START), (STAIR_START, STAIR_END),
                                   (STAIR_END, (10, 6))),
              f'{sorted((L, tuple(sorted(p))) for L, p in got.get(1, ()))}')

        print('(b) an F.Cu end 0.255 mm from a radius-0.25 via')
        check('lands on the via centre',
              got.get(2) == as_set(((3, 12), (8.255, 12)))
              | as_set(((8.255, 12), (12, 12)), layer='B.Cu'),
              f'{sorted((L, tuple(sorted(p))) for L, p in got.get(2, ()))}')

        print('(c) a 0.05 mm sliver collinear with its neighbours to 0.5 um')
        check('merges into one track', got.get(3) == as_set(((3, 16), (10, 16))),
              f'{sorted((L, tuple(sorted(p))) for L, p in got.get(3, ()))}')

        print('(d) a 0.05 mm width step between a 0.5 mm and a 0.25 mm track')
        step = sorted((widths[(4, p)], tuple(sorted(p))) for _L, p in got.get(4, ()))
        check('joins a neighbour: a 0.5 mm track from J7 meets a 0.25 mm one to J8 '
              'where the step was',
              len(step) == 2 and step[0][0] == 0.25 and step[1][0] == 0.5
              and step[0][1][1] == (10, 18.5) and step[1][1][0] == (3, 18.5)
              and step[0][1][0] == step[1][1][1] and step[0][1][0] in ((6, 18.5), (6.05, 18.5)),
              f'{step}')

        print('(g) a via nothing goes on from, with a stub in its disc')
        check('both go, and the leg to it', got.get(5) == as_set(((14, 3), (15, 3)), ((15, 3), (16, 4)), ((16, 4), (20, 4))), f'{got.get(5)}')
        check('...the via too', '(at 15.8 3.5)' not in open(out, encoding='utf-8').read())

        def legs(net):
            at = {}
            for L, p in got.get(net, ()):
                a, b = tuple(p)
                at.setdefault((L, a), []).append(b)
                at.setdefault((L, b), []).append(a)
            return at
        print('(h) a joint with a branch at 45 degrees to both others')
        check('no joint has such a branch', len(got.get(6, ())) >= 5 and all(
            joint_ok(p, its) for (_L, p), its in legs(6).items()), f'{got.get(6)}')
        print('(i) a via beside a track, joined by a piece of 0.088 mm')
        short = [p for L, p in got.get(7, ()) if math.dist(*p) < 0.1 and (24.9375, 7) not in p]
        check('no short piece but to the middle of the via', not short, f'{got.get(7)}')

        print('(j) a piece of 0.071 mm in the disc of a via, on the way to its middle')
        its = [p for L, p in got.get(8, ()) if L == 'F.Cu']
        check('the way still leads to the middle, the last piece alone is short', ('F.Cu', (27.05, 17)) in legs(8) and all(
            math.dist(*p) >= 0.1 - 1e-6 or (27.05, 17) in p for p in its), f'{its}')

        print('(k) a jog of 0.05 mm in a passage neither run it joins goes through')
        check('one run midway between the two', got.get(9) == as_set(
            ((5, 28), (5, 25.075)), ((5, 25.075), (6.15, 23.925)), ((6.15, 23.925), (6.15, 22))), f'{got.get(9)}')

        print('(l) a jog of 0.071 mm between a neck and a wider track that does not fit on its line')
        check('the neck goes on to the corner', got.get(10) == as_set(
            ((12.5, 28.2), (13.4, 28.2)), ((13.4, 28.2), (14, 27.6)), ((14, 27.6), (14, 27)), ((14, 27), (14, 24.1)),
            ((14, 24.1), (12.3, 22.4)), ((12.3, 22.4), (10, 22.4))), f'{got.get(10)}')
        check('...with its width', widths.get((10, frozenset(((14, 27), (14, 24.1))))) == 0.425 and
              widths.get((10, frozenset(((14, 24.1), (12.3, 22.4))))) == 0.5)

        print('(m) a track that lands on the body of a drawn one, short of its loose end')
        check('the drawn one stays', as_set(*DRAWN) <= got.get(15, set()), f'{got.get(15)}')
        check('...and goes on from its end', len(legs(15).get(('F.Cu', (23, 23.6)), ())) == 2 and
              ('F.Cu', (22.5, 23.3)) not in legs(15), f'{got.get(15)}')

        con = subprocess.run(PY + [os.path.join('py_router', 'check_connected.py'), out],
                             capture_output=True, text=True, cwd=REPO).stdout
        check('every net stays connected', 'ALL NETS FULLY CONNECTED' in con, con[-400:])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    if failures:
        print(f'FAIL: {len(failures)}: ' + '; '.join(failures))
        return 1
    print('ALL PASS')
    return 0


def test_final_track_geometry():
    assert main() == 0


if __name__ == '__main__':
    sys.exit(main())
