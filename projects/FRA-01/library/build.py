"""Assemble the evidence-pinned FRA-01 edition without private inputs."""
from hashlib import sha256
import json
from pathlib import Path
from . import atlas, cost, recovery, reports, research, terrain
from .render import load_records, render, write

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "discoveries"
REV = "4e06b3ade8b0e938c5e6004b1df494905fe21118"
LEDGER = "f5893c7f1d3ee4133c278ae38119e50e1e21cbb48f75cc45adcbe4bfcabb25b6"
EXTRA = {
    "atlas": ("data/atlas.json", "873d4ce0ce91b735e203e4ca9687f9461e45a6bfd8d6e92f2166774956bc0ac6",
              "python3 -B -S -m fra01 start"),
    "demo": ("demos/FRA-01-Half-a-Byte.html", "1aaa38ccf156ba744e76a291f194b9808b555737109449144921ba1ab76e4110",
             "Open the original demo offline to run its embedded checks."),
    "campaign": ("evidence/fra01-campaign-v1.md", "ebedb2972737afab8b7a7fc3f045d33099fec47804a01f3593eed8cdecf38e97",
                 "F07 · python3 -B -S -m library --check verifies this projection. Original timing needs the private runner."),
    "residual": ("evidence/residual-code-comparison-v1.md", "cddeabfaef25a424bd57e1ab427982da8a52c63dbf3987d70347c9a01381fa76",
                 "python3 -B -S -m library --check recomputes packet totals from the recorded table. The full trial used a private runner."),
}
TOPICS = {
    "Earlier answers": ["half-byte", "pair-order", "mountain"],
    "Recovery": ["two-observations", "repair-equations", "repair-index"],
    "Invariance": ["invariance", "offset", "aliases"],
    "Optimisation": ["swaps", "integer-cost", "old-reader"],
    "Compression": ["residual", "stride", "purpose"]
}


def verified(path, pin):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"unverified evidence {path.name}")
    return raw


def evidence(root, run=None):
    """Only the matching arm is fresh. Everything else is a pinned archive."""
    ledger = json.loads(verified(root/"data/fringe-v1.json", LEDGER))["runs"]
    data, sources = {}, {}
    fresh = {}
    if run:
        fresh = json.loads((run/"complete.json").read_bytes())
        if fresh not in ledger.values():
            raise ValueError("incomplete or unrecognised run")
    for arm in ("synthetic", "canterbury", "calgary"):
        for key, info in ledger[arm].items():
            if key in data:
                if info != ledger["synthetic"][key]:
                    raise ValueError("inconsistent shared pin")
                continue
            path = "evidence/fringe/"+key+".json"
            raw = verified(root/path, info["sha256"])
            if len(raw) != info["bytes"]:
                raise ValueError("wrong evidence size")
            if key in fresh:
                raw = verified(run/(key+".json"), info["sha256"])
            data[key] = json.loads(raw)
            cmd = "python3 -B -S -m fra01 fringe --check"
            if arm != "synthetic":
                cmd += " --known "+arm+" (requires pinned "+arm+" files)"
            sources[key] = dict(name=path, revision=REV, sha256=info["sha256"],
                                replay="From projects/FRA-01 · "+cmd)
    for key, (path, pin, replay) in EXTRA.items():
        raw = verified(root/path, pin)
        data[key] = json.loads(raw) if key == "atlas" else raw.decode()
        sources[key] = dict(name=path, revision=REV, sha256=pin, replay="From projects/FRA-01 · "+replay)
    return data, sources


def build(run=None):
    data, sources = evidence(ROOT, run)
    adapters = [atlas, recovery, terrain, cost, reports]
    built = [r for module in adapters for r in module.entries(data)]
    by_id = {r["slug"]: r for r in built}
    rows = [dict(by_id[key], topic=topic, project="FRA-01 / LAB-F01")
            for topic, keys in TOPICS.items() for key in keys]
    if len(rows) != len(built) or len(by_id) != len(built):
        raise ValueError("unindexed discovery")
    load_records(ROOT/"library/records", rows, sources)
    # This is also the self-contained JSON example for another project.
    masked = next(r for r in rows if r["slug"] == "hidden-cell")
    cases = json.loads((ROOT/"library/records/hidden-cell.json").read_bytes())["cases"]
    matrix = data["invariants"]["mask"]["rows"]
    if [c["after"] for c in cases] != [f"{r['equal']} unchanged" for r in matrix]:
        raise ValueError("hidden-cell cases do not match the independent sweep")
    masked["evidence"].append("invariants")
    masked["related"] = ["invariance", "offset"]
    return research.attach(render(rows, sources, "TADA Labs"), ROOT)


def publish_run(run):
    dest = run/"discoveries"
    files = build(run)
    write(files, dest)
    write(files, dest, check=True)
    return dest/"index.html"
