#!/usr/bin/env python3
"""Import the official Factorio graphical demo into the launcher's writable data directory."""
import argparse
import errno
import fcntl
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import sys
import tarfile

import cache_seed


ARCHIVE = 'factorio_demo_x64_1.1.110.tar.xz'
# https://www.factorio.com/download/sha256sums/
SHA256 = cache_seed.DEMO_SHA256
ARCHIVE_BYTES = 1412525880
INSTALL = 'factorio-demo-1.1.110'
CLIENT = Path('bin/x64/factorio')
TUTORIAL = Path('data/base/campaigns/tutorial/level-01/control.lua')
# The installed tree takes about 1.713 GB at 4 KiB per block, plus 49.4 MB of local sprite cache.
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


class CheckedStream:
    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()
        self.size = 0

    def read(self, size):
        block = self.source.read(size)
        self.size += len(block)
        if self.size > ARCHIVE_BYTES:
            raise ValueError('Download exceeds the size of the official demo.')
        self.digest.update(block)
        return block


def unpack(source, staging):
    # No room for both the 1.41 GB archive and its installed contents. Only the
    # private staging tree receives bytes until the entire compressed stream verifies.
    file = CheckedStream(source)
    total = 0
    with tarfile.open(fileobj=file, mode='r|xz', bufsize=64 * 1024) as bundle:
        for index, item in enumerate(bundle):
            name = PurePosixPath(item.name)
            if not name.parts or name.parts[0] != 'factorio' or '..' in name.parts:
                raise ValueError(f'Unexpected archive path {name}')
            total += item.size
            if total > MIN_FREE or index >= 50000 or item.size < 0:
                raise ValueError('Unexpected demo archive contents.')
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
    # tar EOF may precede XZ padding, its index and footer.
    while file.read(CHUNK):
        pass
    if file.size != ARCHIVE_BYTES or file.digest.hexdigest() != SHA256:
        raise ValueError('The download does not match Wube’s published SHA-256.')


def verified_install(game):
    stamp = game / '.archive-sha256'
    return (stamp.is_file() and stamp.read_text().strip() == SHA256 and
            os.access(game / CLIENT, os.X_OK) and (game / TUTORIAL).is_file())


def install_demo(source, data, game, sidecar):
    staging = data / ('.' + INSTALL + '.partial')
    if staging.exists():  # Reclaim an import interrupted by power loss before checking free space.
        shutil.rmtree(staging)
    # Include space for the graphics cache that Wube creates on the first launch.
    needed = MIN_FREE
    if sidecar:
        needed = max(needed, 1713287168 + cache_seed.payload_bytes(sidecar) + 2 * 1024 * 1024)
    if shutil.disk_usage(data).free < needed:
        raise ValueError(f'The import needs at least {(needed + 1048575) // 1048576:,} MiB free in app storage.')
    staging.mkdir(mode=0o700)
    try:
        if source is None:
            # Tell the network client that the lock, disk preflight and staging area are ready.
            print(f'READY {ARCHIVE_BYTES}', flush=True)
            unpack(sys.stdin.buffer, staging)
        else:
            with source.open('rb') as file:
                unpack(file, staging)
        extracted = staging / 'factorio'
        if not os.access(extracted / CLIENT, os.X_OK) or not (extracted / TUTORIAL).is_file():
            raise ValueError('Missing Linux graphical client or tutorial level 1.')
        (extracted / '.archive-sha256').write_text(SHA256 + '\n', encoding='ascii')
        extracted.rename(game)
    finally:
        shutil.rmtree(staging)


def import_game(source, data, *, stream=False):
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
        if source is None and not stream:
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
    print('Verified Factorio 1.1.110 is installed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--usb', action='store_true', help='look for a local archive in /media/<label>/')
    mode.add_argument('--stdin', action='store_true', help='read the official demo from the launcher')
    parser.add_argument('archive', nargs='?', type=Path, help=ARCHIVE)
    parser.add_argument('data_dir', type=Path, help='app data directory supplied by the launcher')
    args = parser.parse_args()
    if (args.usb or args.stdin) == bool(args.archive):
        parser.error('supply an archive path, --stdin or --usb')
    def terminate(signum, frame):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, terminate)
    try:
        import_game(args.archive, args.data_dir, stream=args.stdin)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            parser.exit(1, 'Insufficient disk space or OAP app quota to complete the import.\n')
        parser.exit(1, str(error) + '\n')
    except (ValueError, EOFError, tarfile.TarError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
