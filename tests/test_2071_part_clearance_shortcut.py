#!/usr/bin/env python3
"""#2071: every pass of route.py that shortens a track keeps it off a part's
clearance region by the RULE's distance, not by the run's clearance.

A rule holding net A and copper on no net 0.6 mm off the pads of FID1, TP6 and
TP7 (their parts ORed, as a generated voltage-spacing rule names them). The
search went round them at 0.6 mm; the octolinear smoothing then drew the detour
straight at the run's 0.2 mm, and the shipped board broke the rule.

  1. kicad-cli finds the rule on straight tracks 0.3 mm from the pads;
  2. B, a net the rule does not list, goes round TP7 closer than the rule; A
     goes round FID1 and both TP6 at the rule and through the slot of TP8 and
     TP9, which it does not name; the JSON summary names the rule under
     design_rules.part_clearance; kicad-cli finds no clearance violation;
  3. a through-hole TP6 under the rule with (layer "B.Cu"): A goes round it at
     the rule on B.Cu, closer on F.Cu; kicad-cli finds nothing on either;
  4. a rule that names a part in one of its alternatives and none in the other,
     but whose `A.Type == 'Pad'` term holds one item to a pad, is read off every
     pad of the board; without that term it stays NOT honoured. The nets asked
     together answer as each net asked alone.

    python3 tests/test_2071_part_clearance_shortcut.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
sys.path.insert(0, os.path.join(REPO, 'py_router'))
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.join(TESTS, 'oracle'))
import run_utils  # noqa: E402
from constraint_agreement import find_kicad_cli, write_board  # noqa: E402

PY = [sys.executable, '-X', 'utf8', '-B']
FAILS = []

A, B, C = 1, 2, 3
PAD, WIDTH, GAP, RULE_MM, FLOOR = 1.0, 0.2, 0.3, 0.6, 0.2
OFF = PAD / 2 + WIDTH / 2 + GAP
ROW_A, ROW_B = 10.0, 25.0
# ref: (x, y, net id, net name, on the straight line when routed)
PADS = {'TP8': (11.0, ROW_A - OFF, C, 'C', False), 'TP9': (11.0, ROW_A + OFF, C, 'C', False),
        'FID1': (19.0, ROW_A, 0, '', True), 'TP6': (27.0, ROW_A, C, 'C', True),
        'TP6#2': (32.0, ROW_A, C, 'C', True), 'TP7': (20.0, ROW_B, C, 'C', True)}
NAME = 'voltage spacing, pad, bared: test'
COND = ("A.Type == 'Pad' && B.Type != 'Pad' && (((A.memberOfFootprint('TP6') && "
        "A.NetName == 'C') || ((A.memberOfFootprint('TP7') && A.NetName == 'C') || "
        "(A.memberOfFootprint('FID1') && !(A.NetName != '')))) && "
        "(B.NetName == 'A' || !(B.NetName != '')))")
DRU = f'(rule "{NAME}" (constraint clearance (min {RULE_MM}mm)) (condition "{COND}"))'


def ok(cond, msg, detail=''):
    print(f"  [{'ok' if cond else 'FAIL'}] {msg}{(': ' + str(detail)) if detail and not cond else ''}")
    if not cond:
        FAILS.append(msg)


def where(ref, straight):
    x, y, _n, _nn, on_line = PADS[ref]
    return x, (y + OFF if straight and on_line else y)


def board(path, segments=(), straight=False):
    fps = [dict(ref='A1', x=5.0, y=ROW_A, net_id=A, net_name='A', size=PAD),
           dict(ref='A2', x=35.0, y=ROW_A, net_id=A, net_name='A', size=PAD),
           dict(ref='B1', x=5.0, y=ROW_B, net_id=B, net_name='B', size=PAD),
           dict(ref='B2', x=35.0, y=ROW_B, net_id=B, net_name='B', size=PAD)]
    for ref, (_x, _y, n, nn, _o) in PADS.items():
        x, y = where(ref, straight)
        fps.append(dict(ref=ref.split('#')[0], x=x, y=y, net_id=n, net_name=nn, size=PAD))
    write_board(path, footprints=fps, segments=segments, dru=DRU, edge=(0, 0, 40, 35))
    with open(path, encoding='utf-8') as fh:
        if fh.read().count('"Reference" "TP6"') != 2:
            raise AssertionError('BROKEN TEST: the board does not carry two parts referenced TP6')
    return run_utils.evidence(path, 'the board')


def gaps(path, net):
    """Edge-to-edge distance from `net`'s tracks to each pad of PADS."""
    from shapely.geometry import LineString, box
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(path)
    nid = next(i for i, n in pcb.nets.items() if n.name == net)
    segs = [s for s in pcb.segments if s.net_id == nid]
    out = {}
    for ref in PADS:
        x, y = where(ref, False)
        pad = box(x - PAD / 2, y - PAD / 2, x + PAD / 2, y + PAD / 2)
        out[ref] = min((LineString([(s.start_x, s.start_y), (s.end_x, s.end_y)]).distance(pad)
                        - s.width / 2 for s in segs), default=None)
    return out


