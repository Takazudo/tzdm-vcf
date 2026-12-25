#!/usr/bin/env python3
"""Schematic gate, from KiCad's own ERC and netlist exports.

    python3 verify.py [--mutate]

check_nets() traces the circuit from the jacks and the header with the data sheet pin numbers below, without reading the
specification: it also runs on the pad nets of a board file. Every net it passes must hold exactly the listed terminals. The
netlist is then compared with the specification, and every part with the component inventory. --mutate breaks a copy once per
rule and requires the matching finding.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402

REPO = HERE.parents[2]
KICAD = '10.0.9'
INVENTORY = REPO / '.claude/skills/component-spec-audit/references/inventory.json'
FIELDS = ('MPN', 'Manufacturer', 'LCSC')
KINDS = {line[3]: kind for kind, line in spec.LINES.items()}

# Data sheet pins. Two-pin resistors, capacitors and fuses have no polarity and need no entry.
PINS = {
    'power': {**dict.fromkeys(('1', '2'), 'neg'), **dict.fromkeys('345678', 'gnd'), **dict.fromkeys(('9', '10'), 'pos')},  # Doepfer A-100 10-pin bus
    'opamp': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'out3', '9': 'in3-', '10': 'in3+',
              '14': 'out4', '13': 'in4-', '12': 'in4+', '4': 'v+', '11': 'v-'},                                            # OPA4197 PW, TI SBOS737
    'dual': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'v+', '4': 'v-'},          # OPA2197 D, TI SBOS737
    'vca': {'2': 'in1', '3': 'vc1', '4': 'out1', '7': 'in2', '6': 'vc2', '5': 'out2', '10': 'in3', '11': 'vc3', '12': 'out3',
            '15': 'in4', '14': 'vc4', '13': 'out4', '16': 'v+', '9': 'v-', '8': 'gnd', '1': 'mode'},                       # SSI2164 Rev. 3.4; V2164M/D is equal
    'reference': {'2': 'in', '4': 'gnd', '5': 'nr', '6': 'out', '1': 'nc', '3': 'nc', '7': 'nc', '8': 'nc'},                              # REF5050 DGK, TI SBOS410
    'diodes': {'1': 'a', '2': 'k', '3': 'mid'},                                                                            # BAV99: anode 1, cathode 2, 3 common
    'diode': {'1': 'k', '2': 'a'},                                                                                         # SOD-123 footprint: pad 1 is the cathode band
    'schottky': {'1': 'k', '2': 'a'},                                                                                      # D_SMA footprint: pad 1 is the cathode band
    'trim': {'1': 'ccw', '2': 'wiper', '3': 'cw'},                                                                         # TC33X drawing
    'pot': {'1': 'ccw', '2': 'wiper', '3': 'cw', '4': 'tab', '5': 'tab'},                                                  # RV09AF drawing
    'slider': {'1': 'low', '2': 'wiper', '3': 'high', 'L': 'free', 'E': 'lamp-k', 'B': 'lamp-a'},                          # PTL, page 4, Circuit: B (+), E (-), L dummy
    'jack': {'T': 'tip', 'TN': 'switch', 'S': 'sleeve'},
}
PINS['small100k'] = PINS.pop('pot')
SECTIONS = '1234'


def kicad(*args) -> str:
    r = subprocess.run(['kicad-cli', *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'kicad-cli {" ".join(map(str, args))} failed: {r.stdout}{r.stderr}')
    return r.stdout.strip()


def read_netlist(path: Path):
    """({net name: set of (ref, pin)}, {ref: (MPN, manufacturer, LCSC code, footprint)})."""
    root = ET.parse(path).getroot()
    nets = {n.get('name'): {(x.get('ref'), x.get('pin')) for x in n.iter('node')} for n in root.iter('net')}
    parts = {c.get('ref'): (*(c.findtext(f'fields/field[@name="{f}"]') or '' for f in FIELDS), c.findtext('footprint').split(':')[-1])
             for c in root.iter('comp')}
    return nets, parts


class Trace:
    """Follows nets through parts, and collects findings instead of stopping.

    A terminal is written kind.pin, such as pot.cw, or only the kind for a part without polarity. Op amp and 2164 terminals
    leave out the section, because any section may do any job."""

    def __init__(self, nets, kinds):
        self.nets, self.kinds, self.errors = nets, kinds, []
        self.at = {node: name for name, nodes in nets.items() for node in nodes}

    def need(self, ok, message):
        if not ok:
            self.errors.append(message)
        return ok

    def terminal(self, node):
        ref, pin = node
        kind = self.kinds.get(ref, '?')
        return f'{kind}.{re.sub("[1-4]", "", PINS[kind].get(pin, pin))}' if kind in PINS else kind

    def pin(self, ref, name):
        """The net of a named pin."""
        return next((self.at.get((ref, p)) for p, n in PINS[self.kinds[ref]].items() if n == name), None)

    def holds(self, net, want, label):
        """The net has exactly these terminals, written as '2*kind.pin kind'."""
        expected = []
        for item in want.split():
            count, _, name = item.rpartition('*')
            expected += [name] * int(count or 1)
        have = sorted(map(self.terminal, self.nets.get(net, ())))
        self.need(have == sorted(expected), f'{label}: {net} holds {", ".join(have)}, expected {", ".join(sorted(expected))}')

    def across(self, net, kind, label):
        """Far net of the only unpolarized part of a kind on a net."""
        found = sorted({r for r, _ in self.nets.get(net, ()) if self.kinds.get(r) == kind})
        if not self.need(len(found) == 1, f'{label}: expected one {kind} on {net}, found {found}'):
            return None
        a, b = (self.at.get((found[0], p)) for p in '12')
        return b if a == net else a

    def between(self, a, b, kind, label):
        """At least one part of a kind joins two nets."""
        self.need(any(self.kinds.get(r) == kind and {self.at.get((r, '1')), self.at.get((r, '2'))} == {a, b} for r, _ in self.nets.get(a, ())),
                  f'{label}: no {kind} between {a} and {b}')

    def owner(self, net, terminal, label):
        """(reference, section) of the only such terminal on a net."""
        found = [(r, PINS[self.kinds[r]][p]) for r, p in self.nets.get(net, ()) if self.terminal((r, p)) == terminal]
        if not self.need(len(found) == 1, f'{label}: expected one {terminal} on {net}, found {len(found)}'):
            return None, ''
        ref, name = found[0]
        return ref, ''.join(c for c in name if c in SECTIONS)

    def amp(self, net, side, label, kind='opamp'):
        """(output net, net of the other input) of the amplifier that has one input on a net."""
        ref, n = self.owner(net, f'{kind}.in{side}', label)
        return (self.pin(ref, f'out{n}'), self.pin(ref, f'in{n}{"+" if side == "-" else "-"}')) if ref else (None, None)

    def loose(self, node):
        net = self.at.get(node)
        return net is None or (len(self.nets[net]) == 1 and net.startswith('unconnected-'))


def _power(t: Trace) -> None:
    gnd, vcc, vee, p5, n5 = spec.GND, spec.VCC, spec.VEE, spec.P5V, spec.N5V
    header = next((r for r, k in t.kinds.items() if k == 'power'), None)
    rail = {name: {t.at.get((header, p)) for p, n in PINS['power'].items() if n == name} for name in ('neg', 'gnd', 'pos')}
    t.need(rail['gnd'] == {gnd}, f'power header: ground pins are on {rail["gnd"]}')
    for name, supply, first, second, bulk in (('pos', vcc, 'a', 'k', 2), ('neg', vee, 'k', 'a', 1)):
        label = f'{"+12" if name == "pos" else "-12"} V entry'
        if not t.need(len(rail[name]) == 1, f'{label}: header pins are on {rail[name]}'):
            continue
        raw = next(iter(rail[name]))
        t.holds(raw, f'2*power.{name} schottky.{first}', label)
        middle = t.pin(t.owner(raw, f'schottky.{first}', label)[0] or header, second)
        t.holds(middle, f'schottky.{second} fuse', label)
        t.need(t.across(middle, 'fuse', label) == supply, f'{label}: the fuse does not feed {supply}')
        for kind, want in (('100n', 7), ('10u', bulk)):
            near = sum(1 for r in {r for r, _ in t.nets.get(supply, ())} if t.kinds[r] == kind and {t.at.get((r, p)) for p in '12'} == {supply, gnd})
            t.need(near == want, f'{supply} has {near} capacitors {kind} to GND, needs {want}')
    chips = lambda pin: f'4*opamp.{pin} 2*vca.{pin} dual.{pin}'
    t.holds(vcc, f'fuse 2*10u 7*100n {chips("v+")} reference.in', 'VCC')
    t.holds(vee, f'fuse 10u 7*100n {chips("v-")} schottky.a', 'VEE')            # the last one is the clamp for a missing -12 V
    clamp, _ = t.owner(vee, 'schottky.a', 'VEE clamp')
    t.need(clamp and t.pin(clamp, 'k') == gnd, 'VEE clamp: its cathode is not on GND')
    ref, _ = t.owner(p5, 'reference.out', '5 V reference')
    if ref:
        t.need(t.pin(ref, 'gnd') == gnd, '5 V reference: its ground pin is not on GND')
        t.need(all(t.loose((ref, p)) for p in '1378'), '5 V reference: a pin that must stay open is connected')
        t.holds(t.pin(ref, 'nr'), 'reference.nr 1u', '5 V reference, noise filter')
        t.between(t.pin(ref, 'nr'), gnd, '1u', '5 V reference, noise filter')
    series = t.across(p5, '1.2R', '5 V reference, output capacitor')
    t.holds(series, '1.2R 10u', '5 V reference, output capacitor')
    t.between(series, gnd, '10u', '5 V reference, output capacitor')
    t.holds(p5, 'reference.out 1.2R 3*slider.high 51k 5.6k 10k 15k', '+5 V loads')
    t.holds(n5, 'opamp.out 3*51k 1.5M 499k 22p 33k 10k', '-5 V loads')
    node = t.across(p5, '51k', '-5 V reference')
    t.holds(node, '2*51k 22p opamp.in-', '-5 V reference')
    t.need(t.amp(node, '-', '-5 V reference') == (n5, gnd), '-5 V reference: not an inverter of +5 V')
    t.between(node, n5, '51k', '-5 V reference')
    t.between(node, n5, '22p', '-5 V reference')


def _depth(t: Trace, name: str, cv: str, knob: dict, load: str) -> str | None:
    """CV depth: (2 w - 1) times the CV. Returns its output net."""
    label = f'{name} depth'
    t.holds(cv, 'jack.tip 100k small100k.cw', name)
    t.need((knob['ccw'], knob['cw']) == (spec.GND, cv), f'{label} pot: clockwise is not the CV of its row')
    sense = t.across(cv, '100k', label)
    t.holds(sense, '2*100k 22p opamp.in-', label)
    depth, plus = t.amp(sense, '-', label)
    t.between(sense, depth, '100k', f'{label} feedback')
    t.between(sense, depth, '22p', f'{label} feedback')
    t.holds(plus, '10k opamp.in+', label)
    t.holds(knob['wiper'], '10k small100k.wiper', label)
    t.between(plus, knob['wiper'], '10k', label)
    t.holds(depth, f'opamp.out 100k 22p {load}', label)
    return depth


def _cell_input(t: Trace, chip: str, cell: str, label: str, ohms: str = '51k') -> str | None:
    """Checks the RC network of a cell and returns the net behind its input resistor."""
    pin = t.pin(chip, f'in{cell}')
    t.holds(pin, f'{ohms} 499R vca.in', f'{label} input')
    middle = t.across(pin, '499R', f'{label} RC network')
    t.holds(middle, '499R 560p', f'{label} RC network')
    t.between(middle, spec.GND, '560p', f'{label} RC network')
    return t.across(pin, ohms, f'{label} input')


def _amplifier(t: Trace, name: str, wiper: str, depth: str | None, ohms: str, dead: str) -> tuple[set, str | None, str | None]:
    """The linear 2164 amplifier. Returns its cells, the net that feeds its audio cell and the net of its audio output."""
    node = t.across(wiper, ohms, name)
    label = f'summing node {name}'
    t.holds(node, f'2*{ohms} {dead} 100p vca.out opamp.in- diodes.mid', label)
    t.between(depth, node, ohms, f'{name} CV depth to its summing node')
    t.between(node, spec.N5V, dead, f'dead zone {name}')
    pair, _ = t.owner(node, 'diodes.mid', f'clamp {name}')
    t.need(pair and t.at.get((pair, '1')) == t.at.get((pair, '2')) == spec.GND, f'clamp {name}: not one diode each way to GND')
    drive, plus = t.amp(node, '-', f'servo {name}')
    t.need(plus == spec.GND, f'servo {name}: the non-inverting input is on {plus}')
    t.between(drive, node, '100p', f'servo {name}')
    t.holds(drive, 'opamp.out 100p diode.a', f'servo {name}')                    # anode at the op amp: it can only push the control voltage up
    diode, _ = t.owner(drive, 'diode.a', f'servo diode {name}')
    behind = t.pin(diode, 'k') if diode else None
    t.holds(behind, 'diode.k 4.7k', f'servo diode {name}')
    control = t.across(behind, '4.7k', f'control net {name}')
    t.holds(control, '4.7k 2*vca.vc', f'control net {name}')
    cells = {(r, PINS['vca'][p][2:]) for r, p in t.nets.get(control, ()) if t.kinds.get(r) == 'vca'}
    t.need(len({r for r, _ in cells}) == 1, f'amplifier {name}: its two cells are not in one chip: {sorted(cells)}')
    reference = t.owner(node, 'vca.out', f'reference cell {name}')
    if not t.need(reference in cells and len(cells) == 2, f'amplifier {name}: the cell on its summing node has another control net'):
        return cells, None, None
    t.need(_cell_input(t, *reference, f'reference cell {name}') == spec.N5V, f'reference cell {name}: not fed from -5 V')
    audio, = cells - {reference}
    return cells, _cell_input(t, *audio, f'audio cell {name}'), t.pin(audio[0], f'out{audio[1]}')


def _integrator(t: Trace, name: str, source: str | None, control: str | None) -> tuple[tuple, str | None]:
    """The integrator that a net feeds through 30 k. Returns its cell and its output net."""
    label = f'{name} integrator'
    into = [n for r, p in t.nets.get(source, ()) if t.kinds.get(r) == '30k' for n in [t.at.get((r, '2' if p == '1' else '1'))]
            if any(t.terminal(x) == 'vca.in' for x in t.nets.get(n, ()))]
    if not t.need(len(into) == 1, f'{label}: {source} feeds {len(into)} integrators'):
        return (None, ''), None
    cell = t.owner(into[0], 'vca.in', label)
    _cell_input(t, *cell, label, '30k')
    t.need(t.pin(cell[0], f'vc{cell[1]}') == control, f'{label}: its control pin is on {t.pin(cell[0], f"vc{cell[1]}")}, not on the FREQ control voltage')
    node = t.pin(cell[0], f'out{cell[1]}')
    t.holds(node, 'vca.out 180p 22p opamp.in-', label)
    out, plus = t.amp(node, '-', label)
    t.need(plus == spec.GND, f'{label}: the non-inverting input is on {plus}')
    middle = t.across(node, '180p', label)
    t.holds(middle, '180p 1.5k', label)
    t.need(t.across(middle, '1.5k', label) == out, f'{label}: its feedback does not come from its output')
    t.between(node, out, '22p', label)
    return cell, out


def _frequency(t: Trace, wiper: str, depth: str | None) -> str | None:
    """The FREQ control. Returns the control voltage of the integrators."""
    t.holds(wiper, 'slider.wiper 34k', 'FREQ')
    node = t.across(wiper, '34k', 'FREQ sum')
    t.holds(node, '34k 33k trim.cw 300R 100p dual.in-', 'FREQ sum')
    t.between(node, spec.N5V, '33k', 'FREQ sum, lowest cutoff')
    trimmer, _ = t.owner(node, 'trim.cw', 'SCALE trimmer')
    scale = t.pin(trimmer, 'wiper') if trimmer else None
    t.need(trimmer and t.pin(trimmer, 'ccw') == scale, 'SCALE trimmer: its wiper is not joined to the counter-clockwise end')
    t.holds(scale, 'trim.wiper trim.ccw 63.4k', 'SCALE trimmer')
    t.between(scale, depth, '63.4k', 'FREQ CV to the sum')
    total, plus = t.amp(node, '-', 'FREQ sum', 'dual')
    t.need(plus == spec.GND, f'FREQ sum: the non-inverting input is on {plus}')
    middle = t.across(node, '300R', 'FREQ sum feedback')
    t.holds(middle, '300R ptc', 'FREQ sum feedback')
    t.need(t.across(middle, 'ptc', 'FREQ sum feedback') == total, 'FREQ sum feedback: the PTC resistor does not end at the output')
    t.need(sum(k == 'ptc' for k in t.kinds.values()) == 1, 'there must be one PTC resistor')
    t.between(node, total, '100p', 'FREQ sum')
    t.holds(total, 'dual.out dual.in+ ptc 100p', 'FREQ sum output')
    drive, sense = t.amp(total, '+', 'FREQ amplifier', 'dual')
    t.holds(drive, 'dual.out diode.a 22p', 'FREQ amplifier')                      # anode at the op amp: the control voltage stays at 0 V or above
    diode, _ = t.owner(drive, 'diode.a', 'FREQ diode')
    behind = t.pin(diode, 'k') if diode else None
    t.holds(behind, 'diode.k 470R', 'FREQ diode')
    control = t.across(behind, '470R', 'FREQ control voltage')
    t.holds(sense, 'dual.in- 9.09k 1k 22p', 'FREQ amplifier feedback')
    t.need(t.across(sense, '9.09k', 'FREQ amplifier feedback') == control, 'FREQ amplifier feedback: not taken from the control voltage')
    t.between(sense, spec.GND, '1k', 'FREQ amplifier feedback')
    t.between(sense, drive, '22p', 'FREQ amplifier')
    t.holds(control, '470R 9.09k 2*vca.vc opamp.in+', 'FREQ control voltage')
    return control


def _limiter(t: Trace, out: str, node: str) -> None:
    pair, _ = t.owner(node, 'diodes.mid', 'limiter')
    for pin, supply, half in (('a', spec.N5V, 'positive'), ('k', spec.P5V, 'negative')):
        label = f'limiter, {half} half'
        side = t.pin(pair, pin) if pair else None
        t.holds(side, f'diodes.{pin} 15k 10k', label)
        t.between(side, out, '15k', label)
        t.between(side, supply, '10k', label)


def _filter(t: Trace, tip: dict, control: str | None, resonance: tuple) -> tuple[set, str | None]:
    """The filter from IN to its three outputs. Returns the cells of the integrators and the inverted input."""
    t.holds(tip['IN'], 'jack.tip 100k', 'IN')
    node = t.across(tip['IN'], '100k', 'input')
    t.holds(node, '2*100k 22p opamp.in-', 'input')
    inn, plus = t.amp(node, '-', 'input')
    t.need(plus == spec.GND, f'input: the non-inverting input is on {plus}')
    t.between(node, inn, '100k', 'input feedback')
    t.between(node, inn, '22p', 'input feedback')
    t.holds(inn, 'opamp.out 100k 22p 30k 51k', 'inverted input')

    minus = t.across(inn, '30k', 'HP sum')
    t.holds(minus, '3*30k 4.7p opamp.in-', 'HP sum')
    high, plus = t.amp(minus, '-', 'HP sum')
    t.between(minus, high, '30k', 'HP sum feedback')
    t.between(minus, high, '4.7p', 'HP sum feedback')
    first, band = _integrator(t, 'BP', high, control)
    second, low = _integrator(t, 'LP', band, control)
    t.need(first[0] and first[0] == second[0], f'the integrators are not in one chip: {first}, {second}')
    t.between(minus, low, '30k', 'HP sum: LP must go to the inverting input')
    t.holds(plus, '30.1k 60.4k 15p opamp.in+', 'HP sum')
    t.between(plus, band, '30.1k', 'HP sum: BP must go to the non-inverting input')
    _, source, out = resonance
    t.need(source == band, f'RES: its cell is fed from {source}, not from BP')
    t.holds(out, 'vca.out opamp.in- 110k 4.7p diodes.mid', 'resonance amplifier')
    back, ground = t.amp(out, '-', 'resonance amplifier')
    t.need(ground == spec.GND, f'resonance amplifier: the non-inverting input is on {ground}')
    t.between(out, back, '110k', 'resonance amplifier')
    t.between(out, back, '4.7p', 'resonance amplifier')
    t.between(plus, back, '60.4k', 'HP sum: D must go to the non-inverting input')
    t.between(plus, back, '15p', 'HP sum')
    t.holds(back, 'opamp.out 110k 4.7p 2*15k 60.4k 15p', 'resonance amplifier output')
    _limiter(t, back, out)
    # Exact contents: nothing of GAIN can reach a filter output.
    for name, net, want in (('LP', low, 'opamp.out 1.5k 22p 30k 1.5k-out'), ('BP', band, 'opamp.out 1.5k 22p 30k 30.1k 51k 1.5k-out'), ('HP', high, 'opamp.out 2*30k 4.7p 1.5k-out')):
        t.holds(net, want, f'{name} output')
        t.holds(tip[name], 'jack.tip 1.5k-out', f'{name} jack')
        t.between(net, tip[name], '1.5k-out', f'{name} jack')
    return {first, second}, inn


def _output(t: Trace, node: str | None, out: str) -> None:
    t.holds(node, 'vca.out opamp.in- 50k 47p', 'output amplifier')
    drive, plus = t.amp(node, '-', 'output amplifier')
    t.need(plus == spec.GND, f'output amplifier: the non-inverting input is on {plus}')
    t.holds(drive, 'opamp.out 47p 1.5k-out', 'output amplifier')
    t.between(node, drive, '47p', 'output amplifier')
    t.holds(out, 'jack.tip 1.5k-out 50k', 'OUT')
    t.between(drive, out, '1.5k-out', 'OUT')
    t.between(node, out, '50k', 'output feedback, from the jack side')


def _lamps(t: Trace, pot: dict, depth: dict, control: str | None) -> None:
    """The slider's lamp in the feedback of an amplifier, its current set by 2.2k, one diode the other way round."""
    copy, _ = t.amp(control, '+', 'FREQ lamp, follower')
    t.holds(copy, 'opamp.out opamp.in- 2.2k', 'FREQ lamp, follower')
    level = t.across(spec.P5V, '15k', 'FREQ lamp, 2 V')
    t.holds(level, '15k 10k opamp.in+', 'FREQ lamp, 2 V')
    t.between(level, spec.GND, '10k', 'FREQ lamp, 2 V')
    lamps = {'FREQ': (level, copy)}
    for name in ('RES', 'GAIN'):
        half = t.across(pot[name]['wiper'], '100k', f'{name} lamp')
        t.holds(half, '2*100k opamp.in+', f'{name} lamp'), t.between(half, depth[name], '100k', f'{name} lamp, CV')
        lamps[name] = half, spec.GND
    for name, (source, foot) in lamps.items():
        label, low, high = f'{name} lamp', pot[name]['lamp-k'], pot[name]['lamp-a']
        t.holds(low, 'slider.lamp-k opamp.in- 2.2k diodes.a', label), t.between(low, foot, '2.2k', label)
        t.holds(high, 'slider.lamp-a opamp.out diodes.mid', label)
        t.need(t.amp(low, '-', label) == (high, source), f'{label}: its amplifier does not follow the right voltage')
        back, _ = t.owner(high, 'diodes.mid', label)
        t.need(back and t.at.get((back, '1')) == low and t.loose((back, '2')), f'{label}: the diode does not run against the lamp')


