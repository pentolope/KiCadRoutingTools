#!/usr/bin/env python3
"""autoroute and the nets a board's `.kicad_dru` keeps off a layer or forbids
a via.

1. A real run on a synthetic 2-layer board: a 2 x 24.5 mm wall on F.Cu
   stands between the pads of LIM and of FREE, with a 4.5 mm gap at the
   bottom. With no rules file LIM crosses under the wall on B.Cu, with two
   vias (the premise). With a rule keeping LIM's tracks off B.Cu and a rule
   forbidding its vias, read back from the routed copper: LIM has no via
   and no B.Cu track, and every net is connected; the route step reports
   the via rule honoured (LIM is left one layer, where no via ends).
2. The via rule alone, no track ban: LIM keeps both layers, so the route
   step reports the via rule NOT honoured; and with both rules on a board
   where LIM already carries a via, the route step reports it NOT honoured
   either, naming LIM.
3. `net_keepouts.restricted_nets` reads LIM's banned layer, its via ban and
   both rules; analyze() states LIM in `restricted_nets` with the pattern
   that keeps the fanouts off it, also when that pattern selects the net
   LI/ too (no pattern selects LIM alone).
4. The fanout steps, for an analysis naming a net banned from an outer
   layer, one banned from an inner layer only and one with no via: every
   qfn_fanout rung excludes the outer and the no-via net and keeps the
   inner one; every bga_fanout rung excludes all three.
"""
import json
import os
import re
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'py_router'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import autoroute as AP                                        # noqa: E402
from kicad_parser import parse_kicad_pcb                     # noqa: E402
from run_utils import check, evidence                        # noqa: E402
from synth import RoutingBoard, write_board                  # noqa: E402

RUN_ALL_TIMEOUT = 900
SCRIPT = os.path.join(ROOT, 'py_router', 'autoroute.py')
TRACK_BAN = ('(rule "lim_layers" (layer "B.Cu")\n\t(constraint disallow track)\n'
             "\t(condition \"A.NetName == 'LIM'\"))\n")
VIA_BAN = ('(rule "lim_vias"\n\t(constraint disallow via)\n'
           "\t(condition \"A.NetName == 'LIM'\"))\n")
FAILS = []


def expect(cond, what):
    print(('  ok   ' if cond else '  FAIL ') + what)
    if not cond:
        FAILS.append(what)


def board(tmp, *rules, via=False, sibling=False):
    b = RoutingBoard(40, 30)
    b.pad('A1', 5, 8, 'LIM')
    b.pad('A2', 35, 8, 'LIM')
    b.pad('B1', 5, 12, 'FREE')
    b.pad('B2', 35, 12, 'FREE')
    b.pad('W1', 20, 12.75, '', sx=2, sy=24.5)
    if via:
        b.via(10, 4, 'LIM')
    if sibling:
        b.pad('C1', 30, 27, 'LI/')
        b.pad('C2', 34, 27, 'LI/')
    path = write_board(b.text(), os.path.join(tmp, 'board.kicad_pcb'))
    default = {'name': 'Default', 'clearance': 0.15, 'track_width': 0.15,
               'via_diameter': 0.6, 'via_drill': 0.3, 'priority': 2147483647}
    with open(os.path.join(tmp, 'board.kicad_pro'), 'w') as fh:
        json.dump({'board': {'design_settings': {'rules': {'min_clearance': 0.15,
                                                          'min_track_width': 0.15}}},
                   'meta': {'filename': 'board.kicad_pro', 'version': 1},
                   'net_settings': {'classes': [default], 'meta': {'version': 3}}}, fh)
    if rules:
        with open(os.path.join(tmp, 'board.kicad_dru'), 'w') as fh:
            fh.write('(version 1)\n' + ''.join(rules))
    fab = os.path.join(tmp, 'fab.txt')
    with open(fab, 'w') as fh:
        fh.write('clearance = 0.15\ntrack_width = 0.15\nvia_diameter = 0.6\nvia_drill = 0.3\n')
    return path, fab


