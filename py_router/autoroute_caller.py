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
  block for a supply in tracks, no patch at a converter, no ground on the other layers. --nets asks it too: a pour is
  every net's neighbour.
- `--quick LEVEL`: route.py's own for every route pass, and none of the last steps: a chain to judge a placement by.
- `--json-out FILE`: the run in one document (`account`).

`settle` brings an analysis of the board (autoroute.analyze) to what the caller asked. Two more things follow from the
board and come with it:

- a net a rule of the board keeps off a layer or forbids a via is left out of the fan-outs, which hold no such rule
  (fanout_rules says so of what they laid); the route steps, which do, route it from its pads;
- with --board-rules a net class wider than the run's clearance is routed in a call of its own, as a pairwise rule's
  groups are (list_nets.route_group_steps) and for the same reason: a call prices every obstacle at the widest clearance
  a net it routes has.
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
                        'the copper of any other net stays as it is, and no step pours')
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


def _calls(pcb, board, nets, base, poured, classes):
    """The nets of each route.py call of a pass, in order: a group for each requirement the board's pairwise rules make
    (kicad_dru.scoped_route_groups), and of each the nets of a wider class (CLASSES {net: mm} above BASE) first, the widest
    first. A net with a pour stays with its group's others: the call's plane finalize joins it over what they laid."""
    from kicad_dru import scoped_route_groups
    ids = {n.name: i for i, n in pcb.nets.items() if n.name}
    groups = scoped_route_groups(pcb, board, net_ids=[ids[n] for n in nets])
    out = []
    for names in [g['names'] for g in groups] or [nets]:
        by = {}
        for n in names:
            by.setdefault(base if n in poured else max(base, classes.get(n, base)), []).append(n)
        out += [by[c] for c in sorted(by, reverse=True)]
    return out


def settle(a, pcb, board, args):
    """The analysis A of BOARD (PCB, parsed) as the caller's ARGS have it; returned, and changed in place."""
    from autoroute import _glob, _selects_exactly
    from list_nets import net_clearance_map_by_id
    from net_keepouts import restricted_nets
    from net_queries import expand_net_patterns, identify_power_nets
    names = sorted({n.name for n in pcb.nets.values() if n.name})
    scope = scope_of(pcb, args.nets)
    within = set(names if scope is None else scope)
    if len(args.power_nets) != len(args.power_nets_widths):
        raise Refused(f'--power-nets gives {len(args.power_nets)} pattern(s) and --power-nets-widths '
                      f'{len(args.power_nets_widths)} width(s); give one width per pattern')
    if scope is not None:
        a['nets'] = scope
        a['planes'] = [(n, l) for n, l in a['planes'] if n in within]
        a['pair_nets'] = [n for p in zip(a['pair_nets'][::2], a['pair_nets'][1::2]) if within.issuperset(p) for n in p]
        for k in ('plane_nets', 'power_nets', 'switch_nodes', 'coil_outputs'):
            a[k] = [n for n in a[k] if n in within]
    if args.track_width is not None:
        a['route_track'] = args.track_width
    if args.keep_pours or args.nets:
        a['keep_pours'] = True
    if args.quick:
        a['quick'] = args.quick
    if args.power_nets:
        ids = identify_power_nets(pcb, args.power_nets, args.power_nets_widths)
        a['net_widths'] = {pcb.nets[i].name: w for i, w in sorted(ids.items()) if pcb.nets[i].name in within}
        for n, w in a['net_widths'].items():
            if not _selects_exactly(_glob(n), n, names):
                raise Refused(f'--power-nets: no pattern selects only {n} on this board')
            a['globs'][n], a['power_widths'][n] = _glob(n), w
            if n not in a['power_nets']:
                a['power_nets'].append(n)
        for k in ('switch_nodes', 'coil_outputs'):
            a[k] = [n for n in a[k] if n not in a['net_widths']]
    a['restricted_nets'] = {n: r for n, r in restricted_nets(pcb, board).items() if n in within}
    base, classes = a['clearance'], {}
    if a.get('board_rules'):
        classes = {pcb.nets[i].name: round(c, 4) for i, c in
                   net_clearance_map_by_id(board, {i: n.name for i, n in pcb.nets.items() if n.name}).items()
                   if c > base + 1e-9 and pcb.nets[i].name in within}
    a['class_clearances'] = dict(sorted(classes.items()))
    if scope is not None or classes:
        nets = scope if scope is not None else sorted(set(expand_net_patterns(pcb, ['*'], quiet=True)) & within)
        poured = {z.net_name for z in pcb.zones if z.net_name and not z.in_footprint}
        a['route_groups'] = [[_glob(n) for n in call] for call in _calls(pcb, board, nets, base, poured, classes)]
    return a


def fanout_nets(a):
    """The --nets of a fan-out: the scope, less the nets a rule keeps off a layer or a via"""
    from autoroute import _glob
    return [_glob(n) for n in a['nets']] if a.get('nets') else ['*'], \
        [f'!{_glob(n)}' for n in a.get('restricted_nets') or ()]


def open_outside(ch, a):
    """The nets outside the scope that are open on the board the chain starts from: none of its business"""
    said = ch.open_nets(ch.cur) if a.get('nets') else None
    return set(said[0]) - set(a['nets']) if said else set()


def account(ch, a, plan, summary, final, grade):
    """--json-out's document. `route_steps`: of each route.py step the shipped board came through, in order, its tag and
    the summary route.py wrote for it with its own --json-out; `shipped_pass`: the tag of the last of them that was a
    pass over the nets; `status`: 'route_pass', or 'no_route_pass' (the board is the input's or another step's), or
    'no_board'."""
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
    from autoroute import route_tags
    heads = {t for tags in route_tags(a) for t in tags}
    passes = [s['tag'] for s in steps if s['tag'] in heads or s['tag'].rpartition('_g')[0] in heads]
    return {'status': 'no_board' if not final else 'route_pass' if passes else 'no_route_pass',
            'shipped_step': summary.get('final_tag'), 'shipped_pass': passes[-1] if passes else None,
            'route_steps': steps, 'analysis': a, 'plan': plan, 'steps': ch.steps, 'decisions': ch.decisions,
            'grade': grade, 'summary': summary}
