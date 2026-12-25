#!/usr/bin/env python3
"""Mechanical fit and placement of the committed board and panel files. Standard library only.

    python3 hardware/tzdm-vcf-3u/test/fit.py [--mutate] [--report]

Positions are read back from the .kicad_pcb files, not from layout.py. Every limit below is a calculation from drawings,
maximum part heights and project trial values; none of it is fit proof.
"""
from __future__ import annotations

import argparse
import copy
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
CAD = HERE.parent / 'cad'
sys.path[:0] = [str(CAD), str(HERE.parents[1] / 'shared/gen')]
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import spec  # noqa: E402
from core import child, children, parse  # noqa: E402

JACK, SMALL, SLIDER, POWER = (G.P[k] for k in ('jack', 'small', 'slider', 'power'))
ORIGIN = 100.0          # board_tools.ORIGIN, which needs pcbnew to import
BODY_TOL = JACK['tolerance']
POT_TOL = 0.30          # trial, on the potentiometer body
SLIDER_TOL = 0.25       # Bourns, each side of the body: +/-0.5 on the size
AXIS_ERR = 0.10         # part or card placement error, as used for tzdm-ao
ROUTE_TOL = 0.20        # routed board edge
BORE_TOL = 0.10
CARD_MAX_H = 110.0
EDGE_COPPER = 0.30
HOLE_TO_HOLE = 0.45
SCREW_HEAD_D = 6.0      # trial M3 oval head
PLUG_D, PLUG_D_WIDE = 8.0, 10.0  # trial plug barrels; only the first is a limit
PLUG_ALLOW = 0.6        # combined barrel diameter and position allowance, as used for tzdm-ao
SLIDER_LENGTH_TOL = 0.5 # Bourns, on the body depth, the lever height and the terminals
LEVER_TOL = 0.05        # Bourns, each side of the lever: +/-0.1 on the size
LEVER_OUT = 4.0         # trial: slider lever left in front of the panel for a finger
FINGER = 4.0            # trial room for a finger, as used for tzdm-osc and tzdm-sh
KNOB_ALLOW = 0.4        # trial: shaft diameter and position
WEB_MIN = 1.0           # trial panel material beside a hole
SLOT_WEB_MIN = 0.5      # trial panel material between a screw slot and the panel side
PANEL_T_TOL = 0.10      # relative
NUT_TOL = 0.10
SPARE_THREAD_MIN = 0.3  # trial: the whole nut is on the thread, with some thread left
SLOT = L.HP * L.HP_PITCH
SLOT_SIDE = (SLOT - L.PANEL_W) / 2  # half of the gap to the next panel
RAIL_Y = 9.0            # trial: rails and their screws stay above this line and below its mirror image
SOCKET_TOL = 0.075      # half of the +/-0.15 on the socket width and length
SOLDER_GAP = 0.25       # trial room between a courtyard and a pad that is soldered by hand; the courtyard adds 0.25 to the part
SHROUD_TOL = 0.15       # XUNPU drawing: +/-0.30 on the length, half of it here; the width has half as much
SIDE_GAP = 0.2          # trial room between a rear part and the side of the shroud
DECOUPLING_MAX = 3.0    # brief: 100 nF within 3 mm of the supply pin
CELL_MAX = 7.0          # trial: input resistor and stability parts of a 2164 cell to its input pin
NODE_MAX = 9.0          # trial: parts on a summing node or integrator input to their chip pin
IRON_GAP = 0.35         # trial room between a courtyard and a pin of a 2164, which is soldered by hand
TRIM_FREE = 10.0        # trial room between the SCALE trimmer and the plugged power cable
PTC_NEAR = 3.0          # trial gap between the compensation resistor and U1, the chip whose temperature it follows
WARM_APART = 20.0       # trial: that pair to the fuses and power diodes, part centres
PTC = next(r for r, p in spec.placed().items() if p['MPN'].startswith('TFPT'))
WARM = ('D1', 'D2', 'F1', 'F2')
# Nets where a small current or a stray charge is heard: longest total track (trial), and the nets of the same stage, which may run beside it.
SENSITIVE = {
    'MBP': (18.0, 'BP BP_C IBP'), 'MLP': (15.0, 'LP LP_C ILP'), 'IBP': (10.0, 'HP MBP IBP_Z'), 'ILP': (10.0, 'BP MLP ILP_Z'), 'SD': (22.0, 'D XP XN AUDIOR'),
    'MOUT': (22.0, 'DRIVE OUT AUDIOG'), 'SH': (10.0, 'HP LP INN PH'), 'SF': (30.0, 'FREQ_W SCALE_A FSUM PTC_A'), 'SR': (45.0, 'RES_W CVDR SERVOR REFR'),
    'SG': (22.0, 'GAIN_W CVDG SERVOG REFG'), 'PTC_A': (6.0, 'SF FSUM')}
QUIET = {spec.GND, 'VCC', 'VEE', spec.P5V, spec.N5V}
HELD = {'MBP', 'MLP', 'SD', 'MOUT', 'SF', 'SR', 'SG'}      # op amps hold these at 0 V, so they do not disturb each other
APART = 0.35            # trial distance from these nets to tracks of other signals on the same side of the board
PUSH = 10.0             # trial force on a knob, N
FR4_E = 18000.0         # N/mm2, lower end of common FR-4 data


def _rect(tree):
    xs, ys = [], []
    for s in children(tree, 'gr_line'):
        if child(s, 'layer')[1] == 'Edge.Cuts':
            for p in (child(s, 'start'), child(s, 'end')):
                xs.append(float(p[1]) - ORIGIN)
                ys.append(float(p[2]) - ORIGIN)
    return ('rect', min(xs), min(ys), max(xs), max(ys))


