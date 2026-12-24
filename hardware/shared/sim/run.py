#!/usr/bin/env python3
"""Simulate the filter, its frequency control and the amplifier, and write results.json.

    python3 hardware/shared/sim/run.py            # fetch the model if needed, run every gate, write results.json
    python3 hardware/shared/sim/run.py --check    # offline: the recorded results belong to the current circuit

Decks are built from gen/spec.py. TI does not allow its models to be redistributed: they stay in the git-ignored cache and only
the URL and hash are recorded here. No maker's model of the 2164 was used: each cell is a behavioural model written from the data
sheet figures below. Both chips are simulated, because the board accepts both. Needs ngspice 42 and numpy.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import itertools
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / 'gen')]
import spec  # noqa: E402

if '--check' not in sys.argv:  # the offline check runs in CI without numpy
    import numpy as np

RESULTS = HERE / 'results.json'
CACHE = ROOT / '.circuit-cache/models'
OPAMP = {'part': 'OPA4197IPWR and OPA2197IDR (the model covers OPAx197)', 'title': 'TI OPAx197 PSpice Model (Rev. D), Final 1.3',
         'url': 'https://www.ti.com/lit/zip/SBOMA34',
         'sha256': '9e55fcaa23d54cee025dda3fa9872b11c41c531f82e0802c2b93d51e943666e5',
         'file': 'OPAx197.LIB', 'file_sha256': 'fc5b020e63346e511bd808bf41c856b0150b000bcf8a41fe00eeececb1f422a5'}
# The op amp model's noise generators have zero DC, AC and transient output but stall ngspice's operating point search.
NOISE = re.compile(r'(?s)\.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0\.1 GLF=0\.1352 RNV=35\.8\n.*?\.ENDS  VNSE_OPAx197')
NOISELESS = '.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0.1 GLF=0.1352 RNV=35.8\nVNOISELESS 1 2 0\n.ENDS  VNSE_OPAx197'

# 2164 cell from the data sheets: SSI2164 Rev. 3.4 (February 2023) and CoolAudio V2164M/D.
#   gain        10^(-VC / (20 k)). k is proportional to the absolute temperature of the die, as page 4 of the SSI2164 data sheet says. Its
#               -33 mV/dB with -3300 ppm/K then belong to a die near 60 C. Here the die is RISE warmer than the board: 118 C/W times
#               6 mA times 24 V. A floor of -100 dB is the maximum attenuation.
#   rc          resistance of a control pin to GND: 10 k (SSI2164, 9 to 11 k), 5 k (V2164, typical)
#   db          gain at 0 V: the SSI2164 lists +0.30 dB typical, the V2164 lists nothing
#   offset      output current without a signal at gain 1: the SSI2164 lists +/-150 nA and the V2164 +/-50 nA, both as typical
#   bandwidth   500 kHz. The makers measured it with 10 pF across the current-to-voltage resistor, which alone gives 530 kHz at
#               30 k, so a pole of 500 kHz inside the cell is a cautious reading.
#   noise       -93 dBu (SSI) and -94 dBu (V2164) with 30 k in and out, 20 Hz to 20 kHz, taken as a current at the output at gain 1
CHIPS = {'SSI2164': {'rc': 10e3, 'db': 0.30, 'offset': 150e-9, 'noise_dbu': -93}, 'V2164': {'rc': 5e3, 'db': 0.0, 'offset': 50e-9, 'noise_dbu': -94}}
MATCH_DB = 0.07                    # channel-to-channel gain matching at unity gain, typical; no limit is printed
SPREAD_DB = 0.20                   # assumed spread of the gain at 0 V between chips; no limit is printed
BANDWIDTH = 500e3
RISE = 20.0


def slope(celsius: float, rise: float = RISE) -> float:
    """V per dB of a cell: kT/q x ln(10) / 20 behind the 10:1 divider at its control pin."""
    return 0.0992e-3 * (273.15 + celsius + rise)


# OPA4197 data sheet: 10 MHz, 120 dB, 20 V/us, output to 0.2 V from the rails, 65 mA, 1.6 pF differential and 6.4 pF common-mode input capacitance.
MODELS = '''.subckt SIMPLE p n vp vm o
CD p n 1.6p
CP p 0 6.4p
CN n 0 6.4p
G1 0 x value={limit(1e-3*(v(p)-v(n))*62.83, 1.99e-2, -1.99e-2)}
R1 x 0 15.9Meg
C1 x 0 1n
D1 x hi DCL
D2 lo x DCL
BH hi 0 V=max(v(vp)-0.9, 0.5*(v(vp)+v(vm)))
BL lo 0 V=min(v(vm)+0.9, 0.5*(v(vp)+v(vm)))
.model DCL D (IS=1e-14 N=1)
B2 y 0 V=v(x)
R2 y o 50
.ends
.subckt CELL iin vc iout PARAMS: rc=10k db=0 ios=0 bw=500k vdb=0.0315
VIN iin 0 0
RC vc 0 {rc}
CC vc 0 5p
BG g 0 V=i(VIN)*1e4*(pwr(10, min(max({vdb*db}-v(vc), -6), 2)*{1/(20*vdb)})+1e-5)
RG g h 1k
CG h 0 {1/(6283.2*bw)}
BO iout 0 I=-v(h)*1e-4-{ios}
CO iout 0 5p
.ends'''
FUSE_R = 4.5                       # 1206L016 R1max, one hour after reflow or a trip
END = {'10k': 0.002, '100k': 0.01}  # end resistance as a share of the value: 20 ohm for the slider, 1 % for the small pot
PTC = (0.90014, 3.87235e-3, 4.86825e-6, 1.37559e-9)     # Vishay TFPT data sheet 33017: R / R25 against degrees Celsius


def ptc(celsius: float, shift: float = 0.0) -> float:
    """Resistance of the compensation resistor against 25 C; shift in ppm/K, the data sheet allows +/-400."""
    ratio = lambda t: sum(c * t ** n for n, c in enumerate(PTC))
    return ratio(celsius) / ratio(25) + shift * 1e-6 * (celsius - 25)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def value(text: str) -> float:
    number, unit = re.match(r'([\d.]+)([pnukM]?)', text).groups()
    return float(number) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'k': 1e3, 'M': 1e6, '': 1}[unit]


def circuit_digest() -> str:
    """Hash of everything the results are built from: values, nets, models and these scripts."""
    parts = {r: p['value'] for r, p in spec.placed().items()}
    nets = sorted((r, p, n or '') for (r, p), n in spec.nets().items())
    return sha(json.dumps([parts, nets, *(sha((HERE / f).read_bytes()) for f in ('diodes.lib', 'run.py'))]).encode())


def fetch(model: dict) -> bytes:
    path = CACHE / model['sha256'][:16]
    stored = path.exists()
    if stored:
        data = path.read_bytes()
    else:
        request = urllib.request.Request(model['url'], headers={'User-Agent': 'Mozilla/5.0'})
        data = urllib.request.urlopen(request, timeout=60).read()
    if sha(data) != model['sha256']:
        raise SystemExit(f'{model["part"]}: the file differs from the recorded hash; review the new revision')
    if not stored:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def models() -> Path:
    text = zipfile.ZipFile(io.BytesIO(fetch(OPAMP))).read(OPAMP['file'])
    if sha(text) != OPAMP['file_sha256']:
        raise SystemExit('the TI op amp model file differs from the recorded hash')
    patched, count = NOISE.subn(NOISELESS, text.decode('latin-1').replace('\r\n', '\n'))
    if count != 1:
        raise SystemExit('the noise generator patch does not apply')
    out = CACHE / 'opamp.lib'
    out.write_text(patched, encoding='latin-1')
    return out


LIBRARY: list[Path] = []
PLACED, NETS = spec.placed(), spec.nets()


def node(net: str | None) -> str:
    return '0' if net == spec.GND else {spec.P5V: 'p5v', spec.N5V: 'n5v'}.get(net) or (spec.plain(net).lower() if net else 'nc')


def at(ref: str, pin: str) -> str:
    return node(NETS[ref, pin]) if NETS[ref, pin] else f'nc_{ref}_{pin}'.lower()


JACK = {name: ref for ref, (name, _) in spec.JACKS.items()}
HOME = {'FREQ': 0.5, 'RES': 0.0, 'GAIN': 0.0, 'FREQ CV depth': 0.5, 'RES CV depth': 0.5, 'GAIN CV depth': 0.5, 'SCALE': 0.5}
CELL_OF = {place: name for name, place in spec.CELLS.items()}
SHEETS = {s: {(p.ref, p.unit) for name, p in spec.parts(spec.BOARD) if name == s} for s in {name for name, _ in spec.parts(spec.BOARD)}}
SHEETS['lamps'] |= {(ref, 1) for ref in spec.LAMPS}
SHEETS['inverter'] = {(p.ref, p.unit) for name, p in spec.parts(spec.BOARD) if name == 'power' and 'N5V_FB' in map(spec.plain, filter(None, p.pins.values()))}
for _key in 'FRG':              # each CV depth stage alone, into a summing node held at 0 V
    SHEETS[f'depth{_key}'] = {(p.ref, p.unit) for name, p in spec.parts(spec.BOARD) if name != 'lamps' and {spec.plain(net or '') for net in p.pins.values()} & {f'CVD{_key}', f'CVD{_key}_FB', f'CVD{_key}_P', f'DEPTH{_key}_W'}}
FILTER = ('core', 'resonance', 'frequency')         # everything that LP, BP and HP depend on
SECTIONS = {'OPA4197IPWR': spec.QUAD, 'OPA2197IDR': spec.DUAL}
MIN_BUS, MAX_BUS = 11.4, 12.6


def deck(control: str, knobs=None, sources=None, bus=12.0, celsius=25.0, chip='SSI2164', cells=None, offsets=None, cable=0.0, load=100e3, loop=None, tweaks=None,
         strays=None, noisy=False, exact=(), end=None, bandwidth=BANDWIDTH, rise=RISE, tcr=0.0, sheets=(), drive=None, ramp=None) -> str:
    """knobs: travel 0 to 1 by name; sources: SPICE source text by input jack name; cells: {cell name of spec.CELLS: (dB, A)}, gain at 0 V and output
    offset current, default the listed gain and no offset; offsets: {op amp output node: V}; loop: output node of the amplifier that gets the loop gain
    sources; tweaks: {reference: factor}; strays: {(net, net): F}; exact: output nodes of the op amps that use the TI model; end: end resistance of
    the pots as a share, default the limits; rise: die above board, K; tcr: error of the compensation resistor in ppm/K, None for a plain resistor;
    sheets: only the parts of these sheets, on ideal supplies; drive: {node: source text} for nodes that come from another sheet;
    ramp: source text of both bus rails for +1 V, scaled by the bus voltage."""
    knobs, sources, tweaks = HOME | (knobs or {}), {spec.JACKS[r][0]: 'DC 0' for r in spec.INPUTS} | (sources or {}), tweaks or {}
    data, k = CHIPS[chip], slope(celsius, rise)
    ohms = lambda ref: tweaks.get(ref, 1) * value(PLACED[ref]['value'])
    # Gear: trapezoidal integration collapses on the op amp model's 1 F internal nodes (found in tzdm-ao).
    lines = ['* tzdm-vcf', f'.include "{LIBRARY[0]}"', f'.include "{HERE / "diodes.lib"}"', MODELS, f'.options method=gear abstol=1e-12 reltol=1e-4 temp={celsius:g}']
    used = {u for s in sheets for u in SHEETS[s]}
    if sheets:
        rail = bus - 0.4
        lines += [f'V_{name} {name} 0 DC {volt:g}' for name, volt in (('vcc', rail), ('vee', -rail), ('p5v', 5), *((('n5v', -5),) if 'inverter' not in sheets else ()))]
        inside = {at(ref, p) for ref, u in used for (r, p) in NETS if r == ref}
        given = {'scale_a': 'DC 0', 'sr': 'DC 0', 'sg': 'DC 0', 'bp': 'DC 0', 'inn': 'DC 0', 'd': 'DC 0', 'vcf': 'DC 1', 'cvdr': 'DC 0', 'cvdg': 'DC 0'}
        made = {o for ref, u in used if PLACED[ref]['MPN'] in SECTIONS and u in SECTIONS[PLACED[ref]['MPN']] for o in [at(ref, SECTIONS[PLACED[ref]['MPN']][u][0])]}
        made |= {'vcf', 'scale_a'} if 'frequency' in sheets else set()
        made |= {at(ref, spec.VCA[u][2]) for ref, u in used if u in spec.VCA and PLACED[ref]['MPN'] == 'SSI2164S-TU'}
        lines += [f'V_{n} {n} 0 {text}' for n, text in (given | (drive or {})).items() if n in inside - made]
        if 'frequency' in sheets and 'core' not in sheets:          # the two control pins on the other sheet
            lines.append(f'RPINS vcf 0 {data["rc"] / 2:g}')
        if 'inverter' in sheets:                                       # what the other sheets take from -5 V
            lines.append('RUSERS n5v 0 5.6k')
    else:
        wave = lambda sign: ramp(sign * bus) if ramp else f'DC {sign * bus:g}'
        lines += [f'VBUSP pos_raw 0 {wave(1)}', f'VBUSM neg_raw 0 {wave(-1)}']
    for ref, p in PLACED.items():
        if sheets and ref not in {r for r, _ in used}:
            continue
        kind, one, two = p['MPN'], at(ref, '1') if (ref, '1') in NETS else '', at(ref, '2') if (ref, '2') in NETS else ''
        if ref in spec.JACKS:
            name = spec.JACKS[ref][0]
            if name in sources:
                lines.append(f'VJ{ref} {at(ref, "T")} 0 {sources[name]}')
            else:
                lines += [f'RL{ref} {at(ref, "T")} 0 {load:g}', *([f'CL{ref} {at(ref, "T")} 0 {cable:g}'] if cable else [])]
        elif ref == spec.TRIMMER:
            assert one == two, 'the trimmer is a series resistor from its wiper to the clockwise end'
            lines.append(f'R{ref} {two} {at(ref, "3")} {ohms(ref) * max(1 - knobs["SCALE"], 0) + 1:g}')
        elif ref[:2] == 'RV':
            travel, total = knobs[spec.POTS[ref][0]], ohms(ref)
            stop = max(END[p['value'].split()[0]] if end is None else end, 1e-6)
            travel = min(max(travel, stop), 1 - stop)
            lines += [f'R{ref}A {one} {two} {total * travel:g}', f'R{ref}B {two} {at(ref, "3")} {total * (1 - travel):g}']
            if ref in spec.LAMPS and (not sheets or 'lamps' in sheets):
                lines.append(f'D{ref} {at(ref, "L")} {at(ref, "E")} D_LAMP')
        elif ref == 'P1':
            continue
        elif kind == 'TFPT0603L1001FV':
            lines.append(f'{ref} {one} {two} {ohms(ref) * (1 if tcr is None else ptc(celsius, tcr)):.8g}')
        elif ref[0] in 'RC':
            lines.append(f'{ref} {one} {two} {ohms(ref):.8g}')
        elif ref[0] == 'F':
            lines.append(f'R{ref} {one} {two} {FUSE_R}')
        elif kind == 'SS14-E3/61T':
            lines.append(f'D{ref} {two} {one} D_SS14_TYP')
        elif kind == '1N4148W-7-F':
            lines += [f'D{ref} {two} {one} D_1N4148W_MAXVF', f'BLEAK{ref} {one} {two} I=25n*exp(0.05526*(temper-25))*max(v({one},{two}), 0)/20']
        elif kind == 'BAV99,215':
            lines += [f'D{ref}A {one} {at(ref, "3")} D_BAV99_TYP', f'D{ref}B {at(ref, "3")} {two} D_BAV99_TYP']
        elif kind == 'REF5050AIDGKR':
            # An ideal 5 V that follows its supply below that. It takes the load current from VCC; it cannot sink it below 0 V.
            if not sheets:
                supply, out, noise = at(ref, '2'), at(ref, '6'), at(ref, '5')
                lines += [f'BREF ref_i 0 V=min(max(v({supply})-0.2, 0), 5)', 'VREFI ref_i ref_o DC 0', f'RREFO ref_o {out} 0.05', f'BREFS {supply} 0 I=max(i(VREFI), 0)+1m*(v({supply})>2.7)',
                          f'RNR {noise} ref_o 1k']
        elif kind in SECTIONS:
            for unit, pins in SECTIONS[kind].items():
                if sheets and (ref, unit) not in used:
                    continue
                o, i, q = (at(ref, x) for x in pins)
                own, plus, tag = f'{o}_amp' if loop == o else o, f'{o}_plus', f'{ref}{unit}'
                # 5.5 nV/rtHz of input noise as the thermal noise of a resistor
                lines += [f'VOS{tag} {plus} {q} DC {(offsets or {}).get(o, 0):g}', *([f'RN{tag} {plus} {plus}n 1.84k'] if noisy else []),
                          f'X{tag} {plus}{"n" if noisy else ""} {i} vcc vee {own} {"OPAx197" if o in exact else "SIMPLE"}']
                if loop == o:
                    lines += [f'VINJ {own} {o} DC 0 AC 1', f'IINJ 0 {o} DC 0 AC 0']
        elif kind == 'SSI2164S-TU':
            for cell, pins in spec.VCA.items():
                if sheets and (ref, cell) not in used:
                    continue
                a, c, o = (at(ref, x) for x in pins)
                name = CELL_OF.get((ref, cell))
                if not name:                # an unused cell: every pin is on GND
                    assert {a, c, o} == {'0'}, (ref, cell)
                    continue
                db, ios = (cells or {}).get(name, (data['db'], 0.0))
                lines.append(f'X{ref}{cell} {a} {c} {o} CELL PARAMS: rc={data["rc"]:g} db={db:g} ios={ios:g} bw={bandwidth:g} vdb={k:g}')
                if noisy and 'reference' not in name:
                    amps = 0.7746 * 10 ** (data['noise_dbu'] / 20) / 30e3 / math.sqrt(20e3 - 20)       # A/rtHz
                    lines += [f'RNC{ref}{cell} nc{ref}{cell} 0 1k', f'BNC{ref}{cell} 0 {o} I=v(nc{ref}{cell})*{amps / 4.07e-9:g}*{noise_share(name, noisy)}']
        else:
            raise SystemExit(f'no model for {ref} {kind}')
    present = {word for line in lines for word in line.split()}         # with a part of the sheets, strays of absent nets are left out
    lines += [f'CSTRAY{n} {a} {b} {farad:g}' for n, ((a, b), farad) in enumerate((strays or {}).items()) if not sheets or {a, b} <= present]
    return '\n'.join([*lines, '.control', 'set numdgt=12', control, '.endc', '.end']) + '\n'


def noise_share(name: str, noisy) -> float:
    """noisy: True for the noise current of gain 1 in every audio cell, or {cell name: share of it}."""
    return noisy.get(name, 1.0) if isinstance(noisy, dict) else 1.0


def spice(text: str, seconds: float = 300) -> list:
    """Rows of numbers of every out* file that the deck wrote with wrdata."""
    with tempfile.TemporaryDirectory() as d:
        # optran: the last resort of the operating point search. Its default of 10 us ends before the op amps have settled.
        (Path(d) / '.spiceinit').write_text('set ngbehavior=psa\nset num_threads=1\nset noaskquit\noptran 1 1 1 1u 5m 0\n')
        (Path(d) / 'deck.cir').write_text(text)
        r = subprocess.run(['ngspice', '-b', 'deck.cir'], cwd=d, capture_output=True, text=True, timeout=seconds, stdin=subprocess.DEVNULL, env=dict(os.environ, HOME=d))
        files = sorted(Path(d).glob('out*'))
        if not files or re.search(r'(?m)^Error|Timestep too small|aborted', r.stdout + r.stderr):
            raise RuntimeError('ngspice failed:\n' + (r.stdout + r.stderr)[-2500:])
        return [np.loadtxt(f, ndmin=2) for f in files]


# --- measurements -------------------------------------------------------------------------------------------------------------------

R = {r: value(p['value']) for r, p in PLACED.items() if r[0] in 'RC' and r[1] != 'V' and p['MPN'] != 'WQP518MA'}


def _find(a: str, b: str) -> str:
    found = [r for r in R if r[0] == 'R' and {at(r, '1'), at(r, '2')} == {a, b}]
    assert len(found) == 1, (a, b, found)
    return found[0]


_c = lambda a, b: next(r for r in R if r[0] == 'C' and {at(r, '1'), at(r, '2')} == {a, b})
VOS = 100e-6                       # OPA4197 and OPA2197 input offset, limit at 25 C
CORNER = 1 / (2 * math.pi * R[_find('hp', 'ibp')] * (R[_c('mbp', 'bp_c')] + R[_c('mbp', 'bp')]))        # cutoff at a control voltage of 0 V and cell gain 1
CENT = 1200


def point(what: str, **kw):
    """Node voltages and currents with every source at its DC value."""
    return spice(deck(f'op\nwrdata out {what}', **kw))[0][0, 1::2]


def tran(what: str, step: float, stop: float, start: float = 0.0, **kw):
    d = spice(deck(f'tran {step:g} {stop:g} {start:g} {step:g}\nwrdata out {what}', **kw))[0]
    return d[:, 0], d[:, 1::2]


def curves(low=2.0, high=100e3, points=60, **kw):
    """Frequency and the complex LP, BP and HP for 1 V at IN."""
    kw = {'sheets': FILTER} | kw
    d = spice(deck(f'ac dec {points} {low:g} {high:g}\nwrdata out v(lp) v(bp) v(hp)', **kw | {'sources': (kw.get('sources') or {}) | {'IN': 'DC 0 AC 1'}}))[0]
    return d[:, 0], *(d[:, 3 * i + 1] + 1j * d[:, 3 * i + 2] for i in range(3))


def centre(f, bp) -> tuple[float, float]:
    """Cutoff, where BP is exactly opposite to the input, and Q, which is the size of BP there."""
    phase = np.unwrap(np.angle(-bp))
    phase -= 2 * math.pi * round(phase[np.argmax(np.abs(bp))] / 2 / math.pi)
    i = np.where((phase[:-1] > 0) & (phase[1:] <= 0))[0][0]
    share = phase[i] / (phase[i] - phase[i + 1])
    return float(f[i] * (f[i + 1] / f[i]) ** share), float(abs(bp[i]) * abs(bp[i + 1] / bp[i]) ** share)


def cutoff(**kw) -> float:
    f, _, bp, _ = curves(**{'points': 100} | kw)
    return centre(f, bp)[0]


def vcf(**kw) -> float:
    return float(point('v(vcf)', **{'sheets': ('frequency',)} | kw)[0])


def ideal(volts: float, chip='SSI2164', celsius=25.0, rise=RISE) -> float:
    """Cutoff that the cells give for this control voltage, without any delay."""
    return CORNER * 10 ** ((CHIPS[chip]['db'] - volts / slope(celsius, rise)) / 20)


def knob_for(hertz: float, **kw) -> float:
    """FREQ travel for this cutoff."""
    knobs, travel = kw.pop('knobs', {}), (0, 0.05, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.95, 1)
    model = {k: kw[k] for k in ('chip', 'celsius', 'rise') if k in kw}
    octaves = [math.log2(ideal(vcf(knobs=knobs | {'FREQ': x}, end=0, **kw), **model)) for x in travel]
    return float(np.interp(math.log2(hertz), octaves, travel))


def ring(**kw) -> float:
    """g: 2 is the edge of oscillation. Measured at the resonance sheet with 0.1 V at BP, and weighted as the HP sum weights it."""
    d = float(point('v(d)', sheets=('resonance',), drive={'bp': 'DC 0.1'}, **kw)[0])
    t = kw.get('tweaks') or {}
    a, b = (R[r] * t.get(r, 1) for r in (_find('bp', 'ph'), _find('d', 'ph')))
    return -d / 0.1 * a / b * 2


def damping(**kw) -> float:
    """What the HP sum makes of BP, 2 in the plan: 1/Q = damping x (1 - g / 2)."""
    t = kw.get('tweaks') or {}
    r = lambda a, b: R[_find(a, b)] * t.get(_find(a, b), 1)
    a, b, rf = r('bp', 'ph'), r('d', 'ph'), r('hp', 'sh')
    return b / (a + b) * (1 + rf / r('inn', 'sh') + rf / r('lp', 'sh'))


def tone(hertz: float, cycles: int = 60, steps: int = 200, kick: float = 0.1, out='v(lp) v(bp) v(hp) v(d)', keep: float = 0.4, **kw) -> dict:
    """Self-oscillation: frequency from the zero crossings of BP, peaks, distortion of LP. A short pulse at IN starts it."""
    step = 1 / hertz / steps
    kw = {'sheets': FILTER} | kw
    kw['sources'] = {'IN': f'PULSE(0 {kick:g} {step:g} {step:g} {step:g} {5 * step:g} 1)'} | (kw.get('sources') or {})
    t, y = tran(out, step, cycles / hertz, (1 - keep) * cycles / hertz, **kw)
    bp = y[:, 1]
    z = np.where((bp[:-1] < 0) & (bp[1:] >= 0))[0]
    if len(z) < 4:
        return {'hertz': 0.0, 'peak': [0.0] * y.shape[1], 'thd': 1.0, 'steady': False}
    zero = t[z] - bp[z] * (t[z + 1] - t[z]) / (bp[z + 1] - bp[z])
    f = (len(zero) - 1) / (zero[-1] - zero[0])
    grid = np.linspace(zero[0], zero[-1], (len(zero) - 1) * 256, endpoint=False)
    spectrum = np.abs(np.fft.rfft(np.interp(grid, t, y[:, 0]))) [::len(zero) - 1]
    first, last = (np.abs(bp[part]).max() for part in (slice(0, len(bp) // 4), slice(-(len(bp) // 4), None)))
    return {'hertz': float(f), 'peak': [float(p) for p in np.abs(y).max(axis=0)], 'thd': float(np.sqrt((spectrum[2:12] ** 2).sum()) / spectrum[1]),
            'steady': bool(abs(first / last - 1) < 0.02)}


FAMILY = {'servog': ('gain',), 'cvdg': ('depthG',), 'drive': ('gain',), 'servor': ('resonance',), 'cvdr': ('depthR',), 'd': ('resonance',),
          'fsum': ('frequency',), 'vcf_drv': ('frequency',), 'cvdf': ('depthF',), 'n5v': ('inverter',),
          **dict.fromkeys(('freq_l', 'res_l', 'gain_l', 'vcf_b'), ('lamps',))}


def margin(out: str, **kw) -> float:
    """Phase margin in degrees of the loop around one op amp, by Middlebrook's double injection at its output."""
    control = (f'ac dec 100 3k 100meg\nlet tv=-v({out}_amp)/v({out})\nwrdata out1 tv\nalter vinj ac=0\nalter iinj ac=1\n'
               'ac dec 100 3k 100meg\nlet ti=-i(vinj)/(i(vinj)+1)\nwrdata out2 ti')
    kw = {'sheets': FAMILY.get(out, ('core',))} | kw
    # The TI model misses some operating points. Another bus voltage or CV of a few tenths of a volt finds one and leaves the loop as it is.
    nudge = lambda v: {'sources': {f'{n} CV': f'DC {v}' for n in ('FREQ', 'RES', 'GAIN')}} if out.startswith('cvd') else {}
    # Around a lamp the voltages of the simple model are the start, and the slider moves instead of the CV.
    hint = ''
    if kw['sheets'] == ('lamps',):
        nets = [f'{n.lower()}_{x}' for n in ('FREQ', 'RES', 'GAIN') for x in 'lem'] + ['vcf_b']
        volts = point(' '.join(f'v({n})' for n in nets), **{k: v for k, v in kw.items() if k != 'strays'})
        hint = '.nodeset ' + ' '.join(f'v({n})={v:.6g}' for n, v in [*zip(nets, volts), (f'{out}_amp', volts[nets.index(out)])]) + '\n'
    for shift, start in itertools.product((0, 0.1, 0.3, -0.2, 0.5, -0.4, 1.0), (hint, '') if hint else ('',)):
        try:
            moved = {'knobs': {k: v + shift / 10 for k, v in kw['knobs'].items()}} if hint and 'knobs' in kw else {}
            text = deck(control, loop=out, exact={out}, **{'bus': 12 + shift / 2} | nudge(shift) | kw | moved)
            if hint:            # the second operating point search of one run does not start from the hint, so each injection gets its own run
                text = text.replace('.control', f'{start}.control', 1)
                one, two = control.split('\nalter vinj ac=0\nalter iinj ac=1\n')
                a = spice(text.replace(control, one), 12)[0]
                b = spice(re.sub(r'(?m)^(IINJ .* AC) 0$', r'\1 1', re.sub(r'(?m)^(VINJ .* AC) 1$', r'\1 0', text.replace(control, two))), 12)[0]
            else:
                a, b = spice(text, 12)
            break
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
    else:
        raise RuntimeError(f'loop at {out} with {kw}: no operating point')
    tv, ti = a[:, 1] + 1j * a[:, 2], b[:, 1] + 1j * b[:, 2]
    loop = (tv * ti - 1) / (tv + ti + 2)
    phase = np.degrees(np.unwrap(np.angle(loop)))
    below = np.where(np.abs(loop) < 1)[0]
    if not len(below) or not below[0]:
        raise RuntimeError(f'{out}: no crossover')
    # Counted from 100 kHz: below that the filter's own resonance can turn the phase of a whole loop.
    start = np.searchsorted(a[:, 0], 1e5)
    phase -= 360 * round(phase[start] / 360)
    return float(phase[below[np.searchsorted(below, start)]] + 180)


