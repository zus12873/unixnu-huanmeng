#!/usr/bin/env python3
"""Stage a Windows-side update package from a finished 12 GiB build.

usage: stage-12g-package.py <name> --from <previous package name> --readme <text file> [--out BUILD_ROOT]

Copies the previous package's scripts, takes the payload files out of the new payload.img and the new boot.img, renames the
update script and writes SHA256SUMS.txt. The previous package is only read. Names are the part after "macos-27-stage-".
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

PACKAGES = Path('/Volumes/12873/sharkywoa_work')
BUILD = Path('/Volumes/UniXNUBuild/sheng-macos27-usbhostfix-12g-20261221')
IMAGE = 'sheng/macos-27.3-26C5035r/sheng_macos'
PAYLOADS = 'EFI/UniXNU/Payloads'
FILES = ('kernel.macho', 'kernel.macho.adt', 'kernel.macho.crypto-hmac.json', 'kernel.macho.gpuaddon', 'kernel.macho.trustcache',
         'kernel.macho.vroot', 'scratch-data.img')


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('name')
    parser.add_argument('--from', dest='previous', required=True)
    parser.add_argument('--readme', type=Path, required=True)
    parser.add_argument('--out', type=Path, default=BUILD)
    args = parser.parse_args()
    image = args.out / IMAGE
    old, new = (PACKAGES / ('macos-27-stage-' + n) for n in (args.previous, args.name))
    if new.exists():
        raise SystemExit(f'already exists: {new}')
    manifest = json.loads((image / 'package.manifest.json').read_text())
    if 'data-reset=' in manifest['kernel_command_line']:
        raise SystemExit('the default boot arguments would erase the Data volume')
    for key, path in (('boot.img', image / 'boot/boot.img'), ('payload.img', image / 'payload/payload.img')):
        if sha(path) != manifest['outputs'][key]['sha256']:
            raise SystemExit(f'{key} does not match the build manifest')

    skip = {'SHA256SUMS.txt', '.DS_Store', 'boot-12gb.img'}
    def ignore(_, names):
        return [n for n in names if n in skip or n in FILES or n.startswith(('._', '1-Update-', 'README'))]
    shutil.copytree(old, new, ignore=ignore, copy_function=shutil.copyfile)

    update = (old / f'1-Update-MacOS-Payloads-{args.previous}.bat').read_bytes()
    with tempfile.TemporaryDirectory() as mount:
        subprocess.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-mountpoint', mount, str(image / 'payload/payload.img')],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            for name in FILES:
                shutil.copyfile(Path(mount) / PAYLOADS / name, new / PAYLOADS / name)
                if sha(Path(mount) / PAYLOADS / name) != sha(new / PAYLOADS / name):
                    raise SystemExit('copy differs: ' + name)
        finally:
            subprocess.run(['hdiutil', 'detach', mount], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # The update script checks the add-on's size after copying it.
    before = str((old / PAYLOADS / 'kernel.macho.gpuaddon').stat().st_size).encode()
    addon = str((new / PAYLOADS / 'kernel.macho.gpuaddon').stat().st_size).encode()
    if update.count(args.previous.encode()) < 4 or before not in update:
        raise SystemExit('unexpected update script')
    (new / f'1-Update-MacOS-Payloads-{args.name}.bat').write_bytes(
        update.replace(args.previous.encode(), args.name.encode()).replace(before, addon))
    shutil.copyfile(image / 'boot/boot.img', new / 'fastboot/boot-12gb.img')
    text = args.readme.read_text()
    text.encode('ascii')
    (new / 'README.txt').write_bytes(text.replace('\r\n', '\n').replace('\n', '\r\n').encode())
    for script in [*new.glob('*.bat'), *new.glob('*.ps1')]:
        data = script.read_bytes()
        if data.count(b'\n') != data.count(b'\r\n'):
            raise SystemExit(f'not CRLF: {script.name}')

    files = sorted(p.relative_to(new).as_posix() for p in new.rglob('*') if p.is_file() and not p.name.startswith('._'))
    sums = {name: sha(new / name) for name in files}
    (new / 'SHA256SUMS.txt').write_text(''.join(f'{digest}  {name}\n' for name, digest in sums.items()))
    same = [n for n in FILES if sha(old / PAYLOADS / n) == sums[f'{PAYLOADS}/{n}']]
    print(f'{new}\n{len(files)} files; unchanged payloads: {", ".join(same) or "none"}')
    for name in (f'{PAYLOADS}/kernel.macho', 'fastboot/boot-12gb.img'):
        print(sums[name][:16], name)


if __name__ == '__main__':
    main()
