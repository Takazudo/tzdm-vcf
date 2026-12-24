"""Names and signal path printed on the panel. The positions come from layout.py; panel_art.py draws the rest."""
from __future__ import annotations

import layout as L
import panel_art as A

NAMES = {'J1': 'IN', 'J2': 'FREQ CV', 'J3': 'RES CV', 'J4': 'GAIN CV', 'J5': 'LP', 'J6': 'BP', 'J7': 'HP', 'J8': 'OUT',
         'RV1': 'FREQ', 'RV2': 'RES', 'RV3': 'GAIN', 'RV4': 'CV DEPTH', 'RV5': 'CV DEPTH', 'RV6': 'CV DEPTH'}
CORE = (L.CENTRE, L.IN_Y)                   # the filter: IN from the left, OUT to the right, LP, BP and HP below


def _control(ref, x, y):
    if L.spec.placed()[ref]['footprint'] == L.spec.SLIDER_FP:
        return A.Part(ref, 'window', x, y, NAMES[ref], window=(*L.SLIDER_SLOT, L.SLIDER_SLOT[0] / 2), dy=L.SLIDER_SLOT[1] / 2 + 2.1, size=2.3)
    return A.Part(ref, 'trimmer', x, y, NAMES[ref], L.POT_BORE_D, bipolar=True, size=1.9)


PANEL = A.Panel(
    'vcf', L.PANEL_W, L.PANEL_H,
    [A.Part(r, 'out' if r in L.spec.OUTPUTS else 'in', x, y, NAMES[r], L.JACK_BORE_D, size=2.1 if 'CV' in NAMES[r] else None) for r, (x, y, _) in L.JACKS.items()]
    + [_control(r, x, y) for r, (x, y, _) in L.POTS.items()],
    [[f'RV{n}', f'RV{n + 3}', f'J{n + 1}'] for n in (1, 2, 3)] + [['J1', CORE], [CORE, 'J8'], [CORE, 'J6'], ['J5', 'J6', 'J7']])