def _windows(tree) -> list:
    """Bounding boxes of the closed openings inside the outline, from left to right."""
    point = lambda p: tuple(round(float(v) - ORIGIN, 3) for v in p[1:3])
    pieces = [[point(q) for k in ('start', 'mid', 'end') if (q := child(s, k))] for kind in ('gr_line', 'gr_arc') for s in children(tree, kind) if child(s, 'layer')[1] == 'Edge.Cuts']
    loops: list[set] = []
    for piece in pieces:
        joined = [l for l in loops if l & {piece[0], piece[-1]}]
        loops = [l for l in loops if l not in joined] + [set(piece).union(*joined)]
    boxes = sorted((min(x), min(y), max(x), max(y)) for l in loops for x, y in [zip(*l)])
    return [('rect', *b) for b in boxes if b[0] > 0]


def _parts(tree):
    out = {}
    for fp in children(tree, 'footprint'):
        name = {p[1]: p[2] for p in children(fp, 'property')}
        at = [float(v) for v in child(fp, 'at')[1:]]
        ref = name['Reference']
        out[ref] = dict(ref=ref, x=at[0] - ORIGIN, y=at[1] - ORIGIN, rot=(at + [0.0])[2], value=name['Value'],
                        rear=child(fp, 'layer')[1] == 'B.Cu', footprint=fp[1].split(':')[-1],
                        nets={p[1]: (child(p, 'net') or [''])[-1] for p in children(fp, 'pad')},
                        drill=[float(child(p, 'drill')[1]) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] != 'oval'],
                        slot=[tuple(map(float, child(p, 'drill')[2:4])) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] == 'oval'])
    return out


def _tracks(tree) -> dict[str, list]:
    """{net without its sheet: [(start, end, width, layer)]}."""
    out: dict[str, list] = {}
    for t in children(tree, 'segment'):
        a, b = (tuple(float(v) - ORIGIN for v in child(t, k)[1:]) for k in ('start', 'end'))
        out.setdefault(child(t, 'net')[1].split('/')[-1], []).append((a, b, float(child(t, 'width')[1]), child(t, 'layer')[1]))
    return out


def read() -> dict:
    """Everything the checks need, from the two board files."""
    board, panel = (parse((CAD / f'{L.VARIANT}{s}.kicad_pcb').read_text()) for s in ('', '-panel'))
    thickness = lambda t: float(child(child(t, 'general'), 'thickness')[1])
    holes, parts = _parts(panel), _parts(board)
    sliders = sorted((r for r, p in parts.items() if p['footprint'] == spec.SLIDER_FP), key=lambda r: parts[r]['x'])
    return dict(card=_rect(board), face=_rect(panel), card_t=thickness(board), panel_t=thickness(panel), tracks=_tracks(board), parts=parts,
                windows=dict(zip(sliders, _windows(panel), strict=True)),
                bores={p['value']: (p['x'], p['y'], p['drill'][0]) for r, p in holes.items() if r.startswith('B')},
                fix={r: (round(p['x'], 3), round(p['y'], 3), *p['slot'][0]) for r, p in holes.items() if r.startswith('H')})


def inside(shape, rect) -> float:
    """Smallest distance from a shape to the inside of a rectangle; negative when it sticks out."""
    if shape[0] == 'circle':
        r = shape[3] / 2
        shape = ('rect', shape[1] - r, shape[2] - r, shape[1] + r, shape[2] + r)
    return min(shape[1] - rect[1], shape[2] - rect[2], rect[3] - shape[3], rect[4] - shape[4])


def solids(d: dict) -> list[dict]:
    """Every body, terminal, joint, knob and cable envelope of the module in board coordinates."""
    return [f for p in d['parts'].values() for f in G.placed_features(p, d['card_t'], d['panel_t'])]


def pad(p: dict, name: str):
    return G.place(G.pad_shape(name, p['footprint']), p['x'], p['y'], p['rot'], p['rear'])


def pads(p: dict) -> list:
    return [pad(p, n) for n in G.pads(p['footprint'])]


def middle(shape) -> tuple[float, float]:
    return (shape[1], shape[2]) if shape[0] == 'circle' else ((shape[1] + shape[3]) / 2, (shape[2] + shape[4]) / 2)


def length(d: dict, net: str) -> float:
    return sum(math.dist(a, b) for a, b, *_ in d['tracks'][net])


def _segment_gap(s, t) -> float:
    """Edge to edge distance of two straight tracks."""
    (a, b, w, _), (c, e, v, _) = s, t
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(a, b, c) * side(a, b, e) < 0 and side(c, e, a) * side(c, e, b) < 0:
        return -(w + v) / 2

    def point(p, q, r):
        dx, dy = r[0] - q[0], r[1] - q[1]
        k = ((p[0] - q[0]) * dx + (p[1] - q[1]) * dy) / ((dx * dx + dy * dy) or 1)
        k = min(1.0, max(0.0, k))
        return math.hypot(p[0] - q[0] - k * dx, p[1] - q[1] - k * dy)
    return min(point(a, c, e), point(b, c, e), point(c, a, b), point(e, a, b)) - (w + v) / 2


def apart(d: dict, one: str, two: str) -> float:
    """Smallest gap between the tracks of two nets on the same side of the board."""
    return min((_segment_gap(s, t) for s in d['tracks'][one] for t in d['tracks'].get(two, ()) if s[3] == t[3]), default=math.inf)


def others(d: dict, net: str) -> list[str]:
    """Signals that must stay away from a sensitive net."""
    return [o for o in d['tracks'] if o not in QUIET | HELD and o != net and o not in SENSITIVE[net][1].split()]


def supply_pins() -> list[tuple[str, str, str, str]]:
    """(chip, pin, capacitor, pin) of every supply pin with its own 100 nF."""
    out, nets = [], spec.nets()
    for ref, p in spec.placed().items():
        if (role := p['Role'].split())[-1] == 'decoupling':
            chip, rail = role[:2]
            out.append((chip, next(n for (r, n), net in nets.items() if r == chip and net == rail), ref, next(n for (r, n), net in nets.items() if r == ref and net == rail)))
    return out