def check_nets(board: str, nets: dict[str, set], kinds: dict[str, str] | None = None) -> list[str]:
    """Findings of the circuit rules on {net name: {(ref, pin)}}, from a schematic or from board pads."""
    kinds = kinds or {ref: KINDS[p['MPN']] for ref, p in spec.placed(board).items()}
    t = Trace(nets, kinds)
    gnd = spec.GND
    _power(t)

    tip = {}
    for ref, (name, _) in spec.JACKS.items():
        tip[name] = t.at.get((ref, 'T'))
        t.need(t.at.get((ref, 'S')) == gnd, f'{name} jack: sleeve is on {t.at.get((ref, "S"))}')
        if name in ('LP', 'BP', 'HP', 'OUT'):
            t.need(t.loose((ref, 'TN')), f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}')
        else:
            t.need(t.at.get((ref, 'TN')) == gnd, f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}, not GND')
    pot = {}
    for ref, (name, *_) in spec.POTS.items():
        if kinds.get(ref) == 'slider':
            pot[name] = {n: t.pin(ref, n) for n in ('low', 'wiper', 'high', 'lamp-a', 'lamp-k')}
            t.need(t.loose((ref, 'L')), f'{name} slider: the dummy pin L is connected')
            t.need((pot[name]['low'], pot[name]['high']) == (gnd, spec.P5V), f'{name} slider: up is not +5 V')
        else:
            pot[name] = {n: t.pin(ref, n) for n in ('ccw', 'wiper', 'cw')}
            t.need(all(t.at.get((ref, p)) == gnd for p in '45'), f'{name} pot: a mounting tab is not on GND')

    depth = {n: _depth(t, f'{n} CV', tip[f'{n} CV'], pot[f'{n} CV depth'], {'FREQ': '63.4k', 'RES': '41.2k 100k', 'GAIN': '46.4k 100k'}[n]) for n in ('FREQ', 'RES', 'GAIN')}
    control = _frequency(t, pot['FREQ']['wiper'], depth['FREQ'])
    t.holds(pot['RES']['wiper'], 'slider.wiper 41.2k 5.6k 100k', 'RES')
    t.between(pot['RES']['wiper'], spec.P5V, '5.6k', 'RES law')
    t.holds(pot['GAIN']['wiper'], 'slider.wiper 46.4k 100k', 'GAIN')
    resonance = _amplifier(t, 'RES', pot['RES']['wiper'], depth['RES'], '41.2k', '499k')
    gain = _amplifier(t, 'GAIN', pot['GAIN']['wiper'], depth['GAIN'], '46.4k', '1.5M')
    integrators, inn = _filter(t, tip, control, resonance)
    t.need(gain[1] == inn, f'GAIN: its cell is fed from {gain[1]}, not from the inverted input')
    _output(t, gain[2], tip['OUT'])
    _lamps(t, pot, depth, control)

    # Unused cells, and the pins that all cells of a chip share
    chips = [r for r, k in kinds.items() if k == 'vca']
    idle = [(r, n) for r in chips for n in SECTIONS if (r, n) not in integrators | resonance[0] | gain[0]]
    t.need(len(idle) == 2 and all(t.pin(r, f'{name}{n}') == gnd for r, n in idle for name in ('in', 'vc', 'out')), f'unused 2164 cells {idle}: a pin is not on GND')
    for r in chips:
        t.need(t.pin(r, 'gnd') == gnd, f'{r}: the ground pin is on {t.pin(r, "gnd")}')
        t.need(t.loose((r, '1')), f'{r}: MODE is connected, class AB needs it open')
    return [f'{board}: {e}' for e in t.errors]


