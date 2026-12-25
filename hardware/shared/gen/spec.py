"""The circuit: the only maintained electrical source.

Blocks that another module can copy are functions of their own: frequency_control() turns a slider and a CV into the control voltage of
two 2164 cells, amplifier() is the linear 2164 amplifier of tzdm-mix4, cv_depth() a bipolar CV knob. Every pin of every part is listed;
None is a deliberate no-connect. Orderable identities live here once; the evidence for them is in the component owner bundles.
"""
from __future__ import annotations

from core import Part, Sheet

LIB = 'tzdm-vcf'
BOARD = 'tzdm-vcf-3u'
FOLDER = {BOARD: f'hardware/{BOARD}'}
GND, VCC, VEE, P5V, N5V = 'GND', 'VCC', 'VEE', '+5V', '-5V'

R0603, R1206, C0603, C1206 = 'R_0603_1608Metric', 'R_1206_3216Metric', 'C_0603_1608Metric', 'C_1206_3216Metric'
JACK_FP = 'Jack_3.5mm_HOAUC_PJ301CM'
SMALL_FP = 'Potentiometer_Alpha_RV09AF-40'                  # the small potentiometer: its knurled shaft is the knob
SLIDER_FP = 'Slider_Bourns_PTL30'
POT_FPS = (SMALL_FP,)
POWER_FP, TRIM_FP = 'IDC-Header_2x05_XUNPU_Vertical', 'Potentiometer_Bourns_TC33X_Vertical'

# Parts that stand on the front of the board. Everything else stands on the rear.
FRONT_FP = {JACK_FP, SLIDER_FP, *POT_FPS}
THROUGH_FP = FRONT_FP | {POWER_FP}


def _r(value, mpn, lcsc, fp=R0603):
    return ('R', value, fp, mpn, 'YAGEO', lcsc)


