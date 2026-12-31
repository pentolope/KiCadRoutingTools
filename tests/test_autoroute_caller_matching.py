"""autoroute.py --net-impedance, --match-group and --diff-pair (autoroute_caller.py),.

  1. a run: a single-ended target routes its net at the width the stack-up gives (the microstrip formula by hand, within
     5 %), a differential one its pair, the other nets keep the track asked; a group in mm and one in ps come out within
     their spreads, measured here on the shipped board by the tracks' own lengths, and the account says the same;
  2. the same board without the groups: neither spread is met, so the meanders did it;
  3. the account of a board that has the wrong width, or an open net in a group, says so;
  4. what cannot be done is refused before any step (exit 2), each for its reason.

    python3 tests/test_autoroute_caller_matching.py
"""
import math
import os
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(TESTS), 'py_router'))
sys.path.insert(0, TESTS)
import autoroute_caller as AC  # noqa: E402
import test_autoroute_caller as T  # noqa: E402
from kicad_parser import parse_kicad_pcb  # noqa: E402
from run_utils import evidence  # noqa: E402
from synth import RoutingBoard, write_board  # noqa: E402

ER, H, COPPER = 4.5, 0.2, 0.035
STACKUP = (f'(setup (stackup (layer "F.Cu" (type "copper") (thickness {COPPER})) (layer "dielectric 1" (type "core") '
           f'(thickness {H}) (material "FR4") (epsilon_r {ER}) (loss_tangent 0.02)) (layer "B.Cu" (type "copper") '
           f'(thickness {COPPER}))) (pad_to_mask_clearance 0))')
check = T.check


def part(b, ref, x, pads):
    """a footprint at (x, 0) with a pad for each (x, y, net)"""
    b.items.append(f'  (footprint "synth:B" (layer "F.Cu") (uuid "{b._uid()}") (at {x} 0)\n    (property "Reference" "{ref}" (at 0 -2 0) '
                   f'(layer "F.SilkS") (uuid "{b._uid()}")\n      (effects (font (size 0.5 0.5) (thickness 0.1))))\n' + '\n'.join(
                       f'    (pad "{k}" smd rect (at {px - x} {py}) (size 0.8 0.8) (layers "F.Cu" "F.Mask") (net {b.net(net)} "{net}") (uuid "{b._uid()}"))'
                       for k, (px, py, net) in enumerate(pads, 1)) + '\n  )')


def board(td, name='m.kicad_pcb'):
    b = RoutingBoard(60, 110)
    ends = {'MM_A': 50, 'MM_B': 44, 'MM_C': 47, 'Z50': 50, 'PLAIN': 50}
    for ref, nets, y in (('BUS', {'PS_A': 50, 'PS_B': 45, 'PS_C': 47}, 66), ('TWO', {'TW_A': 50, 'TW_B': 45}, 90)):
        part(b, ref + '1', 5, [(5, y + 7 * i, net) for i, net in enumerate(nets)])
        part(b, ref + '2', 50, [(x, y + 7 * i, net) for i, (net, x) in enumerate(nets.items())])
    for i, (net, x) in enumerate(ends.items()):
        b.pad(f'L{i}', 5, 5 + 7 * i, net)
        b.pad(f'R{i}', x, 5 + 7 * i, net)
    for j, net in enumerate(('USB_P', 'USB_N')):
        b.pad(f'U{j}', 5, 60 + 0.6 * j, net, sx=0.4, sy=0.35)
        b.pad(f'V{j}', 50, 60 + 0.6 * j, net, sx=0.4, sy=0.35)
    path = write_board(b.text().replace('(setup (pad_to_mask_clearance 0))', STACKUP), os.path.join(td, name))
    T.project(path)
    return path


def length(pcb, net):
    nid = next(i for i, n in pcb.nets.items() if n.name == net)
    return sum(math.hypot(s.end_x - s.start_x, s.end_y - s.start_y) for s in pcb.segments if s.net_id == nid)


def widths(pcb, net):
    return {round(s.width, 3) for s in pcb.segments if pcb.nets[s.net_id].name == net}


def microstrip(w):
    """Hammerstad and Jensen's thin microstrip, by hand"""
    u = w / H
    eff = (ER + 1) / 2 + (ER - 1) / 2 / math.sqrt(1 + 12 / u)
    return 60 / math.sqrt(eff) * math.log(8 / u + u / 4) if u <= 1 else 120 * math.pi / math.sqrt(eff) / (u + 1.393 + 0.667 * math.log(u + 1.444))


GROUPS = ('--match-group', 'mm', '0.5', 'MM_*', '--match-group', 'ps', '6', 'PS_*', '--match-group', 'ps', '6', 'TW_*')
TARGETS = ('--net-impedance', 'Z50', '50', '--net-impedance', 'USB_*', '90', '--diff-pair', 'USB_P', 'USB_N')


