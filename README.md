# tzdm-vcf

**Look at [tzdm-central](https://github.com/Takazudo/tzdm-central#readme) first.** It has the index of all tzdm modules, the shared parts and circuits, the common dimensions and rules, and the combined holds. This repository holds only what belongs to tzdm-vcf.

Voltage-controlled filter with low-pass, band-pass and high-pass outputs, and a separate voltage-controlled amplifier for the dry signal. For Takazudo Modular (tzdm): Eurorack 3U, 8HP, one board.

The circuit, the board and the panel are designed and pass their simulated and digital checks. **Physical hold:** nothing is ordered, built or measured.

- [Documentation site with 3D viewer](https://tzdm-vcf.zudolab.dev/) ([source](doc/src/content/docs/project/index.mdx), [deployment](circuit/WORKFLOW.md#deployment))
- [Board and panel](hardware/tzdm-vcf-3u/README.md)
- [Shared hardware and tools](hardware/shared/README.md), with the temperature-compensated FREQ control that other modules can copy
- [Workflow](circuit/WORKFLOW.md)

```sh
pnpm install
pnpm dev                       # documentation site
bash verification/validate.sh  # offline checks
bash verification/kicad.sh     # KiCad 10.0.9 checks
python3 hardware/shared/sim/run.py  # simulation: ngspice 42 and numpy, downloads one model
node verification/browser.mjs  # page screenshots, after pnpm build; needs Playwright
```
