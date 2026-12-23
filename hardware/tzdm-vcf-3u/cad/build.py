#!/usr/bin/env python3
"""Write every generated file from layout.py (KiCad's python + trimesh).

    /usr/bin/python3 hardware/tzdm-vcf-3u/cad/build.py [--renders DIR]

--renders also writes KiCad pictures to DIR. They are for looking at and are not committed.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
CAD = Path(__file__).resolve().parent
sys.path[:0] = [str(CAD), str(CAD.parents[1] / 'shared/gen'), str(CAD.parents[1] / 'shared/panel')]
import pcbnew  # noqa: E402

import board_tools as T  # noqa: E402
import exports as X  # noqa: E402
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import panel_art as A  # noqa: E402
from panel import PANEL as FACE  # noqa: E402

PCB, PANEL = CAD / f'{L.VARIANT}.kicad_pcb', CAD / f'{L.VARIANT}-panel.kicad_pcb'
LAYERS = {L.F: pcbnew.F_Cu, L.B: pcbnew.B_Cu}


def draw_board():
    board = T.new_board(L.BOARD_T, L.VARIANT, L.REVISION, len(L.LAYERS))
    T.place_parts(board, L.VARIANT, L.positions())
    (x0, x1), (y0, y1) = L.BOARD_X, L.BOARD_Y
    T.outline(board, x0, y0, x1, y1)
    tracks, vias = L.copper()
    for net, layer, width, points in tracks:
        T.track(board, net, points, LAYERS[layer], width)
    for net, x, y in vias:
        T.via(board, net, x, y)
    T.gnd_pour(board, x0 + L.POUR_INSET, y0 + L.POUR_INSET, x1 - L.POUR_INSET, y1 - L.POUR_INSET, layers=LAYERS.values())
    silk(board)
    return board


# Names of the panel parts, the trimmer and the compensation resistor, each beside or behind its part: (text, x, y, angle)
LABELS = [
    ('IN', 7.22, 78.45, 0),
    ('FREQ CV', 5.48, 17.7, 0),
    ('RES CV', 4.1, 37.35, 0),
    ('GAIN CV', 5.55, 57.15, 0),
    ('LP', 7.2, 95.85, 0),
    ('BP', 20.2, 95.4, 0),
    ('HP', 33.12, 95.85, 0),
    ('OUT', 32.92, 78.3, 0),
    ('FREQ', 18.1, 17.7, 0),
    ('RES', 18.23, 37.5, 0),
    ('GAIN', 17.85, 57.8, 90),
    ('FREQ CV depth', 33, 17.68, 90),
    ('RES CV depth', 33.55, 29.7, 0),
    ('GAIN CV depth', 33, 57.65, 90),
    ('SCALE', 34.98, 50.7, 0),
    ('CW +', 37.2, 47.68, 90),
    ('PTC', 26.85, 64.1, 90),
    ('tzdm-vcf-3u r1', 10.8, 59.35, 90),
]
# Test points are existing pads. A short line leads from the name to its pad: (x, y, angle, line start, line end)
TEST_POINTS = {
    'VCC': (32.88, 107.5, 0, (31.07, 106.89), (30.79, 106.78)),
    'VEE': (4, 26, 0, (5.42, 26.85), (5.47, 27.12)),
    '+5V': (27.12, 94.2, 0, (28.73, 95.05), (28.77, 95.32)),
    '-5V': (16.77, 60.7, 0, (18.65, 61.37), (18.92, 61.54)),
    'GND': (20.02, 32.05, 0, (21.10, 32.91), (21.10, 33.16)),
    'VCF': (25.45, 35.72, 90, (24.60, 34.92), (24.29, 34.92)),
    'VCR': (37.08, 73.9, 0, (35.85, 73.05), (35.85, 72.73)),
    'VCG': (1.9, 30.02, 90, (2.54, 31.82), (2.67, 32.10)),
    'D': (22.65, 86.55, 0, (23.3, 86.75), (23.6, 86.75)),
}


def silk(board):
    rear = pcbnew.B_SilkS
    for text, x, y, angle in LABELS:
        T.text(board, text, x, y, angle=angle)
    for name, (x, y, angle, start, end) in TEST_POINTS.items():
        T.text(board, name, x, y, angle=angle)
        T.line(board, rear, start, end)
    for chip in ('U1', 'U2'):               # under the body: read before the chip is soldered by hand
        x, y, turn = L.PARTS[chip]
        T.text(board, f'{chip} SSI2164', x, y, angle=(turn + 90) % 180)
    x, y = 25.7, 10.4
    T.text(board, 'PANEL', x, y + 2.1)
    T.text(board, 'TOP', x, y + 3.6)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (x, y), (x + wing, y + 0.9))
    # The pin 1 ring of the header stands between RED and STRIPE.
    T.text(board, '-12 V RED', 20.05, 109.035)
    T.text(board, 'STRIPE', 12.05, 109.01)
    T.text(board, '+12 V', 27.85, 109.01)


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for ref, (x, y, _) in L.FRONT.items():
        T.npth(panel, f'B{ref}', x, y, L.BORES[T.spec.placed()[ref]['footprint']], ref)
    for ref, (x, y) in L.FIX.items():
        A.slot_on(panel, ref, x, y, L.FIX_L, L.FIX_D)
    A.print_on(panel, FACE)
    return panel


def write(board, path: Path = PCB) -> None:
    T.save(board, path, T.INTERLOCKED_JACKS)


def build() -> None:
    write(draw_board())
    T.panel_project(PANEL.with_suffix('.kicad_pro'))
    T.save(draw_panel(), PANEL, None)


def export() -> None:
    drawings, fab = CAD / 'drawings', CAD / 'fab'
    drawings.mkdir(exist_ok=True)
    fab.mkdir(exist_ok=True)
    X.gerbers(PCB, fab / 'gerber')
    X.gerbers(PANEL, fab / 'panel-gerber')
    X.bom(PCB, fab / f'{L.VARIANT}-bom.csv')
    X.placement(PCB, fab / f'{L.VARIANT}-placement.csv')
    X.assembly_drawing(PCB, drawings / f'{L.VARIANT}-assembly.svg', L.VARIANT,
                       ['Rear parts are seen from the back. U1 and U2 are soldered by hand.'])
    X.layer_svg(PCB, drawings / 'board-front-copper.svg', 'F.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-rear-copper.svg', 'B.Cu,Edge.Cuts', mirror=True)
    (drawings / 'panel-front.svg').write_text(A.svg(FACE))
    G.write_glb(PCB, A.meshes(FACE, L.BOARD_T + G.FRONT_Z), CAD / f'assembly/{L.VARIANT}-assembly.glb', X.parts(PCB), L.BOARD_T, L.PANEL_T,
                nuts=A.nut_colours(FACE))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--renders', type=Path)
    a = ap.parse_args()
    build()
    export()
    if a.renders:
        a.renders.mkdir(parents=True, exist_ok=True)
        for pcb, name in ((PCB, 'board'), (PANEL, 'panel')):
            for side, view in (('top', 'front'), ('bottom', 'rear')):
                X.render(pcb, a.renders / f'{name}-{view}.png', side, 600, 1800)


if __name__ == '__main__':
    main()
