#!/usr/bin/env python3
"""The plan of all nets keeps from the other copper what the planned nets have to, not what another net of the call has to.

A clearance rule of a few nets raises every obstacle of the call (#1491). The plan leaves such nets out (plan_together._kept_apart), and read
the raised map all the same: a signal whose pin stands beside a ground pin had no way in it, and was left to the search after every other route.
Measured on a board of 81 nets with six such groups: 47 of 65 nets in the plan, 9 of them without a way, one open at the end; 65 of 65 since.

The board: two rows of pins at 0.65 mm, signals with ground between them, and two nets a rule holds 0.6 mm off everything.

  1. each signal is in the plan, none without a way;
  2. nothing is open and the board passes with its rule;
  3. beside the copper of the two nets the rule holds as before, pair by pair: a signal that would fit between two of their pads at its own
     0.15 mm goes round them, and where there is no way round it has none in the plan and no copper on the board;
  4. a run whose nets no rule tells apart keeps its settings as they are.

    python3 tests/test_plan_at_own_rules.py
"""
import os
import re
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))
sys.path.insert(0, TESTS)
from synth import RoutingBoard, write_board  # noqa: E402

FAILS = []
SIGNALS = [f'S{i}' for i in range(4)]


def check(ok, what):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}")
    if not ok:
        FAILS.append(what)


def board(folder):
    b = RoutingBoard(30, 24)
    for i, n in enumerate(SIGNALS):
        for side, x in (('L', 6), ('R', 24)):
            b.pad(f'{side}{2 * i}', x, 5 + 1.3 * i, n, sx=1.4, sy=0.4)
            b.pad(f'{side}{2 * i + 1}', x, 5.65 + 1.3 * i, 'GND', sx=1.4, sy=0.4)
    for i, n in enumerate(('HV1', 'HV2')):
        b.pad(f'H{i}', 6, 15 + 4 * i, n)
        b.pad(f'K{i}', 24, 15 + 4 * i, n)
    path = write_board(b.text(), os.path.join(folder, 'in.kicad_pcb'))
    with open(os.path.join(folder, 'in.kicad_dru'), 'w', encoding='utf-8') as fh:
        fh.write('(version 1)\n(rule "apart" (constraint clearance (min 0.6mm))\n'
                 ' (condition "A.NetName == \'HV1\' || A.NetName == \'HV2\'"))\n')
    return path


def gate(folder, shut):
    """two signals, the straight way of the first between two pads of HV1, 0.5 mm apart, in a row of them with a way round its end, or none (SHUT)"""
    os.makedirs(folder)
    b = RoutingBoard(30, 24)
    for n, y in (('T1', 8.75), ('T2', 3)):
        b.pad(f'{n}a', 4, y, n)
        b.pad(f'{n}b', 26 if n == 'T1' else 12, y, n)
    for i in range(16 if shut else 7):
        b.pad(f'H{i}', 15, 0.5 + 1.5 * i if shut else 5 + 1.5 * i, 'HV1')
    b.pad('K', 22, 20, 'HV1')
    b.pad('G', 22, 3, 'GND')
    path = write_board(b.text(), os.path.join(folder, 'in.kicad_pcb'))
    with open(os.path.join(folder, 'in.kicad_dru'), 'w', encoding='utf-8') as fh:
        fh.write('(version 1)\n(rule "apart" (constraint clearance (min 0.6mm)) (condition "A.NetName == \'HV1\'"))\n')
    return path


def route(path, nets, *more):
    out = path.replace('in.kicad_pcb', 'out.kicad_pcb')
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'py_router', 'route.py'), path, out, '--nets', *nets,
                        '--track-width', '0.15', '--clearance', '0.15', '--via-size', '0.5', '--via-drill', '0.3', *more],
                       capture_output=True, text=True, cwd=ROOT)
    check(r.returncode == 0, f'route.py ends ({r.returncode})')
    said = re.search(r'^Plan: .*$', r.stdout, re.M)
    return out, said.group(0) if said else 'no plan'


def clean(path):
    d = subprocess.run([sys.executable, os.path.join(ROOT, 'py_router', 'check_drc.py'), path], capture_output=True, text=True, cwd=ROOT)
    return 'NO DRC VIOLATIONS' in d.stdout


def near(path, name, other):
    """(how many tracks the net NAME has, mm from them to the pads of OTHER)"""
    from kicad_parser import parse_kicad_pcb
    from shapely import LineString, box
    pcb = parse_kicad_pcb(path)
    ids = {n.name: i for i, n in pcb.nets.items()}
    its = [LineString([(s.start_x, s.start_y), (s.end_x, s.end_y)]).buffer(s.width / 2) for s in pcb.segments if s.net_id == ids[name]]
    pads = [box(p.global_x - p.size_x / 2, p.global_y - p.size_y / 2, p.global_x + p.size_x / 2, p.global_y + p.size_y / 2)
            for p in pcb.pads_by_net[ids[other]]]
    return len(its), min((a.distance(b) for a in its for b in pads), default=None)


def main():
    folder = tempfile.mkdtemp(prefix='krt_own_rules_')
    path = board(folder)
    out, said = route(path, [*SIGNALS, 'HV1', 'HV2'])
    check(f'Plan: {len(SIGNALS)} of {len(SIGNALS)} net(s)' in said and 'no way' not in said, said[:160])
    from check_connected import run_connectivity_check
    check(not run_connectivity_check(out, [*SIGNALS, 'HV1', 'HV2'], quiet=True), 'every net is joined')
    check(clean(out), 'the board passes with its rule')

    for shut in (False, True):
        out, said = route(gate(os.path.join(folder, 'shut' if shut else 'open'), shut), ['T1', 'T2', 'HV1'], '--layers', 'F.Cu')
        n, mm = near(out, 'T1', 'HV1')
        check(clean(out), 'the board passes with its rule')
        if shut:
            check('no way' in said and 'T1' in said and not n, f'no way round: {said[:150]}; {n} track(s) of T1')
        else:
            check('Plan: 2 of 2' in said and n and mm >= 0.6 - 1e-3, f'a way round: {said[:60]}; T1 at {mm} mm from HV1')

    import kicad_dru
    import plan_together
    from kicad_parser import parse_kicad_pcb
    from routing_config import GridRouteConfig
    pcb = parse_kicad_pcb(path)
    ids = {n.name: i for i, n in pcb.nets.items()}
    cfg = GridRouteConfig(clearance=0.15)
    sc = kicad_dru.ScopedClearanceRules.for_board(pcb, path)
    for nets, same in ((SIGNALS, True), ([*SIGNALS, 'HV1'], False)):
        cfg.scoped_clearance = kicad_dru.ScopedClearanceInstall(sc, [ids[n] for n in nets], {})
        got = plan_together.at_own_rules(cfg, [ids[n] for n in SIGNALS])
        check((got is cfg) == same and not got.scoped_clearance.stamp(ids['GND'], 'smd', got),
              f"{'the same settings' if same else 'settings of their own'} for the signals of a call of {', '.join(nets)}")
    if FAILS:
        print(f'FAILED: {len(FAILS)}')
        return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
