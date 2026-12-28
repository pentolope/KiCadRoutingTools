#!/usr/bin/env python3
"""The joint plan and a pour of a net the run does not route (plan_together.cutters). SIG and AUX are routed, V5 is not and joins its two pads
by its pour on F.Cu alone. SIG has a pad within it, so no guard keeps tracks off. Straight across, SIG parts that pour and nothing in the run joins it again: the plan
leaves it to the search, which pays for the ground beside a pour's edge. With V5 among the run's nets its finalize joins the pour.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'py_router'))
import plan_together
from kicad_parser import Segment, parse_kicad_pcb
from routing_config import GridRouteConfig
from run_utils import run_step, tool
from synth import RoutingBoard, write_board

FAILED = []


def check(ok, what, got=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{'' if ok else f': {got}'}")
    if not ok:
        FAILED.append(what)


def zone(b, net, x0, y0, x1, y1):
    pts = ' '.join(f'(xy {x} {y})' for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    b.items.append(f'  (zone (net {b.net(net)}) (net_name "{net}") (layer "F.Cu") (uuid "{b._uid()}") (hatch edge 0.5) (connect_pads yes (clearance 0.2)) '
                   f'(min_thickness 0.2) (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) (polygon (pts {pts})))')


with tempfile.TemporaryDirectory() as td:
    b = RoutingBoard(30, 30)
    zone(b, 'V5', 5, 5, 20, 25)
    for ref, x, y, net in (('C1', 12, 8, 'V5'), ('C2', 12, 22, 'V5'), ('U0', 2.5, 15, 'SIG'), ('U1', 14, 15, 'SIG'), ('U2', 22.5, 15, 'SIG'), ('U3', 26, 6, 'AUX'), ('U4', 26, 24, 'AUX')):
        b.pad(ref, x, y, net)
    src = write_board(b.text(), os.path.join(td, 'in.kicad_pcb'))
    pcb = parse_kicad_pcb(src)
    ids = {n.name: i for i, n in pcb.nets.items()}
    config = GridRouteConfig(track_width=0.2, clearance=0.2, via_size=0.5, via_drill=0.25, layers=['F.Cu', 'B.Cu'])

    def cut(routes, run=()):
        """the names of the nets whose route [(layer, x1, y1, x2, y2)] parts the pour"""
        results = {ids[n]: {'new_segments': [Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2, width=0.2, layer=L, net_id=ids[n])
                                             for L, x1, y1, x2, y2 in its], 'new_vias': []} for n, its in routes.items()}
        return sorted(pcb.nets[i].name for i in plan_together.cutters(pcb, config, results, {ids[n] for n in run}))
    across, beside = ('F.Cu', 2.5, 15, 22.5, 15), ('F.Cu', 26, 6, 26, 24)
    check(cut({'SIG': [across], 'AUX': [beside]}) == ['SIG'], 'the route across parts it, the one beside does not')
    check(cut({'SIG': [('B.Cu', *across[1:])]}) == [], 'nor one beneath it')
    check(cut({'SIG': [across]}, run=['SIG', 'V5']) == [], "nor is a pour of the run's own looked at")
    check(cut({'SIG': [('F.Cu', 2.5, 15, 14, 15)]}) == [], 'half way across parts nothing')
    check(cut({'SIG': [('F.Cu', 2.5, 15, 14, 15)], 'AUX': [('F.Cu', 14, 15, 26, 15)]}) == ['AUX'], 'the second half does, once the first is laid')

    for name, nets, says in (('without', ['SIG', 'AUX'], True), ('with', ['SIG', 'AUX', 'V5'], False)):
        out = os.path.join(td, f'{name}.kicad_pcb')
        _rc, said = run_step([tool('route.py'), src, out, '--nets', *nets, '--track-width', '0.2', '--clearance', '0.2'], outputs=(out,))
        check(('1 route(s) left to the search, each parting a pour' in said and 'SIG (V5' in said) == says,
              f"{name} V5 among the nets the plan {'leaves SIG to the search and says why' if says else 'keeps its route'}")

print('ALL PASS' if not FAILED else f'FAILED: {FAILED}')
sys.exit(bool(FAILED))