# --- gates --------------------------------------------------------------------------------------------------------------------------

GATES: list = []


def gate(limit: str):
    def add(function):
        GATES.append((function.__name__, limit, function))
        return function
    return add


def round_all(rows, digits=1):
    return [round(float(x), digits) for x in rows]


db = lambda x: 20 * np.log10(np.abs(x))
OCTAVES = lambda chip='SSI2164', celsius=25.0, rise=RISE: slope(celsius, rise) * 20 * math.log10(2)        # volts per octave at the control pins
FULL = {'RES': 1.0}
CAPS = [r for r in R if value(PLACED[r]['value']) == 180e-12]


@gate('cutoff with the FREQ slider and no CV: 20 Hz or less to 17 kHz or more, nominal parts, both chips; the spread over tolerances and track ends is reported')
def cutoff_range(run):
    ends = {chip: run(lambda x: cutoff(chip=chip, end=0, knobs={'FREQ': x}), (0.0, 1.0)) for chip in CHIPS}
    # Each tolerance alone, in octaves at mid travel; then added, and added in squares.
    freq, bias = _find('freq_w', 'sf'), _find('n5v', 'sf')
    ptc_ref = next(r for r, p in PLACED.items() if p['MPN'].startswith('TFPT'))
    causes = {'180 pF, 5 %': {'tweaks': {c: 0.95 for c in CAPS}}, 'compensation resistor, 1 %': {'tweaks': {ptc_ref: 0.99}},
              'resistors of the FREQ sum, 0.1 %': {'tweaks': {freq: 1.001, bias: 0.999}}, 'gain of the cells at 0 V, 0.2 dB assumed': {'cells': {n: (0.5, 0.0) for n in ('BP', 'LP')}},
              'die 10 K warmer or colder': {'rise': RISE + 10}}
    base = cutoff(points=300, knobs={'FREQ': 0.5})
    spread = dict(zip(causes, run(lambda kw: math.log2(cutoff(points=300, knobs={'FREQ': 0.5}, **kw) / base), causes.values())))
    stop = run(lambda x: cutoff(knobs={'FREQ': x}), (0.0, 1.0))
    return max(e[0] for e in ends.values()) <= 20 and min(e[1] for e in ends.values()) >= 17e3, {
        'lowest and highest cutoff, Hz': {c: round_all(e) for c, e in ends.items()}, 'with 20 ohm left at both ends of the track, Hz': round_all(stop),
        'shift at mid travel by each tolerance, octaves': {k: round(v, 3) for k, v in spread.items()},
        'sum of all, octaves': round(sum(map(abs, spread.values())), 2), 'sum of squares, octaves': round(math.sqrt(sum(v * v for v in spread.values())), 2)}


