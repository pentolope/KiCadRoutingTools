"""WHAT A CALLER MAY ASK OF autoroute.py's CHAIN, beside what it reads off the board: a scope, widths, the pours left as
they are drawn, and an account of the run a program can read.

- `--nets PATTERN...`: only the nets these select, as route.py's own --nets reads them, are routed, by any step. What the
  board has of another net stays as it is; a net outside that was open before is no net the chain grades, and one the
  chain leaves open is.
- `--track-width MM`: route.py's own, for every route step. The fan-outs and the pair step draw at the narrowest track the
  board allows, which their escapes need (with --board-rules the Board Setup minimum, not the Default class's width).
- `--power-nets PATTERN...` with `--power-nets-widths MM...`: route.py's own, one width a pattern, ahead of what the board
  asks of a supply (autoroute.rail_widths).
- `--keep-pours`: the planes are the board's own pours, and no step pours any, on the finished board either: no planes, no
  block for a supply in tracks, no patch at a converter, no ground on the other layers. With --nets the planes of its nets
  are poured, where they are not drawn, but nothing on the finished board: such a pour is every net's neighbour.
- `--diff-pair P N`: the pair step routes these pairs, and none found by name. `--net-impedance PATTERN OHMS`: the nets are
  routed at the width the stack-up asks for it, on each layer: pairs, a differential target, by a pair step of their own,
  other nets by a route.py call of their own. `--match-group mm|ps SPREAD PATTERN...`: the nets are drawn together on the
  finished board, no two farther apart: recorded on the chain's own copy of the board as a datasheet's groups are
  (fast_nets.save_length_groups). The account measures both on the board that ships.
- `--keep-tracks`: the tracks the board came with are as wide at the end as they were (the last steps straighten no such track
  as it is, but draw a supply's wider).
- `--quick LEVEL`: route.py's own for every route pass, and none of the last steps: a chain to judge a placement by.
- `--json-out FILE`: the run in one document (`account`).

`settle` brings an analysis of the board (autoroute.analyze) to what the caller asked. Two more things follow from the
board and come with it:

- a net a rule of the board keeps off a layer or forbids a via is left out of the fan-outs, which hold no such rule
  (fanout_rules says so of what they laid); the route steps, which do, route it from its pads;
- with --board-rules a net class wider than the run's clearance is routed in a call of its own, as a pairwise rule's
  groups are (list_nets.route_group_steps) and for the same reason: a call prices every obstacle at the widest clearance
  a net it routes has. But the first pass is one call for all of them, and these calls follow where a net is open after it
  (calls_in_order).
"""
from __future__ import annotations

import argparse
import json
import math
import os


class Refused(ValueError):
    """The caller asked for what this board or chain cannot give; said before any step runs."""


def width(text):
    v = float(text)
    if not math.isfinite(v) or v <= 0:
        raise argparse.ArgumentTypeError(f'must be a finite width > 0, not {text}')
    return v


