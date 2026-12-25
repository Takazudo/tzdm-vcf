# Shared hardware

| Path | Purpose |
| --- | --- |
| `gen/spec.py` | Parts, sheets and nets: the only circuit source |
| `gen/generate.py` | Writes the schematics and project file (`--check` compares) |
| `gen/library.py` | Symbols, footprints and package models (`--check` compares with the receipt; `--sources DIR` rebuilds from checkouts of tzdm-mix4, tzdm-ar and tzdm-osc) |
| `gen/verify.py` | ERC and circuit rules (`--mutate` proves that faults are rejected) |
| `gen/board_tools.py` | Board building: part placement on both sides, tracks, vias, ground pour, silk, panel holes, stable save, DRC |
| `panel/` | Panel generator, an unchanged copy from [tzdm-central](https://github.com/Takazudo/tzdm-central/tree/main/panels). `python3 hardware/shared/panel/sync.py --check` compares it. Change it in central, not here |
| `gen/exports.py` | Review Gerbers, parts list, placement file, assembly drawing, layer SVG, render |
| `gen/model_geometry.py` | Jack, pot, header, socket and cable shapes from their drawings, clearance and conflict helpers, assembly GLB, CAD receipts |
| `sim/run.py` | ngspice gates of the whole circuit; writes `sim/results.json`. Name gates to run only those |
| `sim/plots.py` | The simulated curves of the architecture pages (`--check` compares the circuit) |

Run with KiCad 10.0.9, `/usr/bin/python3` (for `pcbnew`), numpy 2.5.3 and trimesh 5.2.6. The simulation needs ngspice 42.

## Blocks that other modules can copy

- `frequency_control()` in `gen/spec.py` is an exponential control for 2164 cells with temperature compensation and an exact stop at the
  highest cutoff. The [FREQ control page](../../doc/src/content/docs/architecture/frequency-control.mdx) has the law and the list of files.
- `amplifier()`, `cell_input()` and `cv_depth()` come from tzdm-mix4. This module uses the amplifier for GAIN and RES.
  See the [amplifier page](../../doc/src/content/docs/architecture/linear-amplifier.mdx).

## Frame and sides

Front view, millimetres, X right, Y down, origin at the top left corner of the panel. Board files are shifted by
`board_tools.ORIGIN` (100, 100). Jacks and pots are on the front, every other part is on the rear. A rear part mirrors its
local Y before it turns, as KiCad stores it: `model_geometry.xform()`.

## Simulation

`sim/run.py --check` runs offline and fails when the circuit has changed after the recorded run. The full run downloads the OPAx197
model from TI and checks its hash. TI does not allow the model to be redistributed, so never commit it here.

- The simulator finds no operating point with the TI model in every place. It is used for the amplifier under test, and a simple
  10 MHz model everywhere else.
- No maker's model of the 2164 was used. Ours is written from the data sheet figures: law, bandwidth, control input resistance,
  offset current, noise and matching. It has no distortion.
- `diodes.lib` holds fits to data sheet curves, not maker models.

## Holds

The jack holes come from the maker's drawing; no real jack has been tried in them. The footprint is a copy of the
central one: change it in [tzdm-central](https://github.com/Takazudo/tzdm-central/tree/main/catalog), not here. Nut, washer, knob, plug and cable bend sizes without a drawing are trial values.