@gate('LP and HP fall by 11 to 12.5 dB per octave: from one octave beyond the cutoff with Q 0.7, from two octaves with RES at zero')
def slopes(run):
    q07 = float(np.interp(2 - math.sqrt(2), *zip(*((ring(knobs={'RES': x}), x) for x in np.linspace(0.05, 0.4, 15)))))
    def one(c):
        chip, res, away = c
        f, lp, bp, hp = curves(chip=chip, points=200, end=0, knobs={'RES': res})
        f0, q = centre(f, bp)
        level = lambda y, x: float(np.interp(math.log(x), np.log(f), db(y)))
        return level(lp, f0 * away) - level(lp, f0 * away * 2), level(hp, f0 / away) - level(hp, f0 / away / 2), q
    cases = [(chip, res, away) for chip in CHIPS for res, away in ((q07, 2), (0.0, 4))]
    rows = run(one, cases)
    fall = [x for r in rows for x in r[:2]]
    return 11 <= min(fall) and max(fall) <= 12.5, {f'{c[0]}, Q {r[2]:.2f}, dB per octave': {'LP': round(r[0], 1), 'HP': round(r[1], 1)} for c, r in zip(cases, rows)}


def q_zero(**kw) -> float:
    f, _, bp, _ = curves(points=100, knobs={'RES': 0.0}, **kw)
    return centre(f, bp)[1]