def add_args(ap):
    g = ap.add_argument_group('what the caller asks (autoroute_caller.py)')
    g.add_argument('--nets', nargs='+', default=[], metavar='PATTERN',
                   help='route only the nets these patterns select, read as route.py reads its --nets, in every step; '
                        'the copper of any other net stays as it is, and the last steps pour nothing')
    g.add_argument('--track-width', type=width, default=None, metavar='MM',
                   help='route.py\'s --track-width for every route step; the fan-outs and the pair step draw at the '
                        'narrowest track the board allows')
    g.add_argument('--power-nets', nargs='+', default=[], metavar='PATTERN',
                   help='route.py\'s --power-nets, ahead of the widths the board asks of its supplies: a net takes the '
                        'width of the first pattern that selects it')
    g.add_argument('--power-nets-widths', nargs='+', type=width, default=[], metavar='MM',
                   help='the width of each --power-nets pattern, in order')
    g.add_argument('--keep-pours', action='store_true',
                   help='take the planes from the board\'s own pours, and pour none, on the finished board either')
    g.add_argument('--diff-pair', action='append', nargs=2, default=None, dest='diff_pairs', metavar=('P', 'N'),
                   help='a differential pair, by its nets\' exact names (repeatable): route_diff.py routes these, and no pair '
                        'found by name')
    g.add_argument('--net-impedance', action='append', nargs=2, default=[], metavar=('PATTERN', 'OHMS'),
                   help='an impedance target for the nets PATTERN selects (repeatable): differential for the nets of pairs, '
                        'single-ended for others; at the widths the board\'s stack-up gives')
    g.add_argument('--match-group', action='append', nargs='+', default=[], dest='match_groups', metavar='mm|ps SPREAD PATTERN',
                   help='a group of nets to draw together on the finished board, no two farther apart than SPREAD mm of track '
                        'or ps between their pads (repeatable)')
    g.add_argument('--keep-tracks', action='store_true',
                   help='the last steps draw no track wider that the board came with')
    g.add_argument('--clean-geometry', action='store_true',
                   help='a last step (final_geometry.py) that ends every track of the run on what it joins, with no piece under 0.1 mm '
                        'but into a pad or via and no corner but of 45 or 90 degrees, and takes out dead vias and tails')
    g.add_argument('--quick', type=int, choices=(1, 2), default=0, metavar='LEVEL',
                   help='every route pass at route.py\'s --quick LEVEL and none of the last steps: a chain to judge a '
                        'placement by, not to ship')
    g.add_argument('--json-out', metavar='FILE',
                   help='write FILE: the analysis, the plan, every step and decision, the grade, and route.py\'s own '
                        '--json-out summary of each route step the shipped board came through')


def scope_of(pcb, patterns):
    """The names PATTERNS select, as route.py's --nets does; None without any"""
    from net_queries import expand_net_patterns
    if not patterns:
        return None
    named = {n.name for n in pcb.nets.values() if n.name}
    got = sorted(set(expand_net_patterns(pcb, list(patterns), quiet=True)) & named)
    if not got:
        raise Refused('--nets: the patterns select no net on this board')
    return got


def _pairs(given, names):
    """[P, N, P, N..] of the pairs GIVEN; route_diff.py knows a pair by its names, so each has to be one by them"""
    from net_queries import extract_diff_pair_base
    flat = []
    for p, n in given:
        for x in (p, n):
            if x not in names or x in flat:
                raise Refused(f'--diff-pair {p} {n}: {x} is ' + ('in two pairs' if x in flat else 'no net on this board'))
            flat.append(x)
        a, b = extract_diff_pair_base(p), extract_diff_pair_base(n)
        if not (a and b and a[1] and not b[1] and (a[0], a[2]) == (b[0], b[2])):
            raise Refused(f'--diff-pair {p} {n}: route_diff.py pairs nets by their names, and these are not the positive and '
                          f'the negative half of one pair (P/N, +/-, _t/_c, DP/DM, positive first)')
    return flat


def _selected(pcb, pattern, within, label):
    """The nets of WITHIN that PATTERN selects; refused where there is none, or one outside"""
    from net_queries import expand_net_patterns
    got = sorted(set(expand_net_patterns(pcb, [pattern], quiet=True)) & {n.name for n in pcb.nets.values() if n.name})
    if not got or pattern.startswith('!'):
        raise Refused(f'{label}: {pattern} selects no net')
    if not within.issuperset(got):
        raise Refused(f"{label}: {pattern} selects {', '.join(sorted(set(got) - within))}, outside the nets this run routes")
    return got


