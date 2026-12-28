#!/usr/bin/env python3
"""The layer-swap pre-pass does not count a net as needing a via when its
locked via already takes it to the other layer.

A net whose copper reaches a locked via on one layer only is routed to land
on the via on its other layers (test_locked_via_continuation), but the via
spans both layers: the island already reaches every layer the via does, so
the net needs no NEW via. Board 00 of the PCBA bench: ADC_MISO (two pads and
a locked via its F.Cu copper reaches) was counted as needing a via once the
landing restriction reached get_net_endpoints, the swap pass then planned
around it, and the route diverged into 4 more open nets.

Fixture: tests/fixtures/locked_via_continuation/locked_via.kicad_pcb, net
VCC: C2.1 on F.Cu with a locked F.Cu stub to a locked F.Cu-B.Cu via, and
U3.1 on F.Cu. Oracle: the via's own span (F.Cu and B.Cu) holds the other
pad's layer, so the two ends share a layer and the pre-pass must not list
the net; and route.py's run on the same board still joins the via on B.Cu.

    python3 tests/test_locked_via_swap_prepass.py
"""
import contextlib
import io
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from kicad_parser import parse_kicad_pcb  # noqa: E402
from routing_config import GridRouteConfig  # noqa: E402
from layer_swap_optimization import apply_single_ended_layer_swaps  # noqa: E402

BOARD = os.path.join(TESTS_DIR, 'fixtures', 'locked_via_continuation',
                     'locked_via.kicad_pcb')
FAILS = []


def check(name, cond, detail=''):
    if not cond:
        FAILS.append(name)
    print(('  PASS ' if cond else '  FAIL ') + name + (f'  {detail}' if detail else ''))


def main():
    with contextlib.redirect_stdout(io.StringIO()):
        pcb = parse_kicad_pcb(BOARD)
    vcc = next(nid for nid, n in pcb.nets.items() if n.name == 'VCC')
    via = next(v for v in pcb.vias if v.net_id == vcc)
    check('the fixture via is locked and spans F.Cu and B.Cu',
          via.locked and {'F.Cu', 'B.Cu'} <= set(via.layers or ()),
          f'{via.locked} {via.layers}')
    other = [p for p in pcb.pads_by_net[vcc] if p.component_ref == 'U3']
    check('the other pad is on F.Cu', other and 'F.Cu' in other[0].layers)

    cfg = GridRouteConfig(track_width=0.3, clearance=0.2, via_size=0.6,
                          via_drill=0.3, grid_step=0.1,
                          layers=['F.Cu', 'B.Cu'])
    mods, vias, segs = [], [], []
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        swaps = apply_single_ended_layer_swaps(
            pcb, cfg, [('VCC', vcc)], True, mods, vias, verbose=True,
            all_swap_segments=segs)
    text = out.getvalue()
    check('the pre-pass lists no net as needing a via',
          'needing via' not in text, text.strip()[-400:])
    check('the pre-pass applies no swap', swaps == 0 and not mods and not vias,
          f'swaps={swaps} mods={len(mods)} vias={len(vias)}')
    print()
    if FAILS:
        print(f'{len(FAILS)} FAILURE(S): {", ".join(FAILS)}')
        return 1
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
