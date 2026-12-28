#!/usr/bin/env python3
"""autoroute.py --retry-unescaped: an escape with no room for a via at its end shuts in the net it was drawn for, and no pass takes
one up. Where nets stay open after every route pass, the route step runs once more without the fan-outs' escapes.

  1. the rung is there only when asked for, with a part to fan out, and is the last;
  2. it starts on the board of the route step less what the fan-outs laid, but the pairs' and the board's own copper, on the fine grid;
  3. its board ships only where it is the better one, and it is not run where every net is closed or no escape was laid.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'py_router'))
import run_utils  # noqa: F401
import autoroute as AP
import autoroute_caller as AC
from kicad_parser import parse_kicad_pcb
from synth import RoutingBoard, write_board
from test_autoroute import GroupChain

FAILED = []


def check(ok, what, got=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{'' if ok else f': {got}'}")
    if not ok:
        FAILED.append(what)


class Chain(GroupChain):
    """a scripted chain that takes copper up for real and records what a call read"""

    def __init__(self, cur, work, opens):
        super().__init__([10] * 9, {})
        self.cur, self.work, self.opens, self.n, self.grids = cur, work, list(opens), 0, []

    def grade(self, board):
        n = self.opens[len(self.calls) - 1]
        return {'open': n, 'drc': 0, 'open_nets': ['A'] * bool(n)}

    def run(self, kind, args, tag, **kw):
        self.grids.append(args[args.index('--grid-step') + 1])
        return super().run(kind, args, tag, **kw)

    def no_way(self, *_a):
        return {}


def analysis(**more):
    return dict(dict(clearance=0.1, track=0.1, via=0.45, drill=0.2, grid=0.1, power_nets=[], congested=False, globs={},
                     parts=['U1'], pair_nets=['D_P', 'D_N'], retry_unescaped=True), **more)


print('1. the rung')
check([r['name'] for r in AP.route_rungs(analysis())] == ['floor', AC.UNESCAPED], 'asked for, it is the last')
check(len(AP.route_rungs(analysis(parts=[]))) == 1 and len(AP.route_rungs(analysis(retry_unescaped=False))) == 1,
      'not without a part to fan out, nor unasked')

with tempfile.TemporaryDirectory() as td:
    b = RoutingBoard(20, 20)
    for i, net in enumerate(('A', 'B', 'D_P', 'D_N')):
        b.pad(f'U{i}', 5, 4 + 3 * i, net)
        b.pad(f'R{i}', 15, 4 + 3 * i, net)
    b.seg(5, 4, 6, 4, 'A')
    before = write_board(b.text(), os.path.join(td, 'before.kicad_pcb'))
    for i, net in enumerate(('A', 'B', 'D_P', 'D_N')):
        b.seg(5, 4 + 3 * i, 5, 5 + 3 * i, net)
    b.via(5, 8, 'B')
    fanned = write_board(b.text(), os.path.join(td, 'fanned.kicad_pcb'))

    def passes(opens, a=None, unfanned=before):
        ch = Chain(fanned, td, opens)
        _, best, g = AP.route_passes(ch, a or analysis(), ['F.Cu', 'B.Cu'], ['1', '1.5'], unfanned=unfanned)
        return ch, best, g

    print('2. what it starts on')
    ch, best, g = passes([3, 3, 1, 1])
    check([c[0] for c in ch.calls] == ['route', 'route_p2', 'route_unescaped', 'route_unescaped_p2'], 'it runs after the passes at the sizes',
          [c[0] for c in ch.calls])
    pcb = parse_kicad_pcb(ch.calls[2][2])
    left = sorted((pcb.nets[s.net_id].name, s.end_x) for s in pcb.segments)
    check(left == [('A', 6.0), ('D_N', 5.0), ('D_P', 5.0)] and not pcb.vias, "the escapes of A and B are gone, the pair's and A's own track are not", left)
    check(ch.grids == ['0.1', '0.1', '0.05', '0.05'], 'it routes on the fine grid', ch.grids)

    print('3. which board ships')
    check(best == 'out3' and g['open'] == 1, 'the better one, without the escapes', (best, g))
    check(passes([3, 3, 4, 4])[1] == 'out1', 'the first, where the other leaves more open')
    ch = passes([0])[0]
    check(len(ch.calls) == 1, 'a board with no open net is not routed again', ch.calls)
    ch = passes([3, 3], unfanned=fanned)[0]
    check(len(ch.calls) == 2 and ch.skipped.get('route_unescaped') == 'no fan-out laid an escape', 'nor one no fan-out laid an escape on', ch.skipped)

print('ALL PASS' if not FAILED else f'FAILED: {FAILED}')
sys.exit(bool(FAILED))
