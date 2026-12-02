"""Stream the pinned x86-64 X11/GL runtime into the Store package."""

import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import time
import urllib.request


LOCK = Path(__file__).with_name("packages.json")


def copy_verified(source, target, spec):
    digest = hashlib.sha256()
    size = 0
    while True:
        chunk = source.read(256 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > spec["size"]:
            raise ValueError("Oversized package: " + spec["package"])
        digest.update(chunk)
        target.write(chunk)
    if size != spec["size"] or digest.hexdigest() != spec["sha256"]:
        raise ValueError("Package checksum mismatch: " + spec["package"])
    target.seek(0)


@contextlib.contextmanager
def verified_package(origin, spec):
    """Keep only one compressed package on the Store's scratch disk at a time."""
    url = origin + spec["archive"]
    if spec["origin"] == "ubuntu":
        urls = [mirror + spec["archive"] for mirror in
                ("https://mirrors.edge.kernel.org/ubuntu/", "https://archive.ubuntu.com/ubuntu/")]
        urls.append(url)
    elif spec["origin"] == "slackware":
        urls = [url, "https://slackware.uk/slackware/slackware64-14.2/" + spec["archive"],
                "https://mirrors.slackware.com/slackware/slackware64-14.2/" + spec["archive"]]
    else:
        urls = [url] * 3
    cache = os.environ.get("FACTORIO_DEB_CACHE")
    cached = Path(cache) / Path(spec["archive"]).name if cache else None
    with tempfile.TemporaryFile() as data:
        if cached and cached.exists():
            with cached.open("rb") as source:
                copy_verified(source, data, spec)
        else:
            for attempt, endpoint in enumerate(urls):
                try:
                    request = urllib.request.Request(endpoint, headers={"User-Agent": "MGU-Factorio-Store/0.1"})
                    with urllib.request.urlopen(request, timeout=25) as response:
                        copy_verified(response, data, spec)
                    break
                except (OSError, http.client.HTTPException, ValueError) as error:
                    if attempt + 1 == len(urls):
                        raise RuntimeError("Cannot fetch verified package {} from {}: {}".format(
                            spec["package"], ", ".join(dict.fromkeys(urls)), error)) from error
                    data.seek(0)
                    data.truncate()
                    time.sleep(1 + attempt)
            if cached:
                cached.parent.mkdir(parents=True, exist_ok=True)
                # Publish only a complete download to other concurrent desktop builds.
                with tempfile.NamedTemporaryFile(dir=cached.parent, delete=False) as new:
                    try:
                        shutil.copyfileobj(data, new)
                        new.close()
                        os.replace(new.name, cached)
                    finally:
                        if os.path.exists(new.name):
                            os.unlink(new.name)
                data.seek(0)
        yield data


def seek_data_tar(deb):
    """Position an ar stream at the compressed data.tar member of a .deb."""
    if deb.read(8) != b"!<arch>\n":
        raise ValueError("Invalid deb header")
    while True:
        header = deb.read(60)
        if len(header) != 60 or header[-2:] != b"`\n":
            raise ValueError("Missing data.tar member")
        name = header[:16].strip().rstrip(b"/")
        if name.startswith(b"data.tar."):
            return
        size = int(header[48:58])
        deb.seek(size + size % 2, os.SEEK_CUR)


def relocate_xvfb(image):
    # X.Org 1.19.6 has two build-time paths with no command-line override.
    # Keep the verified ELF layout and printf argument types. %.s consumes an
    # unused string with zero output. The bridge sets both quoted paths, starts
    # Xvfb in share/X11/xkb and supplies '-xkbdir .'. A Store install can make
    # every app file 0644, so the compiler also runs through the system loader.
    replacements = (
        (b'"%s%sxkbcomp" -w %d %s -xkm "%s" -em1 %s -emp %s -eml %s "%s%s.xkm"',
         b'"$FX_LD" "$FX_KB"%.s%.s -I -I. -w%d %s -xkm %s%.s%.s%.s "%s%s.xkm"'),
        (b"/usr/lib/x86_64-linux-gnu/dri", b"../../../lib/dri"),
        # This Xvfb advertises GLX_ARB_context_flush_control from Mesa but
        # returns BadValue to both release modes. Decline that DRI capability
        # so SDL uses the default flush behavior when creating its GL context.
        (b"DRI_FlushControl", b""),
    )
    for original, relocated in replacements:
        original += b"\0"
        if len(relocated) >= len(original) or image.count(original) != 1:
            raise ValueError("Unexpected Xvfb relocation site")
        image = image.replace(original, relocated.ljust(len(original), b"\0"))
    return image


def add_file(archive, name, size, content, executable=False):
    member = tarfile.TarInfo(name)
    member.size = size
    member.mode = 0o755 if executable else 0o644
    archive.addfile(member, content)


def add_runtime(archive, prefix):
    manifest = json.loads(LOCK.read_text(encoding="utf-8"))
    sources = []
    for spec in manifest["packages"]:
        origin = manifest["origins"][spec["origin"]]
        wanted = {src: dest for dest, src in spec["files"].items()}
        with verified_package(origin, spec) as package:
            if spec["archive"].endswith(".deb"):
                seek_data_tar(package)
            with tarfile.open(fileobj=package, mode="r|*") as contents:
                for member in contents:
                    name = member.name[2:] if member.name.startswith("./") else member.name
                    dest = wanted.pop(name, None)
                    if dest is None:
                        continue
                    if not member.isfile():
                        raise ValueError("Expected a regular package member: " + name)
                    with contents.extractfile(member) as source:
                        if dest == "bin/Xvfb":
                            data = relocate_xvfb(source.read())
                            add_file(archive, prefix + "/" + dest, len(data), io.BytesIO(data), True)
                        else:
                            add_file(archive, prefix + "/" + dest, member.size, source,
                                     dest.startswith("bin/"))
                    if not wanted:
                        break
            if wanted:
                raise ValueError("Missing members in " + spec["package"] + ": " + ", ".join(wanted))
        sources.append("\n".join((spec["package"], origin + spec["archive"], spec["sha256"],
                                  origin + spec["source"], spec["notice"])))
    records = {"x11-preload.txt": "\n".join(manifest["preload"]),
               "SOURCES.txt": "\n\n".join(sources)}
    for name, record in records.items():
        data = (record + "\n").encode("utf-8")
        add_file(archive, prefix + "/" + name, len(data), io.BytesIO(data))
