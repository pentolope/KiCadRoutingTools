"""Exact same-layer escape from a boxed pad.

The grid map blocks a cell when a track end there could come within
clearance of foreign copper, and it widens every pad's CORNER by half a cell
(`routing_utils.pad_blocked_cells_array`'s corner buffer) so a diagonal step
past a corner cannot shave it. At a fine-pitch pin whose only exit is a
channel exactly as wide as the rules allow -- a 0.15 mm track between two
neighbours held 0.25 mm off it by a .kicad_dru pad rule on a 0.5 mm pitch --
the channel is open along the pad and closed where it passes the neighbours'
corners, so the search starts on the pad and never leaves it, although a
straight track out along the channel keeps every clearance.

`escape_launches` looks for such an exit near a pad of a stuck side: a path
over the map's free cells plus the blocked cells near the pad that an EXACT
test passes (pads with their real corner radius and the board's rules, tracks,
vias, holes, the board edge, keep-outs, pour barriers, sense copper), from
the pad's own copper to a free cell outside the pocket the search was stuck
in. Each path becomes straight segments at the run's track width, tested
again exactly as laid. The caller adds the far cell as a terminal of the
stuck side and ships the segments when the route ends there.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Dict, List, Optional, Tuple

from kicad_parser import Segment

#: Exact-tested cells reach at most this far (mm) past the pad's copper.
ESCAPE_REACH_MM = 0.3
#: Free cells a launch must have among its 8 neighbours outside the pocket.
LAUNCH_MIN_OPEN = 3
#: Launches tried per stuck pad.
MAX_LAUNCHES = 4
#: How deep inside the pad's copper (mm) a stub's pad end lies.
INSIDE_MM = 0.01

_NB8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


class _ExactTest:
    """Exact clearance of new track copper of `net_id` at width `w`: what every
    pass that redraws copper asks (pcb_modification.track_clears_fn), and what
    the search holds besides (the net's own sense copper, the keep-outs a
    terminal is asked, the BGA exclusion zones)."""

    def __init__(self, pcb_data, config, net_id, w):
        from pcb_modification import track_clears_fn
        from single_ended_routing import _keepout_gate
        self.pcb, self.cfg, self.net, self.w = pcb_data, config, net_id, w
        edge = getattr(config, 'board_edge_clearance', 0.0) or 0.0
        self.clears, self.base = track_clears_fn(
            pcb_data, config, config.clearance, getattr(config, 'net_clearances', None) or None,
            edge if edge > 0 else config.clearance)
        self.gate = _keepout_gate(pcb_data)

    def ok(self, x1, y1, x2, y2, layer) -> bool:
        """May the track (x1, y1)-(x2, y2) be laid?"""
        from sense_branch import terminal_sense_dist
        hw = self.w / 2.0
        if not self.clears(x1, y1, x2, y2, layer, self.net, self.w):
            return False
        if terminal_sense_dist(self.pcb, self.net, x1, y1, x2, y2, layer, hw) \
                < self.base(self.net, layer) + hw - 1e-6:
            return False
        if self.gate is not None and self.gate(segments=[Segment(
                start_x=x1, start_y=y1, end_x=x2, end_y=y2, width=self.w,
                layer=layer, net_id=self.net)]):
            return False
        return not any(min(x1, x2) - hw <= z[2] and max(x1, x2) + hw >= z[0]
                       and min(y1, y2) - hw <= z[3] and max(y1, y2) + hw >= z[1]
                       for z in getattr(self.cfg, 'bga_exclusion_zones', None) or ())


def _simplify(cells):
    """Grid cells -> the cells where the direction changes (ends kept)."""
    if len(cells) <= 2:
        return list(cells)
    out = [cells[0]]
    for a, b, c in zip(cells, cells[1:], cells[2:]):
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            out.append(b)
    out.append(cells[-1])
    return out


def stub_width(config, net_id, layer) -> Optional[float]:
    """The width an escape stub of `net_id` is laid at on `layer`, as the
    neck-down ladder of `_route_main_connection` would narrow the net: a
    power-wide net to the layer width, an impedance-wide net to the nominal
    width only when KICAD_IMPEDANCE_NECKDOWN allows (else at its own width),
    any other net at its width; never under the track_width a custom rule sets
    for the net on the layer. None when the stub would be narrower than the
    net and ``--escalation off`` forbids it (the pad-entry neck alone may
    narrow there, #1452)."""
    from fab_tiers import may_narrow
    from single_ended_routing import _impedance_neckdown_allowed
    net_w = config.get_net_track_width(net_id, layer)
    layer_w = config.get_track_width(layer)
    if net_w > layer_w + 1e-9:
        w = layer_w if config.power_tap_neckdown else net_w
    elif net_w > config.track_width + 1e-9 and _impedance_neckdown_allowed():
        w = config.track_width
    else:
        w = net_w
    w = max(w, (config.custom_track_min(net_id, layer)[0] if hasattr(config, 'custom_track_min') else None) or 0.0)
    if w < net_w - 1e-9 and not may_narrow():
        return None
    return w


def note_used(pcb_data, net_id, used) -> None:
    """Record the launch cells a route ended on, `used` = {cell: stub}: a
    path end there connects through its stub, never by a connector of its
    own (`joins_launch`)."""
    reg = pcb_data.__dict__.setdefault('_pad_escape_ends', {})
    for cell, segs in used.items():
        reg[(net_id,) + tuple(cell[:3])] = list(segs)


def joins_launch(pcb_data, net_id, cell, config) -> bool:
    """Is grid `cell` (gx, gy, layer_idx) a launch whose stub joins it to
    the net's pad -- committed to the board, or held by a plan probe, which
    commits nothing?"""
    reg = getattr(pcb_data, '_pad_escape_ends', None)
    segs = reg.get((net_id,) + tuple(cell[:3])) if reg else None
    if not segs:
        return False
    if getattr(config, 'plan_probe', False):
        return True
    have = {id(sg) for sg in pcb_data.segments}
    return all(id(sg) in have for sg in segs)


def escape_launches(obstacles, config, pcb_data, net_id, pad, layer_idx,
                    side_cells, coord, w) -> List[Tuple[Tuple[int, int, int], list]]:
    """[((gx, gy, layer_idx), [Segment, ...]), ...]: free cells outside the
    stuck pocket of `side_cells` around `pad` on layer `layer_idx`, each with
    the exact-clear straight segments joining it to the pad's copper. Empty
    when the pocket is not closed near the pad or no such exit exists."""
    from check_drc import point_to_pad_distance
    layer = config.layers[layer_idx]
    step = coord.grid_step
    test = _ExactTest(pcb_data, config, net_id, w)

    hx, hy = pad.size_x / 2.0, pad.size_y / 2.0
    if getattr(pad, 'rect_rotation', 0):
        r = math.hypot(hx, hy)
        hx = hy = r
    span = ESCAPE_REACH_MM + 3 * step
    gx0, gy0 = coord.to_grid(pad.global_x - hx - span, pad.global_y - hy - span)
    gx1, gy1 = coord.to_grid(pad.global_x + hx + span, pad.global_y + hy + span)

    def inside(c):
        return gx0 <= c[0] <= gx1 and gy0 <= c[1] <= gy1

    def free(c):
        return not obstacles.is_blocked(c[0], c[1], layer_idx)

    # The pocket: what the stuck search could reach from its own cells.
    seeds = [(c[0], c[1]) for c in side_cells if c[2] == layer_idx and inside(c)]
    if not seeds:
        return []
    pocket = set(seeds)
    q = deque(seeds)
    while q:
        c = q.popleft()
        for dx, dy in _NB8:
            n = (c[0] + dx, c[1] + dy)
            if n in pocket or not free(n):
                continue
            if not inside(n):
                return []           # not closed near this pad
            pocket.add(n)
            q.append(n)

    # Cell verdicts carry over between calls on the same copper (the rescue
    # and reconciliation laps ask about the same pads); the segments a
    # launch ships are always tested afresh.
    store = getattr(pcb_data, '_pad_escape_memo', None)
    if store is None or len(store) > 64:
        store = pcb_data._pad_escape_memo = {}
    # keyed by the pad too: a cell's verdict depends on the pad (the reach
    # bound is measured from it)
    exact_memo: Dict[Tuple[int, int], bool] = store.setdefault(
        (getattr(pcb_data, '_copper_epoch', 0), len(pcb_data.segments),
         len(pcb_data.vias), net_id, pad.component_ref, pad.pad_number,
         pad.global_x, pad.global_y, layer, w, step, config.clearance,
         hash(frozenset((getattr(config, 'net_clearances', None) or {}).items()))), {})

    def to_mm(c):
        return c[0] * step, c[1] * step

    def pad_gap(c):
        x, y = to_mm(c)
        return point_to_pad_distance(x, y, pad)

    def passable(c):
        if free(c):
            return True
        v = exact_memo.get(c)
        if v is None:
            v = pad_gap(c) <= ESCAPE_REACH_MM and test.ok(*to_mm(c), *to_mm(c), layer)
            exact_memo[c] = v
        return v

    def is_launch(c):
        if c in pocket or not free(c):
            return False
        n_open = sum(1 for dx, dy in _NB8
                     if (c[0] + dx, c[1] + dy) not in pocket
                     and free((c[0] + dx, c[1] + dy)))
        return n_open >= LAUNCH_MIN_OPEN

    def on_pad(c):
        # inside the pad's copper by INSIDE_MM, so the stub's end is the
        # pad's by any reading of the edge
        x, y = to_mm(c)
        return all(point_to_pad_distance(x + dx, y + dy, pad) <= 0.0
                   for dx, dy in ((INSIDE_MM, 0), (-INSIDE_MM, 0),
                                  (0, INSIDE_MM), (0, -INSIDE_MM)))

    starts = []
    for gx in range(gx0, gx1 + 1):
        for gy in range(gy0, gy1 + 1):
            c = (gx, gy)
            if on_pad(c) and passable(c):
                starts.append(c)
    if not starts:
        return []

    out = []
    banned = set()
    for _ in range(3 * MAX_LAUNCHES):
        if len(out) >= MAX_LAUNCHES:
            break
        prev = {c: None for c in starts}
        q = deque(starts)
        goal = None
        while q and goal is None:
            c = q.popleft()
            for dx, dy in _NB8:
                n = (c[0] + dx, c[1] + dy)
                if n in prev or n in banned or not inside(n) or not passable(n):
                    continue
                prev[n] = c
                if is_launch(n):
                    goal = n
                    break
                q.append(n)
        if goal is None:
            break
        cells = []
        c = goal
        while c is not None:
            cells.append(c)
            c = prev[c]
        cells.reverse()
        # Start from the LAST cell on the pad's copper: the stub begins there.
        k = max(i for i, c in enumerate(cells) if on_pad(c))
        pts = _simplify(cells[k:])
        if len(pts) > 2:
            # one straight octilinear leg from the pad when one is clear
            line = _straight_leg(starts, goal, test, to_mm, layer)
            if line is not None:
                pts = [line, goal]
        segs = []
        good = True
        for a, b in zip(pts, pts[1:]):
            (x1, y1), (x2, y2) = to_mm(a), to_mm(b)
            if not test.ok(x1, y1, x2, y2, layer):
                good = False
                break
            segs.append(Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                                width=w, layer=layer, net_id=net_id))
        banned.add(goal)
        if good and segs:
            out.append(((goal[0], goal[1], layer_idx), segs))
    # the fewest legs first; a straight exit makes the bent ones moot
    out.sort(key=lambda r: (len(r[1]), sum(math.hypot(g.end_x - g.start_x,
                                                       g.end_y - g.start_y)
                                            for g in r[1])))
    if out and len(out[0][1]) == 1:
        out = [r for r in out if len(r[1]) == 1]
    return out


def _straight_leg(starts, goal, test, to_mm, layer):
    """The start cell nearest `goal` on an octilinear line to it whose
    straight segment is exact-clear, or None."""
    best = None
    for c in starts:
        dx, dy = goal[0] - c[0], goal[1] - c[1]
        if not (dx == 0 or dy == 0 or abs(dx) == abs(dy)):
            continue
        d = max(abs(dx), abs(dy))
        if best is not None and d >= best[0]:
            continue
        if test.ok(*to_mm(c), *to_mm(goal), layer):
            best = (d, c)
    return None if best is None else best[1]
