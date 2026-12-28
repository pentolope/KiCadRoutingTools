"""route.py --net-priority: the order holds in every loop of the run, and the
JSON summary says so.

  1. `priority_record` over hand-made orders;
  2. on four three-pad nets of different boxed-in risk: the main loop and Phase 3
     each start a prioritised net first, the others in the order they have without
     the flag; the summary's `net_priority` names them and is honoured, a wrong
     order would not be;
  3. a net the joint plan leaves to the search (its net class is wider) is
     started before the planned ones when it stands above them, and after them
     without the flag.

    python3 tests/test_net_priority_order.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))
sys.path.insert(0, TESTS)
from net_ordering import priority_record  # noqa: E402
from run_utils import evidence, tool  # noqa: E402
from synth import RoutingBoard, write_board  # noqa: E402

FAILS = []


def check(ok, what, detail=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{f': {detail}' if detail and not ok else ''}")
    if not ok:
        FAILS.append(what)


def record():
    print('1. the record')
    names = {1: 'A', 2: 'B', 3: 'C'}
    for main, taps, want in (([2, 1, 3], [], True), ([1, 2, 3], [], False), ([2, 3], [3, 2], False),
                             ([2, 3], [2, 3], True), ([], [], None), ([3, 1], [], True)):
        got = priority_record(names, {2: 5}, main, taps)
        check(got['honoured'] is want and got['levels'] == {'B': 5}, f'{main} / {taps}: {want}', got)


def taps_board(path):
    """Four three-pad nets; one-pad nets within 1 mm of every pad of M_2 (one
    each) and M_3 (two each) make Phase 3's own order M_3, M_2, M_1, M_4."""
    b, k = RoutingBoard(60, 60), 0
    near = {'M_1': (), 'M_2': ((0.9, 0.9),), 'M_3': ((0.9, 0.9), (-0.9, -0.9)), 'M_4': ()}
    for row, net in enumerate(sorted(near)):
        y = 5 + 13 * row
        for i, (x, py) in enumerate([(5, y), (55, y), (30, y + 8)]):
            b.pad(f'{net}{i}', x, py, net)
            for dx, dy in near[net]:
                k += 1
                b.pad(f'K{k}', x + dx, py + dy, f'K_{k}')
    return write_board(b.text(), path)


def route(src, tag, *flags, env=None):
    out = src[:-len('.kicad_pcb')] + f'_{tag}.kicad_pcb'
    js = out + '.json'
    r = subprocess.run([sys.executable, '-X', 'utf8', tool('route.py'), src, out, '--nets', '*', '--json-out', js, *flags],
                       capture_output=True, text=True, env=dict(os.environ, **(env or {})))
    if r.returncode:
        raise AssertionError((r.stdout + r.stderr)[-1500:])
    head, _, tail = r.stdout.partition('Multi-point Phase 3:')
    with open(evidence(js, '--json-out'), encoding='utf-8') as fh:
        doc = json.load(fh)
    return (re.findall(r'^\[\d+/\d+[^\]]*\] Routing (.*) \(id=\d+\)$', head, re.M),
            re.findall(r'^(M_\d) \(net \d+\):$', tail, re.M), doc.get('net_priority'))


def loops(td):
    print('2. both loops')
    src = taps_board(os.path.join(td, 'taps.kicad_pcb'))
    searched = {'KICAD_PLAN_TOGETHER': '0'}
    main_, taps, rec = route(src, 'plain', env=searched)
    check(main_[0] != 'M_4' and taps[0] != 'M_4' and len(taps) == 4 and rec is None,
          'without the flag M_4 is first in neither', (main_, taps, rec))
    m, t, rec = route(src, 'first', '--net-priority', 'M_4:2', env=searched)
    check(m == ['M_4'] + [n for n in main_ if n != 'M_4'], 'the main loop starts M_4, then the others as before', m)
    check(t == ['M_4'] + [n for n in taps if n != 'M_4'], 'Phase 3 too', t)
    check(rec == {'levels': {'M_4': 2}, 'main_loop': ['M_4'], 'phase3': ['M_4'], 'others': len(main_) - 1, 'honoured': True},
          'the summary says so', rec)


def planned(td):
    print('3. beside the joint plan')
    b = RoutingBoard(40, 40)
    for i, net in enumerate(('N_1', 'N_2', 'N_3', 'WIDE')):
        b.pad(f'L{i}', 5, 6 + 8 * i, net)
        b.pad(f'R{i}', 35, 6 + 8 * i, net)
    src = write_board(b.text(), os.path.join(td, 'plan.kicad_pcb'))
    cls = {'name': 'Default', 'clearance': 0.2, 'track_width': 0.2, 'via_diameter': 0.6, 'via_drill': 0.3}
    with open(src[:-len('kicad_pcb')] + 'kicad_pro', 'w', encoding='utf-8') as fh:
        json.dump({'board': {'design_settings': {'rules': {'min_clearance': 0.15}}}, 'meta': {'version': 1},
                   'net_settings': {'classes': [cls, dict(cls, name='W', clearance=0.5)], 'meta': {'version': 3},
                                    'netclass_patterns': [{'netclass': 'W', 'pattern': 'WIDE'}]}}, fh)
    flags = ('--track-width', '0.2', '--via-size', '0.6', '--via-drill', '0.3')
    m, _t, _rec = route(src, 'plain', *flags)
    check(m[-1] == 'WIDE', 'without the flag the net the plan leaves out is last', m)
    m, _t, rec = route(src, 'first', '--net-priority', 'WIDE:1', *flags)
    check(m[0] == 'WIDE' and rec['honoured'] is True, 'above them it is first', (m, rec))


def main():
    record()
    with tempfile.TemporaryDirectory() as td:
        loops(td)
        planned(td)
    print(f'FAILED: {len(FAILS)}' if FAILS else 'ALL PASS')
    return bool(FAILS)


if __name__ == '__main__':
    sys.exit(main())
