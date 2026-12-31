"""Isolated, content-pinned source closure for immutable FRA/URO editions."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ARCHIVE = "docs/representation/replay-engine-v1.zip"
ARCHIVE_SHA256 = "791850a21e8b0203847cacedcaa15408bb44c9f15520030a257101a97cec2d31"
MANIFEST = "docs/representation/uro-engine-replay.json"
EVIDENCE = {
    "docs/representation/uro/evidence.json": "4a929f567c85d06167d43a9667f892aa05e3eb55b554b907be88b8f94a632ab5",
    "docs/representation/v1/evidence.json": "eaffd077edc6bf69b983d6073637fa236856355fda0435310fbff0e727588755",
}


def bundle(root):
    raw = (root / ARCHIVE).read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Frozen replay source closure differs")
    return zipfile.ZipFile(BytesIO(raw))


def qualified_software(root, historical_raw):
    with bundle(root) as archive:
        raw = archive.read(MANIFEST)
        if (root / MANIFEST).read_bytes() != raw:
            raise ValueError("Frozen replay manifest changed")
        manifest = json.loads(raw)
        if (sha256(historical_raw).hexdigest() != EVIDENCE["docs/representation/uro/evidence.json"]
                or manifest["historical_evidence_sha256"] != sha256(historical_raw).hexdigest()):
            raise ValueError("Replay manifest names different evidence")
        historical = json.loads(historical_raw)["software"]
        software = manifest["software"]
        additions = {"athena/phase_geometry.py", "athena/phase_polymorph.py"}
        changes = {"athena/next_phase.py", "athena/atlas_replay.py", "athena/phase_knowledge.py"}
        if set(software) != set(historical) | additions:
            raise ValueError("Replay source set changed")
        if any(software[k] != historical[k] for k in historical.keys() - changes):
            raise ValueError("Historical replay kernel changed")
        for name, identity in software.items():
            body = archive.read(name)
            if identity != dict(bytes=len(body), sha256=sha256(body).hexdigest()):
                raise ValueError("Source differs from qualified replay engine at " + name)
    return software


def run(root, base, args):
    """Materialize the pinned release into private scratch; retain shared lock authority."""
    qualified_software(root, (root / "docs/representation/uro/evidence.json").read_bytes())
    with tempfile.TemporaryDirectory(prefix="frozen-replay-", dir=base) as tmp:
        target = Path(tmp)
        with bundle(root) as archive:
            archive.extractall(target)
        for name, identity in EVIDENCE.items():
            raw = (root / name).read_bytes()
            if sha256(raw).hexdigest() != identity:
                raise ValueError("Frozen evidence changed: " + name)
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        script = ("import sys; from pathlib import Path; from athena import workspace; "
                  "base=Path(sys.argv.pop(1)); workspace.home=lambda:base; "
                  "from athena.atlas_replay import main; main()")
        subprocess.run([sys.executable, "-E", "-B", "-S", "-c", script, str(base), *args],
                       cwd=target, check=True, env={k:v for k,v in os.environ.items() if not k.startswith("PYTHON")})
