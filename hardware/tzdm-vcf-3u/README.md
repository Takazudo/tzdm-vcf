# tzdm-vcf-3u

Voltage-controlled filter and dry amplifier for Eurorack 3U, 8HP. J1 is IN, J2 FREQ CV, J3 RES CV, J4 GAIN CV, J5 LP, J6 BP, J7 HP and J8 OUT. RV1 to RV3 are the FREQ, RES and GAIN sliders with a lamp in the lever, RV4 to RV6 their CV depth pots with a click in the middle. RV7 SCALE is a trimmer on the rear. The power header is shrouded. Digital work on physical hold.

- `cad/layout.py` is the only source of the board and panel geometry, including every track and via. After a change, run `/usr/bin/python3 cad/build.py` (KiCad 10.0.9, trimesh), `python3 cad/width_study.py` and `/usr/bin/python3 test/stray.py` (ngspice 42, about a minute), then commit every file they write. `cad/build.py --renders DIR` also writes pictures to look at.
- `cad/panel.py` holds the names on the panel and the signal path of its lines. Positions come from `layout.py`, the look from `hardware/shared/panel/`.
- The schematics and `cad/tzdm-vcf-3u.kicad_pro` come from `hardware/shared/gen/`.
- `cad/fab/` holds Gerbers, drill files, the parts list and the placement file for review only. `cad/assembly/` holds the 3D model.
- `test/check.sh` (needs KiCad) covers the rebuild, design rules, nets and copper isolation, and checks that the record of the simulation with tracks belongs to the present tracks. `test/offline.sh` (Python standard library) covers the mechanical fit and the placement limits. Both include failing mutations. `python3 test/fit.py --report` prints every value.

## Rules for the layout

- `MBP`, `MLP`, `IBP` and `ILP` are the integrator nodes. U1 stands beside U3 so that they stay short.
- R308 is the temperature compensation. It stands beside U1, and both stay at least 20 mm away from the fuses and the power diodes.
- `SENSITIVE` in `test/fit.py` lists the quiet nets, their longest length and the nets that may run beside them.
- U1 and U2 are soldered by hand: leave room at their pins.
- SCALE stays clear of the power cable, so that it can be turned while the module runs.
- The parts were placed and the tracks routed by programs that are not kept. The committed coordinates are the reference; move single parts and tracks by hand and let the checks judge the result.

See the [board page](../../doc/src/content/docs/project/tzdm-vcf-3u/index.mdx) for results and holds, and [shared hardware](../shared/README.md) for the board tools.
