#!/usr/bin/env python3
"""A net is finished through its locked vias, never around them.

A decoupling capacitor's locked via, reached by a locked F.Cu stub from the
pad, has nothing yet on B.Cu. The Phase 3 tap to that island landed on the
stub with a new via 1 mm short of the locked one, so the locked via joined
F.Cu only: KiCad `via_dangling`, which no pass may clear (the via is locked).

Fixtures in tests/fixtures/locked_via_continuation/, 2-layer boards whose
locked vias sit at the end of locked F.Cu stubs, every pad on F.Cu, so the
shortest route joins each island on F.Cu and leaves its via dangling:
  locked_via -- VDD: C1.1 (stub + via), U1.1, U2.1, a multipoint net whose
                via island is a Phase 1 end; VCC: C2.1 (stub + via), U3.1, a
                two-pad net (get_net_endpoints);
  phase3     -- VDD: four pads, the via island reached only by a Phase 3 tap
                that arrives from the side away from the stub, on F.Cu;
  two_vias   -- VCC: C2.1 with two locked stubs, each ending in a locked via;
  in_pad     -- VCC: a locked via inside the C2.1 pad, no track;
  over_pad   -- VCC: GND on B.Cu sends the way from the via to U3.1 up to
                F.Cu, where the straight line leads over the pad the stub comes
                from and would join the island there;
  walled     -- VCC: the via boxed in on B.Cu by locked GND copper, so it
                cannot be joined: the router must report the net failed.

Oracle: kicad-cli DRC of route.py's output (via_dangling, unconnected items),
the geometry read back from the written file (the locked stub and via
unchanged, new copper ending inside each via's barrel on B.Cu), and for the
walled board the router's --json-out failure lists, which must name the net
KiCad flags. The input's own DRC must carry the dangling vias, or a fixture
tests nothing.

    python3 tests/test_locked_via_continuation.py
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from geometry_utils import point_to_segment_distance  # noqa: E402
from kicad_parser import parse_kicad_pcb  # noqa: E402
from kicad_oracle import find_kicad_cli  # noqa: E402
from run_utils import tool, evidence  # noqa: E402

FIXTURES = os.path.join(TESTS_DIR, 'fixtures', 'locked_via_continuation')
#: board -> (nets routed, {net: [(stub start, locked via), ...]}, joinable)
CASES = {
    'locked_via': (['VDD', 'VCC'],
                   {'VDD': [((5.0, 10.0), (5.0, 8.0))],
                    'VCC': [((5.0, 4.0), (5.0, 2.0))]}, True),
    'phase3': (['VDD'], {'VDD': [((27.0, 13.0), (27.0, 16.0))]}, True),
    'two_vias': (['VCC'], {'VCC': [((5.0, 8.0), (5.0, 5.0)),
                                   ((5.0, 8.0), (5.0, 11.0))]}, True),
    'in_pad': (['VCC'], {'VCC': [(None, (5.0, 8.0))]}, True),
    'over_pad': (['VCC'], {'VCC': [((5.0, 8.0), (5.0, 5.0))]}, True),
    'walled': (['VCC'], {'VCC': [((5.0, 8.0), (5.0, 4.0))]}, False),
}
FAILS = []


def check(name, cond, detail=''):
    if not cond:
        FAILS.append(name)
    print(('  PASS ' if cond else '  FAIL ') + name + (f'  {detail}' if detail else ''))


def drc(cli, board, report):
    subprocess.run([cli, 'pcb', 'drc', '--format', 'json', '--severity-all',
                    '-o', report, board], capture_output=True, text=True)
    with open(evidence(report, 'kicad-cli DRC report'), encoding='utf-8') as f:
        rep = json.load(f)
    dangling = sorted(i['description'] for v in rep['violations']
                      if v['type'] == 'via_dangling' for i in v['items'])
    return dangling, len(rep.get('unconnected_items') or ())


def failed_nets(summary):
    return (set(summary.get('failed_single') or ())
            | set(summary.get('open_single') or ())
            | {d['net_name'] for d in summary.get('failed_multipoint') or ()})


def run_case(cli, work, name, nets, held, joinable):
    print(f'{name}:')
    src = os.path.join(work, f'{name}.kicad_pcb')
    shutil.copy(os.path.join(FIXTURES, f'{name}.kicad_pcb'), src)
    shutil.copy(os.path.join(FIXTURES, f'{name}.kicad_pro'),
                os.path.join(work, f'{name}.kicad_pro'))
    expected = sorted(f'Via [{net}] on F.Cu - B.Cu'
                      for net, vias in held.items() for _ in vias)
    dangling, _ = drc(cli, src, os.path.join(work, f'{name}_in.json'))
    check(f'{name}: the input carries every locked via dangling',
          dangling == expected, f'{dangling}')

    out = os.path.join(work, f'{name}_routed.kicad_pcb')
    summary_path = os.path.join(work, f'{name}_summary.json')
    r = subprocess.run([sys.executable, tool('route.py'), src, out,
                        '--nets', *nets, '--json-out', summary_path],
                       cwd=ROOT, capture_output=True, text=True)
    check(f'{name}: route.py exits 0', r.returncode == 0,
          f'exit {r.returncode}: {(r.stdout + r.stderr)[-1500:]}' if r.returncode else '')
    if r.returncode:
        return r.stdout
    dangling, unconnected = drc(cli, out, os.path.join(work, f'{name}_out.json'))
    with open(evidence(summary_path, 'route.py --json-out'), encoding='utf-8') as f:
        failed = failed_nets(json.load(f))
    if joinable:
        check(f'{name}: KiCad flags no via_dangling on the routed board',
              not dangling, f'{dangling}')
        check(f'{name}: KiCad reports no unconnected items', unconnected == 0,
              f'{unconnected}')
        check(f'{name}: the router reports every net routed', not failed,
              f'{sorted(failed)}')
    else:
        check(f'{name}: KiCad still flags the walled via', dangling == expected,
              f'{dangling}')
        check(f'{name}: the router reports the net KiCad flags as failed',
              failed == set(held), f'{sorted(failed)}')

    pcb = parse_kicad_pcb(out)
    names = {nid: n.name for nid, n in pcb.nets.items()}
    for net, vias in held.items():
        stubs = {frozenset(((s.start_x, s.start_y), (s.end_x, s.end_y)))
                 for s in pcb.segments
                 if names.get(s.net_id) == net and s.locked and s.layer == 'F.Cu'}
        locked = {(v.x, v.y) for v in pcb.vias
                  if names.get(v.net_id) == net and v.locked and v.size == 0.6}
        for start, at in vias:
            if start is not None:
                check(f'{name}: {net}: the locked stub to {at} is unchanged',
                      frozenset((start, at)) in stubs, f'{sorted(stubs, key=str)}')
            check(f'{name}: {net}: the locked via at {at} is unchanged',
                  at in locked, f'{sorted(locked)}')
            if not joinable:
                continue
            joins = [s for s in pcb.segments
                     if names.get(s.net_id) == net and not s.locked
                     and s.layer == 'B.Cu'
                     and min(math.hypot(x - at[0], y - at[1])
                             for x, y in ((s.start_x, s.start_y), (s.end_x, s.end_y)))
                     < 0.3]
            check(f'{name}: {net}: new copper ends in the barrel at {at} on B.Cu',
                  bool(joins))
            over = [s for s in pcb.segments if start is not None and name == 'over_pad' and not s.locked and s.layer == 'F.Cu'
                    and point_to_segment_distance(*start, s.start_x, s.start_y, s.end_x, s.end_y) < 0.5 + s.width / 2]
            check(f'{name}: {net}: and goes round the pad at {start}', not over, f'{[(s.start_x, s.start_y, s.end_x, s.end_y) for s in over]}')
    return r.stdout


def main():
    cli = find_kicad_cli(warn=False)
    if not cli:
        print('FAIL: kicad-cli is required: its DRC is the oracle')
        return 1
    work = tempfile.mkdtemp(prefix='locked_via_')
    try:
        logs = {name: run_case(cli, work, name, *spec)
                for name, spec in CASES.items()}
        check('phase3: the via island is the target of a Phase 3 tap',
              'Multi-point net Phase 3' in logs['phase3']
              and 'target=(27.00, 16.00)' in logs['phase3'])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print()
    if FAILS:
        print(f'{len(FAILS)} FAILURE(S): {", ".join(FAILS)}')
        return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
