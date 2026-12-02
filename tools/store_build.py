#!/usr/bin/env python3
"""Build one arcade game with the MGU Store's SDK and the pinned iDrive 7 App Kit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
KIT_COMMIT = '9b5e9cf8a49399939d51d3458fb29b6a3cec8346'
KIT_SHA256 = '153634148de77dfa88b21a3c7d9c1afd6d27ad528f932f79f98666e02dfeb150'
KIT_URL = 'https://codeload.github.com/cauliflowermossgrape/idrive7-apps/tar.gz/' + KIT_COMMIT


def fetch_kit(work):
    archive = work / 'upstream.tar.gz'
    digest = hashlib.sha256()
    request = Request(KIT_URL, headers={'User-Agent': 'hollows-games-id7-store-build'})
    print('Downloading iDrive 7 App Kit at ' + KIT_COMMIT, flush=True)
    with urlopen(request, timeout=60) as response, archive.open('wb') as target:
        for block in iter(lambda: response.read(1024 * 1024), b''):
            digest.update(block)
            target.write(block)
    if digest.hexdigest() != KIT_SHA256:
        raise RuntimeError('App Kit archive does not match the pinned checksum')

    checkout = work / ('idrive7-apps-' + KIT_COMMIT)
    prefix = checkout.name + '/'
    kit_paths = tuple(prefix + 'kit/' + name + '/' for name in ('tools', 'runtime', 'platform'))
    with tarfile.open(archive, 'r:gz') as bundle:
        members = (item for item in bundle if item.isfile() and
                   (item.name.startswith(kit_paths) or item.name == prefix + 'LICENSE'))
        bundle.extractall(work, members=members, filter='data')
    archive.unlink()
    shutil.copyfile(checkout / 'LICENSE', checkout / 'kit' / 'runtime' / 'LICENSE')
    return checkout


def patch_runtime(runtime):
    patches = json.loads((TOOLS / 'runtime.json').read_text(encoding='utf-8'))
    for patch in patches:
        path = runtime / patch['file']
        content = path.read_text(encoding='utf-8')
        if content.count(patch['old']) != 1:
            raise RuntimeError('Runtime patch does not match ' + patch['file'])
        path.write_bytes(content.replace(patch['old'], patch['new'], 1).encode('utf-8'))
    for extension in (TOOLS / 'runtime').glob('*.js'):
        shutil.copyfile(extension, runtime / extension.name)


def main():
    apps = ROOT / 'apps'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', choices=sorted(p.parent.name for p in apps.glob('*/app.json')))
    app = parser.parse_args().app
    spec = json.loads((apps / app / 'app.json').read_text(encoding='utf-8'))
    if spec.get('id', app) != app:
        parser.error('The app ID must match its directory name')

    output = os.environ.get('MGU_OUT')
    if not output:
        parser.error('MGU_OUT must name the Store output directory')
    sdk = ROOT / 'bmw-extracted' / 'oap-sdk'
    sdk_files = ('index.js', 'package.json')
    if not all((sdk / name).is_file() for name in sdk_files):
        parser.error('The Store must supply the SDK in bmw-extracted/oap-sdk')

    with tempfile.TemporaryDirectory(prefix='mgu-arcade-') as temporary:
        checkout = fetch_kit(Path(temporary))
        patch_runtime(checkout / 'kit' / 'runtime')
        shutil.copytree(apps / app, checkout / 'apps' / app)
        (checkout / 'oap-sdk').mkdir()
        for name in sdk_files:
            shutil.copyfile(sdk / name, checkout / 'oap-sdk' / name)
        subprocess.run([sys.executable, str(checkout / 'kit' / 'tools' / 'build.py'), app], check=True)
        package = app + '@' + spec['version'] + '.tgz'
        shutil.copyfile(checkout / 'dist' / package, Path(output) / package)


if __name__ == '__main__':
    main()