def _impedance(pcb, given, within, pairs, a):
    """{net: {'ohms', 'differential', 'widths' {layer: mm}}} of the targets GIVEN"""
    from impedance import calculate_layer_widths_for_impedance
    mate, out, solved = {n: pairs[i ^ 1] for i, n in enumerate(pairs)}, {}, {}
    for pattern, ohms in given:
        label = f'--net-impedance {pattern} {ohms}'
        try:
            target = width(ohms)
        except (ValueError, argparse.ArgumentTypeError):
            raise Refused(f'{label}: the ohms must be a finite number > 0') from None
        got = _selected(pcb, pattern, within, label)
        if len({n in mate for n in got}) > 1:
            raise Refused(f'{label}: selects nets of pairs (a differential target) and others (a single-ended one); give each '
                          f'kind its own pattern')
        for n in got:
            if out.setdefault(n, {'ohms': target, 'differential': n in mate})['ohms'] != target:
                raise Refused(f"--net-impedance: {n} is given {out[n]['ohms']:g} and {target:g} ohm")
    for n, spec in sorted(out.items()):
        if spec['differential'] and (out.get(mate[n]) or {}).get('ohms') != spec['ohms']:
            raise Refused(f'--net-impedance: {n} and {mate[n]} are one pair; give both the same ohms')
    if out and not pcb.board_info.stackup:
        raise Refused('--net-impedance: the board declares no stackup, so no width can be solved for a target')
    for spec in out.values():
        key = spec['ohms'], spec['differential']
        if key not in solved:
            open_ = []
            solved[key] = calculate_layer_widths_for_impedance(
                pcb, list(pcb.board_info.copper_layers), key[0], spacing=max(a['pair_gap'], a['clearance']) if key[1] else 0.0,
                is_differential=key[1], fallback_width=a['track'], unsolved_report=open_)
            if open_:
                raise Refused(f"--net-impedance: the stackup solves no width for {key[0]:g} ohm on {', '.join(open_)}")
        spec['widths'] = {l: round(w, 4) for l, w in solved[key].items()}
    return out


def _groups(pcb, given, within):
    """[{'unit', 'spread', 'nets'}] of the groups GIVEN"""
    ids, out = {n.name: i for i, n in pcb.nets.items() if n.name}, []
    for g in given:
        label = f"--match-group {' '.join(g)}"
        try:
            unit, spread = g[0], float(g[1])
        except (IndexError, ValueError):
            raise Refused(f'{label}: a unit, mm or ps, a spread, and the nets') from None
        nets = sorted({n for p in g[2:] for n in _selected(pcb, p, within, label)})
        if unit not in ('mm', 'ps') or not 0 < spread < math.inf or len(nets) < 2:
            raise Refused(f'{label}: two nets or more, mm or ps, and a spread above 0')
        ends = {n: [p.component_ref for p in pcb.pads_by_net.get(ids[n], ())] for n in nets}
        more = [n for n in nets if len(ends[n]) != 2]
        if unit == 'ps' and more:
            raise Refused(f"{label}: {', '.join(more)} has not two pads to be timed between")
        both = set.intersection(*map(set, ends.values()))
        if len(nets) == 2 and len(both) < 2 or unit == 'ps' and not both:
            # (what match_lengths.py takes for the two lines of a pair, and what it times a bus from)
            raise Refused(f'{label}: ' + ('two nets are matched between two parts that both go to' if len(nets) == 2 else
                                          'a time is taken from one part, and no part has a pad of every one of these nets'))
        out.append({'unit': unit, 'spread': spread, 'nets': nets})
    return out


def record_groups(a, board):
    """The groups the caller asked for, put down on BOARD, the chain's own copy of the input, beside what is recorded there. Of three
    nets and more a time is held to either side of the middle one: half the spread; of two it is what they may be apart"""
    if not a.get('match_groups'):
        return
    from fast_nets import save_length_groups
    from kicad_parser import parse_kicad_pcb
    from protected_nets import read_length_groups_for_pcb_data
    its = dict(read_length_groups_for_pcb_data(parse_kicad_pcb(board), board))
    for k, g in enumerate(a['match_groups'], 1):
        its[f"asked for {k}, {g['spread']:g} {g['unit']}"] = {
            'nets': g['nets'], 'tolerance_' + g['unit']: g['spread'] / 2 if g['unit'] == 'ps' and len(g['nets']) > 2 else g['spread']}
    save_length_groups(board, its)


