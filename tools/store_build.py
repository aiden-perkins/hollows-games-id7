#!/usr/bin/env python3
"""Build one arcade game with the MGU Store's SDK and the pinned iDrive 7 App Kit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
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
        for item in bundle:
            if not item.isfile() or not (item.name.startswith(kit_paths) or item.name == prefix + 'LICENSE'):
                continue
            if '..' in Path(item.name).parts:
                raise ValueError('Invalid App Kit member: ' + item.name)
            target = work / item.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(item) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)
            target.chmod(0o755 if item.mode & 0o111 else 0o644)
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


def stage_app(source, destination):
    if source.name != 'factorio':
        shutil.copytree(source, destination)
        return
    # The Kit packs every subdirectory as a data pack. Keep private imports,
    # test captures and native build inputs out of the distributed app.
    destination.mkdir(parents=True)
    for item in [source / 'app.json', source / 'icon.png', *source.glob('*.js')]:
        shutil.copyfile(item, destination / item.name)


def package_factorio(app, stage, output):
    # Source-build network access ends at installation. OAP also needs the
    # runtime permission so the deploy tool enrolls this app in mgu-uplink.
    manifest = stage / 'package.json'
    meta = json.loads(manifest.read_text(encoding='utf-8'))
    meta['mguInternet'] = json.loads((app / 'app.json').read_text(encoding='utf-8'))['mguInternet']
    manifest.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    js = stage / 'javascript'
    native = js / 'native'
    native.mkdir()
    shutil.copyfile(app / 'cache_seed.py', js / 'cache_seed.py')
    for src, dst in [(app / 'import_game.py', js / 'import_game.py'),
                     (app / 'native' / 'bridge.py', native / 'bridge.py')]:
        shutil.copyfile(src, dst)
        dst.chmod(0o755)
    # Stream large native members straight into the package. Store builds
    # have a 200 MiB workspace, including downloads and output.
    add_runtime = runpy.run_path(str(app / 'runtime' / 'build_runtime.py'))['add_runtime']
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        package = Path(work) / output.name
        with tarfile.open(package, 'w:gz', compresslevel=6, dereference=True) as archive:
            archive.add(stage, arcname='package')
            add_runtime(archive, 'package/javascript/native')
        package.replace(output)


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
        stage_app(apps / app, checkout / 'apps' / app)
        (checkout / 'oap-sdk').mkdir()
        for name in sdk_files:
            shutil.copyfile(sdk / name, checkout / 'oap-sdk' / name)
        subprocess.run([sys.executable, str(checkout / 'kit' / 'tools' / 'build.py'), app], check=True)
        package = app + '@' + spec['version'] + '.tgz'
        destination = Path(output) / package
        if app == 'factorio':
            package_factorio(apps / app, checkout / 'dist' / app / 'source', destination)
        else:
            shutil.copyfile(checkout / 'dist' / package, destination)


if __name__ == '__main__':
    main()