def inventory(board: str) -> dict[str, tuple]:
    out = {}
    for line in json.loads(INVENTORY.read_text())['lines']:
        out |= {p['refdes']: (line['mpn'], line['manufacturer'], line['lcsc']) for p in line['placements'] if p['board'] == board and not p['dnp']}
    return out


def check(root: Path, board: str, erc=True) -> list[str]:
    sch = root / spec.FOLDER[board] / 'cad' / f'{board}.kicad_sch'
    errors = []
    with tempfile.TemporaryDirectory() as d:
        if erc:
            kicad('sch', 'erc', '--severity-all', '--format', 'json', '-o', f'{d}/erc.json', sch)
            report = json.loads(Path(f'{d}/erc.json').read_text())
            errors += [f'{board}: ERC {v["type"]}: {v["description"]}' for s in report['sheets'] for v in s['violations']]
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', f'{d}/net.xml', sch)
        nets, parts = read_netlist(Path(f'{d}/net.xml'))
    unknown = {r: p[0] for r, p in parts.items() if p[0] not in KINDS}
    if unknown:
        return errors + [f'{board}: unknown parts {unknown}']
    errors += check_nets(board, nets, {r: KINDS[p[0]] for r, p in parts.items()})
    at = {node: name for name, nodes in nets.items() for node in nodes}
    for pin, want in spec.nets(board).items():
        have = at.pop(pin, None)
        if have != want and not (want is None and (have or '').startswith('unconnected-')):
            errors.append(f'{board}: {pin} is on {have}, the specification says {want}')
    errors += [f'{board}: unexpected pin {pin}' for pin in at]
    if (want := {r: (p['MPN'], p['Manufacturer'], p['LCSC'], p['footprint']) for r, p in spec.placed(board).items()}) != parts:
        errors.append(f'{board}: parts differ from the specification: {sorted(set(parts.items()) ^ set(want.items()))}')
    if (listed := inventory(board)) != (have := {r: p[:3] for r, p in parts.items()}):
        errors.append(f'{board}: parts differ from the inventory: {sorted(set(have.items()) ^ set(listed.items()))}')
    return errors