def _calls(pcb, board, nets, base, poured, classes, targets=(), levels=()):
    """The nets of each route.py call of a pass, in order: a group for each requirement the board's pairwise rules make
    (kicad_dru.scoped_route_groups), and of each the nets of a wider class (CLASSES {net: mm} above BASE) first, the widest
    first, and those of an impedance target (TARGETS {net: ohms}) in a call of their own. A net with a pour stays with its
    group's others: the call's plane finalize joins it over what they laid.

    LEVELS {net: --net-priority above 0}: those nets come before every other, the highest first, with a new call wherever
    the next is of another requirement."""
    from kicad_dru import scoped_route_groups
    ids = {n.name: i for i, n in pcb.nets.items() if n.name}
    groups = scoped_route_groups(pcb, board, net_ids=[ids[n] for n in nets])
    groups.sort(key=lambda g: (not g['bound'], len(g['names']), sorted(g['names'])))
    needs = {n: (k, -(base if n in poured else max(base, classes.get(n, base))), -dict(targets).get(n, 0.0))
             for k, names in enumerate([g['names'] for g in groups] or [nets]) for n in sorted(names)}
    out, last = [], None
    for n in sorted((n for n in needs if dict(levels).get(n, 0) > 0), key=lambda n: (-levels[n], needs[n], n)):
        if needs[n] != last:
            out.append([])
        out[-1].append(n)
        last = needs[n]
    by = {}
    for n in needs:
        if dict(levels).get(n, 0) <= 0:
            by.setdefault(needs[n], []).append(n)
    return out + [by[k] for k in sorted(by)]


def settle(a, pcb, board, args, finish=False):
    """The analysis A of BOARD (PCB, parsed) as the caller's ARGS have it; returned, and changed in place."""
    from autoroute import _glob, _selects_exactly
    from list_nets import net_clearance_map_by_id, net_track_width_map_by_id
    from net_ordering import resolve_net_priorities
    from net_keepouts import restricted_nets
    from net_queries import expand_net_patterns, identify_power_nets
    names = sorted({n.name for n in pcb.nets.values() if n.name})
    scope = scope_of(pcb, args.nets)
    within = set(names if scope is None else scope)
    if len(args.power_nets) != len(args.power_nets_widths):
        raise Refused(f'--power-nets gives {len(args.power_nets)} pattern(s) and --power-nets-widths '
                      f'{len(args.power_nets_widths)} width(s); give one width per pattern')
    if args.diff_pairs is not None:
        a['pair_nets'] = _pairs(args.diff_pairs, names)
        if not within.issuperset(a['pair_nets']):
            raise Refused(f"--diff-pair: {', '.join(n for n in a['pair_nets'] if n not in within)} is not among the nets this run routes")
        alone = [n for n in a['pair_nets'] if not _selects_exactly(_glob(n), n, names)]
        if alone:
            raise Refused(f"--diff-pair: no pattern selects only {', '.join(alone)} on this board")
        a['globs'].update((n, _glob(n)) for n in a['pair_nets'])
    if scope is not None:
        a['nets'] = scope
        a['planes'] = [(n, l) for n, l in a['planes'] if n in within]
        a['pair_nets'] = [n for p in zip(a['pair_nets'][::2], a['pair_nets'][1::2]) if within.issuperset(p) for n in p]
        for k in ('plane_nets', 'power_nets', 'switch_nodes', 'coil_outputs'):
            a[k] = [n for n in a[k] if n in within]
    if args.track_width is not None:
        a['route_track'] = args.track_width
    if args.keep_pours:
        a['keep_pours'] = True
    if args.keep_tracks:
        a['keep_tracks'] = True
    if args.clean_geometry:
        a['clean_geometry'] = True
    if args.keep_pours or args.nets:
        a['no_last_pour'] = True
    if args.power_nets:
        ids = identify_power_nets(pcb, args.power_nets, args.power_nets_widths)
        # (by name, as everything here: the numbers of the nets change with every writing of the board)
        a['net_widths'] = {n: w for n, w in sorted((pcb.nets[i].name, w) for i, w in ids.items()) if n in within}
        for n, w in a['net_widths'].items():
            if not _selects_exactly(_glob(n), n, names):
                raise Refused(f'--power-nets: no pattern selects only {n} on this board')
            a['globs'][n], a['power_widths'][n] = _glob(n), w
            if n not in a['power_nets']:
                a['power_nets'].append(n)
        for k in ('switch_nodes', 'coil_outputs'):
            a[k] = [n for n in a[k] if n not in a['net_widths']]
    if (args.net_impedance or args.match_groups) and finish:
        raise Refused('--net-impedance and --match-group: --finish routes only the nets still open')
    if args.net_impedance:
        a['net_impedance'] = _impedance(pcb, args.net_impedance, within, a['pair_nets'], a)
        a['globs'].update((n, _glob(n)) for n in a['net_impedance'])
    if args.match_groups:
        a['match_groups'] = _groups(pcb, args.match_groups, within)
        a['lengths'] = [*(a.get('lengths') or ()), *({'name': f"asked for, {g['spread']:g} {g['unit']}", 'nets': len(g['nets']), 'declared': True}
                                                    for g in a['match_groups'])]
    a['restricted_nets'] = {n: r for n, r in restricted_nets(pcb, board).items() if n in within}
    base, classes = a['clearance'], {}
    if a.get('board_rules'):
        classes = {pcb.nets[i].name: round(c, 4) for i, c in
                   net_clearance_map_by_id(board, {i: n.name for i, n in pcb.nets.items() if n.name}).items()
                   if c > base + 1e-9 and pcb.nets[i].name in within}
    a['class_clearances'] = dict(sorted(classes.items()))
    if a.get('board_rules'):
        a['class_widths'] = {pcb.nets[i].name: round(w, 4) for i, w in sorted(net_track_width_map_by_id(
            board, {i: n.name for i, n in pcb.nets.items() if n.name in within}).items())}
    levels = {}
    if a.get('net_priority'):
        levels = {pcb.nets[i].name: n for i, n in resolve_net_priorities(pcb, a['net_priority']).items() if pcb.nets[i].name in within}
    single = {n: t['ohms'] for n, t in (a.get('net_impedance') or {}).items() if not t['differential']}
    if scope is not None or classes or single:
        nets = scope if scope is not None else sorted(set(expand_net_patterns(pcb, ['*'], quiet=True)) & within)
        poured = {z.net_name for z in pcb.zones if z.net_name and not z.in_footprint}
        calls = _calls(pcb, board, nets, base, poured, classes, single, levels)
        a['route_groups'] = [[_glob(n) for n in call] for call in calls]
        ahead = next((k for k, call in enumerate(calls) if levels.get(call[0], 0) <= 0), len(calls))
        if ahead:
            a['priority_calls'] = ahead
        if len(calls) > 1:
            a['one_call'] = True
    return a


