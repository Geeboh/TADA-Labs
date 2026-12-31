"""Offline structural replay. Does not create an installed study or publish a claim."""
import argparse
import hashlib
import json
import subprocess
import sys
import time
import zlib



def sources():
    from . import next_phase as n, phase_atlas as atlas, workspace as w
    files = [m.__file__ for m in (*atlas.MODULES, atlas, n, n.phase_knowledge, n.phase_geometry, n.phase_polymorph)]
    from pathlib import Path
    result = {}
    for path in map(Path, [*files, __file__, w.ROOT/"athena/deep_dive_guard.py"]):
        body = path.read_bytes()
        result[path.relative_to(w.ROOT).as_posix()] = dict(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    return result


def qualified_software(root, historical_raw):
    from .replay_snapshot import qualified_software as check
    return check(root, historical_raw)


def measure(topic, lock):
    from . import next_phase as n, phase_atlas as atlas, workspace as w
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
    from . import phase_atlas as atlas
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
    from . import workspace as w
    if "--check" in sys.argv[1:]:
        from . import replay_snapshot
        return replay_snapshot.run(w.ROOT, w.home(), sys.argv[1:])
    from . import phase_atlas as atlas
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
    print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__ == "__main__":
    main()
