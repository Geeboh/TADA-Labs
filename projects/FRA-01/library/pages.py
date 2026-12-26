"""Export only the reviewed static edition, without copying any directory tree."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import mkdtemp

from .build import build, DEST
from .render import write


def snapshot():
    files = build()
    write(files, DEST, check=True)
    # A new publication requires reviewing the exact bytes, including roadmap edits.
    manifest = json.loads(Path(__file__).with_name("public-v1.json").read_bytes())
    if manifest != {name:sha256(data).hexdigest() for name, data in files.items()}:
        raise ValueError("edition differs from the reviewed public snapshot")
    return {**files, ".nojekyll":b"Static HTML\n"}


if __name__ == "__main__":
    from fra01.cycle import RUNTIME, publish, safe_directory
    files = snapshot()
    target = Path(mkdtemp(dir=safe_directory(RUNTIME/"pages")))
    for name, data in files.items():
        publish(target/name, data)
    print(target)