@gate('RES at zero: Q 0.45 to 0.55 over tolerances and with 20 ohm left at the end of the track')
def res_zero(run):
    summing, dead, pull = _find('res_w', 'sr'), _find('n5v', 'sr'), _find('p5v', 'res_w')
    worst = {summing: 0.99, dead: 1.01, pull: 0.99}
    cases = [(chip, end, t) for chip in CHIPS for end, t in ((0, {}), (None, {}), (None, worst))]
    rows = run(lambda c: q_zero(chip=c[0], end=c[1], tweaks=c[2]), cases)
    return 0.45 <= min(rows) and max(rows) <= 0.55, {'Q, nominal': round(rows[0], 3), 'with 20 ohm left': round(rows[1], 3), 'and 1 % resistors in the worst direction': round(max(rows), 3),
                                                     'gain of the RES CV depth at its centre': 'a CV can still open the resonance'}


# The two worst corners of g. The gain of the audio cell at 0 V counts fully; the reference cell does not matter at the limit.
WEAK = {'tweaks': {_find('d', 'sd'): 0.999, _find('bp', 'audior'): 1.001}}
STRONG = {'tweaks': {_find('d', 'sd'): 1.001, _find('bp', 'audior'): 0.999}}
corner_db = lambda chip, sign: {'RES audio': (CHIPS[chip]['db'] + sign * SPREAD_DB, 0.0)}


@gate('RES at full: oscillates and starts by itself in the worst case of tolerances with both chips, 5 to 45 C, 20 Hz to 17 kHz; g between 2.03 and 2.35')
def res_full(run):
    g = {chip: [ring(chip=chip, knobs=FULL, cells=corner_db(chip, s), **kw) for s, kw in ((-1, WEAK), (1, STRONG))] for chip in CHIPS}
    cases = [(chip, t, f) for chip in CHIPS for t in (5.0, 45.0) for f in (20.0, 1e3, 17e3)]
    def one(c):
        chip, celsius, f = c
        kw = {'chip': chip, 'celsius': celsius, 'cells': corner_db(chip, -1), 'tweaks': WEAK['tweaks']}
        x = knob_for(f, chip=chip, celsius=celsius, knobs=FULL)
        # From a kick of 1 mV to the full level: it grows by itself.
        return tone(f, cycles=110, steps=100, kick=1e-3, knobs={'FREQ': x} | FULL, end=0, keep=0.15, **kw)
    rows = dict(zip(cases, run(one, cases)))
    low = min(r['peak'][1] for r in rows.values())
    fine = all(r['steady'] for r in rows.values()) and low > 3
    return fine and min(map(min, g.values())) >= 2.03 and max(map(max, g.values())) <= 2.35, {
        'g, weakest and strongest': {c: round_all(v, 3) for c, v in g.items()}, 'lowest BP peak of 12 cases, V': round(low, 2),
        'start': 'from 1 mV to a steady level within 95 cycles in every case', 'note': 'the spread of the cell gain at 0 V, 0.2 dB, is an assumption: no limit is printed'}


@gate('oscillation starts between 75 and 97 % of the RES travel over tolerances')
def onset(run):
    summing, dead, pull = _find('res_w', 'sr'), _find('n5v', 'sr'), _find('p5v', 'res_w')
    def one(c):
        chip, sign, pot = c
        kw = {'chip': chip, 'cells': corner_db(chip, sign) | {'RES reference': (CHIPS[chip]['db'] + sign * (SPREAD_DB - MATCH_DB), 0.0)},
              'tweaks': {**(STRONG if sign > 0 else WEAK)['tweaks'], summing: 1 - 0.01 * sign, dead: 1 + 0.01 * sign, pull: 1 - 0.01 * sign, 'RV2': 1 + 0.2 * pot}}
        if not sign:
            kw['tweaks'], kw['cells'] = {'RV2': 1 + 0.2 * pot}, None
        low, high = 0.5, 1.0
        for _ in range(9):
            mid = (low + high) / 2
            low, high = (low, mid) if ring(knobs={'RES': mid}, end=0, **kw) > 2 else (mid, high)
        return high
    cases = list(itertools.product(CHIPS, (-1, 0, 1), (-1, 0, 1)))
    rows = dict(zip(cases, run(one, cases)))
    return 0.75 <= min(rows.values()) and max(rows.values()) <= 0.97, {'nominal, %': {c: round(100 * rows[c, 0, 0], 1) for c in CHIPS}, 'over tolerances, %': [round(100 * min(rows.values()), 1), round(100 * max(rows.values()), 1)],
                                                                      'note': 'electrical travel; the mechanical end stops add to it'}


@gate('oscillation at full RES: 3.5 to 6.5 V peak at LP and BP, distortion of LP 5 % or less, 20 Hz to 17 kHz, over the corners of g')
def level(run):
    cases = [(chip, f, s) for chip in CHIPS for f in (20.0, 1e3, 17e3) for s in (-1, 0, 1)]
    def one(c):
        chip, f, s = c
        kw = {} if not s else {'cells': corner_db(chip, s), **(STRONG if s > 0 else WEAK)}
        return tone(f, steps=120, chip=chip, knobs={'FREQ': knob_for(f, chip=chip, knobs=FULL)} | FULL, end=0, **kw)
    rows = dict(zip(cases, run(one, cases)))
    peaks = [p for r in rows.values() for p in r['peak'][:2]]
    return 3.5 <= min(peaks) and max(peaks) <= 6.5 and max(r['thd'] for r in rows.values()) <= 0.05, {
        'LP and BP at 1 kHz, V peak': {c: round_all(rows[c, 1e3, 0]['peak'][:2], 2) for c in CHIPS}, 'lowest and highest of all, V': round_all((min(peaks), max(peaks)), 2),
        'distortion of LP at 1 kHz, %': {c: round(100 * rows[c, 1e3, 0]['thd'], 1) for c in CHIPS}, 'highest, %': round(100 * max(r['thd'] for r in rows.values()), 1)}


def flatness(run, chip='SSI2164', bandwidth=BANDWIDTH, **kw) -> list:
    """Height of the BP peak in dB at RES 0.7 for cutoffs from 50 Hz to 15 kHz."""
    def one(f):
        x = knob_for(f, chip=chip)
        return float(db(curves(low=f / 1.5, high=f * 1.5, points=400, chip=chip, bandwidth=bandwidth, end=0, knobs={'FREQ': x, 'RES': 0.7}, **kw)[2]).max())
    return run(one, (50.0, 200.0, 1e3, 5e3, 10e3, 15e3))


@gate('at RES 0.7 the peak at BP changes by 2 dB or less between cutoffs of 50 Hz and 15 kHz; cell bandwidths of 250 kHz and 1 MHz are shown')
def resonance_flat(run):
    rows = {(chip, bw): flatness(run, chip, bw) for chip in CHIPS for bw in (BANDWIDTH, 250e3, 1e6)}
    change = {k: max(v) - min(v) for k, v in rows.items()}
    return max(change[c, BANDWIDTH] for c in CHIPS) <= 2, {'peak at 50 Hz to 15 kHz, dB': round_all(rows['SSI2164', BANDWIDTH]),
                                                          'change, dB': {c: {f'{bw / 1e3:g} kHz': round(change[c, bw], 1) for bw in (BANDWIDTH, 250e3, 1e6)} for c in CHIPS}}


def scale_for(celsius=25.0, rise=RISE, chip='SSI2164', octave=None, **kw) -> tuple[float, dict]:
    """Travel of SCALE for exactly one octave per volt between 0 and 3 V, and octaves per volt at both ends of the trimmer."""
    octave = octave or OCTAVES(chip, celsius, rise)
    def rate(travel):
        a, b = (vcf(knobs={'SCALE': travel, 'FREQ CV depth': 1.0, 'FREQ': 0.2}, end=0, sources={'FREQ CV': f'DC {v}'}, celsius=celsius, chip=chip, rise=rise, **kw) for v in (0, 3))
        return (a - b) / 3 / octave
    ends = rate(0.0), rate(1.0)
    travel, x, y = 0.5, (0.0, 1.0), ends
    for _ in range(4):
        travel = float(np.interp(1, y, x))
        now = rate(travel)
        x, y = (x[0], travel, x[-1]), (y[0], now, y[-1])
        if abs(now - 1) < 1e-6:
            break
    return travel, {'ends': ends, 'rate': now}


NOTES = (-3, -2, -1, 0, 1, 2, 3, 4, 5)              # octaves around the reference note of 440 Hz, as volts at FREQ CV


def tracking(run, bandwidth=BANDWIDTH, chip='SSI2164', notes=NOTES, **kw) -> dict:
    """Error in cents of the oscillation against exact octaves from 440 Hz, driven by the FREQ CV, with SCALE set as the calibration page says."""
    travel, more = scale_for(chip=chip)
    x = knob_for(440, chip=chip, knobs=FULL)
    def one(note, scale):
        want = 440 * 2.0 ** note
        return tone(want, steps=160, bandwidth=bandwidth, chip=chip, end=0, knobs=FULL | {'FREQ': x, 'SCALE': scale, 'FREQ CV depth': 1.0},
                    sources={'FREQ CV': f'DC {note}', 'IN': f'PULSE(0 0.1 {0.01 / want:g} {0.01 / want:g} {0.01 / want:g} {0.03 / want:g} 100)'}, **kw)['hertz']
    # Two notes three octaves apart, 110 and 880 Hz: turn SCALE until the interval is right.
    low, high = run(lambda n: one(n, travel), (-2, 1))
    away = math.log2(high / low) / 3 - 1
    travel -= away / (more['ends'][1] - more['ends'][0])
    found = run(lambda n: one(n, travel), notes)
    base = found[list(notes).index(0)]
    return {n: CENT * (math.log2(f / base) - n) for n, f in zip(notes, found)}


@gate('oscillation follows FREQ CV within 10 cents from 55 Hz to 7 kHz and 40 cents at 14 kHz, SCALE set, nominal; cell bandwidths of 250 kHz and 1 MHz are shown')
def track(run):
    rows = {chip: tracking(run, chip=chip) for chip in CHIPS}
    other = {f'{bw / 1e3:g} kHz': tracking(run, bandwidth=bw) for bw in (250e3, 1e6)}
    show = lambda r: {f'{440 * 2.0 ** n:g} Hz': round(c, 1) for n, c in r.items()}
    fine = all(abs(c) <= (10 if n <= 4 else 40) for r in rows.values() for n, c in r.items())
    return fine, {'error in cents': {c: show(r) for c, r in rows.items()}, 'SSI2164 with another cell bandwidth': {k: show(r) for k, r in other.items()},
                  'note': 'simple models; the real slope and bandwidth of a chip are bench items'}


