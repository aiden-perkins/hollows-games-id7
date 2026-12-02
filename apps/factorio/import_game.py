#!/usr/bin/env python3
"""Import the official Factorio graphical demo into the launcher's writable data directory."""
import argparse
import errno
import fcntl
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile

import cache_seed


ARCHIVE = 'factorio_demo_x64_1.1.110.tar.xz'
# https://www.factorio.com/download/sha256sums/
SHA256 = cache_seed.DEMO_SHA256
INSTALL = 'factorio-demo-1.1.110'
CLIENT = Path('bin/x64/factorio')
TUTORIAL = Path('data/base/campaigns/tutorial/level-01/control.lua')
# The installed files and directories occupy about 1.713 GB on a 4 KiB filesystem.
MIN_FREE = 1690 * 1024 * 1024
CHUNK = 1024 * 1024


def usb_archive(installed):
    media = Path('/media')
    names = [ARCHIVE, cache_seed.SIDECAR] if installed else [ARCHIVE]
    sticks = {p.parent for name in names for p in media.glob('*/' + name)
              if p.is_file() and not p.is_symlink()}
    if len(sticks) > 1:
        raise ValueError('More than one USB stick contains the demo. Leave one connected.')
    if not sticks:
        if installed:
            return None
        raise ValueError(f'Place {ARCHIVE} at the top level of a readable USB stick.')
    return sticks.pop() / ARCHIVE


def unpack(source, staging):
    with source.open('rb') as file:
        digest = hashlib.sha256()
        for block in iter(lambda: file.read(CHUNK), b''):
            digest.update(block)
        if digest.hexdigest() != SHA256:
            raise ValueError(f'Incorrect SHA-256. Import the official {ARCHIVE}.')
        file.seek(0)
        print('Checksum verified. Extracting the game.', flush=True)
        with tarfile.open(fileobj=file, mode='r|xz', bufsize=64 * 1024) as bundle:
            for item in bundle:
                name = PurePosixPath(item.name)
                if not name.parts or name.parts[0] != 'factorio' or '..' in name.parts:
                    raise ValueError(f'Unexpected archive path {name}')
                path = staging.joinpath(*name.parts)
                if item.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                elif item.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.extractfile(item) as reader, path.open('xb') as writer:
                        shutil.copyfileobj(reader, writer, CHUNK)
                    path.chmod(0o755 if item.mode & 0o111 else 0o644)
                else:
                    raise ValueError(f'Unexpected archive member {name}')


def verified_install(game):
    stamp = game / '.archive-sha256'
    return (stamp.is_file() and stamp.read_text().strip() == SHA256 and
            os.access(game / CLIENT, os.X_OK) and (game / TUTORIAL).is_file())


def install_demo(source, data, game, sidecar):
    staging = data / ('.' + INSTALL + '.partial')
    if staging.exists():  # Reclaim an import interrupted by power loss before checking free space.
        shutil.rmtree(staging)
    # Full game measured on a 4 KiB filesystem, plus directory allocation slack.
    needed = MIN_FREE
    if sidecar:
        needed = max(needed, 1713287168 + cache_seed.payload_bytes(sidecar) + 2 * 1024 * 1024)
    if shutil.disk_usage(data).free < needed:
        raise ValueError(f'The import needs at least {(needed + 1048575) // 1048576:,} MiB free in app storage.')
    staging.mkdir(mode=0o700)
    try:
        unpack(source, staging)
        extracted = staging / 'factorio'
        if not os.access(extracted / CLIENT, os.X_OK) or not (extracted / TUTORIAL).is_file():
            raise ValueError('Missing Linux graphical client or tutorial level 1.')
        (extracted / '.archive-sha256').write_text(SHA256 + '\n', encoding='ascii')
        extracted.rename(game)
    finally:
        shutil.rmtree(staging)


def import_game(source, data):
    data.mkdir(parents=True, exist_ok=True)
    game = data / INSTALL
    with (data / ('.' + INSTALL + '.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('An import is already running.') from None
        installed = verified_install(game)
        if game.exists() and not installed:
            raise ValueError(f'Incomplete or unrecognised installation at {game}.')
        if source is None:
            source = usb_archive(installed)
        sidecar = source.parent / cache_seed.SIDECAR if source else None
        if sidecar and (sidecar.exists() or sidecar.is_symlink()):
            if sidecar.is_symlink() or not sidecar.is_file():
                raise ValueError('The graphics cache sidecar must be a regular file.')
        else:
            sidecar = None
        if not installed:
            install_demo(source, data, game, sidecar)
        if sidecar:
            state = data / 'game'
            state.mkdir(exist_ok=True)
            with (state / '.bridge.lock').open('a') as session:
                try:
                    fcntl.flock(session, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError('End Factorio before importing its graphics cache.') from None
                print('Checking the prepared graphics cache.', flush=True)
                cache_seed.install(sidecar, data)
                print('Verified graphics cache installed.', flush=True)
        elif installed:
            print('Factorio 1.1.110 is already imported.')
            return
    print('Factorio 1.1.110 imported. The USB stick can be removed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--usb', action='store_true', help='look for the demo in /media/<label>/')
    parser.add_argument('archive', nargs='?', type=Path, help=ARCHIVE)
    parser.add_argument('data_dir', type=Path, help='app data directory supplied by the launcher')
    args = parser.parse_args()
    if args.usb == bool(args.archive):
        parser.error('supply an archive path or --usb')
    try:
        import_game(args.archive, args.data_dir)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            parser.exit(1, 'Insufficient disk space or OAP app quota to complete the import.\n')
        parser.exit(1, str(error) + '\n')
    except (ValueError, tarfile.TarError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