# kind: (symbol, value, footprint, MPN, manufacturer, LCSC code; empty = none adopted)
LINES = {
    'jack': ('PJ301CM', 'PJ301CM', JACK_FP, 'HYCW-PJ301CM-146B', 'HOAUC', 'C56407603'),
    'slider': ('PTL30', '10k linear, red lamp', SLIDER_FP, 'PTL30-10R0-103B2', 'Bourns', 'C17590043'),
    'small100k': ('RV09AF', '100k linear, centre click', SMALL_FP, 'RV09AF-40-25K-B100K-0C85', 'Alpha', ''),
    'trim': ('TC33X', '10k', TRIM_FP, 'TC33X-2-103E', 'Bourns', 'C719176'),
    'power': ('Conn_02x05_Odd_Even', 'IDC2.54-01-05PZS', POWER_FP, 'IDC2.54-01-05PZS', 'XUNPU', 'C7501626'),
    'vca': ('SSI2164', 'SSI2164', 'SOIC-16_3.9x9.9mm_P1.27mm', 'SSI2164S-TU', 'Sound Semiconductor', ''),
    'opamp': ('OPA4197IPWR', 'OPA4197IPWR', 'TSSOP-14_4.4x5mm_P0.65mm', 'OPA4197IPWR', 'Texas Instruments', 'C2057327'),
    'dual': ('OPA2197IDR', 'OPA2197IDR', 'SOIC-8_3.9x4.9mm_P1.27mm', 'OPA2197IDR', 'Texas Instruments', 'C139363'),
    'reference': ('REF5050AIDGKR', 'REF5050AIDGKR', 'MSOP-8_3x3mm_P0.65mm', 'REF5050AIDGKR', 'Texas Instruments', 'C194571'),
    'diode': ('1N4148W', '1N4148W', 'SOD-123', '1N4148W-7-F', 'Diodes Incorporated', 'C83528'),
    'diodes': ('BAV99', 'BAV99,215', 'SOT-23', 'BAV99,215', 'Nexperia', 'C2500'),
    'schottky': ('D_Schottky', 'SS14', 'D_SMA', 'SS14-E3/61T', 'Vishay', 'C47460'),
    'fuse': ('Polyfuse', '160mA 30V PTC', R1206, '1206L016WR', 'Littelfuse', 'C151161'),
    'ptc': ('R', '1k 1% +4110ppm/K', R0603, 'TFPT0603L1001FV', 'Vishay', 'C143724'),
    '1.2R': _r('1.2 1%', 'RC0603FR-071R2L', 'C137771'), '300R': _r('300 0.1%', 'RT0603BRD07300RL', 'C705763'),
    '470R': _r('470 1%', 'RC0603FR-07470RL', 'C114669'), '499R': _r('499 1%', 'RC0603FR-07499RL', 'C137714'),
    '1k': _r('1k 0.1%', 'RT0603BRD071KL', 'C110776'), '1.5k': _r('1.5k 1%', 'RC0603FR-071K5L', 'C114668'),
    '2.2k': _r('2.2k 1%', 'RC0603FR-072K2L', 'C114662'), '4.7k': _r('4.7k 1%', 'RC0603FR-074K7L', 'C99782'), '5.6k': _r('5.6k 1%', 'RC0603FR-075K6L', 'C114627'),
    '9.09k': _r('9.09k 0.1%', 'RT0603BRD079K09L', 'C861611'), '10k': _r('10k 1%', 'RC0603FR-0710KL', 'C98220'),
    '15k': _r('15k 1%', 'RC0603FR-0715KL', 'C114661'), '30k': _r('30k 0.1%', 'RT0603BRD0730KL', 'C723585'),
    '30.1k': _r('30.1k 0.1%', 'RT0603BRD0730K1L', 'C705764'), '33k': _r('33k 0.1%', 'RT0603BRD0733KL', 'C705768'),
    '34k': _r('34k 0.1%', 'RT0603BRD0734KL', 'C705770'), '41.2k': _r('41.2k 1%', 'RC0603FR-0741K2L', 'C185330'), '46.4k': _r('46.4k 1%', 'RC0603FR-0746K4L', 'C165747'),
    '50k': _r('50k 0.1%', 'RT0603BRD0750KL', 'C861451'), '51k': _r('51k 0.1%', 'RT0603BRD0751KL', 'C861458'),
    '60.4k': _r('60.4k 0.1%', 'RT0603BRD0760K4L', 'C861495'), '63.4k': _r('63.4k 0.1%', 'RT0603BRD0763K4L', 'C326723'),
    '100k': _r('100k 1%', 'RC0603FR-07100KL', 'C14675'), '110k': _r('110k 0.1%', 'RT0603BRD07110KL', 'C326736'),
    '499k': _r('499k 1%', 'RC0603FR-07499KL', 'C131054'), '1.5M': _r('1.5M 1%', 'RC0603FR-071M5L', 'C137773'), '1.5k-out': _r('1.5k 1% 0.5W', 'RC1206FR-7W1K5L', 'C4049550', R1206),
    '4.7p': ('C', '4.7p 50V C0G', C0603, 'CC0603CRNPO9BN4R7', 'YAGEO', 'C282071'),
    '15p': ('C', '15p 50V C0G', C0603, 'CC0603JRNPO9BN150', 'YAGEO', 'C107037'),
    '22p': ('C', '22p 50V C0G', C0603, 'CC0603JRNPO9BN220', 'YAGEO', 'C105620'),
    '47p': ('C', '47p 50V C0G', C0603, 'CC0603JRNPO9BN470', 'YAGEO', 'C105622'),
    '100p': ('C', '100p 50V C0G', C0603, 'CC0603JRNPO9BN101', 'YAGEO', 'C14665'),
    '180p': ('C', '180p 50V C0G', C0603, 'CC0603JRNPO9BN181', 'YAGEO', 'C107041'),
    '560p': ('C', '560p 50V C0G', C0603, 'CC0603JRNPO9BN561', 'YAGEO', 'C107054'),
    '100n': ('C', '100n 50V X7R', C0603, 'CC0603KRX7R9BB104', 'YAGEO', 'C14663'),
    '1u': ('C', '1u 50V X5R', C0603, 'CL10A105KB8NNNC', 'Samsung Electro-Mechanics', 'C15849'),
    '10u': ('C', '10u 50V X5R', C1206, 'CL31A106KBHNNNE', 'Samsung Electro-Mechanics', 'C13585'),
}

# Panel: reference: (name, net of the tip); inputs have their switch contact on GND, so an unpatched input reads 0 V.
JACKS = {'J1': ('IN', 'IN'), 'J2': ('FREQ CV', 'FREQ_CV'), 'J3': ('RES CV', 'RES_CV'), 'J4': ('GAIN CV', 'GAIN_CV'),
         'J5': ('LP', 'LP_J'), 'J6': ('BP', 'BP_J'), 'J7': ('HP', 'HP_J'), 'J8': ('OUT', 'OUT')}