def route(tmp, *rules, via=False):
    src, fab = board(tmp, *rules, via=via)
    out = os.path.join(tmp, 'routed.kicad_pcb')
    r = check([sys.executable, '-X', 'utf8', SCRIPT, src, out, '--fab-overrides', fab],
              accept=True)
    m = re.search(r'^AUTOROUTE_SUMMARY: (\{.*\})$', r.stdout, re.M)
    logs = ''
    work = out + '.autoroute'
    for name in sorted(os.listdir(work)):
        if name.endswith('.log'):
            with open(os.path.join(work, name)) as fh:
                logs += fh.read()
    return parse_kicad_pcb(evidence(out, 'routed board')), json.loads(m.group(1)), logs


def copper(pcb, net):
    nid = next(i for i, n in pcb.nets.items() if n.name == net)
    return (sorted({s.layer for s in pcb.segments if s.net_id == nid}),
            sum(1 for v in pcb.vias if v.net_id == nid))


def rule_lines(logs, name):
    return sorted({l.strip() for l in logs.splitlines() if f"rule '{name}'" in l})


def test_real_run(tmp):
    print("a real run: LIM kept on F.Cu with no via")
    n = len(FAILS)
    os.makedirs(os.path.join(tmp, 'free'))
    pcb, _s, _l = route(os.path.join(tmp, 'free'))
    layers, vias = copper(pcb, 'LIM')
    expect(layers == ['B.Cu', 'F.Cu'] and vias >= 2,
           f"no rules file: LIM crosses under the wall on B.Cu ({layers}, {vias} vias)")
    os.makedirs(os.path.join(tmp, 'kept'))
    pcb, summary, logs = route(os.path.join(tmp, 'kept'), TRACK_BAN, VIA_BAN)
    layers, vias = copper(pcb, 'LIM')
    expect(layers == ['F.Cu'] and vias == 0,
           f"the rules: LIM routes on F.Cu alone with no via ({layers}, {vias} vias)")
    expect(summary.get('open') == 0, f"every net is connected ({summary.get('open')} open)")
    lines = rule_lines(logs, 'lim_vias')
    expect(lines and all('honoured as one-layer nets' in l for l in lines)
           and not any('NOT honoured' in l for l in lines),
           f"the route step honours the via rule: {lines}")
    assert len(FAILS) == n, FAILS[n:]


def test_via_rule_alone(tmp):
    print("the via rule alone: LIM keeps both layers")
    n = len(FAILS)
    pcb, _s, logs = route(tmp, VIA_BAN)
    lines = rule_lines(logs, 'lim_vias')
    expect(lines and all('NOT honoured' in l for l in lines),
           f"the route step does not claim the via rule: {lines}")
    os.makedirs(os.path.join(tmp, 'via'))
    _pcb, _s, logs = route(os.path.join(tmp, 'via'), TRACK_BAN, VIA_BAN, via=True)
    lines = rule_lines(logs, 'lim_vias')
    expect(lines and all("NOT honoured (disallow via: LIM already carry a via" in l
                         for l in lines),
           f"LIM already has a via: the route step does not claim the via rule: {lines}")
    assert len(FAILS) == n, FAILS[n:]


def test_restricted(tmp):
    print("restricted_nets and the analysis")
    n = len(FAILS)
    from net_keepouts import restricted_nets
    src, _fab = board(tmp, TRACK_BAN, VIA_BAN)
    got = restricted_nets(parse_kicad_pcb(src), src)
    expect(got == {'LIM': {'layers': ['B.Cu'], 'via': True,
                           'rules': ['lim_layers', 'lim_vias']}},
           f"LIM's banned layer, its via ban and both rules ({got})")
    want = {'LIM': {'layers': ['B.Cu'], 'via': True, 'pattern': 'LI[M/]'}}
    a = AP.analyze(src)
    expect(a.get('restricted_nets') == want,
           f"the analysis states LIM restricted ({a.get('restricted_nets')})")
    os.makedirs(os.path.join(tmp, 'sibling'))
    src, _fab = board(os.path.join(tmp, 'sibling'), TRACK_BAN, VIA_BAN, sibling=True)
    names = sorted(n.name for n in parse_kicad_pcb(src).nets.values() if n.name)
    a = AP.analyze(src)
    expect(not AP._selects_exactly('LI[M/]', 'LIM', names)
           and a.get('restricted_nets') == want,
           f"beside LI/, which LI[M/] selects too, LIM is still restricted "
           f"({a.get('restricted_nets')})")
    assert len(FAILS) == n, FAILS[n:]


