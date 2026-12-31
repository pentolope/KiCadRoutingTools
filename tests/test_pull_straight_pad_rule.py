#!/usr/bin/env python3
"""The last steps that draw tracks anew (pull_straight, match_lengths) hold them to the board's clearance rules by kind of item, class
or net (#1491) and between tracks (#735), as the route step does: pull_straight.rules_of installs both. A track laid in a bow round a
pad keeps 0.5 mm from it under a rule for that pad; straight through the bow's foot it would stand 0.3 mm off.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'py_router'))
import run_utils  # noqa: F401
from kicad_parser import parse_kicad_pcb
import pull_straight
from synth import RoutingBoard, write_board

FAILED = []


def check(ok, what, got=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{'' if ok else f': {got}'}")
    if not ok:
        FAILED.append(what)


def held(td, name, condition):
    b = RoutingBoard(30, 20)
    b.pad('U1', 5, 10, 'SIG', sx=.6, sy=.6)
    b.pad('R1', 25, 10, 'SIG', sx=.6, sy=.6)
    b.pad('J1', 15, 10.8, 'OTHER', sx=1, sy=.8)
    path = [(5, 10), (13, 10), (13.5, 9.5), (16.5, 9.5), (17, 10), (25, 10)]
    for p, q in zip(path, path[1:]):
        b.seg(*p, *q, 'SIG', w=0.2)
    src = write_board(b.text(), os.path.join(td, f'{name}.kicad_pcb'))
    if condition:
        with open(os.path.join(td, f'{name}.kicad_dru'), 'w', encoding='utf-8') as fh:
            fh.write(f'(version 1)\n(rule "r"\n\t(constraint clearance (min 0.5mm))\n\t(condition "{condition}"))\n')
    pcb = parse_kicad_pcb(src)
    config = pull_straight.rules_of(pcb, src)
    from pcb_modification import track_clears_fn
    clears = track_clears_fn(pcb, config, config.clearance, config.net_clearances, config.board_edge_clearance)[0]
    nid = next(i for i, n in pcb.nets.items() if n.name == 'SIG')
    gone, new, _said = pull_straight.pull(pcb, src)
    return clears(13, 10, 17, 10, 'F.Cu', nid, 0.2), min([s.end_y for s in new] + [s.end_y for s in pcb.segments if s not in gone])


with tempfile.TemporaryDirectory() as td:
    ok, y = held(td, 'none', '')
    check(ok and y == 10, 'without a rule the bow is drawn straight', (ok, y))
    ok, y = held(td, 'pads', "A.Type == 'Pad' && B.Type != 'Pad' && A.NetName == 'OTHER'")
    check(not ok and y == 9.5, "under a rule for the pad it stays", (ok, y))

print('ALL PASS' if not FAILED else f'FAILED: {FAILED}')
sys.exit(bool(FAILED))