OUTPUTS = ('J5', 'J6', 'J7', 'J8')
INPUTS = tuple(j for j in JACKS if j not in OUTPUTS)
# reference: (name, kind, counter-clockwise or lower end, wiper, clockwise or upper end)
POTS = {'RV1': ('FREQ', 'slider', GND, 'FREQ_W', P5V), 'RV2': ('RES', 'slider', GND, 'RES_W', P5V), 'RV3': ('GAIN', 'slider', GND, 'GAIN_W', P5V),
        'RV4': ('FREQ CV depth', 'small100k', GND, 'DEPTHF_W', 'FREQ_CV'), 'RV5': ('RES CV depth', 'small100k', GND, 'DEPTHR_W', 'RES_CV'),
        'RV6': ('GAIN CV depth', 'small100k', GND, 'DEPTHG_W', 'GAIN_CV')}
# Lamp in the lever of a slider: (anode, cathode). Bourns PTL data sheet, page 4, Circuit: B is plus, E is minus, L is a dummy terminal.
LAMPS = {'RV1': ('FREQ_B', 'FREQ_E'), 'RV2': ('RES_B', 'RES_E'), 'RV3': ('GAIN_B', 'GAIN_E')}
TRIMMER = 'RV7'                    # SCALE, on the rear

# OPA4197 TSSOP-14 sections: (output, inverting, non-inverting); section 5 is the supply pair 4 and 11.
QUAD = {1: ('1', '2', '3'), 2: ('7', '6', '5'), 3: ('8', '9', '10'), 4: ('14', '13', '12')}
# OPA2197 SOIC-8 sections, in the same order; section 3 is the supply pair 8 and 4.
DUAL = {1: ('1', '2', '3'), 2: ('7', '6', '5')}
# 2164 cells: (current input, control, current output); section 5 is V+ 16, V- 9, GND 8, MODE 1.
VCA = {1: ('2', '3', '4'), 2: ('7', '6', '5'), 3: ('10', '11', '12'), 4: ('15', '14', '13')}

# Cells that work as a pair are always in one chip, because the result is their match.
CELLS = {'BP': ('U1', 1), 'LP': ('U1', 2), 'RES reference': ('U1', 4), 'RES audio': ('U1', 3), 'GAIN reference': ('U2', 1), 'GAIN audio': ('U2', 2)}
UNUSED_CELLS = (('U2', 3), ('U2', 4))
# Op amp of every job. The two amplifiers of the FREQ control share the dual, beside U1 and the PTC resistor.
AMPS = {'HP': ('U3', 1), 'BP': ('U3', 2), 'LP': ('U3', 3), 'D': ('U3', 4),
        'INN': ('U4', 1), 'DRIVE': ('U4', 2), 'SERVOG': ('U4', 3), 'CVDG': ('U4', 4),
        'CVDF': ('U5', 1), 'CVDR': ('U5', 2), 'SERVOR': ('U5', 3), N5V: ('U5', 4),
        'FSUM': ('U6', 1), 'VCF_DRV': ('U6', 2),
        'FREQ_B': ('U8', 1), 'RES_B': ('U8', 2), 'GAIN_B': ('U8', 3), 'VCF_B': ('U8', 4)}