@gate('SCALE reaches one octave per volt for cells of 30 to 34 mV per dB with 1 % parts and a trimmer of its nominal value; a trimmer 25 % off is reported')
def scale_range(run):
    knob, ptc_ref = _find('cvdf', 'scale_a'), next(r for r, p in PLACED.items() if p['MPN'].startswith('TFPT'))
    def ends(sign, trimmer=1.0):
        t = {ptc_ref: 1 + 0.01 * sign, knob: 1 - 0.001 * sign, spec.TRIMMER: trimmer}
        return [r * OCTAVES() / (20 * math.log10(2)) for r in scale_for(tweaks=t)[1]['ends']]        # the slope in V per dB that gives one octave per volt here
    reach = lambda *trimmers: (max(ends(s, t)[0] for s in (-1, 1) for t in trimmers), min(ends(s, t)[1] for s in (-1, 1) for t in trimmers))
    low, high = reach(1.0)
    poor = reach(0.75, 1.25)
    travel, more = scale_for()
    a, b = more['ends']
    per_degree = CENT * (b - a) / 210
    return low <= 30e-3 and high >= 34e-3, {'range, mV per dB': [round(1e3 * low, 2), round(1e3 * high, 2)], 'range that is left with the trimmer 25 % off, mV per dB': round_all((1e3 * x for x in poor), 2),
                                            'travel for the assumed chip, %': round(100 * travel, 1), 'cents per octave for one degree of rotation': round(per_degree, 2),
                                            'inputs': 'the 1 % resistors of the CV depth stage change the scale by up to 1 % more; SCALE takes that up at the same time',
                                            'note': 'the end resistance of the trimmer, 2 % at most, takes up to 0.1 mV per dB off the upper end'}


@gate('1 cent per K or less at 440 Hz between 15 and 35 C, nominal; the limits of the compensation resistor and a plain resistor are reported')
def temperature(run):
    x = knob_for(440)
    def drift(tcr, f=440.0, rise=RISE):
        k = knob_for(f)
        low, mid, high = (ideal(vcf(knobs={'FREQ': k}, end=0, celsius=t, tcr=tcr, rise=rise), celsius=t, rise=rise) for t in (15.0, 25.0, 35.0))
        return CENT * math.log2(low / mid) / -10, CENT * math.log2(high / mid) / 10
    nominal, plus, minus, plain = run(drift, (0.0, 400.0, -400.0, None))
    others = {f'{f:g} Hz': round_all(drift(0.0, f), 2) for f in (55.0, 1760.0, 7040.0)}
    check = [cutoff(points=300, knobs={'FREQ': x}, end=0, celsius=t) for t in (15.0, 35.0)]
    return max(map(abs, nominal)) <= 1, {'cents per K below and above 25 C': round_all(nominal, 2), 'compensation resistor at +/-400 ppm/K, cents per K': [round_all(plus), round_all(minus)],
                                         'without compensation, cents per K': round_all(plain), 'other cutoffs, cents per K': others, 'cutoff at 15 and 35 C from the AC analysis, Hz': round_all(check),
                                         'note': 'board and chip change by the same amount and the chip stays 20 K warmer; a different rise or a draught is not covered. 8 ppm/K of the reference is below 0.1 cent per K'}


@gate('CV far above range: VCF at 0 V within 2 mV; far below: control pins inside their ratings; both recover within 1 ms')
def extremes(run):
    cases = [(chip, bus, volt, depth) for chip in CHIPS for bus in (MIN_BUS, MAX_BUS) for volt in (-12, 12) for depth in (0.0, 1.0)]
    def still(c):
        chip, bus, volt, depth_ = c
        up = (volt > 0) == (depth_ == 1.0)
        return up, vcf(chip=chip, bus=bus, end=0, knobs={'FREQ': 1.0 if up else 0.0, 'FREQ CV depth': depth_}, sources={'FREQ CV': f'DC {volt}'})
    rows = run(still, cases)
    top, bottom = [v for up, v in rows if up], [v for up, v in rows if not up]
    def back(c):
        chip, volt = c
        t, y = tran('v(vcf)', 1e-6, 4e-3, sheets=('frequency',), chip=chip, end=0, knobs={'FREQ': 0.5, 'FREQ CV depth': 1.0}, sources={'FREQ CV': f'PULSE({volt} 0 1m 1u 1u 1 2)'})
        off = np.where(np.abs(y[:, 0] - y[-1, 0]) > OCTAVES() / CENT)[0]
        return float(t[off[-1]] - 1e-3) if len(off) else 0.0
    slow = run(back, [(chip, v) for chip in CHIPS for v in (-12, 12)])
    return max(map(abs, top)) <= 2e-3 and max(bottom) < 9.5 and min(top + bottom) > -2e-3 and max(slow) <= 1e-3, {
        'VCF at the highest cutoff, mV': round_all((1e3 * min(top), 1e3 * max(top)), 3), 'VCF at the lowest cutoff, V': round_all((min(bottom), max(bottom)), 2),
        'back to within 1 cent after, us': round(1e6 * max(slow), 1), 'note': 'the control pin may go to the supplies'}


@gate('GAIN moves LP, BP and HP by 0.01 dB or less, and OUT is 80 dB or more down at zero')
def independence(run):
    def one(c):
        chip, g, res = c
        d = spice(deck('ac dec 10 20 20k\nwrdata out v(lp) v(bp) v(hp) v(out)', chip=chip, knobs={'RES': res, 'GAIN': g}, sources={'IN': 'DC 0 AC 1'}))[0]
        return [db(d[:, 3 * i + 1] + 1j * d[:, 3 * i + 2]) for i in range(4)]
    cases = list(itertools.product(CHIPS, (0.0, 1.0), (0.0, 0.7)))
    rows = dict(zip(cases, run(one, cases)))
    change = max(np.abs(rows[chip, 0.0, res][i] - rows[chip, 1.0, res][i]).max() for chip in CHIPS for res in (0.0, 0.7) for i in range(3))
    shut = max((rows[chip, 0.0, res][3] - rows[chip, 1.0, res][3]).max() for chip in CHIPS for res in (0.0, 0.7))
    return change <= 0.01 and shut <= -80, {'largest change of LP, BP or HP, dB': round(float(change), 5), 'OUT with GAIN at zero, dB': round(float(shut), 1),
                                            'note': 'the model has a floor of -100 dB, the listed maximum attenuation; stray coupling is not in it'}


# --- the linear amplifier: the gates of tzdm-mix4, for GAIN; the law also for RES --------------------------------------------------

AMPLIFIER = {'GAIN': ('gain', 'inn', 'out', 'gain_w', 'cvdg', 'sg', 'refg', 'audiog', 'vcg', _find('out', 'mout')),
             'RES': ('resonance', 'bp', 'd', 'res_w', 'cvdr', 'sr', 'refr', 'audior', 'vcr', _find('d', 'sd'))}


def law(name: str, volts):
    """Intended gain of an amplifier for the sum of its control voltages."""
    _, _, _, wiper, _, s, ref, audio, _, rf = AMPLIFIER[name]
    return (volts / R[_find(wiper, s)] - 5 / R[_find('n5v', s)]) * R[rf] / 5 * R[_find('n5v', ref)] / R[_find(audio, AMPLIFIER[name][1])]


def amp_sweep(name: str, low: float, high: float, step: float, level_=0.0, depth_=0.5, **kw):
    """CV, gain, control voltages and the control pins of one amplifier, with 1 V DC at its input."""
    sheet, source, out, wiper, cvd, *_, vc, _ = AMPLIFIER[name]
    d = spice(deck(f'dc VJ{JACK[name + " CV"]} {low:g} {high:g} {step:g}\nwrdata out v({source}) v({out}) v({wiper}) v({cvd}) v({vc})', sheets=(sheet,), drive={source: 'DC 1'},
                   knobs={name: level_, f'{name} CV depth': depth_}, **kw))[0]
    y = d[:, 1::2]
    return d[:, 0], -y[:, 1] / y[:, 0], y[:, 2] + y[:, 3], y[:, 4]


@gate('gain follows GAIN + depth x CV, and RES the same way, within 0.5 % of full scale between 0.02 and 0.98, nominal parts; the tolerance of GAIN is reported')
def gain_law(run):
    full = {'GAIN': 1.0, 'RES': R[_find('d', 'sd')] / 51e3}
    def error(chip, name, level_, depth_, tweaks=None, cells=None):
        _, have, volts, _ = amp_sweep(name, -5, 5, 0.1, level_, depth_, chip=chip, tweaks=tweaks, cells=cells)
        want = law(name, volts)
        inside = (want > 0.02 * full[name]) & (want < 0.98 * full[name])
        return float(np.abs(have - want)[inside].max()) / full[name]
    nominal = run(lambda c: error(*c), list(itertools.product(CHIPS, AMPLIFIER, (0.0, 0.6), (0.0, 1.0)))[1:])
    def corner(chip):
        listed = CHIPS[chip]['db']
        parts = [{_find('gain_w', 'sg'): 1.01, _find('cvdg', 'sg'): 1.01}, {_find('n5v', 'sg'): 1.01}, {_find('n5v', 'refg'): 1.001}, {_find('inn', 'audiog'): 1.001}, {_find('out', 'mout'): 1.001}]
        shifts = [error(chip, 'GAIN', 0.0, 1.0, tweaks=t) for t in parts]
        return sum(shifts) + error(chip, 'GAIN', 0.0, 1.0, cells={'GAIN audio': (listed + MATCH_DB, 0.0)})
    worst = run(corner, CHIPS)
    return max(nominal) <= 0.005, {'largest error, % of full scale': round(100 * max(nominal), 3),
                                   'GAIN, worst case of resistors and matching, % of full scale': {c: round(100 * w, 2) for c, w in zip(CHIPS, worst)}}


@gate('GAIN 0.97 to 1.03 with the slider fully up and far above the limit, over tolerances and track end resistance')
def limit_one(run):
    def one(c):
        chip, side, cv = c
        listed, near = CHIPS[chip]['db'], 1 + side * 0.001
        tweaks = {_find('gain_w', 'sg'): 1.01, _find('n5v', 'sg'): 0.99, _find('n5v', 'refg'): 0.999, _find('inn', 'audiog'): 1 / near, _find('out', 'mout'): near}
        cells = {'GAIN audio': (listed + side * MATCH_DB, 0.0), 'GAIN reference': (listed + MATCH_DB, 0.0)}
        _, g, _, vc = amp_sweep('GAIN', cv, cv + 1, 1, 1.0, 1.0, chip=chip, tweaks=tweaks, cells=cells)
        return float(g[0]), float(vc[0])
    cases = list(itertools.product(CHIPS, (-1, 1), (0, 10)))
    rows = dict(zip(cases, run(one, cases)))
    found = {chip: round_all((min(g for c, (g, _) in rows.items() if c[0] == chip), max(g for c, (g, _) in rows.items() if c[0] == chip)), 4) for chip in CHIPS}
    path = {chip: round(float(point('v(out)', chip=chip, end=0, knobs={'GAIN': 1.0}, sources={'IN': 'DC 1'})[0]), 4) for chip in CHIPS}
    return all(0.97 <= g <= 1.03 for g, _ in rows.values()) and min(path.values()) > 0, {'lowest and highest': found, 'IN to OUT, nominal parts': path, 'control voltage at the limit, mV': round(1e3 * max(abs(v) for _, v in rows.values()), 2)}


