"""Package the locally verified build into a caller-selected output directory."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import zipfile

from build import NAME, ROOT


def sha(data):
    return hashlib.sha256(data).hexdigest()


def copy_new(source, target):
    if target.exists():
        if sha(target.read_bytes()) != sha(source.read_bytes()):
            raise RuntimeError(f'Refusing to replace existing file: {target}')
        return
    shutil.copyfile(source, target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT).strip():
        raise RuntimeError('Commit the source first so the ZIP can identify the exact revision.')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode('utf8').strip('\0').split('\0')
    files = {name: (ROOT / name).read_bytes() for name in names}
    manifest = dict(source_commit=commit, files={
        name: dict(bytes=len(data), sha256=sha(data)) for name, data in files.items()
    })

    dist = ROOT / 'dist'
    exe = dist / (NAME + '.exe')
    archive = dist / (NAME + '-source.zip')
    verification = json.loads(files['VERIFICATION.json'])
    if sha(exe.read_bytes()) != verification['frozen_build']['exe_sha256']:
        raise RuntimeError('The executable does not match the verification report.')
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
        bundle.writestr('SOURCE_MANIFEST.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() or any(bundle.read(name) != data for name, data in files.items()):
            raise RuntimeError('Source ZIP readback failed.')

    args.out.mkdir(parents=True, exist_ok=True)
    if args.out.resolve() != dist.resolve():
        copy_new(exe, args.out / exe.name)
        copy_new(archive, args.out / archive.name)
    copy_new(ROOT / '使用说明.md', args.out / (NAME + '-使用说明.md'))
    print(json.dumps(dict(exe_sha256=sha(exe.read_bytes()), source_zip_sha256=sha(archive.read_bytes()),
                          source_files=len(files), source_commit=commit), indent=2))


if __name__ == '__main__':
    main()
