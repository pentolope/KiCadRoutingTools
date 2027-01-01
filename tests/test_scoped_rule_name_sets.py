"""The scoped clearance channel (#1491) prices a generated rules file as fast as a
drawn one, and answers as before.

A generated voltage-spacing file lists every net of a group in one long `||`. Each
net then had a signature of its own, so a board's 200 nets were priced pair by
pair against every rule, each reading its list term by term: route groups alone
took more than ten minutes on a board of 191 nets under 26 rules.

  1. `name_terms_joined` answers as the condition it was made of, for every pair
     of items over names in, out of and matched by a wildcard of the lists;
  2. two nets every rule lists together have one signature and nets the rules
     tell apart do not: `pair_value` agrees with a resolver that shares nothing;
  3. route groups: one per group of nets, priced in a handful of evaluations;
  4. the resolver answers by the joined terms as by the condition;
  5. a file is read once for all the steps and fan-outs of a run that ask it.

    python3 tests/test_scoped_rule_name_sets.py
"""
import itertools
import os
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(TESTS), 'py_router'))
sys.path.insert(0, TESTS)
import design_rules as DR  # noqa: E402
import kicad_dru as KD  # noqa: E402
from kicad_parser import parse_kicad_pcb  # noqa: E402
from synth import RoutingBoard, write_board  # noqa: E402

FAILS = []


def check(ok, what):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}")
    if not ok:
        FAILS.append(what)


HI, LO = [f'HV{i}' for i in range(12)], [f'LV{i}' for i in range(12)]


def listed(item, names):
    return '(' + ' || '.join(f"{item}.NetName == '{n}'" for n in names) + ')'


RULES = [
    ('groups', 0.4, f"A.Type != 'Pad' && B.Type != 'Pad' && (({listed('A', HI)} && {listed('B', LO)}) || "
                    f"({listed('A', LO)} && {listed('B', HI)}))"),
    ('one', 0.5, f"A.Type == 'Pad' && B.Type != 'Pad' && ({listed('A', HI[:1])} || B.NetName == '{HI[0]}')"),
    ('mixed', 0.3, f"{listed('A', LO[:3] + ['X*'])} && !(B.NetName != 'XY')"),
    ('others', 0.35, "A.Type == 'Track' && A.NetName == 'ALONE' && (" + ' && '.join(
        f"B.NetName != '{n}'" for n in HI + ['x?']) + ')'),
    ('not', 0.6, f"A.NetName == 'hv3' && !{listed('B', HI + LO)} && B.Type == 'Track'")]