@gate('OUT 80 dB or more down with GAIN at zero (1 % end resistance, depth centred) and with a CV that pulls below zero')
def silence(run):
    def one(c):
        chip, level_, depth_, cv, corner = c
        tweaks = {_find('gain_w', 'sg'): 0.99, _find('n5v', 'sg'): 1.01} if corner else {}
        d = spice(deck('ac lin 1 1000 1000\nwrdata out v(inn) v(out)', chip=chip, tweaks=tweaks, sheets=('gain',), drive={'inn': 'DC 0 AC 1'}, bus=MIN_BUS,
                       knobs={'GAIN': level_, 'GAIN CV depth': depth_}, sources={'GAIN CV': f'DC {cv}'}))[0][0]
        return 20 * math.log10(abs(d[4] + 1j * d[5]) / abs(d[1] + 1j * d[2]))
    cases = [(chip, *c) for chip in CHIPS for c in ((0.0, 0.5, 0, False), (0.0, 0.5, 0, True), (0.0, 1.0, -5, False), (0.5, 0.0, 10, False))]
    rows = dict(zip(cases, run(one, cases)))
    return max(rows.values()) <= -80, {'GAIN at zero, dB': round(max(v for c, v in rows.items() if c[3] == 0), 1), 'CV below zero, dB': round(max(v for c, v in rows.items() if c[3]), 1)}


@gate('5 V of CV covers the full range at both ends of the GAIN CV and RES CV depth knobs; 0.01 or less of gain at the electrical centre')
def depth(run):
    def one(c):
        chip, name, level_, travel = c
        return [float(g) for g in amp_sweep(name, 0, 5, 5, level_, travel, chip=chip, end=0.01)[1]]
    cases = [(chip, n, *c) for chip in CHIPS for n in AMPLIFIER for c in ((0.0, 1.0), (1.0, 0.0), (0.5, 0.5))]
    rows = dict(zip(cases, run(one, cases)))
    top = {'GAIN': 0.97, 'RES': 2.05}
    centre_ = max(abs(r[1] - r[0]) for c, r in rows.items() if c[3] == 0.5)
    fine = all(r[1] >= top[c[1]] and r[0] <= 1e-4 for c, r in rows.items() if c[3] == 1.0) and all(r[0] >= top[c[1]] and r[1] <= 1e-4 for c, r in rows.items() if c[3] == 0.0)
    return fine and centre_ <= 0.01, {f'{n}, depth right, gain at 0 and 5 V': round_all(rows['SSI2164', n, 0.0, 1.0], 3) for n in AMPLIFIER} | {
        f'{n}, depth left and slider full, gain at 0 and 5 V': round_all(rows['SSI2164', n, 1.0, 0.0], 3) for n in AMPLIFIER} | {'change at the centre': round(centre_, 5)}


@gate('GAIN CV steps over the whole range, also from far below and above it, settle to 90 % within 100 us; gain never above 1.1, no oscillation')
def steps(run):
    kinds = ((0, 5), (5, 0), (-5, 10), (10, -5))
    def one(c):
        chip, (a, b) = c
        t, y = tran('v(inn) v(out)', 0.5e-6, 6e-3, chip=chip, sheets=('gain',), drive={'inn': 'DC 1'}, knobs={'GAIN CV depth': 1.0}, sources={'GAIN CV': f'PULSE({a} {b} 2m 1u 1u 1 2)'})
        g = -y[:, 1] / y[:, 0]
        before, after = g[np.searchsorted(t, 1.9e-3)], g[-1]
        share = (g - before) / (after - before)
        late = np.where((t > 2e-3) & (np.abs(1 - share) > 0.1))[0]
        return float(t[late[-1]] - 2e-3) if len(late) else 0.0, float(g.max()), float(np.ptp(share[t > 3e-3]))
    rows = dict(zip(itertools.product(CHIPS, kinds), run(one, itertools.product(CHIPS, kinds))))
    fine = max(r[0] for r in rows.values()) <= 100e-6 and max(r[1] for r in rows.values()) <= 1.1 and max(r[2] for r in rows.values()) < 0.005
    return fine, {f'{a:g} to {b:g} V, 90 %, us': round(1e6 * max(rows[c, (a, b)][0] for c in CHIPS), 1) for a, b in kinds} | {'highest gain': round(max(r[1] for r in rows.values()), 3)}


@gate('a GAIN CV ramp of 0 to 5 V in 10 ms from silence is followed within 1 ms; the jump at the start is reported')
def ramp(run):
    def one(chip):
        t, y = tran('v(inn) v(out) v(gain_w) v(cvdg)', 1e-6, 14e-3, chip=chip, sheets=('gain',), drive={'inn': 'DC 1'}, knobs={'GAIN CV depth': 1.0}, sources={'GAIN CV': 'PWL(0 0 2m 0 12m 5)'})
        have, want = -y[:, 1], np.clip(law('GAIN', y[:, 2] + y[:, 3]), 0, None)
        starts = t[np.argmax(want > 1e-3)]
        behind = np.where((np.abs(have - want) > 0.005) & (t > starts) & (want < 0.97))[0]
        near = have[(t > starts) & (t < starts + 2e-3)]
        return float(t[behind[-1]] - starts) if len(behind) else 0.0, float(np.max(near[20:] - near[:-20]))      # over 20 us
    rows = dict(zip(CHIPS, run(one, CHIPS)))
    return max(j for j, _ in rows.values()) <= 1e-3, {chip: {'follows after, ms': round(1e3 * j, 2), 'largest jump of gain within 20 us': round(k, 4)} for chip, (j, k) in rows.items()}


@gate('OUT within 1 dB of 1 kHz at 20 kHz with GAIN full')
def response(run):
    def one(c):
        d = spice(deck('ac lin 1 1000 1000\nwrdata out1 vdb(out)\nac lin 1 20000 20000\nwrdata out2 vdb(out)', chip=c[0], bandwidth=c[1], knobs={'GAIN': 1.0}, sources={'IN': 'DC 0 AC 1'}))
        return float(d[1][0, 1] - d[0][0, 1])
    rows = run(one, [(chip, bw) for chip in CHIPS for bw in (BANDWIDTH, 250e3)])
    return max(map(abs, rows)) <= 1, {'at 20 kHz, dB': round(rows[0], 2), 'cell bandwidth halved, dB': round(min(rows), 2)}


# --- large signals, offsets, noise --------------------------------------------------------------------------------------------------

@gate('5 V peak at any RES and 10 V peak at RES 0: no node of the filter core latches; 10 V at full RES recovers within 20 cycles; where clipping starts is reported')
def large(run):
    f0 = 500.0
    kn = {chip: knob_for(f0, chip=chip) for chip in CHIPS}
    def burst(c):
        chip, volts, res, f = c
        # A loud sine for 20 cycles, then silence: the outputs must fall back to the level that belongs to this RES.
        t, y = tran('v(lp) v(bp) v(hp) v(d)', 1 / f0 / 200, 60 / f0, chip=chip, sheets=FILTER, end=0, knobs={'FREQ': kn[chip], 'RES': res},
                    sources={'IN': burst_text(volts, f, 20 / f0)})
        loud, quiet = t < 20 / f0, t > 40 / f0
        return np.abs(y[loud]).max(axis=0), np.abs(y[quiet]).max(axis=0), np.abs(y[quiet].mean(axis=0)).max()
    cases = [(chip, v, res, f) for chip in CHIPS for v, res in ((5, 0.0), (5, 0.7), (5, 1.0), (10, 0.0), (10, 1.0)) for f in (100.0, 500.0)]
    rows = dict(zip(cases, run(burst, cases)))
    calm = {res: max(max(r[1][:3]) for c, r in rows.items() if c[2] == res) for res in (0.0, 0.7, 1.0)}
    mean = max(r[2] for r in rows.values())
    def clip(res):
        """Largest sine at the cutoff that every output passes with less than 1 % compression of the peak at BP."""
        x = kn['SSI2164']
        small = None
        for volts in (0.05, 0.25, 0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11):
            y = tran('v(bp)', 1 / f0 / 200, 60 / f0, 50 / f0, sheets=FILTER, end=0, knobs={'FREQ': x, 'RES': res}, sources={'IN': f'SIN(0 {volts} {f0})'})[1]
            g = np.abs(y).max() / volts
            small = small or g
            if g < 0.99 * small:
                return volts
        return 11
    starts = dict(zip((0.0, 0.5, 0.7), run(clip, (0.0, 0.5, 0.7))))
    return calm[0.0] < 0.02 and calm[0.7] < 0.02 and 3.5 < calm[1.0] < 6.5 and mean < 0.15, {
        'peaks at LP, BP, HP and D while loud, V': {f'{v} V, RES {res:g}': round_all(np.max([r[0] for c, r in rows.items() if c[1:3] == (v, res)], axis=0)) for v, res in ((5, 0.0), (5, 0.7), (5, 1.0), (10, 0.0), (10, 1.0))},
        'largest LP, BP or HP 20 cycles after the input stops, V': {f'RES {k:g}': round(float(v), 3) for k, v in calm.items()}, 'largest mean value then, V': round(float(mean), 3),
        'the peak at BP loses 1 % from this input at the cutoff, V peak': {f'RES {k:g}': v for k, v in starts.items()}}


def burst_text(volts: float, hertz: float, stop: float) -> str:
    """A sine until stop, then 0 V, as a source."""
    count = int(stop * hertz * 64)
    points = ' '.join(f'{i / hertz / 64:.7g} {volts * math.sin(2 * math.pi * i / 64):.5g}' for i in range(count + 1))
    return f'PWL({points} {stop + 1e-5:.7g} 0)'


@gate('stated, no limit: DC at the outputs with inputs grounded over the cutoff range')
def dc_offset(run):
    def one(c):
        chip, x, constant = c
        listed = CHIPS[chip]
        gain = 10 ** ((listed['db'] - vcf(chip=chip, knobs={'FREQ': x}, end=0) / slope(25)) / 20)
        # The listed output offset is taken to fall with the gain of the cell; a constant part of 1 nA is shown on its own.
        amps = 1e-9 if constant else listed['offset'] * gain
        cells = {n: (listed['db'], amps) for n in ('BP', 'LP')}
        return [1e3 * abs(v) for v in point('v(lp) v(bp) v(hp)', sheets=FILTER, chip=chip, end=0, knobs={'FREQ': x}, cells=cells, offsets={} if constant else {'hp': VOS, 'bp': VOS, 'lp': VOS, 'inn': VOS})]
    knobs = (0.0, 0.5, 1.0)
    follow, fixed = ({(chip, x): r for (chip, x), r in zip(itertools.product(CHIPS, knobs), run(one, [(chip, x, k) for chip in CHIPS for x in knobs]))} for k in (False, True))
    out = {chip: 1e3 * (CHIPS[chip]['offset'] * R[_find('out', 'mout')]) for chip in CHIPS}
    show = lambda rows, chip: {f'FREQ {x:g}': round_all(rows[chip, x]) for x in knobs}
    return True, {'LP, BP, HP in mV, if the offset current falls with the gain': {c: show(follow, c) for c in CHIPS}, 'LP, BP, HP in mV for each constant 1 nA': show(fixed, 'SSI2164'),
                  'OUT with GAIN full, mV': round_all(out.values()), 'note': 'the makers list the offset current at gain 1 only, 150 nA and 50 nA typical. How much is left at low gain decides the DC at low cutoffs: bench item'}


