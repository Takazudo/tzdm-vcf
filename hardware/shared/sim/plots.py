#!/usr/bin/env python3
"""Draw the simulated curves of the architecture pages into doc/public/simulation/ (ngspice 42 and numpy).

    python3 hardware/shared/sim/plots.py [--check]

Every picture names the circuit it was drawn from. --check runs offline and fails when that is no longer the present circuit.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import sys

import run as S

OUT = S.HERE.parents[2] / 'doc/public/simulation'
INK, MUTED, GRID = '#1f2328', '#59636e', '#d8dee4'
COLOURS = ('#2a78d6', '#c2571a', '#3a8a4d', '#8250b4')
PICTURES = ('response.svg', 'resonance.svg', 'tracking.svg')


def panel(lines, left, top, width, height, title, x_ticks, y_ticks, x_label, y_label, log=True) -> str:
    """One chart on a light surface. lines: {name: (x, y)}; x_ticks: {value: label}; y_ticks: values. Curves are cut at the frame."""
    scale = math.log10 if log else float
    low, high = scale(min(x_ticks)), scale(max(x_ticks))
    px = lambda v: left + (scale(v) - low) / (high - low) * width
    py = lambda v: top + (max(y_ticks) - v) / (max(y_ticks) - min(y_ticks)) * height
    text = lambda a, b, s, more='': f'<text x="{a:.1f}" y="{b:.1f}" {more}>{s}</text>'
    out = [text(left, top - 34, title, f'fill="{INK}" font-weight="600"')]
    for v in y_ticks:
        out += [f'<line x1="{left}" x2="{left + width}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="{GRID if v else MUTED}"/>',
                text(left - 8, py(v) + 4, f'{v:g}', f'fill="{MUTED}" text-anchor="end"')]
    for v, label in x_ticks.items():
        out += [f'<line x1="{px(v):.1f}" x2="{px(v):.1f}" y1="{top}" y2="{top + height}" stroke="{GRID}"/>',
                text(px(v), top + height + 18, label, f'fill="{MUTED}" text-anchor="middle"')]
    out += [text(left + width / 2, top + height + 36, x_label, f'fill="{MUTED}" text-anchor="middle"'), text(left - 8, top - 12, y_label, f'fill="{MUTED}" text-anchor="end"')]
    for n, (name, (x, y)) in enumerate(lines.items()):
        inside = [(a, b) for a, b in zip(x, y) if min(x_ticks) <= a <= max(x_ticks) and min(y_ticks) <= b <= max(y_ticks)]
        points = ' '.join(f'{px(a):.1f},{py(b):.1f}' for a, b in inside)
        out.append(f'<polyline points="{points}" fill="none" stroke="{COLOURS[n]}" stroke-width="2" stroke-linejoin="round"/>')
        if len(lines) > 1:
            at = left + 8 + n * (width - 8) / len(lines)
            out += [f'<line x1="{at:.1f}" x2="{at + 18:.1f}" y1="{top - 16}" y2="{top - 16}" stroke="{COLOURS[n]}" stroke-width="3"/>', text(at + 24, top - 12, name, f'fill="{INK}"')]
    return '\n'.join(out)


def svg(name: str, width: int, height: int, title: str, body: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text('\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" font-family="system-ui, sans-serif" font-size="13">',
        f'<title>{title}</title>', f'<desc>Simulated, not measured. Circuit {S.circuit_digest()}</desc>',
        f'<rect width="{width}" height="{height}" rx="6" fill="#ffffff"/>', *body, '</svg>']) + '\n')


def main() -> int:
    if sys.argv[1:] == ['--check']:
        stale = [n for n in PICTURES if S.circuit_digest() not in (OUT / n).read_text()]
        print(f'FAIL drawn from another circuit: {stale}; run sim/plots.py' if stale else 'PASS: the simulated curves belong to this circuit')
        return bool(stale)
    S.LIBRARY[:] = [S.models()]
    hertz = {20: '20 Hz', 100: '100', 1000: '1 k', 10000: '10 k', 20000: ''}
    level = lambda **kw: {n: S.db(y) for n, y in zip(('LP', 'BP', 'HP'), S.curves(low=10, high=30e3, points=100, end=0, **kw)[1:])}
    f = S.curves(low=10, high=30e3, points=100, end=0)[0]
    at_1k = S.knob_for(1000)
    flat = level(knobs={'FREQ': at_1k, 'RES': 0.0})
    svg('response.svg', 640, 380, 'LP, BP and HP at a cutoff of 1 kHz with RES at zero, simulated', [
        panel({n: (f, y) for n, y in flat.items()}, 60, 60, 550, 260, 'Cutoff 1 kHz, RES at zero', hertz, (-60, -40, -20, 0, 20), 'Frequency', 'dB')])
    svg('resonance.svg', 640, 380, 'LP at a cutoff of 1 kHz with four settings of RES, simulated', [
        panel({f'RES {round(100 * r)} %': (f, level(knobs={'FREQ': at_1k, 'RES': r})['LP']) for r in (0.0, 0.4, 0.6, 0.75)}, 60, 60, 550, 260, 'LP, cutoff 1 kHz', hertz,
              (-60, -40, -20, 0, 20), 'Frequency', 'dB')])
    with ThreadPoolExecutor(4) as pool:
        run = lambda function, items: list(pool.map(function, items))
        rows = {f'{bw / 1e3:g} kHz cell': S.tracking(run, bandwidth=bw) for bw in (S.BANDWIDTH, 250e3, 1e6)}
    svg('tracking.svg', 640, 380, 'Error of the oscillation against exact octaves, simulated', [
        panel({n: ([440 * 2.0 ** k for k in r], list(r.values())) for n, r in rows.items()}, 60, 60, 550, 260, 'Oscillation at full RES, FREQ CV at one octave per volt', {50: '50 Hz', 100: '100', 1000: '1 k', 10000: '10 k', 15000: ''},
              (-60, -40, -20, 0, 20, 40), 'Frequency', 'cents')])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