def main():
    td = tempfile.mkdtemp(prefix='krt_names_')
    b = RoutingBoard(80, 80)
    names = [*HI, *LO, 'XY', 'XZ', 'OTHER', 'LAST', 'ALONE']
    for i, n in enumerate(names):
        b.pad(f'P{i}', 5 + 2.5 * (i % 25), 10 + 10 * (i // 25), n)
        b.pad(f'Q{i}', 5 + 2.5 * (i % 25), 50 + 10 * (i // 25), n)
    path = write_board(b.text(), os.path.join(td, 'b.kicad_pcb'))
    with open(os.path.join(td, 'b.kicad_dru'), 'w', encoding='utf-8') as fh:
        fh.write('(version 1)\n' + ''.join(
            f'(rule "{n}" (constraint clearance (min {v}mm)) (condition "{c}"))\n' for n, v, c in RULES))
    pcb = parse_kicad_pcb(path)
    sc = KD.ScopedClearanceRules.for_board(pcb, path)
    check(sc is not None and [r.name for r in sc.rules] == [r[0] for r in RULES], 'the rules are read')
    ids = [i for i, n in pcb.nets.items() if n.name]
    kinds = (('track', None), ('via', None), ('pad', 'smd'))

    print('1. the joined terms answer as the condition')
    bad = 0
    for r in sc.rules:
        ast = KD.name_terms_joined(r.condition)
        for i, j in itertools.product([0, *ids], repeat=2):
            for (ta, pa), (tb, pb) in itertools.product(kinds, repeat=2):
                x, y = sc._item(i, ta, pa), sc._item(j, tb, pb)
                bad += bool(DR._eval(ast, x, y, None)) != bool(DR._eval(r.condition, x, y, None))
    check(not bad, f'every pair of items ({bad} differ)')

    print('2. the signatures')
    sig = {pcb.nets[i].name: sc.net_signature(i) for i in ids}
    check(sig['HV5'] == sig['HV9'] and sig['LV5'] == sig['LV9'], 'nets listed together share one')
    check(len({sig[n] for n in ('HV0', 'HV3', 'HV5', 'LV0', 'LV5', 'XY', 'XZ', 'OTHER')}) == 8,
          'nets a rule tells apart do not')
    check(sig['OTHER'] == sig['LAST'], 'nets no rule names share one')
    bad = 0
    for i, j in itertools.product(ids, repeat=2):
        for (ta, pa), (tb, pb) in itertools.product(kinds, repeat=2):
            got, want = sc.pair_value(i, ta, j, tb, pa, pb), None
            for r in sc.rules:
                x, y = sc._item(i, ta, pa), sc._item(j, tb, pb)
                if DR._eval(r.condition, x, y, None) or DR._eval(r.condition, y, x, None):
                    want = r.constraints['clearance']['min']
            bad += (got and got[0]) != want
    check(not bad, f'pair_value agrees with every rule asked pair by pair ({bad} differ)')

    print('3. the route groups')
    n, evaluate = [0], DR._rule_matches

    def counted(*a, **k):
        n[0] += 1
        return evaluate(*a, **k)
    DR._rule_matches = counted
    try:
        groups = KD.scoped_route_groups(pcb, path)
    finally:
        DR._rule_matches = evaluate
    got = sorted(sorted(g['names']) for g in groups)
    check(sorted(HI[1:3] + HI[4:]) in got and sorted(LO[3:]) in got and ['LAST', 'OTHER'] in got,
          f'the nets of a group are routed together ({[len(g) for g in got]})')
    check(n[0] <= 11 ** 2 * 10 * len(RULES), f'{n[0]} evaluations for {len(ids)} nets')

    print('4. the resolver')
    dr = DR.DesignRules.from_project(pcb, path)
    bad = 0
    for i, j in itertools.product(ids, repeat=2):
        for (ta, pa), (tb, pb) in itertools.product(kinds, repeat=2):
            x, y = sc._item(i, ta, pa), sc._item(j, tb, pb)
            want = [r.constraints['clearance']['min'] for r in dr.rules
                    if DR._eval(r.condition, x, y, None) or DR._eval(r.condition, y, x, None)]
            c = dr.resolve('clearance', x, y)
            bad += (c.min_rule is not None) != bool(want) or bool(want) and c.min != want[-1]
    check(not bad, f'every pair of items ({bad} differ)')

    print('5. one reading')
    n, asked = [0], []
    read, compile_ = KD._tokenize, DR._KiCadCompile.run
    KD._tokenize = lambda text: n.__setitem__(0, n[0] + 1) or read(text)
    DR._KiCadCompile.run = lambda self: asked.append(1) or compile_(self)
    try:
        KD.dru_nodes.cache_clear()
        DR.kicad_condition_refusal.cache_clear()
        two = [DR.DesignRules.from_project(pcb, path) for _ in range(2)]
    finally:
        KD._tokenize, DR._KiCadCompile.run = read, compile_
    check(n[0] == 1 and len(asked) == len(RULES), f'{n[0]} reading(s), {len(asked)} condition(s) asked')
    check(two[0].rules == two[1].rules and not any(a is b for a, b in zip(two[0].rules, two[1].rules)),
          'each resolver has rules of its own')
    if FAILS:
        print(f'FAILED: {len(FAILS)}')
        return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
