"""Durable private science inbox; submitted text is data, never code."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import unicodedata
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import instrument, workspace as w

ID = re.compile(r"[0-9a-f]{64}")
ISSUE = re.compile(r"https://github\.com/Geeboh/TADA-Labs/issues/([1-9][0-9]{0,9})")
LIMIT = 1200
RECORD_LIMIT = 32768


def canonical(text):
    if not isinstance(text, str):
        raise ValueError("Supply research text")
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    try:
        length = len(text.encode("utf8"))
    except UnicodeError as exc:
        raise ValueError("Invalid Unicode research text") from exc
    if not text or length > LIMIT or any(ord(c)<32 and c not in "\n\t" for c in text):
        raise ValueError("Research text must be 1–1200 UTF-8 bytes, without control characters")
    return text


def identity(text):
    # Exact normalized text; case/whitespace can be mathematical semantics.
    return sha256(canonical(text).encode("utf8")).hexdigest()


def _folder(base):
    folder = w.private(base, "science-inbox")
    _sync(base)
    return folder


def _sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > RECORD_LIMIT:
            raise ValueError("Invalid science record")
        return json.loads(stream.read(RECORD_LIMIT + 1))


def _publish(folder, name, row):
    # No-replace publication, same filesystem stage and durable directory entry.
    path = folder / name
    if path.exists() or path.is_symlink():
        if _read(path) != row:
            raise ValueError("Science record identity conflict")
        _sync(folder)
        return False
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp) / "record"
        with stage.open("w", encoding="ascii") as stream:
            json.dump(row, stream, ensure_ascii=True, allow_nan=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(stage, path)
        _sync(folder)
    return True


def get(base, key):
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise ValueError("Invalid science submission ID")
    folder = base / "science-inbox"
    if folder.is_symlink():
        raise ValueError("Linked science inbox")
    row = _read(folder / (key + ".json"))
    if not isinstance(row,dict) or row.get("status") != "Submitted" or row.get("id") != key or identity(row.get("text")) != key or row.get("format") != 1 or row.get("text_sha256") != sha256(row["text"].encode()).hexdigest():
        raise ValueError("Science submission identity differs")
    receipt_id=row.get("first_receipt")
    if not isinstance(receipt_id,str) or not ID.fullmatch(receipt_id):
        raise ValueError("Missing science provenance")
    try:
        receipt=_read(folder/("source-"+receipt_id+".json"))
    except FileNotFoundError as exc:
        raise ValueError("Missing science provenance") from exc
    if (not isinstance(receipt,dict) or receipt.get("id")!=key or receipt.get("text")!=row["text"]
            or sha256(json.dumps(receipt,sort_keys=True,ensure_ascii=True).encode("ascii")).hexdigest()!=receipt_id):
        raise ValueError("Science provenance differs")
    return row


@instrument.measured("Science inbox submission")
def submit(base, text, *, channel="cli", source=None):
    text = canonical(text)
    key = identity(text)
    if channel not in ("cli", "dashboard", "api", "github", "autonomous"):
        raise ValueError("Invalid submission channel")
    if channel == "github":
        if not isinstance(source, str) or not ISSUE.fullmatch(source):
            raise ValueError("Expected a TADA-Labs GitHub issue URL")
    elif source is not None:
        raise ValueError("Source is only set by the GitHub issue importer")
    folder = _folder(base)
    with w.exclusive(base, "science-inbox"):
        # Publish provenance first. A crash can leave an orphan receipt,
        # never a visible proposal lacking its initial source record.
        receipt = dict(format=1, id=key, text=text, channel=channel, source=source)
        receipt_id = sha256(json.dumps(receipt, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()
        _publish(folder, "source-" + receipt_id + ".json", receipt)
        try:
            row = get(base, key)
            created = False
        except FileNotFoundError:
            row = dict(format=1, id=key, text=text, text_sha256=sha256(text.encode()).hexdigest(), created_ns=time.time_ns(),
                       first_receipt=receipt_id, status="Submitted",
                       boundary="Unverified proposal; no execution or transfer authorised")
            _publish(folder, key + ".json", row)
            created = True
        return dict(id=key, created=created, receipt=receipt_id, status=row["status"])


def list_page(base, after="", limit=30):
    if (after and not ID.fullmatch(after)) or type(limit) is not int or not 1<=limit<=100:
        raise ValueError("Invalid science inbox page")
    folder = base / "science-inbox"
    if folder.is_symlink():
        raise ValueError("Linked science inbox")
    if not folder.exists():
        return dict(items=[], next=None)
    from heapq import nsmallest
    with os.scandir(folder) as entries:
        keys = nsmallest(limit + 1, (e.name[:-5] for e in entries
                          if e.name.endswith(".json") and ID.fullmatch(e.name[:-5]) and e.name[:-5]>after))
    return dict(items=[get(base,k) for k in keys[:limit]], next=keys[limit-1] if len(keys)>limit else None)


@instrument.measured("Science issue import")
def import_issue(base, number):
    """Explicit fetch of an exact public TADA-Labs issue, not an arbitrary URL."""
    if type(number) is not int or not 1<=number<=9999999999:
        raise ValueError("Expected a positive GitHub issue number")
    url = f"https://api.github.com/repos/Geeboh/TADA-Labs/issues/{number}"
    request = Request(url, headers={"Accept":"application/vnd.github+json", "User-Agent":"ATHENA-science-intake"})
    try:
        with urlopen(request, timeout=10) as response:
            if response.geturl() != url:
                raise ValueError("Unexpected GitHub issue redirect")
            raw = response.read(65537)
    except URLError as exc:
        raise RuntimeError("GitHub issue unavailable; retry or submit its text") from exc
    if len(raw)>65536:
        raise ValueError("Issue too large; submit a bounded research question")
    issue = json.loads(raw)
    source = f"https://github.com/Geeboh/TADA-Labs/issues/{number}"
    if (issue.get("number") != number or issue.get("html_url") != source or "pull_request" in issue
            or not isinstance(issue.get("title"),str) or not isinstance(issue.get("body") or "",str)):
        raise ValueError("Not a TADA-Labs issue")
    with w.exclusive(base,"installation"):
        return submit(base, issue["title"] + "\n\n" + (issue.get("body") or ""), channel="github", source=source)