class _Builder:
    """Collects the parts of one sheet on a grid and numbers resistors, capacitors and diodes from a base."""

    def __init__(self, base: int):
        self.base, self.count, self.parts, self.spot = base, {}, [], 0

    def _place(self):
        column, row = self.spot % 10, self.spot // 10
        self.spot += 1
        return round(38.1 + 55.88 * column, 4), round(43.18 + 50.8 * row, 4)

    def add(self, kind, pins, role, ref=None, unit=1):
        symbol, value, fp, mpn, maker, lcsc = LINES[kind]
        if ref is None:
            prefix = {'R': 'R', 'C': 'C', 'Polyfuse': 'F'}.get(symbol, 'D')
            self.count[prefix] = self.count.get(prefix, 0) + 1
            ref = f'{prefix}{self.base + self.count[prefix]}'
        if not isinstance(pins, dict):
            pins = {str(n): net for n, net in enumerate(pins, 1)}
        self.parts.append(Part(symbol, ref, *self._place(), pins, value, f'{LIB}:{fp}', {'MPN': mpn, 'Manufacturer': maker, 'LCSC': lcsc, 'Role': role}, unit))
        return ref

    def amp(self, out, minus, plus, role):
        """The op amp that AMPS names for this output net."""
        ref, unit = AMPS[out]
        dual = ref == 'U6'
        self.add('dual' if dual else 'opamp', dict(zip((DUAL if dual else QUAD)[unit], (out, minus, plus))), role, ref, unit)

    def cell(self, chip, unit, current_in, control, current_out, role):
        self.add('vca', dict(zip(VCA[unit], (current_in, control, current_out))), role, chip, unit)

    def supply(self, kind, ref, unit, pins, more=None):
        """Supply pins of a chip with a 100 nF capacitor at each."""
        self.add(kind, dict(zip(pins, (VCC, VEE))) | (more or {}), 'supply pins', ref, unit)
        self.add('100n', (VCC, GND), f'{ref} VCC decoupling')
        self.add('100n', (GND, VEE), f'{ref} VEE decoupling')

    def panel(self, *refs):
        for ref in refs:
            if ref in JACKS:
                name, net = JACKS[ref]
                self.add('jack', {'T': net, 'S': GND, 'TN': GND if ref in INPUTS else None}, name, ref)
            else:
                name, kind, low, wiper, high = POTS[ref]
                rest = {'B': LAMPS[ref][0], 'E': LAMPS[ref][1], 'L': None} if ref in LAMPS else {'4': GND, '5': GND}
                self.add(kind, {'1': low, '2': wiper, '3': high, **rest}, name, ref)

    def lamp(self, slider, source, foot=GND):
        """Current through the lamp of a slider: the voltage from foot to source over 2.2k. The diode carries the current while that voltage
        is negative, so the lamp stays dark, sees no reverse voltage, and the amplifier keeps its loop closed. Taken from tzdm-fold."""
        anode, cathode = LAMPS[slider]
        name = POTS[slider][0]
        self.amp(anode, cathode, source, f'{name} lamp driver')
        self.add('2.2k', (cathode, foot), f'{name} lamp current')
        self.add('diodes', (cathode, None, anode), f'{name} lamp: carries the current of negative voltages; second diode unused')

    def flags(self, *nets):
        for net in nets:
            self.parts.append(Part('PWR_FLAG', f'#FLG{self.base + len(self.parts)}', *self._place(), {'1': net}, 'PWR_FLAG', flag=True))

    def sheet(self, name, title):
        return Sheet(name, title, tuple(self.parts))


# --- the linear 2164 amplifier ------------------------------------------------------------------------------------------------------

def cell_input(b: _Builder, source: str, pin: str, role: str, ohms: str = '51k') -> None:
    """Input resistor of a cell, and the RC network that its data sheet asks for at every used input."""
    b.add(ohms, (source, pin), f'{role} input')
    b.add('499R', (pin, f'{pin}_Z'), f'{role} stability')
    b.add('560p', (f'{pin}_Z', GND), f'{role} stability')


def cv_depth(b: _Builder, cv: str, wiper: str, out: str) -> None:
    """out = (2 w - 1) times cv, where w is the travel of the 100 k pot between cv and GND."""
    b.add('100k', (cv, f'{out}_FB'), 'CV depth input')
    b.add('100k', (out, f'{out}_FB'), 'CV depth feedback')
    b.add('22p', (out, f'{out}_FB'), 'CV depth compensation')
    b.add('10k', (wiper, f'{out}_P'), 'CV depth input protection')
    b.amp(out, f'{out}_FB', f'{out}_P', 'CV depth')


def amplifier(b: _Builder, chip: str, cells: tuple[int, int], control: tuple[str, ...], source: str, out: str, key: str,
              ohms: str = '46.4k', dead: str = '1.5M') -> None:
    """Gain = (sum of the control voltages / ohms - 5 V / dead) / (5 V / 51 k), limited to 0 and 1, of a current into the node out.

    cells: (reference, audio) of one chip. The servo turns the reference cell until its current equals the current into S, and the
    same control voltage VC drives the audio cell. It can only push VC up: at 0 V both cells have unity gain, which is the limit.
    Taken from Takazudo/tzdm-mix4@206954c."""
    node, vc, drive = f'S{key}', f'VC{key}', f'SERVO{key}'
    for net in control:
        b.add(ohms, (net, node), 'control voltage to the summing node')
    b.add(dead, (node, N5V), 'dead zone: keeps zero silent')
    cell_input(b, N5V, f'REF{key}', 'reference cell')
    b.cell(chip, cells[0], f'REF{key}', vc, node, 'reference cell')
    b.amp(drive, node, GND, 'servo, holds the summing node at 0 V')
    b.add('100p', (drive, node), 'servo compensation')
    b.add('diode', (f'{drive}_K', drive), 'servo pushes the control voltage up only')      # pin 1 is the cathode
    b.add('4.7k', (f'{drive}_K', vc), 'limits the control voltage')
    b.add('diodes', (GND, GND, node), 'clamp of the summing node, one diode each way to GND')
    cell_input(b, source, f'AUDIO{key}', 'audio cell')
    b.cell(chip, cells[1], f'AUDIO{key}', vc, out, 'audio cell')