def clearance_rows(cli, path):
    out = path + '.drc.json'
    subprocess.run([cli, 'pcb', 'drc', '--format', 'json', '--severity-all',
                    '--all-track-errors', '--output', out, path],
                   capture_output=True, text=True)
    with open(run_utils.evidence(out, 'the kicad-cli report'), encoding='utf-8') as fh:
        rows = json.load(fh).get('violations')
    if not isinstance(rows, list):
        raise AssertionError(f'BROKEN TEST: kicad-cli wrote no violations list for {path}')
    return [(v.get('description', ''), [i.get('description', '') for i in v.get('items', [])])
            for v in rows if v.get('type') == 'clearance']


def oracle(cli, td):
    print('1. kicad-cli on straight tracks 0.3 mm from each pad')
    b = board(os.path.join(td, 'straight.kicad_pcb'), straight=True,
              segments=[(5.0, ROW_A, 35.0, ROW_A, WIDTH, 'F.Cu', A),
                        (5.0, ROW_B, 35.0, ROW_B, WIDTH, 'F.Cu', B)])
    rows = clearance_rows(cli, b)
    named = sorted(r for _d, items in rows for r in ('FID1', 'TP6', 'TP7', 'TP8', 'TP9')
                   if f' of {r}' in ' '.join(items))
    ok(named == ['FID1', 'TP6', 'TP6'] and all(NAME in d for d, _i in rows),
       'three clearance rows, all by the rule: A against FID1 and both TP6', rows)


def route(src, out, net, summary):
    run_utils.check(PY + [os.path.join(REPO, 'py_router', 'route.py'), src, out,
                          '--nets', net, '--layers', 'F.Cu', '--track-width', str(WIDTH),
                          '--clearance', str(FLOOR), '--grid-step', '0.05',
                          '--escalation', 'off', '--stub-proximity-cost', '0',
                          '--json-out', summary], accept=True)
    with open(run_utils.evidence(summary, 'the summary'), encoding='utf-8') as fh:
        doc = json.load(fh)
    dr = doc.get('design_rules') or {}
    ok(NAME in (dr.get('part_clearance') or {}).get('rules', []) and not dr.get('unsupported_rules'),
       f'{net}: the summary names the rule as kept', dr)
    ok(doc.get('routed_single') == [net], f'{net} routes', doc.get('routed_single'))
    return run_utils.evidence(out, 'the routed board')


def routed(cli, td):
    print('2. routed: B alone, then A')
    src = board(os.path.join(td, 'in.kicad_pcb'))
    ob = route(src, os.path.join(td, 'b.kicad_pcb'), 'B', os.path.join(td, 'b.json'))
    out = route(ob, os.path.join(td, 'ba.kicad_pcb'), 'A', os.path.join(td, 'ba.json'))
    ga, gb = gaps(out, 'A'), gaps(out, 'B')
    ok(gb['TP7'] is not None and FLOOR - 1e-3 <= gb['TP7'] < RULE_MM - 0.1,
       'B, a net the rule does not list, goes round TP7 closer than the rule', gb)
    ok(all(ga[r] is not None and FLOOR - 1e-3 <= ga[r] < RULE_MM - 0.1 for r in ('TP8', 'TP9')),
       'A goes through the slot of TP8 and TP9, pads the rule does not name', ga)
    ok(all(ga[r] is not None and ga[r] >= RULE_MM - 1e-3 for r in ('FID1', 'TP6', 'TP6#2')),
       f'A goes round FID1 (no net) and both TP6 {RULE_MM} mm off', ga)
    print('   kicad-cli on the routed board')
    ok(os.path.isfile(os.path.splitext(out)[0] + '.kicad_dru'), 'the rules file rides along')
    rows = clearance_rows(cli, out)
    ok(not rows, 'no clearance violation', rows)


THT = '(pad "1" thru_hole circle (at 0 0) (size 1.0 1.0) (drill 0.5) (layers "*.Cu")'


