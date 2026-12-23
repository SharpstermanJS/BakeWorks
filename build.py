"""Build a reproducible Blender extension ZIP from an explicit file list."""
import ast
import hashlib
from pathlib import Path
import tomllib
import zipfile

FILES = (
    '__init__.py', 'atlas.py', 'engine.py', 'jobs.py', 'materials.py',
    'pixels.py', 'publish.py', 'storage.py', 'target.py', 'triangulation.py',
    'worker.py', 'blender_manifest.toml', 'README.md', 'LICENSE.txt',
)


def main():
    root = Path(__file__).resolve().parent
    source = root / 'src' / 'bakeworks'
    manifest = tomllib.loads((source / 'blender_manifest.toml').read_text(encoding='utf-8'))
    for name in FILES:
        path = source / name
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(f'Missing or linked build input: {name}')
        if path.suffix == '.py':
            ast.parse(path.read_text(encoding='utf-8'), filename=name)
    if manifest['id'] != 'bakeworks' or manifest['license'] != ['SPDX:GPL-3.0-or-later']:
        raise RuntimeError('Unexpected extension ID or license.')
    output = root / 'dist'
    output.mkdir(exist_ok=True)
    archive_path = output / f'bakeworks-{manifest["version"]}.zip'
    with zipfile.ZipFile(archive_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(FILES):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, (source / name).read_bytes())
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != set(FILES):
            raise RuntimeError('Archive integrity or file list check failed.')
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    print(f'Built {archive_path.relative_to(root).as_posix()}')
    print(f'SHA-256: {digest}')


if __name__ == '__main__':
    main()