def fanout_nets(a):
    """The --nets of a fan-out: the scope, less the nets a rule keeps off a layer or a via"""
    from autoroute import _glob
    return [_glob(n) for n in a['nets']] if a.get('nets') else ['*'], \
        [f'!{_glob(n)}' for n in a.get('restricted_nets') or ()]


def calls_in_order(a, groups, open_nets, reach=None, joint=False):
    """The calls GROUPS of a pass in the order it makes them; as they are but where they are this module's (settle's `one_call`).

    A first pass, with no board graded yet (OPEN_NETS None), and one that lays all it took up again together (JOINT), is one call for
    all but the nets of an impedance target: at the widest clearance any of its nets needs, too much for most, but with every net in one
    plan, where of calls apart the later finds its ways closed by the earlier. A board of 97 nets under seven requirements was
    whole after one such call, and after five passes of seven calls each six nets were open.

    Another pass has each group at its own clearances: first the nets still OPEN, each group's in a call of their own, the call with the
    shortest net first (REACH {net: mm between its pads farthest apart}: a short one has few ways), then the rest of every group; all
    behind the calls of the prioritised nets. What an earlier call laid no later one moves."""
    from autoroute import _glob
    if len(groups) < 2 or not a.get('one_call'):
        return groups
    if open_nets is None or joint:
        by = {}
        for g in groups:
            by.setdefault(tuple(call_args(a, g)), []).extend(g)
        return list(by.values())
    lost, ahead = {_glob(n) for n in open_nets}, a.get('priority_calls') or 0
    far = {_glob(n): mm for n, mm in (reach or {}).items()}
    first = [[n for n in g if n in lost] for g in groups[ahead:]]
    rest = [[n for n in g if n not in lost] for g in groups[ahead:]]
    first = sorted(filter(None, first), key=lambda g: min(far.get(n, math.inf) for n in g))
    return [*groups[:ahead], *first, *filter(None, rest)]


def _pads(board, nets):
    """{net: the places of its pads} of the NETS on BOARD"""
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(board)
    at = {pcb.nets[i].name: [(p.global_x, p.global_y) for p in pads] for i, pads in pcb.pads_by_net.items() if i in pcb.nets}
    return {n: at.get(n, []) for n in nets}