# --- the FREQ control ---------------------------------------------------------------------------------------------------------------

def frequency_control(b: _Builder, wiper: str, cv: str, out: str) -> None:
    """Control voltage of two 2164 cells: 0 V is the highest cutoff, about 193 mV more is one octave less.

    The slope of a 2164 follows its absolute temperature. The first amplifier therefore has a nickel resistor in its feedback, with 300 ohm
    in series: about +3150 ppm/K, for a chip that is about 20 K warmer than the board. All of the control voltage goes through it, the
    slider and the constant part too. Only 0.2 V stands across it, so that it does not heat itself. The second amplifier multiplies by 10.09
    and drives the cells through a diode, with its feedback behind the diode: the cells and the divider pull to GND, so the voltage
    cannot go below 0 V, where the filter would leave its safe range. Nothing else may pull at this net: the FREQ lamp reads it through a follower."""
    b.add('34k', (wiper, 'SF'), 'FREQ to the sum')
    b.add('33k', (N5V, 'SF'), 'lowest cutoff, with FREQ at zero')
    b.add('63.4k', (cv, 'SCALE_A'), 'FREQ CV to the sum, one octave per volt with SCALE')
    b.add('trim', ('SCALE_A', 'SCALE_A', 'SF'), 'SCALE: clockwise is more octaves per volt', TRIMMER)
    b.add('300R', ('SF', 'PTC_A'), 'dilutes the temperature coefficient')
    b.add('ptc', ('PTC_A', 'FSUM'), 'temperature compensation, stands beside U1')
    b.add('100p', ('SF', 'FSUM'), 'FREQ sum compensation')
    b.amp('FSUM', 'SF', GND, 'FREQ sum')
    b.amp('VCF_DRV', 'VCF_FB', 'FSUM', 'FREQ control voltage')
    b.add('diode', (f'{out}_K', 'VCF_DRV'), 'the control voltage stays at 0 V or above')      # pin 1 is the cathode
    b.add('470R', (f'{out}_K', out), 'isolates the control pins')
    b.add('9.09k', (out, 'VCF_FB'), 'FREQ gain, taken behind the diode')
    b.add('1k', ('VCF_FB', GND), 'FREQ gain')
    b.add('22p', ('VCF_DRV', 'VCF_FB'), 'FREQ amplifier compensation')


# --- sheets -------------------------------------------------------------------------------------------------------------------------

def _integrator(b: _Builder, source: str, out: str) -> None:
    """out = -1 / (s C R) times the source; the control voltage VCF makes R larger. Unity gain at 26 kHz with 0 V."""
    chip, cell = CELLS[out]
    cell_input(b, source, f'I{out}', f'{out} integrator', '30k')
    b.cell(chip, cell, f'I{out}', 'VCF', f'M{out}', f'{out} integrator')
    b.add('180p', (f'M{out}', f'{out}_C'), f'{out} integrator')
    b.add('1.5k', (f'{out}_C', out), f'{out} integrator, corrects the delay of the cell')
    b.add('22p', (f'M{out}', out), f'{out} integrator, keeps its op amp stable')
    b.amp(out, f'M{out}', GND, f'{out} integrator')


