#!/usr/bin/env python3
"""Project symbol, footprint and 3D model library.

    python3 library.py --sources DIR           # rebuild from checkouts of the source repositories, DIR/tzdm-mix4 and so on
    python3 library.py --check                 # offline: committed files match the receipt and the generated files
    python3 library.py --check --sources DIR   # also rebuild from the checkouts and compare

All symbols, footprints and package models are copies from other tzdm repositories with only the library name changed: pads and
drills are untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_geometry  # noqa: E402
import spec  # noqa: E402
from core import block  # noqa: E402

LIBDIR = HERE.parent / 'lib'
FOLDER = 'hardware/shared/lib'
SOURCES = {'tzdm-central': '70f7b1be24107650977f50a60f91b6d41b603843',
           'tzdm-mix4': '206954c946e6b12f65245ddc3a856bcd42a0e29d', 'tzdm-ar': '4aa363bd57974b4f38a6c7af1dca574870dfb565', 'tzdm-osc': '87f8784da3b4b57fe1f4a2c9a7a963c74fe0aa1e',
           'tzdm-scopes': '726d8d6a9d676d1aa53a7fc83476d1d98c22b80e'}
SYM, RECEIPT = f'{spec.LIB}.kicad_sym', 'library-receipts.json'
SYMBOLS = {'PJ301CM': 'tzdm-central',
           **dict.fromkeys(('OPA4197IPWR', 'OPA2197IDR', 'SSI2164', 'D_Schottky', '1N4148W', 'BAV99', 'Conn_02x05_Odd_Even', 'Polyfuse', 'R', 'C',
                            'PWR_FLAG'), 'tzdm-mix4'), 'TC33X': 'tzdm-ar', 'PTL30': 'tzdm-ar', 'REF5050AIDGKR': 'tzdm-osc', 'RV09AF': 'tzdm-scopes'}
FOOTPRINTS = sorted({fp for _, _, fp, *_ in spec.LINES.values()})
MESHES = [fp for fp in FOOTPRINTS if fp not in spec.THROUGH_FP | {spec.TRIM_FP}]
WRLS = ('IC_SOIC-16_3.9x9.9', 'IC_SOIC-8_3.9x4.9', 'IC_SOT-23', 'IC_TSSOP-14_4.4x5.0', 'D_SOD-123')
# Files that do not come from tzdm-mix4.
ORIGIN = {spec.JACK_FP: 'tzdm-central', spec.TRIM_FP: 'tzdm-ar', 'MSOP-8_3x3mm_P0.65mm': 'tzdm-osc',
          spec.SLIDER_FP: 'tzdm-ar', spec.SMALL_FP: 'tzdm-scopes'}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def footprint_file(fp: str) -> str:
    return f'{spec.LIB}.pretty/{fp}.kicad_mod'


def shape_file(fp: str) -> str:
    return f'{spec.LIB}.3dshapes/{fp}.wrl'


def show(sources: Path, repo: str, path: str) -> bytes:
    return subprocess.run(['git', '-C', str(sources / repo), 'show', f'{SOURCES[repo]}:{path}'], check=True, capture_output=True).stdout


def copied(sources: Path, name: str) -> tuple[bytes, dict]:
    """(bytes, receipt) of one library file, taken from its source repository."""
    repo = ORIGIN.get(Path(name).stem, 'tzdm-mix4')
    path = f'catalog/footprints/{Path(name).name}' if repo == 'tzdm-central' else f'{FOLDER}/{name.replace(spec.LIB, repo)}'
    raw = show(sources, repo, path)
    data = raw.replace(repo.encode(), spec.LIB.encode()) if name.endswith('.kicad_mod') else raw
    return data, {'repository': repo, 'from': path, 'source_sha256': sha(raw), 'change': 'none' if raw == data else 'library name only'}


def symbol_library(repo: str) -> str:
    return 'catalog/symbols/PJ301CM.kicad_sym' if repo == 'tzdm-central' else f'{FOLDER}/{repo}.kicad_sym'


def build(sources: Path) -> dict[str, bytes]:
    texts = {repo: show(sources, repo, symbol_library(repo)).decode() for repo in sorted(set(SYMBOLS.values()))}
    symbols = [block(texts[repo], f'(symbol "{name}"').replace(repo, spec.LIB) for name, repo in SYMBOLS.items()]
    out = {SYM: ('(kicad_symbol_lib\n  (version 20241209)\n  (generator "tzdm_vcf_library")\n  (generator_version "10.0")\n  '
                 + '\n  '.join(symbols) + '\n)\n').encode()}
    origin = {SYM: {'from': 'symbols of the source repositories',
                    'source_sha256': {f'{r}: {symbol_library(r)}': sha(t.encode()) for r, t in texts.items()}}}
    for name in [*map(footprint_file, FOOTPRINTS), *map(shape_file, WRLS), *(f'packages/{fp}.glb' for fp in MESHES)]:
        out[name], origin[name] = copied(sources, name)
    for fp in model_geometry.KIND:
        out[shape_file(fp)] = model_geometry.wrl(fp).encode()
        origin[shape_file(fp)] = {'generated_by': 'hardware/shared/gen/model_geometry.py'}
    receipt = {'sources': {repo: {'repository': f'https://github.com/Takazudo/{repo}', 'commit': commit} for repo, commit in SOURCES.items()},
               'files': {k: {'sha256': sha(v)} | origin[k] for k, v in sorted(out.items())}}
    return out | {RECEIPT: (json.dumps(receipt, indent=2) + '\n').encode()}


def check() -> list[str]:
    receipt = json.loads((LIBDIR / RECEIPT).read_text())
    problems = [f'{k}: differs from the receipt' for k, v in receipt['files'].items() if sha((LIBDIR / k).read_bytes()) != v['sha256']]
    present = {str(p.relative_to(LIBDIR)) for p in LIBDIR.rglob('*') if p.is_file()}
    problems += [f'{k}: not in the receipt' for k in sorted(present - set(receipt['files']) - {RECEIPT})]
    problems += [f'{shape_file(fp)}: differs from model_geometry.py' for fp in model_geometry.KIND
                 if (LIBDIR / shape_file(fp)).read_bytes() != model_geometry.wrl(fp).encode()]
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--sources', type=Path, metavar='DIR')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if not a.check and not a.sources:
        ap.error('--sources DIR is required to rebuild')
    if not a.check:                 # the part shapes read their footprints
        for name in map(footprint_file, model_geometry.KIND):
            (LIBDIR / name).parent.mkdir(parents=True, exist_ok=True)
            (LIBDIR / name).write_bytes(copied(a.sources, name)[0])
    files = build(a.sources) if a.sources else {}
    if a.check:
        problems = check() + [f'{k}: differs from a rebuild' for k, v in files.items() if (LIBDIR / k).read_bytes() != v]
        for p in problems:
            print('FAIL', p)
        if not problems:
            print('PASS library matches its receipt' + (' and a rebuild from its sources' if files else ''))
        return 1 if problems else 0
    for k, v in files.items():
        (LIBDIR / k).parent.mkdir(parents=True, exist_ok=True)
        (LIBDIR / k).write_bytes(v)
    print(f'{len(files)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
