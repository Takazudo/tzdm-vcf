#!/usr/bin/env python3
"""Tuning, resonance, phase margins and coupling with the stray capacitance of the finished board (KiCad's python + numpy, ngspice 42).

    /usr/bin/python3 hardware/tzdm-vcf-3u/test/stray.py [--check]

Without --check it reads the copper, runs the gates for tracking, resonance and phase margins of shared/sim/run.py again and
writes stray.json. --check needs no simulator: it confirms that the record belongs to the present copper and circuit.

The estimates lean to the high side. To ground: 0.1 pF per mm of track (a 0.25 mm track with ground 0.2 mm away on both
sides and on the other face has about 0.08) and 0.5 pF for every pad and via, on top of the capacitance in the chip models.
Where the gates already allow more at a node, the larger value counts.
Into the signal nodes: 0.04 pF per mm beside a 0.25 mm gap, less in proportion to a wider gap, without the shielding of
the ground copper in between; 0.02 pF where tracks cross on opposite faces.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'shared/gen'), str(HERE.parents[1] / 'shared/sim')]
import fit as F  # noqa: E402
import run as S  # noqa: E402
import spec  # noqa: E402

RECORD = HERE / 'stray.json'
TRACK, PAD = 0.1, 0.5               # pF per mm, pF per pad or via
BESIDE, GAP, CROSSING, REACH = 0.04, 0.25, 0.02, 3.0  # pF per mm at this gap in mm; pF; mm
LIMIT = 45.0
TRACK_CENTS, TOP_CENTS, FLAT_DB = 10.0, 40.0, 2.0  # limits of the gates `track` and `resonance_flat`
STEP = 5.0                          # V at a CV jack
# Nodes at the outputs of the 2164 cells, with the capacitor that takes up a charge there, and what is loud or fast around them.
NODES = {'MBP': 'C105', 'MLP': 'C108', 'SD': 'C205', 'MOUT': 'C405'}
JUMPS = ('FREQ_CV', 'RES_CV', 'GAIN_CV', 'VCR', 'VCG', 'CVDR', 'CVDG', 'SERVOR', 'SERVOG')
SIGNALS = ('IN', 'INN', 'LP', 'BP', 'HP', 'D', 'LP_J', 'BP_J', 'HP_J')          # heard at OUT when GAIN is at zero
SUPPLIES = {spec.GND, 'VCC', 'VEE', spec.P5V, spec.N5V}


def strays() -> dict[str, float]:
    """{net without its sheet: pF to ground} of every signal net."""
    import pcbnew
    board = pcbnew.LoadBoard(str(F.CAD / f'{F.L.VARIANT}.kicad_pcb'))
    out: dict[str, float] = {}
    items = [(t.GetNetname(), PAD if t.GetClass() == 'PCB_VIA' else TRACK * t.GetLength() / 1e6) for t in board.GetTracks()]
    items += [(p.GetNetname(), PAD) for f in board.GetFootprints() for p in f.Pads()]
    for net, farad in items:
        if net in S.NETS.values() and net not in SUPPLIES:
            out[spec.plain(net)] = out.get(spec.plain(net), 0.0) + farad
    return {n: round(v, 2) for n, v in sorted(out.items())}


def coupling(d: dict) -> dict[str, dict[str, float]]:
    """{node: {net: pF}} from jacks, control nets and signals into the current outputs of the cells."""
    copper: dict[str, list] = {}
    for p in d['parts'].values():
        for name, net in p['nets'].items():
            side = [F.L.F, F.L.B] if p['footprint'] in spec.THROUGH_FP else [F.L.B]
            copper.setdefault(net.split('/')[-1], []).append((F.pad(p, name), side))
    return {node: {net: c for net in dict.fromkeys(JUMPS + (SIGNALS if node == 'MOUT' else ())) if (c := _into(d, copper, node, net))} for node in NODES}


def _into(d: dict, copper: dict, node: str, net: str) -> float:
    farad = 0.0
    for a, b, width, layer in d['tracks'][node]:
        long = math.dist(a, b)
        count = max(1, math.ceil(long / 0.25))
        at = lambda k: (a[0] + (b[0] - a[0]) * k / count, a[1] + (b[1] - a[1]) * k / count)
        for k in range(count):
            piece = (at(k), at(k + 1), width, layer)
            dot = ('circle', *at(k + 0.5), width)
            near = min([F._segment_gap(piece, t) for t in d['tracks'].get(net, ()) if t[3] == layer] + [F.G.clearance(dot, shape) for shape, sides in copper[net] if layer in sides], default=math.inf)
            if near < REACH:
                farad += BESIDE * long / count * GAP / max(near, GAP)
        farad += CROSSING * sum(F._segment_gap((a, b, width, layer), t) < 0 for t in d['tracks'].get(net, ()) if t[3] != layer)
    return round(farad, 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    found, into = strays(), coupling(F.read())
    if a.check:
        record = json.loads(RECORD.read_text())
        if record['circuit_sha256'] != S.circuit_digest() or record['stray_pF'] != found or record['coupling_pF'] != into:
            print('FAIL stray.json belongs to another circuit or other tracks; run test/stray.py')
            return 1
    else:
        load = {(n.lower(), '0'): pf * 1e-12 for n, pf in found.items()}
        load |= {k: max(v, load.get(k, 0.0)) for k, v in S.STRAYS.items()}
        rest = {k: v for k, v in load.items() if k[0] not in ('sr', 'sg')}
        S.LIBRARY[:] = [S.models()]
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            run = lambda f, items: list(pool.map(f, items))
            servo = S.servo_margins(run, tuple(sorted(load[k, '0'] + 5e-12 for k in ('sr', 'sg'))), rest)
            signal = S.signal_margins(run, load)
            flat = {chip: S.flatness(run, chip, strays=load) for chip in S.CHIPS}
            cents = {chip: S.tracking(run, chip=chip, strays=load) for chip in S.CHIPS}
        low = min(servo, key=servo.get)
        record = dict(circuit_sha256=S.circuit_digest(), stray_pF=found, coupling_pF=into, phase_margin={f'servo, lowest of {len(servo)} cases': round(servo[low], 1), **signal},
                      resonance_change_dB={c: round(max(v) - min(v), 2) for c, v in flat.items()},
                      tracking_cents={c: {f'{440 * 2.0 ** n:g} Hz': round(v, 1) for n, v in r.items()} for c, r in cents.items()})
        RECORD.write_text(json.dumps(record, indent=1) + '\n')
    margins, flat = record['phase_margin'], record['resonance_change_dB']
    worst = min(margins, key=margins.get)
    middle, top = (max(abs(v) for r in record['tracking_cents'].values() for f, v in r.items() if (float(f[:-3]) > 8e3) == high) for high in (False, True))
    ok = True
    for good, text in ((margins[worst] >= LIMIT, f'phase margin {margins[worst]:.1f} degrees at the worst amplifier ({worst}), limit {LIMIT:g}'),
                       (max(flat.values()) <= FLAT_DB, f'resonance peak changes by {max(flat.values()):.2f} dB between cutoffs of 50 Hz and 15 kHz, limit {FLAT_DB:g}'),
                       (middle <= TRACK_CENTS and top <= TOP_CENTS, f'tracking within {middle:.1f} cents up to 7 kHz and {top:.1f} at 14 kHz, limits {TRACK_CENTS:g} and {TOP_CENTS:g}')):
        ok &= good
        print(f'{"PASS" if good else "FAIL"} with the stray capacitance of the tracks: {text}')
    # A fast edge puts its charge on the capacitor of the node; the resistor beside it or the filter takes it away again.
    hit = {(node, net): STEP * pf / S.R[held] / 1e12 for node, held in NODES.items() for net, pf in into[node].items() if net.endswith('_CV')}
    if hit:
        node, net = max(hit, key=hit.get)
        print(f'REPORT a {STEP:g} V edge on {net} puts at most {hit[node, net] * 1e3:.1f} mV on the output behind {node}')
    leak = sum(into['MOUT'].get(n, 0.0) for n in SIGNALS)
    print(f'REPORT coupling of the filter and input signals into the OUT amplifier: {leak:.2f} pF, or {20 * math.log10(max(2 * math.pi * 1e4 * leak * 1e-12 * S.R[S._find("out", "mout")], 1e-9)):.0f} dB at 10 kHz with GAIN at zero')
    return not ok


if __name__ == '__main__':
    raise SystemExit(main())
