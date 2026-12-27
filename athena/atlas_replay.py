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
    files = [m.__file__ for m in (*atlas.MODULES, atlas, n)]
    from pathlib import Path
    result = {}
    for path in map(Path, [*files, __file__, w.ROOT/"athena/deep_dive_guard.py"]):
        body = path.read_bytes()
        result[path.relative_to(w.ROOT).as_posix()] = dict(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    return result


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
    return dict(profile=atlas.PROFILE, order="ABBA", software=before, zlib=zlib.ZLIB_RUNTIME_VERSION,
                scope="Offline synthetic replay. Structural measurements only. No managed or production evidence.",
                studies=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic",choices=sorted(atlas.TOPICS))
    parser.add_argument("--check",action="store_true",help="Compare to the repository's v1 structural record")
    args = parser.parse_args()
    # Take both normal locks, without requiring a director session or
    # writing to the managed evidence store. No comparative timing claims.
    base = w.home()
    with w.exclusive(base,"next-phase-research"),w.exclusive(base,"qualification-study") as lock:
        result = replay([args.topic] if args.topic else atlas.TOPICS, lock)
    if args.check:
        expected = json.loads((w.ROOT/"docs/representation/v1/evidence.json").read_bytes())
        if args.topic:
            expected["studies"] = {args.topic:expected["studies"][args.topic]}
        if expected != result:
            raise SystemExit("Replay differs. Check source identities, zlib version and structural results.")
        print(f"Matched {len(result['studies'])} synthetic comparisons in ABBA order")
    else:
        print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__ == "__main__":
    main()