class Recorder(AP.ChainEvents):
    """Chain.run recorded; every step succeeds and every grade is clean."""

    def __init__(self):
        self.cur = 'IN'
        self.runs = []
        self.steps = []
        self.last_iterations = 10

    def run(self, kind, args, tag, **kw):
        self.runs.append((kind, tag, list(args)))
        self.steps.append({'tag': tag, 'ok': True, 'log': tag + '.log'})
        return f'OUT{len(self.runs)}', ({'escaped': 4, 'failed': 1}
                                        if kind in ('bga', 'qfn') else {}), {}

    def accept(self, out):
        if out:
            self.cur = out

    def grade(self, board):
        return {'open': 0, 'drc': 0, 'open_nets': []}

    def drc_nets(self, board):
        return set()

    def check_drc(self, board):
        return {'violations': 0, 'items': []}


def test_fanout_exclusions(tmp):
    print("the fanout steps leave the restricted nets to the route steps")
    n = len(FAILS)
    a = dict(layers=['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'], clearance=0.15, track=0.15,
             via=0.5, drill=0.25, fine_via=0.45, fine_drill=0.2,
             planes=[('GND', 'In1.Cu')], plane_nets=['GND'], power_nets=['GND'],
             layer_costs=[1.0, -1.0, 1.0, 1.0], grid=0.05, congested=False, n_nets=10,
             pair_nets=[],
             globs={'GND': 'GN[D/]'},
             parts=[('U1', 'qfn', 0.5), ('U2', 'bga', 0.8)],
             restricted_nets={'OUTER': {'layers': ['B.Cu'], 'via': False,
                                        'pattern': 'OUTE[R/]'},
                              'INNER': {'layers': ['In1.Cu', 'In2.Cu'], 'via': False,
                                        'pattern': 'INNE[R/]'},
                              'NOVIA': {'layers': [], 'via': True, 'pattern': 'NOVI[A/]'}})
    ch = Recorder()
    orig = AP.Chain
    AP.Chain = lambda *args, **kw: ch
    try:
        AP.run_plan('IN', 'OUT', a, tmp)
    finally:
        AP.Chain = orig
    fans = [(kind, tag, args) for kind, tag, args in ch.runs if kind in ('qfn', 'bga')]
    expect({k for k, _t, _a in fans} == {'qfn', 'bga'}, f"both fanouts run ({fans and [t for _k, t, _a in fans]})")
    for kind, tag, args in fans:
        nets = args[args.index('--nets') + 1:]
        nets = nets[:next((i for i, x in enumerate(nets) if x.startswith('--')), len(nets))]
        want = ({'!GN[D/]', '!OUTE[R/]', '!NOVI[A/]'} if kind == 'qfn'
                else {'!GN[D/]', '!OUTE[R/]', '!NOVI[A/]', '!INNE[R/]'})
        expect({x for x in nets if x.startswith('!')} == want,
               f"{tag}: --nets excludes {sorted(want)} ({nets})")
    assert len(FAILS) == n, FAILS[n:]


def main():
    for t in (test_fanout_exclusions, test_restricted, test_via_rule_alone, test_real_run):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                t(tmp)
            except Exception:
                traceback.print_exc()
                FAILS.append(t.__name__)
    if FAILS:
        print(f"FAIL: {len(FAILS)} check(s)")
        return 1
    print("PASS: autoroute net layer limits")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
