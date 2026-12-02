"""Format and verification of an optional, privately prepared Factorio sprite cache."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile


SIDECAR = 'factorio_demo_x64_1.1.110-mgu-atlas-v1.tar'
DEMO_SHA256 = 'bddb91dcba9f300c25d590f861772eaf41f0b6ce8ae6b754de00d0e5f3eb5a35'
DRIVER_SHA256 = '77b95486f6bb4921cb4808cfd8318c252e288e5888bd428c7fcccb859d80f74e'
CACHE_LIMITS = {'atlas-cache.dat': 96 * 1024 * 1024, 'crop-cache.dat': 3 * 1024 * 1024}
IDENTITY = {'format': 1, 'demo_sha256': DEMO_SHA256, 'swrast_sha256': DRIVER_SHA256,
            'preset': 'very-low/low-vram/compressed-atlas'}
ACTIVE = '.mgu-atlas-1.1.110'
HEADER = bytes.fromhex('010001006e000000')  # Wube's 1.1.110 cache version
MANIFEST = 'manifest.json'


def digest_file(file):
    digest = hashlib.sha256()
    for block in iter(lambda: file.read(1024 * 1024), b''):
        digest.update(block)
    return digest.hexdigest()


def parse_manifest(data):
    if len(data) > 2048:
        raise ValueError('Oversized graphics cache manifest.')
    meta = json.loads(data)
    if not isinstance(meta, dict) or any(meta.get(k) != v for k, v in IDENTITY.items()):
        raise ValueError('Graphics cache belongs to another demo or renderer. Prepare it again.')
    files = meta.get('files')
    if not isinstance(files, dict) or set(files) != set(CACHE_LIMITS):
        raise ValueError('Incorrect list of graphics cache files.')
    for name, limit in CACHE_LIMITS.items():
        info = files[name]
        if (not isinstance(info, dict) or type(info.get('size')) is not int or
                not 8 < info['size'] <= limit or not isinstance(info.get('sha256'), str) or
                not re.fullmatch(r'[a-f0-9]{64}', info['sha256'])):
            raise ValueError('Invalid graphics cache manifest entry for ' + name)
    return meta


def packed_manifest(meta):
    return (json.dumps(meta, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


def generation_ok(active, files):
    for name, info in files.items():
        p = active / name
        if not p.is_file() or p.stat().st_size != info['size']:
            return False
        with p.open('rb') as source:
            if digest_file(source) != info['sha256']:
                return False
    return True


def ready(state):
    """The paired cache has been committed, and Wube can see both verified files."""
    try:
        active = state / ACTIVE
        with (active / MANIFEST).open('rb') as source:
            files = parse_manifest(source.read(2049))['files']
        # Wube may replace a cache file via rename. Verify the files the game will actually open.
        return generation_ok(state, files)
    except (OSError, ValueError):
        return False


GENERATION = re.compile(r'\.atlas-seed-[a-f0-9]{64}(?:-[a-f0-9]{12})?')


def reclaim(state):
    active = state / ACTIVE
    current = os.readlink(active) if active.is_symlink() else ''
    for path in state.iterdir():
        owned = GENERATION.fullmatch(path.name) or re.fullmatch(r'\.atlas-import-[a-z0-9_]{8}', path.name)
        if owned and path.name != current and path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
    if GENERATION.fullmatch(current) and not (state / current).is_symlink():
        return state / current
    return None


def activate(state, target):
    # Keep the current pair usable until the symlink switches to the validated generation.
    tag = target.name
    active = state / ACTIVE
    previous = os.readlink(active) if active.is_symlink() else ''
    for name in CACHE_LIMITS:
        alias = state / name
        relative = str(Path(ACTIVE) / name)
        if alias.is_symlink() and os.readlink(alias) == relative:
            continue
        temporary = target / ('.alias-' + name)
        if temporary.is_symlink():
            temporary.unlink()
        temporary.symlink_to(relative)
        temporary.replace(alias)
    temporary = target / '.activate'
    if temporary.is_symlink():
        temporary.unlink()
    temporary.symlink_to(tag)
    temporary.replace(active)
    if GENERATION.fullmatch(previous) and previous != tag:
        shutil.rmtree(state / previous, ignore_errors=True)


def read_manifest(archive):
    first = archive.next()
    if not first or not first.isfile() or first.name != MANIFEST or first.size > 2048:
        raise ValueError('Invalid graphics cache sidecar manifest.')
    with archive.extractfile(first) as file:
        return parse_manifest(file.read())


def payload_bytes(path):
    with tarfile.open(path, 'r:') as archive:
        return sum(e['size'] for e in read_manifest(archive)['files'].values())


def install(path, data):
    """Caller holds both import and game-session locks. Never touch saves or config."""
    state = data / 'game'
    previous = reclaim(state)
    with tarfile.open(path, mode='r:') as archive:
        meta = read_manifest(archive)
        encoded = packed_manifest(meta)
        existing = False
        size = sum(info['size'] for info in meta['files'].values())
        need = size + 64 * 1024
        if previous:
            try:
                with (previous / MANIFEST).open('rb') as stamp:
                    old = parse_manifest(stamp.read(2049))
                valid = generation_ok(previous, old['files'])
                existing = valid and old == meta
            except (OSError, ValueError):
                valid = False
            if not valid:  # Reclaim only our damaged seed. User settings and saves are separate.
                (state / ACTIVE).unlink()
                if previous.is_dir():
                    shutil.rmtree(previous)
        if not existing and shutil.disk_usage(data).free < need:
            raise ValueError(f'The graphics cache import needs {size:,} more writable bytes.')
        with tempfile.TemporaryDirectory(prefix='.atlas-import-', dir=state) as work:
            staged = Path(work) / 'cache'
            staged.mkdir()
            for name in CACHE_LIMITS:
                member = archive.next()
                info = meta['files'][name]
                if not member or member.name != name or not member.isfile() or member.size != info['size']:
                    raise ValueError('Unexpected graphics cache sidecar member for ' + name)
                digest = hashlib.sha256()
                with archive.extractfile(member) as source, open(os.devnull if existing else staged / name, 'wb') as out:
                    header = source.read(len(HEADER))
                    if header != HEADER:
                        raise ValueError('Incorrect Factorio version in ' + name)
                    out.write(header)
                    digest.update(header)
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        out.write(block)
                        digest.update(block)
                if digest.hexdigest() != info['sha256']:
                    raise ValueError('Incorrect SHA-256 for ' + name + ' in the graphics cache sidecar.')
            if archive.next() is not None:
                raise ValueError('Unexpected extra graphics cache sidecar member.')
            if existing:
                activate(state, previous)
            else:
                (staged / MANIFEST).write_bytes(encoded)
                target = state / ('.atlas-seed-' + hashlib.sha256(encoded).hexdigest())
                staged.rename(target)
                activate(state, target)