def netlist(board: str) -> dict[str, set]:
    out: dict[str, set] = {}
    for pin, net in spec.nets(board).items():
        out.setdefault(net or f'unconnected-({pin[0]}-{pin[1]})', set()).add(pin)
    return out


def move(*steps):
    """Mutation: put pins on other nets. Pins are written U1.3; a target is a pin or a net name."""
    def change(nets):
        for pin, target in steps:
            node, goal = tuple(pin.split('.')), tuple(target.split('.'))
            net = next(k for k, v in nets.items() if goal in v or k == target)
            for nodes in nets.values():
                nodes.discard(node)
            nets[net].add(node)
    return change


def swap(a, b):
    """Mutation: exchange two pins."""
    def change(nets):
        one, two = tuple(a.split('.')), tuple(b.split('.'))
        x, y = (next(k for k, v in nets.items() if n in v) for n in (one, two))
        nets[x].remove(one), nets[y].remove(two), nets[x].add(two), nets[y].add(one)
    return change


# rule: (expected finding, change to the netlist)
MUTATIONS = {
    'a reversed Schottky on +12 V': (r'\+12 V entry', swap('D1.1', 'D1.2')),
    'a reversed Schottky on -12 V': (r'-12 V entry', swap('D2.1', 'D2.2')),
    'a reversed clamp on VEE': (r'VEE', swap('D3.1', 'D3.2')),
    'a header turned round': (r'power header|V entry: header pins', move(('P1.1', 'D1.2'), ('P1.9', 'D2.1'))),
    'a header ground pin on a rail': (r'power header: ground pins', move(('P1.3', 'P1.1'))),
    'swapped op amp supplies': (r'VCC holds', swap('U5.4', 'U5.11')),
    'swapped dual op amp supplies': (r'VCC holds', swap('U6.8', 'U6.4')),
    'swapped 2164 supplies': (r'VCC holds', swap('U2.16', 'U2.9')),
    'a missing decoupling capacitor': (r'VEE has 6 capacitors 100n', move(('C111.2', 'GND'))),
    'a missing bulk capacitor': (r'VCC has 1 capacitors 10u', move(('C3.1', 'GND'))),
    'swapped reference pins': (r'5 V reference|\+5 V loads', swap('U7.2', 'U7.6')),
    'a reference off ground': (r'5 V reference: its ground pin', move(('U7.4', 'VEE'))),
    'a connected open pin of the reference': (r'5 V reference: a pin that must stay open', move(('U7.3', 'GND'))),
    'a reference capacitor without its resistor': (r'output capacitor', move(('C5.1', '+5V'))),
    'swapped inputs of the -5 V inverter': (r'-5 V reference', swap('U5.13', 'U5.12')),
    'an extra load on -5 V': (r'-5 V loads', move(('R214.1', '-5V'))),
    'a 2164 ground pin off ground': (r'U1: the ground pin', move(('U1.8', 'VEE'))),
    'a connected MODE pin': (r'U2: MODE', move(('U2.1', 'VCC'))),
    'a reversed FREQ slider': (r'FREQ slider: up', swap('RV1.1', 'RV1.3')),
    'a reversed RES slider': (r'RES slider: up', swap('RV2.1', 'RV2.3')),
    'a reversed GAIN slider': (r'GAIN slider: up', swap('RV3.1', 'RV3.3')),
    'a reversed FREQ CV depth pot': (r'FREQ CV depth pot: clockwise', swap('RV4.1', 'RV4.3')),
    'a reversed RES CV depth pot': (r'RES CV depth pot: clockwise', swap('RV5.1', 'RV5.3')),
    'a reversed GAIN CV depth pot': (r'GAIN CV depth pot: clockwise', swap('RV6.1', 'RV6.3')),
    'a wiper swapped with an end': (r'GAIN', swap('RV3.2', 'RV3.3')),
    'a mounting tab off ground': (r'RES CV depth pot: a mounting tab', move(('RV5.4', 'VCC'))),
    'the CV jacks of two rows swapped': (r'CV depth pot|FREQ CV:', swap('J2.T', 'J3.T')),
    'swapped CV depth amplifier inputs': (r'FREQ CV depth: .*opamp\.in\+', swap('U5.2', 'U5.3')),
    'the RES law resistor to ground': (r'RES law|\+5 V loads', move(('R204.2', 'GND'))),
    'a reversed SCALE trimmer': (r'SCALE trimmer|FREQ sum', swap('RV7.1', 'RV7.3')),
    'an open SCALE wiper': (r'SCALE trimmer', move(('RV7.2', 'NOWHERE'))),
    'swapped inputs of the FREQ sum': (r'FREQ sum', swap('U6.2', 'U6.3')),
    'the FREQ offset from +5 V': (r'lowest cutoff', move(('R305.1', '+5V'))),
    'a PTC resistor outside the feedback': (r'FREQ sum feedback', move(('R308.2', 'GND'))),
    'the PTC resistor in the place of the FREQ resistor': (r'FREQ', lambda n: (swap('R308.1', 'R304.1')(n), swap('R308.2', 'R304.2')(n))),
    'a reversed FREQ diode': (r'FREQ amplifier|FREQ diode', swap('D301.1', 'D301.2')),
    'FREQ feedback from the op amp': (r'feedback: not taken from the control voltage|FREQ control voltage', move(('R310.1', 'U6.7'))),
    'FREQ feedback from the diode': (r'feedback: not taken from the control voltage|FREQ control voltage', move(('R310.1', 'D301.1'))),
    'an extra load on the FREQ control voltage': (r'FREQ control voltage', move(('R204.1', 'VCF'))),
    'the integrators on two control nets': (r'LP integrator: its control pin', swap('U1.6', 'U1.11')),
    'the integrators in two chips': (r'integrators are not in one chip', lambda n: (swap('U1.7', 'U2.7')(n), swap('U1.6', 'U2.6')(n), swap('U1.5', 'U2.5')(n))),
    'the integrators exchanged': (r'integrator', swap('U1.4', 'U1.5')),
    'swapped inputs of the BP integrator': (r'BP integrator', swap('U3.6', 'U3.5')),
    'an integrator fed back from the other output': (r'LP integrator|LP output', swap('R110.2', 'R113.2')),
    'an integrator without its correction resistor': (r'BP integrator', move(('C105.2', 'BP'))),
    'LP on the wrong input of the HP sum': (r'HP sum', swap('R104.2', 'R106.2')),
    'the resonance on the wrong input of the HP sum': (r'HP sum', swap('R107.2', 'R103.2')),
    'swapped inputs of the HP sum': (r'HP sum', swap('U3.2', 'U3.3')),
    'the RES cell fed from LP': (r'RES: its cell|LP output', move(('R211.1', 'U3.8'))),
    'a limiter turned round': (r'limiter', swap('D203.1', 'D203.2')),
    'a limiter with swapped references': (r'limiter', swap('R215.2', 'R217.2')),
    'a limiter with a wrong common pin': (r'limiter|resonance amplifier', swap('D203.1', 'D203.3')),
    'swapped servo inputs': (r'summing node RES', swap('U5.9', 'U5.10')),
    'a reversed RES servo diode': (r'servo RES|servo diode RES', swap('D201.1', 'D201.2')),
    'a reversed GAIN servo diode': (r'servo GAIN|servo diode GAIN', swap('D401.1', 'D401.2')),
    'a servo without its capacitor': (r'summing node GAIN', move(('C403.1', 'GND'), ('C403.2', 'GND'))),
    'a clamp diode off ground': (r'clamp RES: not one diode', move(('D202.2', 'VEE'))),
    'a clamp with a wrong common pin': (r'summing node GAIN', swap('D402.1', 'D402.3')),
    'no dead zone': (r'dead zone GAIN', move(('R406.2', 'GND'))),
    'a reference cell fed from +5 V': (r'reference cell RES: not fed from -5 V', move(('R208.1', '+5V'))),
    'the cells of an amplifier in two chips': (r'not in one chip', lambda n: (swap('U2.6', 'U1.11')(n), swap('U2.5', 'U1.12')(n), swap('U2.7', 'U1.10')(n))),
    'reference and audio outputs swapped': (r'summing node|reference cell', swap('U2.4', 'U2.5')),
    'a cell without its RC network': (r'audio cell GAIN (input|RC)', move(('R411.2', 'GND'))),
    'an RC network off ground': (r'LP integrator RC', move(('C107.2', 'VCC'))),
    'GAIN fed from LP instead of the input': (r'GAIN: its cell|LP output', move(('R410.1', 'U3.8'))),
    'LP taken from OUT': (r'LP jack|LP output', move(('R114.1', 'J8.T'))),
    'two output jacks exchanged': (r'(LP|HP) jack', swap('J5.T', 'J7.T')),
    'swapped inputs of the input amplifier': (r'input', swap('U4.2', 'U4.3')),
    'output feedback before the 1k': (r'output amplifier|output feedback', move(('R413.1', 'R412.1'))),
    'output compensation at the jack': (r'output amplifier', move(('C405.1', 'J8.T'))),
    'an unused cell left open': (r'unused 2164 cells', move(('U2.10', 'NOWHERE'))),
    'an input switch contact left open': (r'IN jack: switch contact', move(('J1.TN', 'NOWHERE'))),
    'a CV switch contact on its tip': (r'GAIN CV jack: switch contact', move(('J4.TN', 'J4.T'))),
    'a connected output switch contact': (r'BP jack: switch contact', move(('J6.TN', 'GND'))),
    'a lamp the wrong way round': (r'RES lamp', swap('RV2.B', 'RV2.E')),
    'exchanged lamps': (r'lamp', lambda n: (swap('RV2.B', 'RV3.B')(n), swap('RV2.E', 'RV3.E')(n))),
    'a diode in the direction of the lamp': (r'GAIN lamp', swap('D503.1', 'D503.3')),
    'a lamp without its current resistor': (r'GAIN lamp', move(('R509.1', 'GND'))),
    'swapped inputs of a lamp driver': (r'RES lamp', swap('U8.5', 'U8.6')),
    'a GAIN lamp that ignores the CV': (r'GAIN lamp|GAIN CV depth', move(('R508.1', 'GND'))),
    'the FREQ lamp current to ground': (r'FREQ lamp', move(('R503.2', 'GND'))),
    'the FREQ lamp straight on the control voltage': (r'FREQ control voltage', move(('R503.2', 'VCF'))),
    'a FREQ lamp follower without feedback': (r'FREQ lamp', move(('U8.13', 'GND'))),
    'the dummy pin L of a slider on ground': (r'dummy pin L', move(('RV3.L', 'GND'))),
    'a lamp on the dummy pin L': (r'dummy pin L', swap('RV3.B', 'RV3.L')),
    'a sleeve off ground': (r'RES CV jack: sleeve', move(('J3.S', 'J3.T'))),
}


