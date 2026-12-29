"""What a caller asks of autoroute.py (autoroute_caller.py): scope, widths, the pours left alone, --quick, --json-out.

  1. the calls of a pass: the nets of a wider class first in a call of their own, a net with a pour with the others;
     without a scope or a wider class there is one call, as without a caller;
  2. a real run with --nets, --keep-pours, --track-width and --power-nets on a board with a pour of its own, a net
     outside the scope that is open and one outside that is routed: only the nets of the scope get copper, signals at the
     track asked and the named net at its width, the copper and the pour outside are as they were, no pour is added, the
     open net outside is no open net of the run's, and the wider class is kept;
  3. its --json-out document: the steps the shipped board came through, each route.py step with the summary it wrote;
  4. a net a rule bans from a layer or a via gets no fan-out: the fan-out without the chain lays the banned copper, the
     chain's board has none;
  5. --quick reaches every route pass and leaves out the last steps;
  6. --keep-tracks: the finishing step draws the board's own track as wide as asked, and with it leaves it;
  7. --clean-geometry: a step of its own on the finished board, behind the power tracks; none without it;
  8. a pattern that selects nothing and a count of widths that is not the patterns' are refused before any step (exit 2).

    python3 tests/test_autoroute_caller.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))
sys.path.insert(0, TESTS)
import autoroute as AP  # noqa: E402
import autoroute_caller as AC  # noqa: E402
from kicad_parser import parse_kicad_pcb  # noqa: E402
from run_utils import evidence, tool  # noqa: E402
from synth import RoutingBoard, write_board  # noqa: E402

FAILS = []


def check(ok, what, detail=''):
    print(f"  [{'ok' if ok else 'FAIL'}] {what}{f': {detail}' if detail and not ok else ''}")
    if not ok:
        FAILS.append(what)


CLASS = {'name': 'Default', 'clearance': 0.15, 'track_width': 0.2, 'via_diameter': 0.6, 'via_drill': 0.3}


def project(board, wide=(), minimum=0.15):
    with open(board[:-len('kicad_pcb')] + 'kicad_pro', 'w', encoding='utf-8') as fh:
        json.dump({'board': {'design_settings': {'rules': {
            'min_clearance': 0.15, 'min_track_width': minimum, 'min_via_diameter': 0.5, 'min_through_hole_diameter': 0.3}}},
            'meta': {'filename': os.path.basename(board)[:-len('kicad_pcb')] + 'kicad_pro', 'version': 3},
            'net_settings': {'classes': [CLASS, dict(CLASS, name='HV', clearance=0.4)], 'meta': {'version': 4},
                             'netclass_patterns': [{'netclass': 'HV', 'pattern': n} for n in wide]}}, fh)


def board(td):
    b = RoutingBoard(40, 40)
    for i, net in enumerate(('SIG_A', 'SIG_B', 'HV_1', 'HV_2', 'PWR', 'OPEN')):
        b.pad(f'L{i}', 4, 5 + 5 * i, net)
        b.pad(f'R{i}', 36, 5 + 5 * i, net)
    b.pad('G1', 4, 36, 'GND', tht=True)
    b.pad('G2', 36, 36, 'GND', tht=True)
    b.pad('D1', 14, 2, 'DONE')
    b.pad('D2', 26, 2, 'DONE')
    b.seg(14, 2, 26, 2, 'DONE', w=0.3)
    n = b.net('GND')
    b.items.append(f'  (zone (net {n}) (net_name "GND") (layer "B.Cu") (uuid "{b._uid()}") (hatch edge 0.5) '
                   '(connect_pads (clearance 0.2)) (min_thickness 0.2) (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) '
                   '(polygon (pts (xy 1 1) (xy 39 1) (xy 39 39) (xy 1 39))))')
    path = write_board(b.text(), os.path.join(td, 'b.kicad_pcb'))
    project(path, ('HV_1', 'HV_2'))
    return path


def autoroute(src, out, *flags):
    return subprocess.run([sys.executable, '-X', 'utf8', tool('autoroute.py'), src, out, '--board-rules', '--keep-placement', *flags],
                          capture_output=True, text=True)


def ran(src, out, *flags):
    r = autoroute(src, out, *flags, '--json-out', out + '.json')
    if r.returncode:
        raise AssertionError((r.stdout + r.stderr)[-2500:])
    with open(evidence(out + '.json', '--json-out'), encoding='utf-8') as fh:
        return json.load(fh)


def calls(td):
    print('1. the calls of a pass')
    src = board(td)
    pcb = parse_kicad_pcb(src)
    nets = ['SIG_A', 'HV_1', 'GND', 'HV_2']
    wide = {'HV_1': 0.4, 'HV_2': 0.6, 'GND': 0.6}
    check(AC._calls(pcb, src, nets, 0.15, {'GND'}, wide) == [['HV_2'], ['HV_1'], ['GND', 'SIG_A']],
          'widest class first, the poured net with the rest', AC._calls(pcb, src, nets, 0.15, {'GND'}, wide))
    got = AC._calls(pcb, src, nets, 0.15, {'GND'}, wide, levels={'SIG_A': 3, 'HV_1': 2, 'GND': 1})
    check(got == [['SIG_A'], ['HV_1'], ['GND'], ['HV_2']], 'a prioritised net before all, in a call of its requirement', got)
    with open(src, encoding='utf-8') as fh:
        text = fh.read()
    count = text.count('  (net ') and max(pcb.nets)
    turned = os.path.join(td, 'turned.kicad_pcb')
    with open(turned, 'w', encoding='utf-8') as fh:
        fh.write(re.sub(r'\(net (\d+)(?=[ )])', lambda m: f'(net {count + 1 - int(m[1])}' if int(m[1]) else m[0], text))
    project(turned, ('HV_1', 'HV_2'))
    asked = ('--dry-run', '--nets', '*', '--power-nets', '*_1', 'SIG_*', '--power-nets-widths', '0.5', '0.6')
    said = [re.search(r'^AUTOROUTE_ANALYSIS: (.*)$', autoroute(b, os.path.join(td, 'x.kicad_pcb'), *asked).stdout, re.M)[1] for b in (src, turned)]
    check(parse_kicad_pcb(turned).nets[count].name == pcb.nets[1].name and said[0].replace('b.kicad_pro', 'turned.kicad_pro') == said[1],
          'a board that numbers its nets the other way has the same analysis', said)
    its = [['HV'], ['MID', 'LOW'], ['SIG', 'OUT']]
    its = [[AP._glob(n) for n in g] for g in its]
    own = {'one_call': True}
    check(AC.calls_in_order(own, its, []) == its, 'with no net open the calls keep their order')
    check(AC.calls_in_order(own, its[:1], ['HV']) == its[:1] and AC.calls_in_order(own, [its[2]], ['OUT']) == [its[2]], 'one group is one call, whatever is open')
    check(AC.calls_in_order({}, its, ['OUT']) == its, 'groups that are not of this module stay as they are')
    check(AC.calls_in_order(own, its, ['OUT'], joint=True) == [[n for g in its for n in g]], 'the pass that lays all together again is one call too')
    check(AC.calls_in_order({}, its, None) == its and AC.calls_in_order(own, its, None) == [[n for g in its for n in g]],
          'the first pass is one call where the groups are this module\'s')
    z = {'one_call': True, 'globs': {'LOW': AP._glob('LOW'), 'MID': AP._glob('MID')}, 'net_impedance': {
        n: {'ohms': 50.0, 'differential': False} for n in ('LOW', 'MID')}}
    check(AC.calls_in_order(z, its, None) == [its[0] + its[2], its[1]], "but for an impedance target's nets, which need a flag of their own")
    out, sig = [AP._glob('OUT')], [AP._glob('SIG')]
    check(AC.calls_in_order(own, its, ['OUT']) == [out, its[0], its[1], sig], 'an open net comes first, alone, its group in its place')
    check(AC.calls_in_order(own, its, ['OUT', 'LOW']) == [[AP._glob('LOW')], out, its[0], [AP._glob('MID')], sig],
          'open nets of two groups in two calls: each group has its own clearances')
    check(AC.calls_in_order(own, its, ['OUT', 'LOW'], {'OUT': 3.0, 'LOW': 20.0})[:2] == [out, [AP._glob('LOW')]], 'the one with the shorter way first')
    check(AC.reach_of(src, ['HV_1']) == {'HV_1': 32.0}, 'as far as its pads are apart', AC.reach_of(src, ['HV_1']))
    check(AC.pads_of_others(src, ['HV_1', 'HV_2']) == {'HV_1': AC._pads(src, ['HV_2'])['HV_2'], 'HV_2': AC._pads(src, ['HV_1'])['HV_1']}
          and len(AC._pads(src, ['HV_2'])['HV_2']) == 2 and AC.pads_of_others(src, ['HV_1']) == {},
          'what an open net has laid round the pads of another open one is looked at too')
    check(AC.calls_in_order({'one_call': True, 'priority_calls': 1}, its, ['OUT', 'HV']) == [its[0], out, its[1], sig], "but behind the prioritised nets'")
    args = SimpleNamespace(nets=[], track_width=None, power_nets=[], power_nets_widths=[], keep_pours=False, keep_tracks=False, clean_geometry=False, quick=0,
                           diff_pairs=None, net_impedance=[], match_groups=[])
    a = AC.settle(dict(clearance=0.15, board_rules=False, route_groups=[], globs={}, power_nets=[], power_widths={}), pcb, src, args)
    check(a['route_groups'] == [] and not a.get('keep_pours') and 'nets' not in a, 'nothing asked, nothing changed', a)


def lengths(pcb):
    out = {}
    for s in pcb.segments:
        out.setdefault(pcb.nets[s.net_id].name, []).append((round(s.width, 3), s))
    return out


def run(td):
    print('2. a run')
    src, out = board(td), os.path.join(td, 'out.kicad_pcb')
    doc = ran(src, out, '--nets', 'SIG_*', 'HV_*', 'PWR', '--keep-pours', '--track-width', '0.25', '--power-nets', 'PWR',
              '--power-nets-widths', '0.6')
    was, now = parse_kicad_pcb(src), parse_kicad_pcb(evidence(out, 'the board'))
    laid = lengths(now)
    check(sorted(laid) == ['DONE', 'HV_1', 'HV_2', 'PWR', 'SIG_A', 'SIG_B'], 'copper on the nets of the scope alone', sorted(laid))
    check({w for n in ('SIG_A', 'SIG_B', 'HV_1', 'HV_2') for w, _s in laid[n]} == {0.25}, 'signals at --track-width')
    check({w for w, _s in laid['PWR']} == {0.6}, 'PWR at its own', {w for w, _s in laid['PWR']})
    same = lambda p: [(s.uuid, s.start_x, s.end_x, s.width) for s in p.segments if p.nets[s.net_id].name == 'DONE']  # noqa: E731
    check(same(was) == same(now), 'the routed net outside is as it was')
    check([(z.net_name, z.layer, z.polygon) for z in now.zones] == [(z.net_name, z.layer, z.polygon) for z in was.zones],
          'the pours are the board\'s own')
    check(doc['grade']['open_nets'] == [] and doc['grade']['drc'] == 0, 'OPEN, outside, is not the run\'s', doc['grade'])
    groups = doc['analysis']['route_groups']
    check(groups[0] == ['HV_[1/]', 'HV_[2/]'] and len(groups) == 2, 'the wider class routes in a call of its own', groups)
    from shapely.geometry import LineString
    line = lambda s: LineString([(s.start_x, s.start_y), (s.end_x, s.end_y)]).buffer(s.width / 2)  # noqa: E731
    near = min((line(s).distance(line(t)) for n in ('HV_1', 'HV_2') for _w, s in laid[n] for m in laid if m != n
                for _v, t in laid[m] if s.layer == t.layer), default=9)
    check(near >= 0.4 - 1e-6, 'and keeps its clearance', near)

    check(doc['analysis']['class_widths'] == {'HV_1': 0.2, 'HV_2': 0.2}, 'the analysis names the widths of the classes', doc['analysis']['class_widths'])

    print('3. its account')
    r = autoroute(src, out, '--dry-run', '--nets', 'SIG_*', 'HV_*', 'PWR', '--keep-pours', '--track-width', '0.25', '--power-nets', 'PWR',
                  '--power-nets-widths', '0.6')
    said = json.loads(re.search(r'^AUTOROUTE_ANALYSIS: (.*)$', r.stdout, re.M).group(1))
    check(doc['analysis'] == said, 'the analysis is the one a dry run states', {k for k in said if doc['analysis'].get(k) != said[k]})
    check((doc['status'], doc['shipped_pass']) == ('route_pass', 'route'), 'the pass that shipped', (doc['status'], doc['shipped_pass']))
    tags = [s['tag'] for s in doc['route_steps']]
    check(tags == ['route', 'rails'] and all(s['summary'] for s in doc['route_steps']), 'every route.py step with its summary', tags)
    check([s['pass'] for s in doc['route_steps'][:1]] == ['route'] and all(s['pass'] is None for s in doc['route_steps'] if s['tag'] == 'rails'),
          'and the pass each is a call of', [(s['tag'], s['pass']) for s in doc['route_steps']])
    routed = [n for s in doc['route_steps'][:1] for n in s['summary']['routed_single']]
    check(sorted(routed) == ['HV_1', 'HV_2', 'PWR', 'SIG_A', 'SIG_B'], 'which name what each routed', routed)
    work = json.load(open(os.path.join(out + '.autoroute', 'plan.json'), encoding='utf-8'))
    check(work['steps'] == doc['steps'] and doc['summary']['final_tag'] == doc['shipped_step'], 'the chain as plan.json has it')


QFN = [(f'P{i}', x, y, sx, sy) for i, (x, y, sx, sy) in enumerate(
    [(20 + (k - 5.5) * 0.5, y, 0.25, 1.0) for y in (16.5, 23.5) for k in range(12)]
    + [(x, 20 + (k - 5.5) * 0.5, 1.0, 0.25) for x in (16.5, 23.5) for k in range(12)])]


def bans(td):
    print('4. the fan-outs and the bans')
    b = RoutingBoard(60, 60)
    for i, (net, *_r) in enumerate(QFN):
        b.pad(f'Q{i}', 3 + (i % 16) * 3.4, 44 + (i // 16) * 4, net)
    pads = ''.join(f'(pad "{i + 1}" smd rect (at {x - 20:.4f} {y - 20:.4f}) (size {sx} {sy}) (layers "F.Cu" "F.Mask") '
                   f'(net {b.net(net)} "{net}") (uuid "{b._uid()}"))\n' for i, (net, x, y, sx, sy) in enumerate(QFN))
    b.items.append(f'(footprint "x:QFN" (layer "F.Cu") (uuid "{b._uid()}") (at 20 20) (property "Reference" "U1" (at 0 -6 0) '
                   f'(layer "F.SilkS") (uuid "{b._uid()}")) (attr smd)\n{pads})')
    src = write_board(b.text(), os.path.join(td, 'q.kicad_pcb'))
    project(src)
    with open(src[:-len('kicad_pcb')] + 'kicad_dru', 'w', encoding='utf-8') as fh:
        fh.write('(version 1)\n(rule "off" (layer "F.Cu") (constraint disallow track) (condition "A.NetName == \'P3\'"))\n'
                 '(rule "novia" (constraint disallow via) (condition "A.NetName == \'P5\'"))\n')
    alone = os.path.join(td, 'alone.kicad_pcb')
    subprocess.run([sys.executable, '-X', 'utf8', tool('qfn_fanout.py'), src, '--output', alone, '--component', 'U1', '--nets', '*',
                    '--width', '0.15', '--clearance', '0.15'], capture_output=True, text=True)
    pcb = parse_kicad_pcb(evidence(alone, 'the fan-out'))
    check('P3' in {pcb.nets[s.net_id].name for s in pcb.segments if s.layer == 'F.Cu'}, 'the fan-out by itself lays the banned track')
    r = autoroute(src, os.path.join(td, 'q_out.kicad_pcb'), '--dry-run', '--track-width', '0.15')
    a = json.loads(re.search(r'^AUTOROUTE_ANALYSIS: (.*)$', r.stdout, re.M).group(1))
    check({n: (x['layers'], x['via']) for n, x in a['restricted_nets'].items()} == {'P3': (['F.Cu'], False), 'P5': ([], True)},
          'the analysis names both', a['restricted_nets'])
    from test_1522_autoroute_fab_floor import RecordingChain
    ch, chain = RecordingChain(), AP.Chain
    AP.Chain = lambda *_a, **_k: ch
    try:
        AP.run_plan('in', 'out', a, td)
    finally:
        AP.Chain = chain
    fans = [args for kind, _t, args in ch.runs if kind == 'qfn']
    check(fans and all({'!P[3/]', '!P[5/]'} <= set(args) for args in fans), 'no rung of the fan-out is given them', fans[:1])


def lattice(td):
    print('4b. what a lattice laid besides')
    from test_autoroute import GroupChain
    b = RoutingBoard(30, 30)
    names = ('IN', 'OUTSIDE', 'BANNED')
    for i, n in enumerate(names):
        b.pad(f'U{i}', 5, 5 + 5 * i, n)
        b.pad(f'R{i}', 25, 5 + 5 * i, n)
    b.seg(5, 10, 7, 10, 'OUTSIDE')
    before = write_board(b.text(), os.path.join(td, 'lat_in.kicad_pcb'))
    for i, n in enumerate(names):
        b.seg(5, 5 + 5 * i, 5, 6.5 + 5 * i, n)
        b.via(5, 6.5 + 5 * i, n)
    after = write_board(b.text(), os.path.join(td, 'lat_out.kicad_pcb'))

    def left(a):
        ch = GroupChain([], {})
        ch.cur, ch.work, ch.n = after, td, 0
        pcb = parse_kicad_pcb(AC.fanned_within(ch, a, before))
        return sorted(pcb.nets[x.net_id].name for x in [*pcb.segments, *pcb.vias])
    check(left({'nets': ['IN', 'BANNED'], 'restricted_nets': {'BANNED': {}}}) == ['IN', 'IN', 'OUTSIDE'],
          "taken up but for the scope's, the banned net's too; the board's own track stays")
    check(left({'restricted_nets': {'BANNED': {}}}) == ['IN', 'IN', 'OUTSIDE', 'OUTSIDE', 'OUTSIDE'], 'without a scope the banned net alone')
    check(len(left({})) == 7, 'and nothing where neither is asked')


def quick(td):
    print('5. --quick')
    src, out = board(td), os.path.join(td, 'quick.kicad_pcb')
    doc = ran(src, out, '--nets', 'SIG_*', '--quick', '2')
    its = [s for s in doc['steps'] if s['tool'] == 'route']
    check(its and all(s['argv'][s['argv'].index('--quick') + 1] == '2' for s in its), 'every route pass has it')
    check(not {'straight', 'rails', 'kicad_links', 'ground'} & {s['tag'] for s in doc['steps']}, 'no last step', [s['tag'] for s in doc['steps']])


def drawn(td):
    print('6. --keep-tracks')
    b = RoutingBoard(40, 20)
    for i, x in enumerate((4, 20, 36)):
        b.pad(f'V{i}', x, 10, '+5V')
    b.seg(4, 10, 20, 10, '+5V', w=0.2)
    src = write_board(b.text(), os.path.join(td, 'w.kicad_pcb'))
    project(src)
    for flags, want in (((), {0.8}), (('--keep-tracks',), {0.2, 0.8})):
        out = os.path.join(td, f'w{len(flags)}.kicad_pcb')
        ran(src, out, '--track-width', '0.2', '--power-nets', '+5V', '--power-nets-widths', '0.8', *flags)
        got = {round(s.width, 2) for s in parse_kicad_pcb(out).segments if abs(s.start_x - s.end_x) > 5}
        check(got == want, f"{' '.join(flags) or 'without it'}: {sorted(want)}", got)


def cleaned(td):
    print('7. --clean-geometry')
    src = board(td)
    for flags in ((), ('--clean-geometry',)):
        doc = ran(src, os.path.join(td, f'g{len(flags)}.kicad_pcb'), '--nets', 'SIG_*', 'PWR', '--power-nets', 'PWR', '--power-nets-widths', '0.5', *flags)
        tags = [s['tag'] for s in doc['steps']]
        check(('geometry' in tags) == bool(flags) and (not flags or tags.index('geometry') > tags.index('rails')
              and doc['steps'][tags.index('geometry')].get('kept')), f"{' '.join(flags) or 'without it'}", tags)


def refused(td):
    print('8. refusals')
    src = board(td)
    for flags, why in ((('--nets', 'NONE*'), 'the patterns select no net'),
                       (('--power-nets', 'PWR', 'SIG_A', '--power-nets-widths', '0.5'), 'give one width per pattern')):
        out = os.path.join(td, 'refused.kicad_pcb')
        r = autoroute(src, out, *flags)
        check(r.returncode == 2 and why in r.stdout and not os.path.exists(out + '.autoroute'), why, (r.returncode, r.stdout[-300:]))


def main():
    for part in (calls, run, bans, lattice, quick, drawn, cleaned, refused):
        with tempfile.TemporaryDirectory() as td:
            part(td)
    print(f'FAILED: {len(FAILS)}' if FAILS else 'ALL PASS')
    return bool(FAILS)


if __name__ == '__main__':
    sys.exit(main())
