#!/usr/bin/env python3
"""A `.kicad_dru` clearance rule for PADS (#1491) binds the pads of the nets the joint plan routes together as it binds any other's
(plan_together._pad_rules). S0 runs between a pad of S1 and one of S2, all three planned; the gap has room for a 0.2 mm track at the
run's 0.1 mm and not at the rule's 0.3 mm, so S0 goes round. The plan went through, 0.25 mm from both.
"""
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'py_router'))
from kicad_parser import parse_kicad_pcb
from run_utils import run_step, tool
from synth import RoutingBoard, write_board

FAILED = []


def check(ok, what, got=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{'' if ok else f': {got}'}")
    if not ok:
        FAILED.append(what)


def gap(pad, s):
    out = 1e9
    for k in range(401):
        x, y = s.start_x + (s.end_x - s.start_x) * k / 400, s.start_y + (s.end_y - s.start_y) * k / 400
        out = min(out, math.hypot(max(0.0, abs(x - pad.global_x) - pad.size_x / 2), max(0.0, abs(y - pad.global_y) - pad.size_y / 2)))
    return out - s.width / 2


def nearest(td, name, rule):
    b = RoutingBoard(30, 30)
    b.pad('U0', 5, 10, 'S0', sx=.5, sy=.5)
    b.pad('R0', 25, 10, 'S0', sx=.5, sy=.5)
    for ref, net, y, far in (('1', 'S1', 9.25, 4), ('2', 'S2', 10.75, 16)):
        b.pad(f'A{ref}', 15, y, net, sx=1, sy=.8)
        b.pad(f'B{ref}', 15, far, net, sx=1, sy=.8)
    src, dst = write_board(b.text(), os.path.join(td, f'{name}.kicad_pcb')), os.path.join(td, f'{name}_out.kicad_pcb')
    if rule:
        with open(os.path.join(td, f'{name}.kicad_dru'), 'w', encoding='utf-8') as fh:
            fh.write('(version 1)\n(rule "pads"\n\t(constraint clearance (min 0.3mm))\n\t(condition "' + rule + '"))\n')
    _rc, said = run_step([tool('route.py'), src, dst, '--nets', 'S*', '--track-width', '0.2', '--clearance', '0.1', '--grid-step', '0.05'],
                         outputs=(dst,))
    pcb = parse_kicad_pcb(dst)
    check('3 of 3 net(s) routed by a plan' in said, f'{name}: all three are planned')
    return min(gap(p, s) for p in (pcb.footprints['A1'].pads[0], pcb.footprints['A2'].pads[0]) for s in pcb.segments if s.net_id != p.net_id)


with tempfile.TemporaryDirectory() as td:
    near = nearest(td, 'none', '')
    check(near < 0.3 - 1e-3, 'without a rule the net runs through the gap', near)
    near = nearest(td, 'pads', "A.Type == 'Pad' && B.Type != 'Pad' && (A.NetName == 'S1' || A.NetName == 'S2')")
    check(near >= 0.3 - 1e-3, 'under it no track is nearer a pad than the rule asks', near)
    near = nearest(td, 'other', "A.Type == 'Pad' && B.Type != 'Pad' && A.NetName == 'ELSE'")
    check(near < 0.3 - 1e-3, "a rule for another net's pads keeps nothing off these", near)

print('ALL PASS' if not FAILED else f'FAILED: {FAILED}')
sys.exit(bool(FAILED))
