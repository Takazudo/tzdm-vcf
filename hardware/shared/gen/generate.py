#!/usr/bin/env python3
"""Write the schematic projects of the board. --check rejects drift."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402
from core import Symbol, render  # noqa: E402

REPO = HERE.parents[2]


def project_files(board: str) -> dict[str, str]:
    def table(kind, suffix):
        uri = '${KIPRJMOD}/../../shared/lib/' + spec.LIB + suffix
        return f'({kind}\n  (version 7)\n  (lib (name "{spec.LIB}") (type "KiCad") (uri "{uri}") (options "") (descr "Shared library"))\n)\n'
    pro = {'meta': {'filename': f'{board}.kicad_pro', 'version': 3}, 'sheets': [], 'text_variables': {}, 'erc': {'erc_exclusions': []}}
    return {f'{board}.kicad_pro': json.dumps(pro, indent=2) + '\n', 'sym-lib-table': table('sym_lib_table', '.kicad_sym'),
            'fp-lib-table': table('fp_lib_table', '.pretty')}


def files() -> dict[str, str]:
    text = (HERE.parent / 'lib' / f'{spec.LIB}.kicad_sym').read_text()
    out = {}
    for board, (title, sheets) in spec.BOARDS.items():
        library = {name: Symbol.load(text, spec.LIB, name) for name in {p.symbol for s in sheets for p in s.parts}}
        written = render(board, title, sheets, 'Draft for review. Physical hold, see the verification page.', library, spec.global_nets(board))
        out |= {f'{spec.FOLDER[board]}/cad/{k}': v for k, v in (written | project_files(board)).items()}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    generated = files()
    if a.check:
        drift = [k for k, v in generated.items() if not (REPO / k).exists() or (REPO / k).read_text() != v]
        for k in drift:
            print('DRIFT', k)
        if not drift:
            print(f'PASS {len(generated)} schematic files match the generator')
        return 1 if drift else 0
    for k, v in generated.items():
        (REPO / k).parent.mkdir(parents=True, exist_ok=True)
        (REPO / k).write_text(v)
    print(f'{len(generated)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