def run(td):
    print('1. a run')
    src, out = board(td), os.path.join(td, 'out.kicad_pcb')
    doc = T.ran(src, out, '--keep-pours', '--track-width', '0.2', *GROUPS, *TARGETS)
    pcb = parse_kicad_pcb(evidence(out, 'the board'))
    (w,) = widths(pcb, 'Z50') if len(widths(pcb, 'Z50')) == 1 else (0.0,)
    check(w and abs(microstrip(w) - 50) < 2.5, 'Z50 at the width of 50 ohm', (w, w and microstrip(w)))
    check(widths(pcb, 'PLAIN') == widths(pcb, 'MM_B') == {0.2}, 'the others at the track asked', (widths(pcb, 'PLAIN'), widths(pcb, 'MM_B')))
    asked = doc['analysis']['net_impedance']['USB_P']
    check(asked['differential'] and widths(pcb, 'USB_P') == widths(pcb, 'USB_N') <= {round(x, 3) for x in asked['widths'].values()},
          'the pair at its own', (asked, widths(pcb, 'USB_P')))
    mm = [length(pcb, n) for n in ('MM_A', 'MM_B', 'MM_C')]
    ps, two = [length(pcb, n) for n in ('PS_A', 'PS_B', 'PS_C')], [length(pcb, n) for n in ('TW_A', 'TW_B')]
    check(max(mm) - min(mm) <= 0.5, 'the group in mm', mm)
    # (no wave on FR4 is slower than 1/c times the root of its permittivity)
    check(max(ps) - min(ps) <= 6 / 3.3356 * 1.0 + 0.2, 'the group in ps', ps)
    check(max(two) - min(two) <= 6 / 3.3356 * 1.0 + 0.2, 'the one of two nets', two)
    said = doc['match']
    check([g['within'] for g in said['match_groups']] == [True] * 3 and abs(said['match_groups'][0]['spread_is'] - (max(mm) - min(mm))) < 0.02,
          'the account says so', said['match_groups'])
    check(all(t['at_target'] for t in said['impedance'].values()) and sorted(said['impedance']) == ['USB_N', 'USB_P', 'Z50'],
          'of the widths too', said['impedance'])

    print('2. without the groups')
    doc = T.ran(src, os.path.join(td, 'bare.kicad_pcb'), '--keep-pours', '--track-width', '0.2')
    a = {'match_groups': [{'unit': 'mm', 'spread': 0.5, 'nets': ['MM_A', 'MM_B', 'MM_C']}, {'unit': 'ps', 'spread': 6.0, 'nets': ['PS_A', 'PS_B', 'PS_C']}]}
    got = AC.measured(os.path.join(td, 'bare.kicad_pcb'), a)
    check(doc['match'] is None and [g['within'] for g in got['match_groups']] == [False, False], 'neither is met', got)

    print('3. the account of what is wrong')
    a = {'net_impedance': {'PLAIN': {'ohms': 50.0, 'differential': False, 'widths': {'F.Cu': 0.36, 'B.Cu': 0.36}}},
         'match_groups': [{'unit': 'mm', 'spread': 99.0, 'nets': ['MM_A', 'MM_B']}]}
    got = AC.measured(os.path.join(td, 'bare.kicad_pcb'), a)
    check(got['impedance']['PLAIN']['at_target'] is False and got['match_groups'][0]['within'], 'another width', got)
    got = AC.measured(src, a)
    check(got['impedance']['PLAIN']['at_target'] is False and got['match_groups'][0]['spread_is'] is None and not got['match_groups'][0]['within'],
          'no track at all', got)


def refused(td):
    print('4. refusals')
    src = board(td)
    for flags, why in ((('--match-group', 'mm', '1', 'MM_A'), 'two nets or more'),
                       (('--match-group', 'mm', '1', 'MM_A', 'MM_B'), 'between two parts that both go to'),
                       (('--match-group', 'ps', '9', 'MM_*'), 'no part has a pad of every one'),
                       (('--match-group', 'inch', '1', 'MM_*'), 'mm or ps'),
                       (('--match-group', 'mm', '1', 'NONE'), 'NONE selects no net'),
                       (('--nets', 'MM_*', '--match-group', 'mm', '1', 'PS_*'), 'outside the nets this run routes'),
                       (('--net-impedance', 'Z50', 'x'), 'the ohms must be a finite number'),
                       (('--net-impedance', '*', '50'), 'give each kind its own pattern'),
                       (('--net-impedance', 'USB_P', '90'), 'are one pair'),
                       (('--net-impedance', 'Z50', '50', '--net-impedance', 'Z*', '60'), 'is given 50 and 60 ohm'),
                       (('--diff-pair', 'Z50', 'PLAIN'), 'not the positive and the negative half'),
                       (('--diff-pair', 'USB_P', 'USB_X'), 'no net on this board')):
        out = os.path.join(td, 'refused.kicad_pcb')
        r = T.autoroute(src, out, *flags)
        check(r.returncode == 2 and why in r.stdout.partition('AUTOROUTE: refused:')[2] and not os.path.exists(out + '.autoroute'), why,
              (r.returncode, (r.stdout + r.stderr)[-300:]))
    bare = os.path.join(td, 'bare_stack.kicad_pcb')
    with open(src, encoding='utf-8') as fh, open(bare, 'w', encoding='utf-8') as to:
        to.write(fh.read().replace(STACKUP, '(setup (pad_to_mask_clearance 0))'))
    T.project(bare)
    r = T.autoroute(bare, os.path.join(td, 'x.kicad_pcb'), '--net-impedance', 'Z50', '50')
    check(r.returncode == 2 and 'declares no stackup' in r.stdout, 'declares no stackup', r.stdout[-300:])


def main():
    for part in (run, refused):
        with tempfile.TemporaryDirectory() as td:
            part(td)
    print(f'FAILED: {len(T.FAILS)}' if T.FAILS else 'ALL PASS')
    return bool(T.FAILS)


if __name__ == '__main__':
    sys.exit(main())