def reach(d: dict, nets) -> float:
    """Longest way from a resistor, capacitor or diode on these nets to the nearest chip pin of its net, pad centres."""
    at = {}
    for (ref, pin), net in spec.nets().items():
        at.setdefault(spec.plain(net or ''), []).append((ref[0], middle(pad(d['parts'][ref], pin))) if ref[:2] != 'RV' else ('V', None))
    return max(min(math.dist(q, c) for k, c in at[net] if k == 'U') for net in nets for kind, q in at[net] if kind in 'RCD')


def push(d: dict, ref: str) -> tuple[float, float]:
    """(mm the board bends back, mm the shaft moves sideways at the panel front) with PUSH on a knob.

    A cantilever from the jack of the same column, which its nut holds; the jacks below help as well but do not count. The load spreads at 45 degrees from the body.
    """
    p, jacks = d['parts'][ref], [q for q in d['parts'].values() if q['footprint'] == spec.JACK_FP]
    arm = abs(min(jacks, key=lambda j: (round(abs(j['x'] - p['x'])), abs(j['y'] - p['y'])))['y'] - p['y'])
    half = SMALL['body_w'] / 2 + arm / 2
    width = min(half, p['x'] - d['card'][1]) + min(half, d['card'][3] - p['x'])
    stiff = FR4_E * width * d['card_t'] ** 3 / 12
    return PUSH * arm ** 3 / (3 * stiff), PUSH * arm ** 2 / (2 * stiff) * (G.FRONT_Z + d['panel_t'])