def _core() -> Sheet:
    b = _Builder(100)
    b.panel('J1', *OUTPUTS[:3])
    b.add('100k', ('IN', 'INN_FB'), 'input')
    b.add('100k', ('INN', 'INN_FB'), 'input feedback')
    b.add('22p', ('INN', 'INN_FB'), 'input compensation')
    b.amp('INN', 'INN_FB', GND, 'input, inverted')
    # HP = IN - LP + 2 BP + D
    b.add('30k', ('INN', 'SH'), 'HP sum: input')
    b.add('30k', ('LP', 'SH'), 'HP sum: LP')
    b.add('30k', ('HP', 'SH'), 'HP sum: feedback')
    b.add('4.7p', ('HP', 'SH'), 'HP sum compensation')
    b.add('30.1k', ('BP', 'PH'), 'HP sum: damping')
    b.add('60.4k', ('D', 'PH'), 'HP sum: resonance')
    b.add('15p', ('D', 'PH'), 'corrects the delay of the resonance cell')
    b.amp('HP', 'SH', 'PH', 'HP sum')
    _integrator(b, 'HP', 'BP')
    _integrator(b, 'BP', 'LP')
    for name in ('LP', 'BP', 'HP'):
        b.add('1.5k-out', (name, f'{name}_J'), f'{name} short protection')
    b.supply('vca', 'U1', 5, ('16', '9'), {'8': GND, '1': None})
    b.supply('opamp', 'U3', 5, ('4', '11'))
    return b.sheet('core', 'Input, state-variable filter and its outputs')


def _resonance() -> Sheet:
    b = _Builder(200)
    b.panel('J3', 'RV2', 'RV5')
    cv_depth(b, 'RES_CV', 'DEPTHR_W', 'CVDR')
    b.add('5.6k', ('RES_W', P5V), 'spreads the upper range of the slider')
    (chip, reference), (_, audio) = CELLS['RES reference'], CELLS['RES audio']
    # The dead zone of RES still covers 500 ohm at the end of the track, 0.4 V with the pull-up. The slider keeps 20 ohm or less.
    amplifier(b, chip, (reference, audio), ('RES_W', 'CVDR'), 'BP', 'SD', 'R', '41.2k', '499k')
    b.amp('D', 'SD', GND, 'resonance')
    b.add('110k', ('D', 'SD'), 'resonance feedback: 2.157 at full RES, oscillation above 2')
    b.add('4.7p', ('D', 'SD'), 'resonance compensation')
    b.add('15k', ('D', 'XP'), 'limiter of the positive half')
    b.add('10k', ('XP', N5V), 'limiter of the positive half')
    b.add('15k', ('D', 'XN'), 'limiter of the negative half')
    b.add('10k', ('XN', P5V), 'limiter of the negative half')
    b.add('diodes', ('XP', 'XN', 'SD'), 'limiter: bends in when D reaches about 9 V')              # pins: anode, cathode, both
    b.supply('opamp', 'U5', 5, ('4', '11'))
    return b.sheet('resonance', 'RES: CV depth, linear 2164 amplifier and soft limiter')


def _frequency() -> Sheet:
    b = _Builder(300)
    b.panel('J2', 'RV1', 'RV4')
    cv_depth(b, 'FREQ_CV', 'DEPTHF_W', 'CVDF')
    frequency_control(b, 'FREQ_W', 'CVDF', 'VCF')
    b.supply('dual', 'U6', 3, ('8', '4'))
    return b.sheet('frequency', 'FREQ: CV depth, scale, temperature compensation and control voltage')


def _gain() -> Sheet:
    b = _Builder(400)
    b.panel('J4', 'RV3', 'RV6', 'J8')
    cv_depth(b, 'GAIN_CV', 'DEPTHG_W', 'CVDG')
    (chip, reference), (_, audio) = CELLS['GAIN reference'], CELLS['GAIN audio']
    amplifier(b, chip, (reference, audio), ('GAIN_W', 'CVDG'), 'INN', 'MOUT', 'G')
    b.amp('DRIVE', 'MOUT', GND, 'output amplifier, inverts back')
    b.add('1.5k-out', ('DRIVE', 'OUT'), 'OUT short protection')
    b.add('50k', ('OUT', 'MOUT'), 'output feedback from the jack')
    b.add('47p', ('DRIVE', 'MOUT'), 'output compensation')
    for chip, unit in UNUSED_CELLS:
        b.cell(chip, unit, GND, GND, GND, 'unused cell')
    b.supply('vca', 'U2', 5, ('16', '9'), {'8': GND, '1': None})
    b.supply('opamp', 'U4', 5, ('4', '11'))
    return b.sheet('gain', 'GAIN: CV depth, linear 2164 amplifier and OUT')


