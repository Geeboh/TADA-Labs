"""Command-line entry point. Run from projects/FRA-01 with python3 -B -m fra01."""

import argparse
import json
import re
from pathlib import Path
import signal
import sys
import tempfile
from threading import Event

from . import __version__, acquire, codec, cycle, experiment
from .cycle import RUNTIME, safe_directory

STATE = RUNTIME / "cycle"


def emit(data):
    print(json.dumps(data, sort_keys=True), flush=True)


def campaign(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", name):
        raise argparse.ArgumentTypeError("use a short campaign name, e.g. local or demo-v2")
    return name


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("start", help="rebuild and check atlas, learner, example, and all synthetic reports")
    sub.add_parser("status", help="inspect local checkpoint history")
    fringe = sub.add_parser("fringe", help="run reversible addressing, invariance and recovery probes")
    fringe.add_argument("--known", choices=acquire.NAMES, help="run the named pinned corpus arm only")
    fringe.add_argument("--check", action="store_true", help="compare against the versioned evidence")
    fetch = sub.add_parser("fetch", help="download a pinned public corpus (network opt-in)")
    fetch.add_argument("name", choices=acquire.NAMES)
    bench = sub.add_parser("bench", help="evaluate one dataset offline")
    which = bench.add_mutually_exclusive_group(required=True)
    which.add_argument("--split", choices=experiment.SPLITS)
    which.add_argument("--manifest", type=Path)
    which.add_argument("--known", choices=acquire.NAMES, help="use already fetched files")
    bench.add_argument("--repeats", type=int, default=3)
    bench.add_argument("--trace", action="store_true", help="save private per-block trials")
    pack = sub.add_parser("pack", help="compress one local file and verify the round trip")
    unpack = sub.add_parser("unpack", help="decode a standalone packet")
    for item in (pack, unpack):
        item.add_argument("path", type=Path)
    for item in (pack, bench):
        item.add_argument("--bank", choices=("initial", "frozen", "current"), default="frozen")
    train = sub.add_parser("cycle", help="run queued jobs or finite generated probes")
    how = train.add_mutually_exclusive_group()
    how.add_argument("--limit", type=int, default=1, help="maximum jobs in this invocation")
    how.add_argument("--continuous", action="store_true", help="wait for jobs, respecting caps")
    train.add_argument("--generate", action="store_true", help="generate synthetic work if idle")
    train.add_argument("--poll", type=int, default=10, help="seconds between continuous polls")
    for item in (pack, bench, train, sub.choices["status"]):
        item.add_argument("--campaign", default="local", type=campaign,
                          help="separate live and generated history")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    if args.action == "fetch":
        manifest = acquire.fetch(args.name, RUNTIME / "sources" / args.name)
        emit({"manifest": str(manifest)})
        return 0
    state = STATE / getattr(args, "campaign", "local")
    if args.action == "cycle":
        if args.generate and args.campaign.split("-")[0] != "demo":
            raise ValueError("use --campaign demo with --generate to isolate synthetic learning")
        stop = Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        report = cycle.run(state, limit=None if args.continuous else args.limit,
                           generate=args.generate, poll=args.poll, stopped=stop.is_set, wait=stop.wait, notify=emit)
        emit(report)
        return 2 if report["failed"] else 0
    if args.action == "status":
        records, ids, tip = cycle.history(safe_directory(state))
        emit(dict(records=len(records), ids=ids, tip=tip, stopped=(state / "STOP").exists(),
                  failed=[r["job"] for r in records if "error" in r]))
        return 0
    directory = Path(tempfile.mkdtemp(dir=safe_directory(RUNTIME / "runs")))
    emit({"directory": str(directory)})
    if args.action == "fringe":
        from .fringe import execute
        outputs = execute(directory, known=args.known, check=args.check)
        if args.check:
            from library.build import publish_run
            emit({"library": str(publish_run(directory)), "fresh": sorted(outputs)})
        emit({"fringe": outputs})
        return 0
    if args.action == "start":
        ids = experiment.replay(directory)
        emit({"verified": ["atlas", "search", "example", "findings"], "ids": ids})
        for split in experiment.SPLITS:
            emit({split: experiment.evaluate(directory, split, ids, trace=True, check=True)})
        return 0
    if args.action == "unpack":
        emit(experiment.file_trial(args.path, directory, unpack=True))
        return 0
    if args.bank == "current":
        if not state.is_dir():
            raise ValueError("unknown campaign, inspect status and campaign name")
        records, ids, _ = cycle.history(safe_directory(state))
        if not any("search" in row for row in records):
            raise ValueError("campaign has no completed search, use --bank frozen")
    elif args.bank == "initial":
        ids = codec.DEFAULT_IDS
    else:
        ids = cycle.frozen()
    if args.action == "pack":
        emit(experiment.file_trial(args.path, directory, ids=ids))
    else:
        manifest = args.manifest
        expected = None
        if args.known:
            manifest = RUNTIME / "sources" / args.known / "manifest.json"
            expected = (cycle.DATA / "manifests" / (args.known + ".json")).read_bytes()
        name = args.split or args.known or "external"
        totals = experiment.evaluate(
            directory, name, ids, manifest=manifest, repeats=args.repeats, trace=args.trace,
            check=args.bank == "frozen" and not args.manifest, expected_manifest=expected)
        emit({"dataset": name, "ids": ids, "totals": totals})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("FRA-01:", error, file=sys.stderr)
        sys.exit(1)