def reach_of(board, nets):
    """{net: the mm between its two pads farthest apart} of the NETS on BOARD"""
    return {n: max((math.dist(p, q) for p in its for q in its), default=0.0) for n, its in _pads(board, nets).items()}


def pads_of_others(board, open_nets):
    """{net: the places of the pads of the others} of the OPEN nets of BOARD: what one of them has laid round a pad of another is in the way
    there like any net's, and with their calls apart no plan moves it"""
    at = _pads(board, open_nets)
    out = {n: [q for m in open_nets if m != n for q in at[m] if q not in at[n]] for n in open_nets}
    return {n: its for n, its in out.items() if its}


def fanned_within(ch, a, before):
    """The chain's board without what the fan-outs laid since BEFORE for a net outside the scope, or for one a rule keeps off a layer or
    a via: a lattice lays every lane of its part together and reads no --nets (qfn_fanout.lattice_method)"""
    from autoroute import take_up_laid
    from kicad_parser import parse_kicad_pcb
    if ch.cur == before or not os.path.isfile(ch.cur) or not (a.get('nets') or a.get('restricted_nets')):
        return ch.cur
    names = {n.name for n in parse_kicad_pcb(ch.cur).nets.values() if n.name}
    off = ({*a['restricted_nets']} if a.get('restricted_nets') else set()) | (names - {*a['nets']} if a.get('nets') else set())
    return take_up_laid(ch, before, ch.cur, sorted(off), 'fanned_within', 'fanout', said=lambda nets, tracks, vias: (
        f"{', '.join(nets[:6])}{', ..' if len(nets) > 6 else ''}: not for a fan-out to lay, by the nets asked for or a rule; taken up "
        f'({tracks} track(s), {vias} via(s))'))


def call_args(a, patterns):
    """What route.py is told besides for the call of these PATTERNS: the impedance its nets are routed at"""
    targets = {a['globs'].get(n): t['ohms'] for n, t in (a.get('net_impedance') or {}).items() if not t['differential']}
    ohms = {targets.get(p) for p in patterns}
    return ['--impedance', str(*ohms)] if len(ohms) == 1 and None not in ohms else []


def pair_calls(a, pairs):
    """[(tag, pair nets, more arguments)]: the pair steps, those without a target first. The legs from the pads to where the
    pair runs together are drawn at --track-width: with a target at the narrowest width it has on a layer"""
    of, by = a.get('net_impedance') or {}, {}
    for n in pairs:
        by.setdefault((of.get(n) or {}).get('ohms'), []).append(n)
    return [('diffpairs' + (f'_{o:g}ohm' if o else ''), by[o], ['--impedance', str(o), '--track-width', str(min(of[by[o][0]]['widths'].values()))] if o else [])
            for o in sorted(by, key=lambda o: o or 0.0)]


def clean_geometry(ch, a, board, grade):
    """THE TRACKS' GEOMETRY SETTLED (final_geometry.py) on BOARD, the board to ship. (the board to ship, its grade): BOARD as it was where
    the step failed or its board grades worse"""
    from autoroute import _finish_clearance, _given_args
    ch.cur = board
    out, said, _ = ch.run('final_geometry', ['{IN}', '{OUT}', *_given_args(ch), *_finish_clearance(a)], 'geometry', hold=True)
    got = ch.grade(out, before=grade) if out else None
    if not out:
        ch.end_step()
        return board, grade
    done = '{} -> {} tracks, {} dead via(s) out; '.format(said['gone'], said['new'], said['vias']) if said else ''
    kept = bool(got) and (not grade or got['open'] <= grade['open'] and got['drc'] <= grade['drc'])
    ch.end_step(result=done + (f"{got['open']} open, {got['drc']} DRC" if got else 'a checker could not grade it')
                + (': kept' if kept else ': not kept'), grade=got, kept=kept)
    return (out, got) if kept else (board, grade)


def rows_asked(a, rows):
    """The plan's ROWS without the last steps the caller has not asked for"""
    pours = {'supplies', 'route_supplies', 'switch_nodes', 'ground'}
    out = [r for r in rows if not (r['tag'] in pours and a.get('no_last_pour') or a.get('quick') and r['tag'] in {
        *pours, 'straight', 'lengths', 'rails', 'geometry', 'kicad_links'})]
    return out + ([{'tag': 'last', 'tool': 'none', 'what': 'no last step', 'optional': True,
                    'why': '--quick judges a placement; the board is not to ship'}] if a.get('quick') else [])


