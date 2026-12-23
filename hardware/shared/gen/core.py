"""Deterministic KiCad 10 schematic writer (stdlib only).

Started from Takazudo/tzdm-b-mult@e7d4914 hardware/shared/gen/core.py. One root schematic
with child sheets; a net that more than one sheet uses is a global label.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
import uuid

NAMESPACE = uuid.UUID('e395b69d-8828-49f4-825f-f0c7bed28272')


def uid(key: str) -> str:
    return str(uuid.uuid5(NAMESPACE, key))


def q(value: object) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def parse(text: str):
    """Nested lists of atoms for one s-expression; quoted strings are unquoted."""
    stack: list[list] = [[]]
    for tok in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', text):
        if tok == '(':
            stack.append([])
        elif tok == ')':
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(json.loads(tok) if tok.startswith('"') else tok)
    if len(stack) != 1 or len(stack[0]) != 1:
        raise ValueError('unbalanced s-expression')
    return stack[0][0]


def children(node, kind):
    return [x for x in node if isinstance(x, list) and x and x[0] == kind]


def child(node, kind):
    return next(iter(children(node, kind)), None)


def block(text: str, head: str) -> str:
    """Source text of the first balanced expression that starts with head."""
    start = text.index(head)
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == '(') - (text[i] == ')')
        if depth == 0:
            return text[start:i + 1]
    raise ValueError(f'unbalanced {head}')


@dataclass(frozen=True)
class Symbol:
    lib_id: str
    body: str
    units: dict[int, dict[str, tuple[float, float, int]]]  # unit -> pin number -> x, y (up), angle

    @classmethod
    def load(cls, library_text: str, nickname: str, name: str):
        body = block(library_text, f'(symbol "{name}"')
        units: dict[int, dict] = {}
        for sub in children(parse(body), 'symbol'):
            unit = units.setdefault(int(sub[1].rsplit('_', 2)[1]), {})
            for pin in children(sub, 'pin'):
                at = child(pin, 'at')
                unit[child(pin, 'number')[1]] = (float(at[1]), float(at[2]), int(float(at[3])))
        common = units.pop(0, {})  # unit 0 is shared by every unit
        units = {u: common | pins for u, pins in units.items()} or {1: common}
        if not any(units.values()):
            raise ValueError(f'{name}: no pins')
        lib_id = f'{nickname}:{name}'
        return cls(lib_id, body.replace(f'(symbol "{name}"', f'(symbol "{lib_id}"', 1), units)


@dataclass(frozen=True)
class Part:
    symbol: str
    ref: str
    x: float
    y: float
    pins: dict[str, str | None]  # None is an explicit no-connect
    value: str
    footprint: str = ''
    attributes: dict[str, str] = field(default_factory=dict)
    unit: int = 1
    flag: bool = False  # ERC power flag: not on the board and not in the parts list


@dataclass(frozen=True)
class Sheet:
    name: str
    title: str
    parts: tuple[Part, ...]


def _prop(name, value, x, y, hidden=False):
    hide = ' (hide yes)' if hidden else ''
    return f'    (property {q(name)} {q(value)} (at {x:g} {y:g} 0) (effects (font (size 1.27 1.27)) (justify left){hide}))'


def _header(key, title, comment, symbols=(), paper='A4'):
    lines = ['(kicad_sch', '  (version 20260306)', '  (generator "tzdm_schgen")', '  (generator_version "10.0")',
             f'  (uuid {q(uid(key))})', f'  (paper {q(paper)})', f'  (title_block (title {q(title)}) (comment 1 {q(comment)}))',
             '  (lib_symbols']
    lines += ['    ' + s.body.replace('\t', '  ').replace('\n', '\n    ') for s in symbols]
    return lines + ['  )']


def _label(net, x, y, angle, key, kind='label'):
    shape = '' if kind == 'label' else ' (shape passive)'
    justify = 'right' if angle in (180, 270) else 'left'
    return (f'  ({kind} {q(net)}{shape} (at {x:g} {y:g} {angle:g}) (effects (font (size 1.27 1.27)) (justify {justify}))'
            f' (uuid {q(uid(key))}))')


def _child(board: str, sheet: Sheet, comment: str, library: dict[str, Symbol], global_nets) -> str:
    path = f'/{uid(f"root:{board}")}/{uid(f"sheet:{board}:{sheet.name}")}'
    lines = _header(f'child:{board}:{sheet.name}', sheet.title, comment, [library[s] for s in sorted({p.symbol for p in sheet.parts})], 'A2')
    for p in sheet.parts:
        symbol = library[p.symbol]
        pins = symbol.units[p.unit]
        if set(p.pins) != set(pins):
            raise ValueError(f'{sheet.name} {p.ref}.{p.unit}: pin map must name every pin, None for a no-connect: {sorted(set(p.pins) ^ set(pins))}')
        key = f'{board}:{p.ref}.{p.unit}'
        listed = 'no' if p.flag else 'yes'
        top, bottom = (max(y for _, y, _ in pins.values()), min(y for _, y, _ in pins.values()))
        lines += [f'  (symbol (lib_id {q(symbol.lib_id)}) (at {p.x:g} {p.y:g} 0) (unit {p.unit})',
                  f'    (exclude_from_sim no) (in_bom {listed}) (on_board {listed}) (dnp no)', f'    (uuid {q(uid("part:" + key))})',
                  _prop('Reference', p.ref, p.x + 2.54, round(p.y - top - 5.08, 4), p.flag),
                  _prop('Value', p.value, p.x + 2.54, round(p.y - bottom + 5.08, 4)),
                  _prop('Footprint', p.footprint, p.x, p.y, True), _prop('Datasheet', '', p.x, p.y, True)]
        lines += [_prop(k, v, p.x, p.y, True) for k, v in p.attributes.items()]
        lines += [f'    (pin {q(n)} (uuid {q(uid(f"pin:{key}:{n}"))}))' for n in pins]
        lines += [f'    (instances (project {q(board)} (path {q(path)} (reference {q(p.ref)}) (unit {p.unit}))))', '  )']
        for n, (px, py, angle) in pins.items():
            x, y, net = round(p.x + px, 4), round(p.y - py, 4), p.pins[n]
            if net is None:
                lines.append(f'  (no_connect (at {x:g} {y:g}) (uuid {q(uid(f"nc:{key}:{n}"))}))')
            else:
                # A label points away from the symbol body: opposite to the pin, whose angle points into the body.
                lines.append(_label(net, x, y, {0: 180, 90: 270, 180: 0, 270: 90}[angle], f'label:{key}:{n}',
                                    'global_label' if net in global_nets else 'label'))
    return '\n'.join(lines + ['  (embedded_fonts no)', ')']) + '\n'


def render(board: str, title: str, sheets: tuple[Sheet, ...], comment: str, library: dict[str, Symbol], global_nets) -> dict[str, str]:
    """{file name: text} of one board: the root schematic and one file per sheet, all in the same folder."""
    out = {f'{s.name}.kicad_sch': _child(board, s, comment, library, global_nets) for s in sheets}
    root = _header(f'root:{board}', title, comment)
    for n, s in enumerate(sheets):
        x, y = 38.1 + 88.9 * (n % 2), 38.1 + 45.72 * (n // 2)
        root += [f'  (sheet (at {x:g} {y:g}) (size 60.96 25.4)', '    (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)',
                 '    (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0))', f'    (uuid {q(uid(f"sheet:{board}:{s.name}"))})',
                 _prop('Sheetname', s.name, x, y - 1), _prop('Sheetfile', f'{s.name}.kicad_sch', x, y + 26.67),
                 f'    (instances (project {q(board)} (path {q("/" + uid(f"root:{board}"))} (page {q(n + 2)}))))', '  )']
    out[f'{board}.kicad_sch'] = '\n'.join(root + ['  (sheet_instances (path "/" (page "1")))', '  (embedded_fonts no)', ')']) + '\n'
    return out