def layered(cli, td):
    print('3. a through-hole TP6 under a rule with (layer "B.Cu")')
    from shapely.geometry import LineString, Point
    from kicad_parser import parse_kicad_pcb
    path = os.path.join(td, 'tht.kicad_pcb')
    fps = [dict(ref='A1', x=5.0, y=ROW_A, net_id=A, net_name='A', size=PAD),
           dict(ref='A2', x=35.0, y=ROW_A, net_id=A, net_name='A', size=PAD),
           dict(ref='TP6', x=20.0, y=ROW_A, net_id=C, net_name='C', size=PAD)]
    write_board(path, footprints=fps, dru=f'(rule "{NAME}" (layer "B.Cu") '
                f'(constraint clearance (min {RULE_MM}mm)) (condition "{COND}"))',
                edge=(0, 0, 40, 20))
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    if text.count('(pad "1" smd rect (at 0 0) (size 1.0 1.0) (layers "F.Cu")') != 3:
        raise AssertionError('BROKEN TEST: the pads to make through-hole are not where expected')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text.replace('(pad "1" smd rect (at 0 0) (size 1.0 1.0) (layers "F.Cu")', THT))
    for layer, bound in (('B.Cu', True), ('F.Cu', False)):
        out = os.path.join(td, f'tht_{layer[0]}.kicad_pcb')
        run_utils.check(PY + [os.path.join(REPO, 'py_router', 'route.py'), path, out,
                              '--nets', 'A', '--layers', layer, '--track-width', str(WIDTH),
                              '--clearance', str(FLOOR), '--grid-step', '0.05',
                              '--escalation', 'off', '--stub-proximity-cost', '0'],
                        accept=True)
        pcb = parse_kicad_pcb(run_utils.evidence(out, 'the routed board'))
        segs = [s for s in pcb.segments if s.net_id == A and s.layer == layer]
        gap = min((LineString([(s.start_x, s.start_y), (s.end_x, s.end_y)]).distance(
            Point(20.0, ROW_A).buffer(PAD / 2, 64)) - s.width / 2 for s in segs), default=None)
        ok(gap is not None and ((gap >= RULE_MM - 1e-3) if bound
                                else (FLOOR - 1e-3 <= gap < RULE_MM - 0.1)),
           f'on {layer} A goes round TP6 {"at the rule" if bound else "closer"}', gap)
        rows = clearance_rows(cli, out)
        ok(not rows, f'on {layer} kicad-cli finds no clearance violation', rows)


def mixed(td):
    print('4. a part in one alternative alone')
    import contextlib
    import io
    import net_keepouts as NK
    from design_rules import install_design_rules
    from kicad_parser import parse_kicad_pcb
    from routing_config import GridRouteConfig
    either = "((A.memberOfFootprint('TP6') && B.NetName == 'A') || (A.NetName == 'C' && B.NetName == 'B'))"

    def derived(cond):
        b = board(os.path.join(td, 'mixed.kicad_pcb'))
        with open(os.path.join(td, 'mixed.kicad_dru'), 'w', encoding='utf-8') as fh:
            fh.write(f'(version 1)\n(rule "{NAME}" (constraint clearance (min {RULE_MM}mm)) (condition "{cond}"))\n')
        pcb, cfg = parse_kicad_pcb(b), GridRouteConfig(layers=['F.Cu', 'B.Cu'])
        with contextlib.redirect_stdout(io.StringIO()):
            install_design_rules(cfg, b, pcb, net_keepouts=True)
        return cfg.rules, sorted((k['name'][k['name'].rindex('('):], tuple(sorted(k['nets'])), k['clearance'])
                                 for k in cfg.rules.net_keepouts)
    rules, got = derived(f"A.Type == 'Pad' && B.Type != 'Pad' && {either}")
    want = sorted([(f'({r}.1)', ('A', 'B') if r == 'TP6' else ('B',), RULE_MM)
                   for r in ('TP6', 'TP6', 'TP7', 'TP8', 'TP9')])
    ok(got == want and not rules.unsupported(), 'every pad the rule binds has its region', got)
    alike, NK._nets_alike = NK._nets_alike, lambda _rules, nets: {(i,): [i] for i in nets}
    try:
        ok(derived(f"A.Type == 'Pad' && B.Type != 'Pad' && {either}")[1] == got, 'as each net asked alone')
        rules, got = derived(COND)
    finally:
        NK._nets_alike = alike
    ok(got and derived(COND)[1] == got, 'and for the rule of 2')
    rules, got = derived(either)
    ok(not got and rules.unsupported(), 'NOT honoured where it may bind two tracks', got)


def main():
    cli = find_kicad_cli()
    if not cli:
        print('SKIP: kicad-cli not found')
        return 77
    td = tempfile.mkdtemp(prefix='krt_fp_pad_')
    try:
        oracle(cli, td)
        routed(cli, td)
        layered(cli, td)
        mixed(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    if FAILS:
        print(f'\nFAILED ({len(FAILS)}):')
        for f in FAILS:
            print(f'  - {f}')
        return 1
    print('\nALL PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
