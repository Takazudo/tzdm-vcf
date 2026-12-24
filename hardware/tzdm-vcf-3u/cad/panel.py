"""Names and signal path printed on the panel. The positions come from layout.py; panel_art.py draws the rest."""
from __future__ import annotations

import layout as L
import panel_art as A

NAMES = {'J1': 'IN', 'J2': 'FREQ CV', 'J3': 'RES CV', 'J4': 'GAIN CV', 'J5': 'LP', 'J6': 'BP', 'J7': 'HP', 'J8': 'OUT',
         'RV1': 'FREQ', 'RV2': 'RES', 'RV3': 'GAIN', 'RV4': 'CV DEPTH', 'RV5': 'CV DEPTH', 'RV6': 'CV DEPTH'}
CORE = (L.CENTRE, L.JACKS['J1'][1])         # the filter: IN from the left, OUT to the right, LP, BP and HP below
PANEL = A.Panel(
    'vcf', L.PANEL_W, L.PANEL_H,
    [A.Part(r, 'out' if r in ('J5', 'J6', 'J7', 'J8') else 'in', x, y, NAMES[r], L.JACK_BORE_D) for r, (x, y, _) in L.JACKS.items()]
    + [A.Part(r, 'trimmer' if L.spec.POTS[r][1].startswith('small') else 'knob', x, y, NAMES[r], L.POT_BORE_D, bipolar=x == L.DEPTH_X, size=2.1 if x == L.DEPTH_X else None) for r, (x, y, _) in L.POTS.items()],
    [['J1', CORE], [CORE, 'J8'], [CORE, 'J6'], [CORE, (CORE[0] - 6.55, CORE[1] + 6.55), 'J5'], [CORE, (CORE[0] + 6.55, CORE[1] + 6.55), 'J7']])
