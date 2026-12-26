"""Explicit, resumable acquisition of two pinned benchmark corpora only."""

import hashlib
import os
import secrets
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from . import corpus


REVISION = "c380ef9dc1dc62691757fdfeebdc2f85710e1e46"
BASE = f"https://raw.githubusercontent.com/pfalcon/canterbury-corpus/{REVISION}"
NAMES = ("canterbury", "calgary")
MANIFESTS = Path(__file__).resolve().parents[1] / "data" / "manifests"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download(name, entry):
    # Host and revision are fixed here. Neither comes from manifest metadata.
    url = f"{BASE}/{name}/{entry['id']}"
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(url, timeout=30) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("unexpected corpus response")
        data = response.read(entry["size"] + 1)
    if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("download pin mismatch for " + entry["id"])
    return data


@contextmanager
def _directory(dest):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(dest.anchor, flags)
    try:
        for part in dest.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o700, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _publish(fd, filename, verified):
    """Link only a complete, synced file into place, never replacing a target."""
    temporary = ".incoming-" + secrets.token_hex(16)
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(verified)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, filename, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
    finally:
        os.unlink(temporary, dir_fd=fd)
    os.fsync(fd)


def fetch(name: str, dest: Path) -> Path:
    """Populate a private, Lab-owned directory and return its checked manifest."""
    dest = Path(dest).absolute()
    if name not in NAMES or dest.name != name or ".." in dest.parts:
        raise ValueError("expected a known corpus under its own Lab directory")
    manifest = dest / "manifest.json"
    raw = (MANIFESTS / f"{name}.json").read_bytes()
    files = corpus._validate(raw)
    if any(e["path"] != e["id"] or e["id"] == manifest.name for e in files):
        raise ValueError("expected simple filenames in the pinned manifest")
    with _directory(dest) as fd:
        try:
            current, _, _ = corpus._read(manifest, len(raw))
        except FileNotFoundError:
            current = None
        if current is not None and current != raw:
            raise ValueError("existing manifest differs from pin")
        missing = []
        for entry in files:
            try:
                data, _, digest = corpus._read(dest / entry["id"], entry["size"])
            except FileNotFoundError:
                missing.append(entry)
                continue
            if len(data) != entry["size"] or digest != entry["sha256"]:
                raise ValueError("existing member differs from pin: " + entry["id"])
        for entry in missing:
            _publish(fd, entry["id"], _download(name, entry))
        if current is None:
            _publish(fd, manifest.name, raw)
    with corpus.external(manifest):
        return manifest