@gate('stated, no limit: noise at the outputs, 20 Hz to 20 kHz, cutoff at 1 kHz')
def noise(run):
    nq = float(np.interp(1.8, *zip(*((ring(knobs={'RES': x}, end=0), x) for x in np.linspace(0.6, 0.85, 26)))))
    def one(c):
        chip, out, res, gain = c
        x = knob_for(1000, chip=chip)
        d = spice(deck(f'noise v({out}) VJJ1 dec 60 20 20k 1\nsetplot noise1\nwrdata out onoise_spectrum', chip=chip, end=0, knobs={'FREQ': x, 'RES': res, 'GAIN': gain}, sources={'IN': 'DC 0 AC 1'}, noisy=True))[0]
        return 1e6 * float(np.sqrt(np.trapezoid(d[:, 1] ** 2, d[:, 0])))
    cases = [(chip, out, res, 1.0) for chip in CHIPS for out in ('lp', 'bp', 'hp') for res in (0.0, nq)] + [(chip, 'out', 0.0, g) for chip in CHIPS for g in (1.0, 0.0)]
    rows = dict(zip(cases, run(one, cases)))
    return True, {'RES at zero, LP, BP, HP, uV': {c: round_all(rows[c, o, 0.0, 1.0] for o in ('lp', 'bp', 'hp')) for c in CHIPS}, 'Q 10, LP, BP, HP, uV': {c: round_all(rows[c, o, nq, 1.0] for o in ('lp', 'bp', 'hp')) for c in CHIPS},
                  'OUT with GAIN full and at zero, uV': {c: round_all(rows[c, 'out', 0.0, g] for g in (1.0, 0.0)) for c in CHIPS},
                  'note': 'every cell is counted with its listed noise at unity gain, although it works at a lower gain: the makers list no other value, so this is cautious'}


# --- stability, supplies, faults ----------------------------------------------------------------------------------------------------

STRAYS = {('mbp', '0'): 10e-12, ('mlp', '0'): 10e-12, ('sh', '0'): 5e-12, ('ph', '0'): 5e-12, ('sd', '0'): 10e-12, ('mout', '0'): 10e-12, ('sf', '0'): 5e-12,
          ('inn_fb', '0'): 5e-12, ('vcf', '0'): 20e-12, ('vcf_fb', '0'): 5e-12, ('n5v_fb', '0'): 5e-12,
          **{(f'cvd{k}_fb', '0'): 5e-12 for k in 'frg'}, **{(f'cvd{k}_p', '0'): 5e-12 for k in 'frg'},
          **{(f'{k}_e', '0'): 10e-12 for k in ('freq', 'res', 'gain')}}


def servo_margins(run, strays=(5e-12, 60e-12), extra=None) -> dict:
    """Lowest phase margin of both servos by stray capacitance at the summing node."""
    def one(c):
        name, chip, bw, farad, g = c
        sheet, _, _, wiper, cvd, s, *_ = AMPLIFIER[name]
        want = (g * 5 / R[_find('n5v', AMPLIFIER[name][6])] + 5 / R[_find('n5v', s)]) * R[_find(wiper, s)]
        return margin('servo' + s[1], chip=chip, bandwidth=bw, strays={(s, '0'): farad} | {k: v for k, v in (extra or {}).items() if s in k}, end=0,
                      knobs={name: 0.0, f'{name} CV depth': 1.0}, sources={f'{name} CV': f'DC {want:g}'})
    cases = [(n, chip, bw, farad, g) for n in AMPLIFIER for chip in CHIPS for bw in (BANDWIDTH, 250e3) for farad in strays for g in (0.002, 0.01, 0.1, 0.5, 0.9, 0.99)]
    return dict(zip(cases, run(one, cases)))


@gate('45 degrees or more around both servos: 5 to 60 pF at the summing node, gain 0.002 to 0.99, both chips, cell bandwidth 500 and 250 kHz')
def servo_loops(run):
    found = servo_margins(run)
    low = min(found, key=found.get)
    return found[low] >= 45, {'lowest, degrees': round(found[low], 1), 'at': f'{low[0]}, {low[1]}, {low[2] / 1e3:g} kHz, {low[3] * 1e12:g} pF, gain {low[4]}', 'highest, degrees': round(max(found.values()), 1), 'cases': len(found)}


def signal_margins(run, strays=None) -> dict:
    strays = STRAYS if strays is None else strays
    cases = {n: (n.lower(), {}) for n in ('INN', 'HP', 'BP', 'LP', 'D')}
    cases |= {f'{n} at the highest cutoff': (n.lower(), {'drive': {'vcf': 'DC 0'}}) for n in ('HP', 'BP', 'LP')}
    cases |= {f'{n} with 10 nF at the jacks': (n.lower(), {'cable': 1e-8}) for n in ('HP', 'BP', 'LP')}
    cases |= {'D, RES full': ('d', {'knobs': FULL}), 'D, limiter on': ('d', {'knobs': FULL, 'drive': {'bp': 'DC 4.5'}}), 'D, limiter on, other half': ('d', {'knobs': FULL, 'drive': {'bp': 'DC -4.5'}})}
    cases |= {f'{n} CV depth, knob at {w:.0%}': (f'cvd{n[0].lower()}', {'knobs': {f'{n} CV depth': w}}) for n in ('FREQ', 'RES', 'GAIN') for w in (0.0, 0.5, 1.0)}
    cases |= {f'FREQ sum, slider at {x:.0%}': ('fsum', {'knobs': {'FREQ': x}, 'end': 0}) for x in (0.0, 0.5, 1.0)}
    cases |= {f'FREQ amplifier, {chip}, slider at {x:.0%}': ('vcf_drv', {'knobs': {'FREQ': x}, 'chip': chip, 'end': 0}) for chip in CHIPS for x in (0.0, 0.5, 0.9, 1.0)}
    cases |= {f'OUT, {c * 1e9:g} nF': ('drive', {'cable': c, 'knobs': {'GAIN': 1.0}}) for c in (0, 1e-10, 1e-9, 1e-8)} | {'OUT into 1 k': ('drive', {'load': 1e3, 'knobs': {'GAIN': 1.0}}), '-5 V reference': ('n5v', {})}
    # The model finds no operating point of the follower below 0.7 V. Its loop hardly depends on the voltage.
    dark = {'sources': {}, 'drive': {'cvdr': 'DC -4', 'cvdg': 'DC -4', 'vcf': 'DC 3'}}
    cases |= {f'{n} lamp, {state}': (f'{n.lower()}_l', kw) for n in ('FREQ', 'RES', 'GAIN')
              for state, kw in (('lit', {'knobs': {'RES': 0.6, 'GAIN': 0.6}, 'drive': {'vcf': 'DC 0.5'}}), ('dark', dark))}
    cases |= {f'FREQ lamp, follower at {v} V': ('vcf_b', {'drive': {'vcf': f'DC {v}'}}) for v in (0.8, 1.5, 2.2)}
    return dict(zip(cases, run(lambda c: round(margin(c[0], strays=strays, **c[1]), 1), cases.values())))


@gate('45 degrees or more around every other op amp, outputs with 0 to 10 nF, the FREQ amplifier from 0 to 2 V; the amplifier under test uses the TI model')
def signal_loops(run):
    found = signal_margins(run)
    return min(found.values()) >= 45, found


@gate('no oscillation of the whole circuit above the audio range: RES 0.7 and full, cutoff 1 kHz and the highest, both chips')
def whole(run):
    def one(c):
        chip, res, x = c
        t, y = tran('v(lp) v(bp) v(hp) v(d) v(vcf) v(vcr) v(vcg) v(out)', 2e-8, 200e-6, chip=chip, end=0, strays=STRAYS, knobs={'RES': res, 'FREQ': x, 'GAIN': 0.5}, sources={'IN': 'PULSE(0 5 1u 0.1u 0.1u 1 2)'})
        grid = np.arange(100e-6, 200e-6, 2e-8)
        lines = [np.abs(np.fft.rfft(np.interp(grid, t, v) * np.blackman(len(grid)))) / 0.42 / len(grid) * 2 for v in y.T]
        return float(max(v[200:].max() for v in lines))                  # lines are 10 kHz apart: 2 MHz and above, past the harmonics of a clipped wave
    cases = list(itertools.product(CHIPS, (0.7, 1.0), (0.55, 1.0)))
    worst = max(run(one, cases))
    return worst < 1e-3, {'largest line above 2 MHz at any op amp or control node, mV': round(1e3 * worst, 3), 'note': 'simple op amp models'}


@gate('5 V reference: load within +/-10 mA and capacitor inside the 1 to 50 uF and 0 to 1.5 ohm of its data sheet')
def reference(run):
    knobs = {'FREQ': 0.0, 'RES': 0.0, 'GAIN': 0.0}
    amps = [float(point('i(vrefi)', bus=MAX_BUS, end=0, knobs=k)[0]) for k in (knobs, {'FREQ': 1.0, 'RES': 1.0, 'GAIN': 1.0})]
    amps += [float(x) for x in np.array(tran('i(vrefi)', 5e-6, 20e-3, 10e-3, sheets=(), end=0, knobs={'FREQ': 0.5, 'RES': 1.0, 'GAIN': 1.0}, sources={'IN': 'SIN(0 5 500)'})[1])[:, 0][::50]]
    # 10 uF, 10 % tolerance, 15 % over temperature, 20 % DC bias at 5 V taken as a cautious share; resistor 1 %
    farad = (10e-6 * 0.9 * 0.85 * 0.8, 11e-6 * 1.15)
    ohm = R[_find('p5v', 'ref_esr')]
    return max(map(abs, amps)) < 10e-3 and farad[0] > 1e-6 and farad[1] < 50e-6 and ohm * 1.01 + 0.05 <= 1.5, {
        'load, mA': round_all((1e3 * min(amps), 1e3 * max(amps)), 2), 'capacitor with tolerances, uF': round_all((1e6 * x for x in farad)), 'series resistance, ohm': ohm,
        'note': 'the maker gives these limits instead of a phase margin; there is no model of the output stage in this simulation'}


