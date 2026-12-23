# Shared hardware

| Path | Purpose |
| --- | --- |
| `gen/spec.py` | Parts, sheets and nets: the only circuit source |
| `gen/generate.py` | Writes the schematics and project file (`--check` compares) |
| `gen/library.py` | Symbols, footprints and package models (`--check` compares with the receipt; `--sources DIR` rebuilds from checkouts of tzdm-fold, tzdm-mix5, tzdm-ab and tzdm-ao) |
| `gen/verify.py` | ERC and circuit rules (`--mutate` proves that faults are rejected) |
| `gen/board_tools.py` | Board building: part placement on both sides, tracks, vias, ground pour, silk, panel holes, stable save, DRC |
| `gen/exports.py` | Review Gerbers, parts list, placement file, assembly drawing, layer SVG, render |
| `gen/model_geometry.py` | Jack, pot, lamp, header, socket and cable shapes from their drawings, clearance and conflict helpers, assembly GLB, CAD receipts |
| `sim/run.py` | ngspice gates of the whole circuit; writes `sim/results.json`. Name gates to run only those |
| `sim/plots.py` | The simulated curves of the architecture page (`--check` compares the circuit) |

Run with KiCad 10.0.9, `/usr/bin/python3` (for `pcbnew`), numpy 2.5.3 and trimesh 5.2.6. The simulation needs ngspice 42.

## The linear 2164 amplifier

`amplifier()` and `cell_input()` in `gen/spec.py` make a voltage-controlled amplifier with a straight-line law that stops exactly at gain 1.
This module uses it five times. The [amplifier page](../../doc/src/content/docs/architecture/linear-amplifier.mdx) has the law, the limits
and the list of files to take.

## Frame and sides

Front view, millimetres, X right, Y down, origin at the top left corner of the panel. Board files are shifted by
`board_tools.ORIGIN` (100, 100). Jacks, pots and the lamp are on the front, every other part is on the rear. A rear part mirrors its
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

The jack pad drills are held until jacks are measured on the
[tzdm-ao fit coupon](https://github.com/Takazudo/tzdm-ao/tree/ba6106f16a77505a587bb8daa672a2745f8407d5/hardware/coupons/wqp518ma-fit).
Do not change them here. Nut, washer, knob, plug and cable bend sizes without a drawing are trial values.
