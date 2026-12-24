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
    ('IN', 7.08, 90.6, 0),
    ('FREQ CV', 5.92, 75.9, 0),
    ('RES CV', 20.9, 78, 0),
    ('GAIN CV', 33.9, 78.9, 0),
    ('LP', 7.05, 103.95, 0),
    ('BP', 20.2, 103.35, 0),
    ('HP', 33.28, 104.25, 0),
    ('OUT', 33.22, 93, 0),
    ('FREQ', 7, 32.85, 0),
    ('RES', 23.18, 23.1, 0),
    ('GAIN', 32.85, 31.7, 90),
    ('FREQ CV depth', 7.5, 61.18, 90),
    ('RES CV depth', 20.1, 61.15, 90),
    ('GAIN CV depth', 33.3, 61.25, 90),
    ('SCALE', 15.32, 65.25, 0),
    ('CW +', 11.85, 67.18, 90),
    ('PTC', 20.15, 83.7, 0),
    ('tzdm-vcf-3u r1', 19.6, 54.9, 0),
]
# Test points are existing pads. A short line leads from the name to its pad: (x, y, angle, line start, line end)
TEST_POINTS = {
    'VCC': (6.08, 24.2, 0, (7.89, 24.81), (8.21, 24.93)),
    'VEE': (9.15, 34.8, 0, (10.88, 35.33), (11.22, 35.37)),
    '+5V': (36.98, 74.65, 0, (35.05, 75.18), (34.73, 75.22)),
    '-5V': (36.22, 80.75, 0, (35.50, 81.61), (35.50, 81.92)),
    'GND': (33.17, 50.1, 0, (34.78, 49.25), (34.82, 48.93)),
    'VCF': (12.22, 84.75, 0, (10.46, 85.18), (10.13, 85.18)),
    'VCR': (26.3, 83.62, 90, (26.52, 85.46), (26.52, 85.81)),
    'VCG': (20.15, 29.92, 90, (19.30, 31.14), (18.96, 31.14)),
    'D': (37.25, 85.85, 0, (37.40, 86.70), (37.40, 87.02)),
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
    x, y = 15.22, 10.1
    T.text(board, 'PANEL', x, y + 2.1)
    T.text(board, 'TOP', x, y + 3.6)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (x, y), (x + wing, y + 0.9))
    # The pin 1 ring of the header stands between RED and STRIPE.
    T.text(board, '-12 V', 13.7, 107.35)
    T.text(board, 'RED', 17.1, 109.01)
    T.text(board, 'STRIPE', 12.05, 109.01)
    T.text(board, '+12 V', 27.85, 109.01)


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for part in FACE.parts:
        if part.window:
            A.window_on(panel, part)
        else:
            T.npth(panel, f'B{part.ref}', part.x, part.y, L.JACK_BORE_D if part.ref in L.JACKS else L.POT_BORE_D, part.ref)
    A.screws_on(panel, FACE)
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
    X.check_placement(PCB, fab / f'{L.VARIANT}-bom.csv', fab / f'{L.VARIANT}-placement.csv')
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