def measured(board, a):
    """What the caller's targets and groups came to on BOARD: {'impedance': {net: its widths by layer and whether every track has the
    target's}, 'match_groups': [the length or delay of each net, the spread, whether it is within the one asked for]}"""
    if not board or not (a.get('net_impedance') or a.get('match_groups')):
        return None
    from kicad_parser import parse_kicad_pcb
    from net_queries import net_match_length
    from signal_time import SignalTime
    pcb = parse_kicad_pcb(board)
    laid = {}
    for s in pcb.segments:
        if s.net_id in pcb.nets:
            laid.setdefault(pcb.nets[s.net_id].name, {}).setdefault(s.layer, set()).add(round(s.width, 4))
    out = {'impedance': {n: {**t, 'laid': {l: sorted(w) for l, w in sorted(laid.get(n, {}).items())},
                             'at_target': bool(laid.get(n)) and all(abs(w - t['widths'].get(l, -1)) <= 1e-3 for l, ws in laid[n].items() for w in ws)}
                         for n, t in (a.get('net_impedance') or {}).items()}, 'match_groups': []}
    for g in a.get('match_groups') or ():
        ids = {pcb.nets[i].name: i for i in pcb.nets}
        times = SignalTime(pcb) if g['unit'] == 'ps' else None

        def of(n):
            way = times and times.way(ids[n], *pcb.pads_by_net[ids[n]])
            return net_match_length(pcb, ids[n]) if times is None else way and times.of(way)
        got = {n: of(n) for n in g['nets']}
        spread = None if None in got.values() else max(got.values()) - min(got.values())
        out['match_groups'].append({**g, 'measured': {n: None if v is None else round(v, 4) for n, v in got.items()},
                                    'spread_is': None if spread is None else round(spread, 4), 'within': spread is not None and spread <= g['spread'] + 1e-6})
    return out


def open_outside(ch, a):
    """The nets outside the scope that are open on the board the chain starts from: none of its business"""
    said = ch.open_nets(ch.cur) if a.get('nets') else None
    return set(said[0]) - set(a['nets']) if said else set()


def account(ch, a, plan, summary, final, grade):
    """--json-out's document. `route_steps`: of each route.py step the shipped board came through, in order, its tag,
    the `pass` over the nets it is a call of (None: another step of route.py) and the summary route.py wrote for it with its
    own --json-out; `shipped_pass`: the last of those passes; `status`: 'route_pass', or 'no_route_pass' (the board is the input's or another step's), or
    'no_board'. A: the analysis as the run printed it; what it came to route on is the summary's `grid`."""
    by_board, steps, at = {s['log'][:-len('.log')]: s for s in ch.steps if s.get('log')}, [], final
    while at:
        step = by_board.get(os.path.basename(at)[:-len('.kicad_pcb')])
        if step and step['tool'] == 'route':
            try:
                with open(at[:-len('.kicad_pcb')] + '.summary.json', encoding='utf-8') as fh:
                    said = json.load(fh)
            except (OSError, ValueError):
                said = None
            steps.insert(0, {'tag': step['tag'], 'summary': said})
        at = ch.came.get(at)
    from autoroute import LAST_PASSES, UNPAIRED, on_tag, route_tags
    heads = {t for tags in route_tags(a) for t in (*tags, on_tag(tags))} | {*LAST_PASSES, UNPAIRED}
    for s in steps:
        s['pass'] = next((t for t in (s['tag'], s['tag'].rpartition('_g')[0]) if t in heads), None)
    passes = [s['tag'] for s in steps if s['pass']]
    return {'status': 'no_board' if not final else 'route_pass' if passes else 'no_route_pass',
            'shipped_step': summary.get('final_tag'), 'shipped_pass': passes[-1] if passes else None,
            'route_steps': steps, 'analysis': a, 'plan': plan, 'steps': ch.steps, 'decisions': ch.decisions,
            'grade': grade, 'summary': summary, 'match': measured(final, a)}
