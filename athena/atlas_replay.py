"""Offline structural replay. Does not create an installed study or publish a claim."""
import argparse
import hashlib
import json
import subprocess
import sys
import time
import zlib

from . import next_phase as n, phase_atlas as atlas, workspace as w


def sources():
    files = [m.__file__ for m in (*atlas.MODULES, atlas, n, n.phase_knowledge, n.phase_geometry, n.phase_reconstruction)]
    from pathlib import Path
    result = {}
    for path in map(Path, [*files, __file__, w.ROOT/"athena/deep_dive_guard.py"]):
        body = path.read_bytes()
        result[path.relative_to(w.ROOT).as_posix()] = dict(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    return result


def qualified_software(root, historical_raw):
    """Preserve the immutable offline book; qualify a separately pinned engine."""
    historical=json.loads(historical_raw)["software"]
    manifest=json.loads((root/"docs/representation/uro-engine-replay.json").read_bytes())
    if manifest["historical_evidence_sha256"]!=hashlib.sha256(historical_raw).hexdigest():
        raise ValueError("Replay manifest names different evidence")
    software=manifest["software"]
    additions={"athena/phase_geometry.py","athena/phase_reconstruction.py"}
    changes={"athena/next_phase.py","athena/atlas_replay.py","athena/phase_knowledge.py"}
    if set(software)!=set(historical)|additions:
        raise ValueError("Replay source set changed")
    if any(software[k]!=historical[k] for k in historical.keys()-changes):
        raise ValueError("Historical replay kernel changed")
    for name,identity in software.items():
        body=(root/name).read_bytes()
        if identity!=dict(bytes=len(body),sha256=hashlib.sha256(body).hexdigest()):
            raise ValueError("Source differs from qualified replay engine at "+name)
    return software


def measure(topic, lock):
    arms = []
    for arm in "ABBA":
        cmd = [sys.executable,"-B","-S",str(w.ROOT/"athena/deep_dive_guard.py"),
               str(time.monotonic()+20),sys.executable,"-B","-S","-m","athena.next_phase","--probe",topic,arm]
        # Keep qualification excluded even if the caller is interrupted.
        # The independent guardian owns the deadline and the inherited lock.
        # subprocess.run would kill the guardian on a terminal interrupt.
        with subprocess.Popen(cmd, cwd=w.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              start_new_session=True, pass_fds=(lock.fileno(),)) as guard:
            stdout, _ = guard.communicate()
        if guard.returncode:
            raise RuntimeError(f"{topic} arm {arm} failed")
        arms.append(json.loads(stdout))
    decision = n.compare(topic,arms)
    if "gain" not in decision:
        raise ValueError(f"{topic} rejected: {decision['reason']}")
    metric = decision["metric"]
    values = [a["cost"].get(metric,a["work"].get(metric)) for a in arms]
    return dict(title=atlas.TOPICS[topic][1], metric=metric, values=values, lower=decision["supported"],
                source_sha256=arms[0]["source"], output_sha256=arms[0]["output"],
                contract=arms[0]["contract"], control=arms[0]["details"], candidate=arms[1]["details"],
                recipients=atlas.TOPICS[topic][3])


def replay(topics, lock):
    before = sources()
    try:
        rows = {k:measure(k, lock) for k in topics}
    finally:
        if sources()!=before:
            raise RuntimeError("Source changed during structural replay. Discard the run.")
    profiles = {atlas.profile(k) for k in rows}
    if len(profiles) != 1:
        raise ValueError("Replay one edition at a time")
    return dict(profile=profiles.pop(), order="ABBA", software=before, zlib=zlib.ZLIB_RUNTIME_VERSION,
                scope="Offline synthetic replay. Structural measurements only. No managed or production evidence.",
                studies=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--topic",choices=sorted(atlas.TOPICS))
    select.add_argument("--uro",action="store_true",help="Replay the URO pilots instead of the original atlas")
    parser.add_argument("--check",action="store_true",help="Compare to the repository's v1 structural record")
    args = parser.parse_args()
    # Take both normal locks, without requiring a director session or
    # writing to the managed evidence store. No comparative timing claims.
    uro = args.uro or args.topic in atlas.URO_IDS
    topics = atlas.URO_IDS if uro else atlas.ORIGINAL_IDS
    base = w.home()
    with w.exclusive(base,"next-phase-research"),w.exclusive(base,"qualification-study") as lock:
        result = replay([args.topic] if args.topic else topics, lock)
    if args.check:
        folder = w.ROOT / "docs/representation"
        historical = (folder/"uro/evidence.json").read_bytes()
        current = json.loads(historical)
        software = qualified_software(w.ROOT,historical)
        expected = dict(current,software=software)
        if not uro:
            # Keep the original evidence immutable. Verify its study rows under
            # the separately recorded, current engine and unchanged v1 kernels.
            original = (folder/"v1/evidence.json").read_bytes()
            if hashlib.sha256(original).hexdigest() != "eaffd077edc6bf69b983d6073637fa236856355fda0435310fbff0e727588755":
                raise SystemExit("Original evidence changed")
            expected = json.loads(original)
            for module in atlas.ORIGINAL:
                name = module.__name__.replace(".", "/") + ".py"
                if expected["software"][name] != current["software"][name]:
                    raise SystemExit("Original kernel changed: "+name)
            expected["software"] = software
            print("Checking frozen v1 results with the URO edition engine")
        if args.topic:
            expected["studies"] = {args.topic:expected["studies"][args.topic]}
        if expected != result:
            raise SystemExit("Replay differs. Check source identities, zlib version and structural results.")
        print(f"Matched {len(result['studies'])} synthetic comparisons in ABBA order")
    else:
        print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__ == "__main__":
    main()