@gate('power-up and power-down with ramps of 1, 10 and 100 ms: the filter settles, no latch-up')
def ramps(run):
    def one(c):
        chip, ms, order = c
        s = ms * 1e-3
        end_ = {1: 40e-3, 10: 60e-3, 100: 260e-3}[ms]
        lag = {'together': (0, 0), '+12 V first': (0, 5e-3), '-12 V first': (5e-3, 0)}[order]
        wave = lambda volt: f'PWL(0 0 {lag[volt < 0] + 1e-6:g} 0 {lag[volt < 0] + s:g} {volt:g})'
        t, y = tran('v(lp) v(bp) v(hp) v(vcf) v(vcr) v(vcg) v(out)', min(s / 200, 2e-5), end_, chip=chip, end=0, knobs={'FREQ': 0.8, 'RES': 0.3, 'GAIN': 0.5}, ramp=wave, sources={'IN': 'DC 1'})
        last, still = y[-1], point('v(lp) v(bp) v(hp) v(vcf) v(vcr) v(vcg) v(out)', chip=chip, end=0, knobs={'FREQ': 0.8, 'RES': 0.3, 'GAIN': 0.5}, sources={'IN': 'DC 1'})
        settled = np.abs(y - still).max(axis=1) > 0.02
        return float(np.abs(last - still).max()), float(t[np.where(settled)[0][-1]] - max(lag) - s) if settled.any() else 0.0, float(y[:, 3:6].min())
    cases = [(chip, ms, o) for chip in CHIPS for ms in (1, 10, 100) for o in (('together', '+12 V first', '-12 V first') if ms < 100 else ('together',))]
    rows = run(one, cases)
    def down(chip):
        """An interruption: both rails to 0 V in 1 ms and back after 20 ms."""
        t, y = tran('v(lp) v(bp) v(hp) v(vcf)', 2e-5, 80e-3, chip=chip, end=0, knobs={'FREQ': 0.8}, ramp=lambda volt: f'PWL(0 {volt:g} 10m {volt:g} 11m 0 31m 0 32m {volt:g})', sources={'IN': 'DC 1'})
        return float(np.abs(y[-1] - y[2]).max())
    cut = run(down, CHIPS)
    return max(r[0] for r in rows) < 0.02 and max(cut) < 0.02 and min(r[2] for r in rows) > -0.05, {
        'largest difference from the settled state, mV': round(1e3 * max(max(r[0] for r in rows), max(cut)), 2), 'settled after the end of the ramp, ms': round(1e3 * max(r[1] for r in rows), 1),
        'lowest control voltage, mV': round(1e3 * min(r[2] for r in rows), 2), 'note': 'the models of the chips are ideal below their supply range: real start-up, brown-out and one missing rail stay bench items'}


@gate('outputs shorted and 12 V on every input and output, module on and off, 12.6 V bus: every part inside its ratings')
def faults(run):
    out_r = {'LP': _find('lp', 'lp_j'), 'BP': _find('bp', 'bp_j'), 'HP': _find('hp', 'hp_j'), 'OUT': _find('drive', 'out')}
    def short(c):
        chip, volt = c
        y = point('v(lp) v(bp) v(hp) v(drive)', chip=chip, load=1e-3, bus=MAX_BUS, end=0, knobs={'GAIN': 1.0, 'FREQ': 1.0}, sources={'IN': f'DC {volt}'})
        return float(np.abs(y).max())
    drive = max(run(short, list(itertools.product(CHIPS, (-12, 12)))))
    top = MAX_BUS - 0.35
    ohm = R[out_r['LP']] * 0.99
    # The op amp at one rail, 12 V of the other sign at the jack. The op amp loses 1 V at this current (data sheet Figures 14 and 15).
    against = (MAX_BUS - 0.35 - 1 + 12) / ohm
    found = {'output shorted, mA': round(1e3 * drive / ohm, 1), 'output against 12 V of the other sign, mA': round(1e3 * against, 1), 'output resistor then, mW': round(1e3 * against ** 2 * ohm),
             'output with the module off and 12 V at the jack, mA': round(1e3 * 12 / ohm, 1)}
    def one(c):
        chip, bus, volt, travel = c
        nets = ('cvdf_p', 'cvdr_p', 'cvdg_p', 'cvdf_fb', 'cvdr_fb', 'cvdg_fb', 'vcf', 'vcr', 'vcg', 'sr', 'sg')
        knobs = dict.fromkeys(HOME, travel)
        v = point(' '.join(f'v({n})' for n in nets), chip=chip, bus=bus, knobs=knobs, sources={spec.JACKS[r][0]: f'DC {volt}' for r in spec.INPUTS}, end=0)
        return float(np.abs(v[6:9]).max()), float(v[6:9].min()), float(np.abs(v[9:]).max())
    rows = run(one, list(itertools.product(CHIPS, (MAX_BUS, 0.0), (-12, 12), (0.0, 1.0))))
    # With the module off the op amp and cell inputs can be held near GND by their protection diodes, so the resistors alone set the current.
    into_opamp = 12 / R[_find('depthf_w', 'cvdf_p')]
    into_cell = max(top / R[_find('bp', 'ilp')], top / R[_find('bp', 'audior')], top / R[_find('inn', 'audiog')])
    # A wiper at an end against 12 V: the track carries it. The pot is rated 50 mW at 70 C, 20 V AC.
    track = 12 ** 2 / 100e3
    found |= {'control pins, highest and lowest V': [round(max(r[0] for r in rows), 2), round(min(r[1] for r in rows), 4)], 'cell outputs, largest V': round(max(r[2] for r in rows), 2),
              'into an op amp input, module off, mA': round(1e3 * into_opamp, 2), 'into a cell input, mA': round(1e3 * into_cell, 2), 'depth pot, mW': round(1e3 * track, 2)}
    # Ratings: 65 mA short circuit and 10 mA input current of the op amp, 0.5 W of the resistor, control pin inside the supplies, 1 mA cell input.
    return (against < 65e-3 and against ** 2 * ohm < 0.5 and into_opamp < 10e-3 and into_cell < 1e-3 and max(r[0] for r in rows) < 9.5 and min(r[1] for r in rows) > -0.05 and max(r[2] for r in rows) < 0.75), found


@gate('lamps: 0.8 to 1.5 mA with a slider fully up, 0.05 mA or less at its lower end and with a negative CV there; each follows its CV; 10 mA or less at every extreme')
def lamps(run):
    ohm = {name: R[_find(f'{name.lower()}_e', 'vcf_b' if name == 'FREQ' else '0')] for name in ('FREQ', 'RES', 'GAIN')}
    def one(c):
        name, travel, cv = c
        low, foot = point(f'v({name.lower()}_e) ' + ('v(vcf_b)' if name == 'FREQ' else 'v(p5v)'), knobs={name: travel, f'{name} CV depth': 1.0}, sources={f'{name} CV': f'DC {cv}'})
        return 1e3 * (low - (foot if name == 'FREQ' else 0)) / ohm[name]
    cases = list(itertools.product(ohm, ((1.0, 0), (0.5, 0), (0.0, 0), (0.0, -5), (0.0, 5), (1.0, 12))))
    rows = dict(zip([(n, *c) for n, c in cases], run(lambda c: one((c[0], *c[1])), cases)))
    up, down = [rows[n, 1.0, 0] for n in ohm], [max(rows[n, 0.0, 0], rows[n, 0.0, -5]) for n in ohm]
    return 0.8 <= min(up) and max(up) <= 1.5 and max(down) <= 0.05 and min(rows[n, 0.0, 5] for n in ohm) >= 0.4 and max(rows.values()) <= 10, {
        f'{n}, mA': {'up, middle, down': round_all((rows[n, 1.0, 0], rows[n, 0.5, 0], rows[n, 0.0, 0]), 3), 'down with a CV of -5 and 5 V': round_all((rows[n, 0.0, -5], rows[n, 0.0, 5]), 3),
                     'up with a CV of 12 V': round(rows[n, 1.0, 12], 2)} for n in ohm}


@gate('70 mA or less per rail by data sheet maxima, below the 120 mA hold current of the fuse at 50 C')
def supply_current(run):
    count = lambda mpn: sum(p['MPN'] == mpn for p in PLACED.values())
    quiet = 8.0 * count('SSI2164S-TU') + 1.5 * (4 * count('OPA4197IPWR') + 2 * count('OPA2197IDR'))
    load = 1e3 * float(point('i(vrefi)', end=0, knobs={'FREQ': 1.0, 'RES': 1.0, 'GAIN': 1.0})[0])
    minus5 = 5e3 * sum(1 / R[r] for r in R if r[0] == 'R' and 'n5v' in (at(r, '1'), at(r, '2')))
    typical = 6.0 * count('SSI2164S-TU') + 1.0 * (4 * count('OPA4197IPWR') + 2 * count('OPA2197IDR'))
    top = point('v(freq_e) v(vcf_b) v(res_e) v(gain_e)', end=0, knobs={'FREQ': 1.0, 'RES': 1.0, 'GAIN': 1.0})
    lit = 1e3 * (max(top[0] - top[1], 0) / R[_find('freq_e', 'vcf_b')] + top[2] / R[_find('res_e', '0')] + top[3] / R[_find('gain_e', '0')])
    plus, minus = quiet + 1.5 + load + lit, quiet + minus5 + 1
    drop = lambda ma: ma * 1e-3 * FUSE_R + 0.35
    # The follower of the FREQ lamp passes its current, 1 mA, to the negative rail.
    return max(plus, minus) <= 70, {'+12 V, mA': round(plus, 1), '-12 V, mA': round(minus, 1), 'typical, mA': [round(typical + 1.0 + load + lit, 1), round(typical + minus5 + 1, 1)], 'of that the three lamps fully lit, mA': round(lit, 1),
                                    'fuse and Schottky at the highest fuse resistance, V': round(drop(max(plus, minus)), 2),
                                    'note': 'without signal and load current; each shorted output adds up to 8 mA to one rail'}


def build(only: list[str]) -> dict:
    LIBRARY[:] = [models()]
    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        def run(function, items):
            return list(pool.map(function, items))
        out = {}
        for name, limit, function in GATES:
            if only and name not in only:
                continue
            start = time.monotonic()
            ok, found = function(run)
            out[name] = {'limit': limit, 'status': 'PASS' if ok else 'FAIL', 'found': found}
            print(f'{out[name]["status"]} {name}: {json.dumps(found)} ({time.monotonic() - start:.0f} s)', flush=True)
    return {'circuit_sha256': circuit_digest(),
            'models': [{k: OPAMP[k] for k in ('part', 'title', 'url', 'sha256')},
                       {'part': 'SSI2164 and V2164', 'title': 'Behavioural cell written from the data sheets in sim/run.py; not a maker\'s model'}],
            'conditions': 'Digital simulation; nothing was measured. The op amps are a simple 10 MHz model except in the phase margin gates, where the amplifier '
                          'under test uses the TI model. The diodes are fits to the data sheets.', 'gates': out}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('gates', nargs='*', help='run only these gates and do not write results.json')
    options = parser.parse_args()
    if options.check:
        found = json.loads(RESULTS.read_text())
        failed = [k for k, v in found['gates'].items() if v['status'] != 'PASS']
        if found['circuit_sha256'] != circuit_digest() or failed:
            print(f'FAIL: failed gates {failed}, or the results belong to another circuit; run sim/run.py')
            return 1
        print(f'PASS: {len(found["gates"])} recorded gates belong to this circuit')
        return 0
    found = build(options.gates)
    if not options.gates:
        RESULTS.write_text(json.dumps(found, indent=1) + '\n')
    return any(g['status'] != 'PASS' for g in found['gates'].values())


if __name__ == '__main__':
    raise SystemExit(main())
