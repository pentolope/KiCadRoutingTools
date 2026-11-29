#!/usr/bin/env python3
"""A net is finished through its locked via, never around it.

Board 14 of the PCBA bench (STM32 SDIO logger) generates its routing source
with C7's +3V3 decoupling via LOCKED, reached by a locked F.Cu stub from the
pad, and nothing yet on B.Cu. The Phase 3 tap to that island landed on the
stub with a new via 1 mm short of the locked one, so the locked via joined
F.Cu only: KiCad `via_dangling`, which no pass may clear (the via is locked).

The fixture tests/fixtures/locked_via_continuation/locked_via.kicad_pcb holds
the same shape twice on a 2-layer board, each pad's locked via 2 mm off the
pad on a locked F.Cu stub, every other pad on F.Cu:
  VDD -- C1.1 (stub + via), U1.1, U2.1: a multipoint net (Phase 1 + Phase 3);
  VCC -- C2.1 (stub + via), U3.1: a two-pad net (get_net_endpoints).
The shortest route joins each island on F.Cu and leaves its via dangling.

Oracle: kicad-cli DRC of route.py's output -- no via_dangling and no
unconnected items -- plus the geometry read back from the written file: the
locked stub and via are unchanged, and new copper of the net ends inside the
via's barrel on B.Cu. The input's own DRC must carry the two via_dangling
rows, or the fixture tests nothing.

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

from kicad_parser import parse_kicad_pcb  # noqa: E402
from kicad_oracle import find_kicad_cli  # noqa: E402
from run_utils import tool, evidence  # noqa: E402

FIXTURE = os.path.join(TESTS_DIR, 'fixtures', 'locked_via_continuation',
                       'locked_via.kicad_pcb')
LOCKED = {'VDD': ((5.0, 10.0), (5.0, 8.0)), 'VCC': ((5.0, 4.0), (5.0, 2.0))}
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


def main():
    cli = find_kicad_cli(warn=False)
    if not cli:
        print('FAIL: kicad-cli is required: its DRC is the oracle')
        return 1
    work = tempfile.mkdtemp(prefix='locked_via_')
    try:
        src = os.path.join(work, 'locked_via.kicad_pcb')
        shutil.copy(FIXTURE, src)
        shutil.copy(FIXTURE[:-len('.kicad_pcb')] + '.kicad_pro',
                    os.path.join(work, 'locked_via.kicad_pro'))
        dangling, _ = drc(cli, src, os.path.join(work, 'in.json'))
        check('the input carries both locked vias dangling',
              dangling == ['Via [VCC] on F.Cu - B.Cu', 'Via [VDD] on F.Cu - B.Cu'],
              f'{dangling}')

        out = os.path.join(work, 'routed.kicad_pcb')
        r = subprocess.run([sys.executable, tool('route.py'), src, out,
                            '--nets', 'VDD', 'VCC'],
                           cwd=ROOT, capture_output=True, text=True)
        check('route.py exits 0', r.returncode == 0,
              f'exit {r.returncode}: {(r.stdout + r.stderr)[-1500:]}' if r.returncode else '')
        if r.returncode:
            return 1
        dangling, unconnected = drc(cli, out, os.path.join(work, 'out.json'))
        check('KiCad flags no via_dangling on the routed board', not dangling,
              f'{dangling}')
        check('KiCad reports no unconnected items', unconnected == 0,
              f'{unconnected}')

        pcb = parse_kicad_pcb(out)
        names = {nid: n.name for nid, n in pcb.nets.items()}
        for net, (pad, via_at) in LOCKED.items():
            stubs = [s for s in pcb.segments if names.get(s.net_id) == net and s.locked]
            vias = [v for v in pcb.vias if names.get(v.net_id) == net and v.locked]
            check(f'{net}: the locked stub is unchanged',
                  len(stubs) == 1 and stubs[0].layer == 'F.Cu'
                  and {(stubs[0].start_x, stubs[0].start_y),
                       (stubs[0].end_x, stubs[0].end_y)} == {pad, via_at},
                  f'{[(s.start_x, s.start_y, s.end_x, s.end_y, s.layer) for s in stubs]}')
            check(f'{net}: the locked via is unchanged',
                  len(vias) == 1 and (vias[0].x, vias[0].y) == via_at
                  and vias[0].size == 0.6,
                  f'{[(v.x, v.y, v.size) for v in vias]}')
            radius = 0.3
            joins = [s for s in pcb.segments
                     if names.get(s.net_id) == net and not s.locked and s.layer == 'B.Cu'
                     and min(math.hypot(x - via_at[0], y - via_at[1])
                             for x, y in ((s.start_x, s.start_y), (s.end_x, s.end_y)))
                     < radius]
            check(f'{net}: new copper ends in the locked via barrel on B.Cu',
                  bool(joins))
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
