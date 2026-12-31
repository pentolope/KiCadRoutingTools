#!/usr/bin/env python3
"""The joint plan starts a net's route on the net's own copper. An escape drawn at the board's least track may end nearer a
pad than the run's wider track may stand: the piece that joins it is drawn no wider than it has room for (plan_together.draw_ends).
The stub here ends 0.2 mm (its half width and the clearance: 0.15 to its edge) from J1's pad; a 0.2 mm track there stood 0.126 mm off.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'py_router'))
import run_utils  # noqa: F401
from kicad_parser import parse_kicad_pcb
from routing_config import GridRouteConfig
import plan_together
from synth import RoutingBoard, write_board
from run_utils import run_step, tool

FAILED = []


def check(ok, what, got=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{'' if ok else f': {got}'}")
    if not ok:
        FAILED.append(what)


def gap(seg, pad):
    """from the edge of a track to the edge of a rectangular pad, in steps along the track"""
    out = 1e9
    for k in range(201):
        x, y = (a + (b - a) * k / 200 for a, b in ((seg.start_x, seg.end_x), (seg.start_y, seg.end_y)))
        dx = max(0.0, abs(x - pad.global_x) - pad.size_x / 2)
        dy = max(0.0, abs(y - pad.global_y) - pad.size_y / 2)
        out = min(out, (dx * dx + dy * dy) ** 0.5 - seg.width / 2)
    return out


def board(td):
    b = RoutingBoard(20, 20)
    b.pad('U1', 11.3625, 6.5, 'SIG', sx=0.825, sy=0.25)
    b.pad('R1', 10.15, 9.05, 'SIG', sx=0.95, sy=0.8)
    b.pad('J1', 11.65, 9.0, 'OTHER', sx=0.95, sy=0.9)
    b.pad('U2', 4, 4, 'FAR', sx=0.8, sy=0.8)
    b.pad('R2', 4, 7, 'FAR', sx=0.8, sy=0.8)
    for p, q in (((11.3625, 6.5), (10.925, 6.5)), ((10.925, 6.5), (10.925, 8.725)), ((10.925, 8.725), (10.95, 8.75))):
        b.seg(*p, *q, 'SIG', w=0.15)
    return write_board(b.text(), os.path.join(td, 'in.kicad_pcb'))


with tempfile.TemporaryDirectory() as td:
    src, dst, js = board(td), os.path.join(td, 'out.kicad_pcb'), os.path.join(td, 'o.json')
    run_step([tool('route.py'), src, dst, '--nets', 'SIG', 'FAR', '--track-width', '0.2', '--clearance', '0.15', '--grid-step', '0.05',
                  '--via-size', '0.5', '--via-drill', '0.25', '--json-out', js], outputs=(dst, js), findings_ok=True)
    pcb = parse_kicad_pcb(dst)
    with open(js, encoding='utf-8') as fh:
        said = json.load(fh)
    pad = pcb.footprints['J1'].pads[0]
    near = {round(gap(s, pad), 4): s.width for s in pcb.segments if s.net_id != pad.net_id}
    check(not said.get('failed_single') and not said.get('open_single'), 'the net is joined', said.get('failed_single'))
    check(min(near) >= 0.15 - 1e-3, "no track of it is nearer the pad than the clearance", min(near))

    pcb = parse_kicad_pcb(src)
    nid = next(i for i, n in pcb.nets.items() if n.name == 'SIG')
    from kicad_parser import Segment
    config = GridRouteConfig(track_width=0.2, clearance=0.15, via_size=0.5, via_drill=0.25, grid_step=0.05, layers=['F.Cu', 'B.Cu'])

    def drawn(*xy):
        s = Segment(start_x=xy[0], start_y=xy[1], end_x=xy[2], end_y=xy[3], width=0.2, layer='F.Cu', net_id=nid)
        plan_together.draw_ends(pcb, config, {nid: {'new_segments': [s], 'new_vias': []}})
        return s.width
    check(drawn(10.95, 8.75, 10.9, 8.75) == 0.15, 'a piece with no room at its width has the width of the track it meets')
    check(drawn(10.925, 6.5, 10.5, 6.5) == 0.2, 'one with room keeps its own')
    check(drawn(10.96, 9.0, 10.9, 9.0) == 0.2, 'one that meets no track of its net is not touched')

print('ALL PASS' if not FAILED else f'FAILED: {FAILED}')
sys.exit(bool(FAILED))