def _lamps() -> Sheet:
    b = _Builder(500)
    # FREQ: the control voltage falls by 0.19 V per octave, so the lamp current rises with the cutoff: 2 V minus the control voltage.
    b.add('15k', (P5V, 'FREQ_M'), 'FREQ lamp: 2 V')
    b.add('10k', ('FREQ_M', GND), 'FREQ lamp: 2 V')
    b.amp('VCF_B', 'VCF_B', 'VCF', 'FREQ lamp: follower of the control voltage')
    b.lamp('RV1', 'FREQ_M', 'VCF_B')
    # RES and GAIN: the mean of the slider and its CV
    for slider, key, cv in (('RV2', 'RES', 'CVDR'), ('RV3', 'GAIN', 'CVDG')):
        b.add('100k', (f'{key}_W', f'{key}_M'), f'{key} lamp: slider')
        b.add('100k', (cv, f'{key}_M'), f'{key} lamp: CV')
        b.lamp(slider, f'{key}_M')
    b.supply('opamp', 'U8', 5, ('4', '11'))
    return b.sheet('lamps', 'Lamps in the sliders: cutoff, resonance and gain, each with its CV')


def _power() -> Sheet:
    b = _Builder(0)
    b.add('power', ('NEG_RAW',) * 2 + (GND,) * 6 + ('POS_RAW',) * 2, 'Eurorack 10-pin: 1-2 -12 V (red stripe), 3-8 GND, 9-10 +12 V', 'P1')
    b.add('schottky', ('POS_D', 'POS_RAW'), '+12 V reverse polarity')
    b.add('fuse', ('POS_D', VCC), '+12 V resettable fuse')
    b.add('10u', (VCC, GND), 'VCC bulk')
    b.add('schottky', ('NEG_RAW', 'NEG_D'), '-12 V reverse polarity')
    b.add('fuse', ('NEG_D', VEE), '-12 V resettable fuse')
    b.add('10u', (GND, VEE), 'VEE bulk')
    b.add('schottky', (GND, VEE), 'keeps VEE from going above GND when only +12 V is present: needed by the V2164')
    b.add('reference', {'1': None, '2': VCC, '3': None, '4': GND, '5': 'REF_NR', '6': P5V, '7': None, '8': None}, '5 V reference for the controls and cells', 'U7')
    b.add('10u', (VCC, GND), 'reference input')
    b.add('1u', ('REF_NR', GND), 'reference noise filter')
    b.add('1.2R', (P5V, 'REF_ESR'), 'series resistance of the reference output capacitor')
    b.add('10u', ('REF_ESR', GND), 'reference output')
    b.add('51k', (P5V, 'N5V_FB'), '-5 V reference')
    b.add('51k', (N5V, 'N5V_FB'), '-5 V reference')
    b.add('22p', (N5V, 'N5V_FB'), '-5 V reference compensation')
    b.amp(N5V, 'N5V_FB', GND, '-5 V reference: +5 V inverted')
    b.flags(GND, VCC, VEE)
    return b.sheet('power', 'Power entry, 5 V reference and -5 V')


BOARDS = {BOARD: ('tzdm-vcf-3u: voltage-controlled filter and amplifier', (_power(), _core(), _resonance(), _frequency(), _gain(), _lamps()))}


def parts(board: str) -> list[tuple[str, Part]]:
    """(sheet name, part) of every real part; a multi-unit part appears once per unit."""
    return [(s.name, p) for s in BOARDS[board][1] for p in s.parts if not p.flag]


def global_nets(board: str) -> set[str]:
    """Nets that more than one sheet uses."""
    where: dict[str, set[str]] = {}
    for sheet, p in parts(board):
        for net in p.pins.values():
            where.setdefault(net, set()).add(sheet)
    return {net for net, sheets in where.items() if net and len(sheets) > 1}


def placed(board: str = BOARD) -> dict[str, dict]:
    """{reference: {kind fields}} of every real part, for boards, parts lists and checks."""
    out: dict[str, dict] = {}
    for _, p in parts(board):
        out.setdefault(p.ref, dict(value=p.value, footprint=p.footprint.split(':')[1], **p.attributes))
    return out


def nets(board: str = BOARD) -> dict[tuple[str, str], str | None]:
    """(reference, pin) to KiCad net name; None is unconnected."""
    shared = global_nets(board)
    return {(p.ref, pin): net if net is None or net in shared else f'/{sheet}/{net}' for sheet, p in parts(board) for pin, net in p.pins.items()}


def plain(net: str) -> str:
    """Net name without its sheet path. The specification never uses one name for two nets."""
    return net.rsplit('/', 1)[-1]