def mutate() -> int:
    clean = netlist(spec.BOARD) | {'NOWHERE': set()}
    if found := check_nets(spec.BOARD, clean):
        print('FAIL the clean netlist has findings', found)
        return 1
    failed = 0
    for label, (pattern, change) in MUTATIONS.items():
        nets = {k: set(v) for k, v in clean.items()}
        change(nets)
        errors = check_nets(spec.BOARD, nets)
        found = [e for e in errors if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}: {errors}')
    # The same rules on edited schematic files, to prove that the KiCad export path reaches them.
    files = {
        'a schematic with an open net': (r'summing node RES', 'resonance', '(label "SR"', '(label "OPEN"'),
        'a schematic with another resistor': (r'differ from the inventory', 'core', '"RC1206FR-7W1K5L"', '"RC0603FR-0710KL"'),
    }
    for label, (pattern, sheet, old, new) in files.items():
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(REPO / 'hardware', Path(d) / 'hardware', ignore=shutil.ignore_patterns('fab', 'assembly', 'drawings', '*.glb'))
            path = Path(d) / spec.FOLDER[spec.BOARD] / f'cad/{sheet}.kicad_sch'
            text = path.read_text()
            assert old in text, (sheet, old)
            path.write_text(text.replace(old, new, 1))
            found = [e for e in check(Path(d), spec.BOARD, erc=False) if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}')
    return int(failed > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mutate', action='store_true')
    options = parser.parse_args()
    if (version := kicad('version')) != KICAD:
        raise SystemExit(f'requires KiCad {KICAD}, found {version}')
    errors = [e for board in spec.BOARDS for e in check(REPO, board)]
    for e in errors:
        print('FAIL', e)
    if errors:
        return 1
    print('PASS schematics: ERC empty, circuit rules, specification and inventory agree')
    return mutate() if options.mutate else 0


if __name__ == '__main__':
    raise SystemExit(main())
