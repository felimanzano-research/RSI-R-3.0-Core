#!/usr/bin/env python3
"""Rebuild only the publication manifest from a clean light tree.
Do not regenerate historical manifests or Phase C certificates.
"""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
NAME = 'SHA256SUMS_REPO.txt'


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main():
    excluded_dirs = {'.git', '__pycache__', '.venv', 'venv', '.pytest_cache', 'AH_archive', 'results_AH_metered'}
    paths = []
    for p in ROOT.rglob('*'):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if rel.as_posix() == NAME or any(d in excluded_dirs or d.startswith('scratch') for d in rel.parts[:-1]):
            continue
        if p.name == 'campaign.json.gz' and rel.parts[0] in {'results_G2_meta', 'results_F_escape', 'results_F_capped'}:
            raise SystemExit('Use the clean light tree, not a restored campaign tree, to regenerate the publication manifest.')
        if p.suffix in {'.pyc', '.pyo', '.zip', '.sqlite3', '.lock', '.tmp'} or p.name.endswith(('-wal', '-shm', '-journal')):
            continue
        if p.is_symlink():
            raise SystemExit(f'Symlink not supported: {rel}')
        paths.append(rel)
    (ROOT / NAME).write_text(''.join(f'{digest(ROOT / rel)}  {rel.as_posix()}\n' for rel in sorted(paths)))
    print(f'Publication manifest: {len(paths)} files')


if __name__ == '__main__':
    main()
