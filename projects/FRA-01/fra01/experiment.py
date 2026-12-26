"""Portable evidence, private block telemetry and deterministic replay checks."""

from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import time

from . import analysis, atlas, benchmark, codec, corpus, cycle, learn
from .cycle import DATA, PROJECT, canonical, digest, publish

SPLITS = ("discovery", "validation", "test")


def replay(directory):
    """Generate the atlas, run a blind-to-test search, then freeze for evaluation."""
    for name, build in (("atlas", atlas.serialize), ("search", None)):
        wall, cpu = time.perf_counter_ns(), time.process_time_ns()
        if build:
            payload = build()
        else:
            with (directory / "discovery-trials.jsonl").open("xb") as trace:
                selection = learn.first(trace=lambda row: trace.write(canonical(row)))
            payload = canonical(selection)
        meta = dict(wall_ns=time.perf_counter_ns() - wall, cpu_ns=time.process_time_ns() - cpu,
                    bytes=len(payload), sha256=digest(payload))
        filename = name + ".json"
        publish(directory / filename, payload)
        if payload != (DATA / filename).read_bytes():
            raise ValueError(f"{name} differs from the frozen experiment")
        publish(directory / (name + "-cost.json"), canonical(meta))
    # Derive the cross-corpus findings only after selection has been frozen.
    findings = analysis.frozen_findings()
    if findings != (DATA / "findings.json").read_bytes():
        raise ValueError("published findings do not match the frozen measurements")
    publish(directory / "findings.json", findings)
    ids = learn.verify_bank(selection["ids"])
    src = corpus.samples("validation")["orbit-v-with-errors"]
    packet = codec.encode(src, ids=ids)
    if codec.decode(packet) != src:
        raise ValueError("example mismatch")
    publish(directory / "example.bin", src)
    publish(directory / "example.fra", packet)
    return ids


class Summary:
    """Measure decisions and missed opportunities without retaining source bytes."""

    def __init__(self, sink):
        self.sink = sink
        self.by_id = {}
        self.edges = Counter()
        self.previous = None

    def __call__(self, event):
        if self.sink is not None:
            self.sink.write(canonical(event))
        winner = "raw" if event["id"] is None else str(event["id"])
        if event["block"]:
            self.edges[f"{self.previous}>{winner}"] += 1
        self.previous = winner
        for trial in event["trials"]:
            row = self.by_id.setdefault(str(trial["id"]), Counter())
            row[trial["decision"]] += 1
            row["near_1_to_8_bytes"] += int(0 < trial["delta_bytes"] <= 8)
            row["errors"] += trial["errors"]
            row["transitions"] += event["input_bytes"] - 1
            row["excess_bytes"] += trial["delta_bytes"]
            row["width_" + str(trial["width"])] += 1


def measure(cases, ids, repeats, sink=None):
    summary = Summary(sink)
    report = benchmark.run(cases, ids, repeats=repeats, trace=summary)
    report.update(initial_ids=list(codec.DEFAULT_IDS), initial_bytes=0,
                  trials=summary.by_id, adjacent_winners=summary.edges)
    for key, source in cases.items():
        packet = codec.encode(source)
        if codec.decode(packet) != source:
            raise ValueError("initial policy round trip failed")
        report["cases"][key]["fra01_initial_bytes"] = len(packet)
        report["initial_bytes"] += len(packet)
    return report


def compare(report, reference):
    """Check lossless results and full packet identities independently of clocks."""
    if report["ids"] != reference["ids"] or set(report["cases"]) != set(reference["cases"]):
        raise ValueError("case set or predictor mismatch")
    for key, item in report["cases"].items():
        expected = reference["cases"][key]
        if (item["raw"] != expected["raw"]
                or item["fra01_initial_bytes"] != expected["fra01_initial_bytes"]
                or any(item["fra01"][k] != expected["fra01"][k] for k in
                       ("sha256", "bytes", "exact", "modes", "byte_components", "winner_ids"))):
            raise ValueError("packet replay mismatch for " + key)
    for key in ("trials", "adjacent_winners", "initial_bytes"):
        if report[key] != reference[key]:
            raise ValueError("summary mismatch for " + key)


def evaluate(directory, name, ids, *, manifest=None, repeats=3, trace=False, check=False, expected_manifest=None):
    # Only write a final report after the post-read integrity checks pass.
    with ExitStack() as stack:
        sink = stack.enter_context((directory / f"{name}.jsonl").open("xb")) if trace else None
        if manifest is None:
            cases = corpus.samples(name)
        else:
            audit = stack.enter_context((directory / f"{name}-audit.jsonl").open("xb"))
            cases = stack.enter_context(corpus.external(
                manifest, audit=lambda event: audit.write(canonical(event)),
                expected_manifest=expected_manifest))
        report = measure(cases, ids, repeats, sink)
    if check:
        compare(report, json.loads((PROJECT / "evidence" / f"{name}.json").read_bytes()))
    publish(directory / f"{name}.json", canonical(report))
    return report["totals"]


def file_trial(source, directory, *, unpack=False, ids=None):
    """Verify a lab-owned file and always write to a new private run directory."""
    path = Path(source).absolute()
    # This file CLI accepts default-block packets up to the maximum source
    # size. Unusually small custom blocks can need a larger byte container.
    cap = codec.MAX_OUTPUT + (codec.MAX_OUTPUT // 1024) * codec.RECORD_SIZE + codec.HEADER_SIZE
    limit = cap if unpack else codec.MAX_OUTPUT
    data, before, pin = corpus._read(path, limit)
    try:
        if unpack:
            result = codec.decode(data)
        else:
            result = codec.encode(data, ids=ids)
            if codec.decode(result) != data:
                raise ValueError("file round trip failed")
    finally:
        _, after, second = corpus._read(path, limit)
        info = {"path": str(path), "source_bytes": len(data), "sha256": pin,
                "after_sha256": second, "unchanged": before == after and pin == second}
        publish(directory / "input.json", canonical(info))
        if not info["unchanged"]:
            raise ValueError("source changed")
    output = directory / ("restored.bin" if unpack else "packet.fra")
    publish(output, result)
    return dict(path=str(output), bytes=len(result), sha256=digest(result))
