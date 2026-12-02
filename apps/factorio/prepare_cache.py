#!/usr/bin/env python3
"""Run the packaged Factorio bridge on Linux to prepare a private USB sprite-cache sidecar."""
import argparse
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

import cache_seed
from import_game import CLIENT, INSTALL, verified_install


CLIENT_SHA256 = '904a6e7dfb2ff6c1d5d5b86fdc75153708b031c6ac56efe859a838724d8752a4'


def warm(bridge, work, timeout, verify_load=False):
    state = work / 'game'
    log = state / 'factorio-current.log'
    if log.exists():  # Both runs use this disposable state. Wait for the new client's own log.
        log.unlink()
    bridge_log = work / 'bridge.log'
    with bridge_log.open('wb') as errors:
        proc = subprocess.Popen([sys.executable, str(bridge), str(work)], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True,
                                env=dict(os.environ, FACTORIO_PREWARM='1'))
        try:
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if proc.poll() is not None:
                    detail = bridge_log.read_text(errors='replace')[-1000:]
                    raise ValueError('The packaged bridge exited during preparation. ' + detail)
                text = log.read_text(errors='replace') if log.exists() else ''
                if 'Factorio initialised' in text:
                    if not all((state / n).is_file() for n in cache_seed.CACHE_LIMITS):
                        raise ValueError('Factorio initialised without writing its atlas. Extract the current Store package.')
                    if verify_load and 'Atlases loaded from disk cache.' not in text:
                        raise ValueError('Factorio rejected its prepared atlas on a fresh launch.')
                    break
                time.sleep(0.25)
            else:
                raise ValueError(f'Timed out after {timeout}s waiting for Factorio initialisation.')
            # The bridge starts the game on its private display. No renderer frames are requested.
            proc.stdin.write(b'quit\n')
            proc.stdin.flush()
            if proc.wait(timeout=12) != 0:
                raise ValueError('The packaged bridge failed to close after preparing the cache.')
        finally:
            proc.stdin.close()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()


def prepare(package, data, output, timeout):
    game = (data / INSTALL).resolve()
    if not verified_install(game):
        raise ValueError('Import the official graphical demo into the supplied data directory first.')
    with (game / CLIENT).open('rb') as binary:
        if cache_seed.digest_file(binary) != CLIENT_SHA256:
            raise ValueError('Imported Factorio executable differs from Wube’s 1.1.110 Linux demo.')
    native = (package / 'javascript/native').resolve()
    with (native / 'lib/dri/swrast_dri.so').open('rb') as driver:
        if cache_seed.digest_file(driver) != cache_seed.DRIVER_SHA256:
            raise ValueError('Unexpected graphics runtime. Extract the matching Factorio Store package.')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.factorio-prewarm-', dir=data.parent) as scratch:
        work = Path(scratch).resolve()
        (work / INSTALL).symlink_to(game, target_is_directory=True)
        print('Loading the verified demo on the private display to prepare its atlas.', flush=True)
        warm(native / 'bridge.py', work, timeout)
        print('Checking that a new Factorio process loads the prepared atlas.', flush=True)
        warm(native / 'bridge.py', work, timeout, verify_load=True)
        state = work / 'game'
        files = {}
        for name in cache_seed.CACHE_LIMITS:
            path = state / name
            with path.open('rb') as f:
                if f.read(len(cache_seed.HEADER)) != cache_seed.HEADER:
                    raise ValueError('Unexpected Factorio version in ' + name)
                f.seek(0)
                files[name] = {'size': path.stat().st_size, 'sha256': cache_seed.digest_file(f)}
        manifest = cache_seed.packed_manifest(dict(cache_seed.IDENTITY, files=files))
        cache_seed.parse_manifest(manifest)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            result = Path(tmp) / cache_seed.SIDECAR
            with tarfile.open(result, 'w:') as archive:
                header = tarfile.TarInfo(cache_seed.MANIFEST)
                header.size = len(manifest)
                archive.addfile(header, io.BytesIO(manifest))
                for name, info in files.items():
                    member = tarfile.TarInfo(name)
                    member.size = info['size']
                    with (state / name).open('rb') as file:
                        archive.addfile(member, file)
                    print(f"{name}  {info['size']} bytes  SHA-256 {info['sha256']}")
            result.replace(output / cache_seed.SIDECAR)
    print(output / cache_seed.SIDECAR)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path, help='extracted package folder containing javascript/')
    parser.add_argument('data', type=Path, help='writable app data folder containing the verified import')
    parser.add_argument('output', type=Path, help='directory for the USB sidecar')
    parser.add_argument('--timeout', type=int, default=300, help='maximum initialisation time in seconds')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    try:
        prepare(args.package.resolve(), args.data.resolve(), args.output.resolve(), args.timeout)
    except (OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