def measure(d: dict) -> list[tuple[str, float, float, str]]:
    """(check, nominal, what is left after the allowance, meaning of the allowance). Left over below 0 fails."""
    rows = []

    def row(name, nominal, allowance, why):
        rows.append((name, round(nominal, 3) + 0.0, round(nominal - allowance, 3) + 0.0, why))

    parts, card, face, every = d['parts'], d['card'], d['face'], solids(d)
    of = lambda fp: {r: p for r, p in parts.items() if p['footprint'] == fp}
    jacks, pots = of(spec.JACK_FP), of(spec.SMALL_FP)
    sliders = of(spec.SLIDER_FP)
    front = {**jacks, **pots, **sliders}
    f = {(s['ref'], s['name']): s for s in every}
    shape = lambda ref, name: f[ref, name]['shape']
    gap = lambda one, two: min((G.clearance(a, b) for ra, a in one for rb, b in two if ra != rb), default=math.inf)
    named = lambda refs, *names: [(r, shape(r, n)) for r in refs for n in names]
    copper = lambda refs: [(r, c) for r in refs for c in pads(parts[r])]
    terminals = lambda refs: [(s['ref'], s['shape']) for s in every if s['ref'] in refs and s['name'].startswith('terminal')]

    # Parts on the front of the board
    row('jack body to the next jack body', gap(named(jacks, 'body'), named(jacks, 'body')), 2 * BODY_TOL + 2 * AXIS_ERR, 'body 0.15 and position 0.10, both jacks')
    row('jack body to the next jack pad copper', gap(named(jacks, 'body'), copper(jacks)), BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('jack body to a potentiometer body', gap(named(jacks, 'body'), named(pots, 'body')), BODY_TOL + POT_TOL / 2 + 2 * AXIS_ERR, 'bodies 0.15 and 0.15, position 0.10 both')
    row('potentiometer body to the next potentiometer body', gap(named(pots, 'body'), named(pots, 'body')), POT_TOL + 2 * AXIS_ERR, 'bodies 0.15, position 0.10, both')
    row('potentiometer body to the next terminal pad', gap(named(pots, 'body'), [(r, pad(p, n)) for r, p in pots.items() for n in '123']), POT_TOL / 2 + AXIS_ERR, 'body 0.15, position 0.10')
    row('jack or potentiometer body to another part\'s pad copper', min(gap(named(jacks, 'body'), copper([*pots, *sliders, 'P1'])), gap(named(pots, 'body'), copper([*jacks, *sliders, 'P1']))),
        BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('slider body to the next slider body', gap(named(sliders, 'body'), named(sliders, 'body')), 2 * SLIDER_TOL + 2 * AXIS_ERR, 'bodies 0.25, position 0.10, both')
    row('slider body to a jack or potentiometer body', gap(named(sliders, 'body'), named([*jacks, *pots], 'body') + named(jacks, 'sleeve-tab')), SLIDER_TOL + BODY_TOL + 2 * AXIS_ERR, 'bodies 0.25 and 0.15, position 0.10 both')
    row('slider body to another part\'s pad copper', gap(named(sliders, 'body'), copper([*front, 'P1'])), SLIDER_TOL + AXIS_ERR, 'body 0.25, position 0.10')
    row('hole of one part to a hole of the next', gap(terminals([*front, 'P1']), terminals([*front, 'P1'])), HOLE_TO_HOLE, 'hole to hole 0.45')
    row('pad copper to the card edge', min(inside(c, card) for _, c in copper(parts)), EDGE_COPPER, 'copper to edge 0.30')
    row('front bodies inside the card', min(inside(s, card) for _, s in named(front, 'body')), SLIDER_TOL, 'body 0.25 at most')

    # Card and panel outline
    sides = lambda s: min(s[1] - face[1], face[3] - s[3])
    row('card height below 110', CARD_MAX_H - (card[4] - card[2]), ROUTE_TOL, 'routed edge 0.20')
    row('card inside the 40.64 slot', sides(card) + SLOT_SIDE, ROUTE_TOL + AXIS_ERR, 'routed edge 0.20, position 0.10')
    row('card away from the rails', min(card[2] - RAIL_Y, (face[4] - RAIL_Y) - card[4]), ROUTE_TOL / 2 + AXIS_ERR, 'trial rail line 9.0 from both panel ends, edge 0.10, position 0.10')
    row('panel width inside 8HP', SLOT - (face[3] - face[1]), 0.0, 'none')

    # Panel holes
    if set(d['bores']) != set(front) - set(sliders) or set(d['windows']) != set(sliders) or {r: h[2:] for r, h in d['fix'].items()} != dict.fromkeys(L.FIX, (L.FIX_L, L.FIX_D)):
        raise SystemExit('FAIL panel holes do not match the front parts and two screw slots')
    hole = lambda r: d['bores'][r][:2] if r in d['bores'] else middle(d['windows'][r])
    off = lambda r: max(abs(a - parts[r][k]) for a, k in zip(hole(r), 'xy'))
    row('panel hole centre to part axis (0.01 limit)', 0.01 - max(map(off, front)), 0.0, 'none')
    radial = lambda refs, dia: min((d['bores'][r][2] - dia) / 2 - off(r) for r in refs)
    row('jack thread in its panel hole, radial', radial(jacks, JACK['thread_d']), (BORE_TOL + BODY_TOL) / 2 + AXIS_ERR, 'hole 0.10 and thread 0.15 on diameter, position 0.10')
    row('jack step beyond the edge of its panel hole, at the corners', math.hypot(JACK['step_w'], JACK['step_l']) / 2 - max(d['bores'][r][2] for r in d['bores'] if r.startswith('J')) / 2,
        (L.JACK_BORE_D - JACK['thread_d'] + BORE_TOL) / 2 + BODY_TOL + 0.5, 'thread at the side of its hole 0.55, step 0.15, trial 0.5')
    row('potentiometer shaft in its panel hole, radial', radial(pots, SMALL['shaft_d']), BORE_TOL / 2 + 2 * AXIS_ERR, 'hole 0.10 on diameter, position 0.20')
    spare = lambda axis: min((d['windows'][r][3 + axis] - d['windows'][r][1 + axis]) / 2 - half[axis] - off(r) for r in sliders)
    half = SLIDER['lever_w'] / 2, (SLIDER['travel'] + SLIDER['lever_base_l']) / 2
    row('slider lever to the side of its slot', spare(0), BORE_TOL / 2 + LEVER_TOL + 2 * AXIS_ERR, 'slot 0.05, lever 0.05, position 0.20')
    row('slider lever to the end of its slot', spare(1), BORE_TOL / 2 + LEVER_TOL + SLIDER_TOL + 2 * AXIS_ERR, 'slot 0.05, lever 0.05, travel 0.25, position 0.20; lever with its 6.6 foot')
    circle = lambda x, y, dia: ('circle', x, y, dia)
    bores = [circle(*h) for h in d['bores'].values()]
    slots = [('rect', x - length / 2, y - width / 2, x + length / 2, y + width / 2) for x, y, length, width in d['fix'].values()]
    pairs = lambda shapes: min(G.clearance(a, b) for i, a in enumerate(shapes) for b in shapes[:i])
    openings = bores + list(d['windows'].values())
    row('panel material beside a hole', min(inside(h, face) for h in openings), WEB_MIN - BORE_TOL / 2, 'trial minimum 1.0')
    row('panel material beside a screw slot', min(inside(s, face) for s in slots), SLOT_WEB_MIN + BORE_TOL / 2, 'trial minimum 0.5 at the round end of the slot')
    row('panel material between holes', pairs(openings + slots), WEB_MIN, 'trial minimum 1.0')

    # In front of the panel
    heads = [circle(x + k * (length - width) / 2, y, SCREW_HEAD_D) for x, y, length, width in d['fix'].values() for k in (-1, -0.5, 0, 0.5, 1)]    # anywhere along the slot
    nuts = [s for _, s in named(jacks, 'washer')]
    knobs, slides = [s for _, s in named(pots, 'knob')], slide_sweeps(d)
    across = lambda one, two: min(G.clearance(a, b) for a in one for b in two)
    plugs = {w: [circle(p['x'], p['y'], w) for p in jacks.values()] for w in (PLUG_D, PLUG_D_WIDE)}
    row('screw head inside the panel sides, middle of the slot', min(sides(('rect', x - SCREW_HEAD_D / 2, 0, x + SCREW_HEAD_D / 2, 0)) for x, *_ in d['fix'].values()), AXIS_ERR, 'position 0.10')
    row('screw head to a washer, knob, slider slot or 8 mm plug', across(heads, nuts + knobs + list(d['windows'].values()) + plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    row('washer inside the panel sides', min(sides(('rect', s[1] - s[3] / 2, 0, s[1] + s[3] / 2, 0)) for s in nuts), AXIS_ERR, 'position 0.10')
    row('knob inside the panel sides', min(sides(('rect', s[1] - s[3] / 2, 0, s[1] + s[3] / 2, 0)) for s in knobs), KNOB_ALLOW, 'trial 0.4')
    row('knob to the next knob', pairs(knobs), 2 * KNOB_ALLOW, 'trial 0.4 both')
    row('knob to a washer', min(G.clearance(a, b) for a in knobs for b in nuts), KNOB_ALLOW, 'trial 0.4')
    row('knob to an 8 mm plug', min(G.clearance(a, b) for a in knobs for b in plugs[PLUG_D]), KNOB_ALLOW + PLUG_ALLOW / 2, 'trial 0.4 and 0.3')
    row('slider lever to a washer', across(slides, nuts), AXIS_ERR * 2 + LEVER_TOL, 'position 0.10 both, lever 0.05')
    row('slider lever to a knob', across(slides, knobs), FINGER, 'trial 4.0 for a finger')
    row('slider lever to the next slider lever', pairs(slides), FINGER, 'trial 4.0 for a finger')
    row('slider lever to an 8 mm plug', across(slides, plugs[PLUG_D]), FINGER, 'trial 4.0 for a finger, over the whole travel')
    row('8 mm plug to the next plug, in both directions', pairs(plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    xs = lambda refs: [parts[r]['x'] for r in refs]
    beside = lambda w: min(xs(jacks)) + SLOT - max(p['x'] + (w + G.P[G.KIND[p['footprint']]]['knob_d']) / 2 for p in pots.values())
    row('knob to an 8 mm plug of the same module next door', beside(PLUG_D), KNOB_ALLOW + PLUG_ALLOW / 2, 'trial 0.4 and 0.3')
    row('8 mm plug to a plug of the same module next door', min(xs(jacks)) + SLOT - max(xs(jacks)) - PLUG_D, PLUG_ALLOW, 'trial 0.6')
    row('slider lever to a slider lever of the same module next door', min(xs(sliders)) + SLOT - max(xs(sliders)) - SLIDER['lever_w'], FINGER, 'trial 4.0 for a finger')

    # Rear parts, header and cable
    package = [(s['ref'], s['shape']) for s in every if s['name'] == 'package']
    shroud, cable = shape('P1', 'insulator'), shape('P1', 'idc-socket')
    row('rear part to a pad soldered by hand', gap(package, copper([*front, 'P1'])), SOLDER_GAP, 'trial 0.25 from the courtyard')
    row('rear part to the next rear part', gap(package, package), 0.0, 'courtyards, none')
    row('rear parts inside the card', min(inside(s, card) for _, s in package), 0.0, 'courtyards, none')
    row('shroud inside the card', inside(shroud, card), SHROUD_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('shroud to a pad soldered from the rear', gap([('P1', shroud)], copper(front)), SHROUD_TOL / 2 + SOLDER_GAP, 'body 0.075, trial 0.25')
    row('rear part beside the shroud', gap(package, [('P1', shroud)]), SHROUD_TOL + SIDE_GAP, 'body 0.15, trial 0.2')
    row('tallest surface-mount part below the shroud', POWER['body_depth'] - max(G.HEIGHTS[p['footprint']] + p.get('raised', 0) for p in parts.values() if p['footprint'] in G.HEIGHTS), 1.0, 'maximum part height, trial 1.0')
    hit = G.conflicts(every)
    row('colliding bodies, terminals, knobs and cable in this module' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    shift = lambda s: ('rect', s[1] + SLOT, s[2], s[3] + SLOT, s[4]) if s[0] == 'rect' else ('circle', s[1] + SLOT, *s[2:])
    hit = [c for c in G.conflicts(every + [dict(s, ref='next ' + s['ref'], shape=shift(s['shape'])) for s in every]) if c.count('next ') == 1]
    row('collisions with the same module next door' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    row('cable socket inside the panel sides', sides(cable), SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')
    row('cable socket above the lower rail line', face[4] - RAIL_Y - cable[4], SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')
    row('SCALE trimmer away from the plugged power cable', gap([(r, s) for r, s in package if r == spec.TRIMMER], [('P1', cable)]), TRIM_FREE, 'trial 10')

    # Electrical placement
    row('100 nF within 3 mm of its supply pin', DECOUPLING_MAX - max(G.clearance(pad(parts[a], m), pad(parts[b], n)) for a, m, b, n in supply_pins()), 0.0, 'between pad edges')
    row('input parts of every 2164 cell within 7 mm of their pin', CELL_MAX - reach(d, ('IBP', 'ILP', 'REFR', 'AUDIOR', 'REFG', 'AUDIOG')), 0.0, 'pad centres')
    row('parts on the integrator inputs and signal summing nodes within 9 mm of their pin', NODE_MAX - reach(d, ('MBP', 'MLP', 'SH', 'PH', 'SD', 'MOUT')), 0.0, 'pad centres')
    centre = lambda r: (parts[r]['x'], parts[r]['y'])
    package_of = {r: s for r, s in package}
    row('temperature compensation resistor beside U1', PTC_NEAR - G.clearance(package_of[PTC], package_of['U1']), 0.0, 'gap between courtyards')
    row('that resistor and U1 away from the fuses and power diodes', min(math.dist(centre(a), centre(b)) for a in (PTC, 'U1') for b in WARM), WARM_APART, 'trial 20 between part centres')
    chips = [r for r, p in parts.items() if p['footprint'] == spec.LINES['vca'][2]]
    row('rear part to a pin of a 2164, soldered by hand', gap([k for k in package if k[0] not in chips], copper(chips)), IRON_GAP, 'trial 0.35 from the courtyard')
    last = lambda p, pin: p['nets'][pin].split('/')[-1]
    row('clockwise end of every potentiometer at the right, terminals down',
        min(middle(pad(p, '3'))[0] - middle(pad(p, '1'))[0] if middle(pad(p, '2'))[1] > p['y'] and (last(p, '1'), last(p, '2'), last(p, '3')) == spec.POTS[r][2:] else -1.0 for r, p in pots.items()),
        0.0, 'seen from the front, clockwise moves the wiper to terminal 3: +5 V or the CV jack; terminal 1 is on GND')
    row('sliders with their high end at the top and the lamp anode at pin B',
        min(middle(pad(p, '1'))[1] - middle(pad(p, '3'))[1] if (last(p, '1'), last(p, '2'), last(p, '3')) == spec.POTS[r][2:] and last(p, 'B').endswith('_B') and last(p, 'E').endswith('_E') and 'unconnected' in p['nets']['L']
            else -1.0 for r, p in sliders.items()), 0.0, 'terminal 1 is on GND, so up is more; the dummy pin L stays free')
    trim = parts[spec.TRIMMER]
    row('SCALE trimmer: clockwise shortens it, more octaves per volt', 0.0 if (last(trim, '1'), last(trim, '2'), last(trim, '3')) == ('SCALE_A', 'SCALE_A', 'SF') else -1.0, 0.0,
        'wiper towards terminal 3, Bourns drawing')
    for net, (limit, _) in SENSITIVE.items():
        row(f'{net} shorter than {limit:g} mm', limit - length(d, net), 0.0, 'all tracks of the net')
    row('sensitive nets to tracks of other signals on the same side', min(apart(d, n, o) for n in SENSITIVE for o in others(d, n)), APART, 'trial 0.35')
    row('shaft inside its hole with 10 N on the knob', radial(pots, SMALL['shaft_d']) - max(push(d, r)[1] for r in pots), BORE_TOL / 2 + 2 * AXIS_ERR,
        'hole 0.10 on diameter, position 0.20; board bent as a cantilever from the nuts')

    # Stack
    row('drawn panel thickness', 0.001 - abs(d['panel_t'] - L.PANEL_T), 0.0, 'none')
    row('drawn card thickness', 0.001 - abs(d['card_t'] - L.BOARD_T), 0.0, 'none')
    row('shortest terminal beyond the card rear', min(p['terminal_len'] for p in (JACK, SMALL, POWER)) - d['card_t'], 0.25 + d['card_t'] * 0.1 + 0.5,
        'terminal 0.25, card 10 %, trial 0.5 solder length')
    row('shortest slider terminal beyond the card rear', SLIDER['terminal_len'] - d['card_t'], SLIDER_LENGTH_TOL + d['card_t'] * 0.1 + 0.5, 'terminal 0.50, card 10 %, trial 0.5 solder length')
    row('jack bodies seat on the panel before the sliders', G.FRONT_Z - SLIDER['body_depth'], BODY_TOL + SLIDER_LENGTH_TOL, 'bodies 0.15 and 0.50')
    row('jack bodies seat on the panel before the potentiometers', G.FRONT_Z - SMALL['collar_h'], BODY_TOL + POT_TOL, 'bodies 0.15 and 0.30')
    for t in (L.PANEL_T,):
        row(f'spare thread in front of the nut, {t} panel', JACK['bushing_h'] - JACK['collar_h'] - t - JACK['washer_h'] - JACK['nut_h'],
            BODY_TOL + t * PANEL_T_TOL + NUT_TOL + SPARE_THREAD_MIN, 'thread 0.15, panel 10 %, nut 0.10, trial 0.3 left')
        out, tol = SLIDER['body_depth'] + SLIDER['lever_h'] - G.FRONT_Z - t, BODY_TOL + t * PANEL_T_TOL
        row(f'slider lever in front of the panel, {t} panel', out, tol + 2 * SLIDER_LENGTH_TOL + LEVER_OUT, 'jack 0.15, panel 10 %, slider body and lever 0.50 each, trial 4.0 for a finger')
        row(f'lamp window of the lever in front of the panel, {t} panel', out - SLIDER['window_h'], tol + 2 * SLIDER_LENGTH_TOL, 'jack 0.15, panel 10 %, slider body and lever 0.50 each')
    return rows


def slide_sweeps(d: dict) -> list:
    """Area over which each slider lever moves."""
    return [G.place(G._box(SLIDER['lever_w'], SLIDER['lever_l'] + SLIDER['travel']), p['x'], p['y'], p['rot']) for p in d['parts'].values() if p['footprint'] == spec.SLIDER_FP]


def reported(d: dict) -> list[str]:
    """Values without a pass limit."""
    f = {(s['ref'], s['name']): s for s in solids(d)}
    deep = lambda name: G.FRONT_Z - f['P1', name]['z'][0]
    cable = f['P1', 'idc-socket']['shape']
    jacks = sorted((p['x'], p['y']) for p in d['parts'].values() if p['footprint'] == spec.JACK_FP)
    pots = [(p['x'], p['y']) for p in d['parts'].values() if p['footprint'] in spec.POT_FPS]
    near = {n: sorted((round(apart(d, n, o), 2), o) for o in others(d, n) if apart(d, n, o) < 3) for n in SENSITIVE}
    between = min(math.dist(a, b) for i, a in enumerate(jacks) for b in jacks[:i])
    knob = min(math.dist(a, b) for a in jacks for b in pots)
    door = min(x for x, _ in jacks) + SLOT - max(x for x, _ in pots)
    half = (PLUG_D_WIDE + SMALL['knob_d']) / 2
    bend = {r: push(d, r) for r, p in d['parts'].items() if p['footprint'] in spec.POT_FPS}
    worst = max(bend, key=lambda r: bend[r][0])
    return [f'depth behind the panel: {deep("insulator"):.1f} to the shroud, {deep("idc-socket"):.1f} to the top of the mated cable socket, '
            f'{deep("cable-bend"):.1f} with the {POWER["bend"]:.0f} mm trial cable bend',
            f'cable socket X {cable[1]:.2f} to {cable[3]:.2f}, Y {cable[2]:.2f} to {cable[4]:.2f}: {d["face"][4] - cable[4]:.2f} above the lower panel end',
            f'10 mm plugs: {between - PLUG_D_WIDE:.2f} between the closest plugs, {knob - half:.2f} to a {SMALL["knob_d"]:g} mm shaft, {door - half:.2f} to a shaft of the same module next door',
            f'{PUSH:g} N on {worst}: the board bends back {bend[worst][0]:.2f} mm, the shaft moves {bend[worst][1]:.2f} mm sideways at the panel',
            *(f'{n}: {length(d, n):.1f} mm of track; nearest on the same side: ' + (', '.join(f'{o} {g:.2f}' for g, o in near[n][:5]) or 'nothing within 3 mm') for n in SENSITIVE)]


def failures(d: dict) -> list[str]:
    return [f'{name}: {left:+.3f} left' for name, _, left, _ in measure(d) if left < -1e-6]


def _part(d, ref, dx=0.0, dy=0.0, bore=True, **fields):
    p = d['parts'][ref]
    d['parts'][ref] = dict(p, **{'x': p['x'] + dx, 'y': p['y'] + dy, **fields})
    if bore and ref in d['bores']:
        x, y, dia = d['bores'][ref]
        d['bores'][ref] = (x + dx, y + dy, dia)
    if bore and ref in d['windows']:
        _, x0, y0, x1, y1 = d['windows'][ref]
        d['windows'][ref] = ('rect', x0 + dx, y0 + dy, x1 + dx, y1 + dy)


def _set(d, key, **fields):
    names = ('_', 'x0', 'y0', 'x1', 'y1')
    d[key] = tuple(fields.get(n, v) for n, v in zip(names, d[key]))


def _hole(d, ref, dia):
    d['bores'][ref] = (*d['bores'][ref][:2], dia)


def _window(d, ref, by_x=0.0, by_y=0.0):
    _, x0, y0, x1, y1 = d['windows'][ref]
    d['windows'][ref] = ('rect', x0 - by_x, y0 - by_y, x1 + by_x, y1 + by_y)


def _track(d, net, *points, layer=L.F):
    d['tracks'][net] = [*d['tracks'][net], *((a, b, 0.25, layer) for a, b in zip(points, points[1:]))]


def _swap_ends(d, ref):
    nets = d['parts'][ref]['nets']
    _part(d, ref, nets={**nets, '1': nets['3'], '3': nets['1']})


def _many(d, refs, **kw):
    for r in refs.split():
        _part(d, r, **kw)


CVS, DEPTHS = 'J2 J3 J4', 'RV4 RV5 RV6'
def _slot(d, ref, dx=0.0, dy=0.0):
    x, y, *size = d['fix'][ref]
    d['fix'][ref] = (x + dx, y + dy, *size)


MUTATIONS = {
    'overlapping jacks': ('jack body to the next jack body', lambda d: _part(d, 'J6', dx=-3.8)),
    'jacks too close to each other\'s pads': ('next jack pad copper', lambda d: _part(d, 'J5', dy=-6.0)),
    'potentiometers that stand together': ('next potentiometer body', lambda d: _part(d, 'RV5', dx=-4.5)),
    'potentiometer terminals under the next body': ('next terminal pad', lambda d: _part(d, 'RV5', dx=-7.0, dy=-7.0)),
    'a potentiometer against the jacks': ('jack body to a potentiometer body', lambda d: _part(d, 'RV5', dy=6.0)),
    'a slider against the next': ('next slider body', lambda d: _part(d, 'RV2', dx=4.0)),
    'a slider against a potentiometer': ('slider body to a jack', lambda d: _part(d, 'RV2', dy=1.0)),
    'jack pins under a slider': ('slider body to another part', lambda d: _part(d, 'J2', dy=-20.0)),
    'a header under a jack': ('another part\'s pad copper', lambda d: _part(d, 'P1', dy=-10.5)),
    'holes that meet': ('hole of one part', lambda d: _part(d, 'RV5', dx=-4.0)),
    'potentiometers moved left': ('pad copper to the card edge', lambda d: _many(d, DEPTHS, dx=-1.5)),
    'a slider past the card side': ('front bodies inside the card', lambda d: _part(d, 'RV1', dy=-0.5)),
    'a card that is too tall': ('card height', lambda d: _set(d, 'card', y1=d['card'][4] + 0.2)),
    'a card that is too wide': ('card inside the 40.64 slot', lambda d: _set(d, 'card', x1=d['card'][3] + 0.3)),
    'a card at the rail': ('card away from the rails', lambda d: _set(d, 'card', y0=9.1)),
    'a panel wider than 8HP': ('panel width', lambda d: _set(d, 'face', x1=40.8)),
    'a shifted panel hole': ('panel hole centre', lambda d: _part(d, 'J3', dx=0.1, bore=False)),
    'a small jack hole': ('jack thread', lambda d: _hole(d, 'J3', 6.2)),
    'a wide jack hole': ('jack step', lambda d: _hole(d, 'J3', 9.0)),
    'a small shaft hole': ('potentiometer shaft', lambda d: _hole(d, 'RV5', 6.4)),
    'a shifted slider slot': ('panel hole centre', lambda d: _part(d, 'RV2', dy=0.1, bore=False)),
    'a narrow slider slot': ('side of its slot', lambda d: _window(d, 'RV1', by_x=-0.3)),
    'a short slider slot': ('end of its slot', lambda d: _window(d, 'RV3', by_y=-0.3)),
    'a large shaft hole': ('panel material beside a hole', lambda d: _hole(d, 'RV4', 13.0)),
    'a hole beside a hole': ('panel material between', lambda d: _window(d, 'RV2', by_y=6.0)),
    'a screw slot at the side': ('beside a screw slot', lambda d: _slot(d, 'H2', dx=-0.5)),
    'a screw slot near a front part': ('screw head to a washer', lambda d: _slot(d, 'H1', dy=12.0)),
    'a washer past the panel side': ('washer inside', lambda d: _many(d, CVS, dx=-3.2)),
    'a knob past the panel side': ('knob inside', lambda d: _many(d, DEPTHS, dx=4.2)),
    'knobs that touch': ('knob to the next knob', lambda d: _part(d, 'RV5', dx=7.0)),
    'a knob over a washer': ('knob to a washer', lambda d: _part(d, 'RV5', dy=9.0)),
    'a knob against a plug': ('knob to an 8 mm plug:', lambda d: _part(d, 'RV5', dy=8.4)),
    'plugs that touch in one row': ('8 mm plug to the next plug', lambda d: _part(d, 'J3', dx=-5.0)),
    'plugs that touch in a column': ('8 mm plug to the next plug', lambda d: _part(d, 'J5', dy=-9.2)),
    'a knob against the module next door': ('knob to an 8 mm plug of the same module next door', lambda d: _many(d, DEPTHS, dx=7.0)),
    'a plug against the module next door': ('plug to a plug of the same module next door', lambda d: _part(d, 'J4', dx=6.0)),
    'levers side by side': ('next slider lever', lambda d: _part(d, 'RV2', dx=-7.5)),
    'a lever at a washer': ('slider lever to a washer', lambda d: _part(d, 'J2', dy=-23.0)),
    'a lever at a plug': ('slider lever to an 8 mm plug', lambda d: _part(d, 'J2', dy=-20.0)),
    'a lever at a knob': ('slider lever to a knob', lambda d: _part(d, 'RV4', dy=-5.0)),
    'a lever against the module next door': ('slider lever of the same module', lambda d: _part(d, 'RV3', dx=9.0)),
    'a part on a slider joint': ('rear part to a pad soldered by hand', lambda d: _part(d, 'C1', x=5.75, y=12.15)),
    'two rear parts on each other': ('next rear part', lambda d: _part(d, 'C109', x=d['parts']['C108']['x'], y=d['parts']['C108']['y'])),
    'a part past the card side': ('rear parts inside', lambda d: _part(d, 'D401', x=1.0)),
    'a shroud past the card end': ('shroud inside the card', lambda d: _part(d, 'P1', dy=0.4)),
    'a shroud at the output jacks': ('shroud to a pad', lambda d: _part(d, 'P1', dy=-9.5)),
    'a diode against the shroud': ('beside the shroud', lambda d: _part(d, 'D1', dx=-1.5)),
    'a tall rear part': ('tallest surface-mount part', lambda d: _part(d, 'C2', raised=7.0)),
    'a header behind the jack joints': ('colliding bodies', lambda d: _part(d, 'P1', dy=-20.0)),
    'a module that reaches next door': ('collisions with the same module next door', lambda d: _part(d, 'RV6', dx=7.0)),
    'a cable past the panel side': ('cable socket inside', lambda d: _part(d, 'P1', dx=12.5)),
    'a cable at the rail': ('lower rail line', lambda d: _part(d, 'P1', dy=2.3)),
    'a trimmer under the power cable': ('SCALE trimmer away', lambda d: _part(d, 'RV7', dy=53.0)),
    'a distant 100 nF capacitor': ('100 nF within', lambda d: _part(d, 'C110', dx=-3.0)),
    'a distant integrator resistor': ('input parts of every 2164', lambda d: _part(d, 'R108', dy=-9.0)),
    'a distant integrator capacitor': ('parts on the integrator inputs', lambda d: _part(d, 'C108', dx=12.0)),
    'a compensation resistor far from U1': ('beside U1', lambda d: _part(d, PTC, dy=-3.0)),
    'a fuse beside U1': ('away from the fuses', lambda d: _part(d, 'F2', dy=-32.0)),
    'a part at the pins of a 2164': ('pin of a 2164', lambda d: _part(d, 'C105', x=13.0, y=95.9)),
    'a potentiometer with swapped ends': ('clockwise end', lambda d: _swap_ends(d, 'RV5')),
    'a potentiometer turned around': ('clockwise end', lambda d: _part(d, 'RV5', rot=180.0)),
    'a slider with swapped ends': ('high end at the top', lambda d: _swap_ends(d, 'RV2')),
    'a slider turned around': ('high end at the top', lambda d: _part(d, 'RV1', rot=180.0)),
    'a depth knob on another CV jack': ('clockwise end', lambda d: _part(d, 'RV5', nets=d['parts']['RV4']['nets'])),
    'a trimmer that turns the wrong way': ('SCALE trimmer: clockwise', lambda d: _part(d, 'RV7', nets={'1': 'SF', '2': 'SF', '3': 'SCALE_A'})),
    'a long integrator input': ('MBP shorter', lambda d: _track(d, 'MBP', (38.0, 20.0), (38.0, 32.0))),
    'a long resonance summing node': ('SD shorter', lambda d: _track(d, 'SD', (38.0, 20.0), (38.0, 32.0))),
    'a jack track beside an integrator input': ('sensitive nets to tracks', lambda d: d['tracks'].update(GAIN_CV=[*d['tracks']['GAIN_CV'], ((a := d['tracks']['MLP'][0])[0], a[1], 0.2, a[3])])),
    'a springy card': ('10 N on the knob', lambda d: d.update(card_t=1.2)),
    'a thick panel': ('drawn panel thickness', lambda d: d.update(panel_t=3.0)),
    'a thick card': ('beyond the card rear', lambda d: d.update(card_t=3.0)),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mutate', action='store_true')
    ap.add_argument('--report', action='store_true', help='print every value as a Markdown table')
    a = ap.parse_args()
    good = read()
    rows = measure(good)
    if a.report:
        print('| Check | Nominal | Left after allowance | Allowance |\n| --- | --- | --- | --- |')
        for name, nominal, left, why in rows:
            print(f'| {name[0].upper() + name[1:]} | {nominal:.3f} | {left:.3f} | {why} |')
    for line in reported(good):
        print('REPORT', line)
    if bad := failures(good):
        print('\n'.join(f'FAIL {b}' for b in bad))
        return 1
    print(f'PASS fit: {len(rows)} checks on the committed board and panel')
    for label, (want, change) in MUTATIONS.items() if a.mutate else ():
        d = copy.deepcopy(good)
        change(d)
        hit = [f for f in failures(d) if want in f]
        if not hit:
            print(f'FAIL accepts {label}: {failures(d)}')
            return 1
        print(f'PASS rejects {label}: {hit[0]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
