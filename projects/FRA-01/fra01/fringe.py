"""Offline FRA-01 research runner. Freeze results separately from clocks and raw data."""
from contextlib import ExitStack
from pathlib import Path
import json
import platform
import resource
import time

from . import corpus, halfbyte, integer, invariants, purpose, recovery, terrain
from .cycle import PROJECT, DATA, RUNTIME, canonical, digest, publish

REFERENCE = DATA / "fringe-v1.json"
MODULES = {"halfbyte": halfbyte, "integer": integer, "invariants": invariants,
           "recovery": recovery, "terrain": terrain}


def snapshot():
    sources = [*sorted((PROJECT/"fra01").glob("*.py")), DATA/"search.json",
               PROJECT.parent/"LAB-001"/"terrain_query.py", REFERENCE,
               *sorted((DATA/"manifests").glob("*.json"))]
    return {str(p.relative_to(PROJECT.parent)): {"bytes": len(raw), "sha256": pin}
            for p in sources for raw, _, pin in [corpus._read(p, 1 << 20)]}


def execute(directory: Path, *, known=None, check=False):
    """Private raw reports and a portable, reproducible checksum ledger."""
    if known not in (None, "calgary", "canterbury"):
        raise ValueError("unknown corpus")
    timings, outputs = {}, {}
    before = snapshot()

    def measure(label, operation):
        wall, cpu = time.perf_counter_ns(), time.process_time_ns()
        result = operation()
        payload = canonical(result)
        timings[label] = {"wall_ns": time.perf_counter_ns()-wall, "cpu_ns": time.process_time_ns()-cpu,
                          "process_peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
        outputs[label] = {"sha256": digest(payload), "bytes": len(payload)}
        publish(directory/(label+".json"), payload)
        return result

    try:
        with ExitStack() as stack:
            if known:
                sink = stack.enter_context((directory/"audit.jsonl").open("xb"))
                cases = stack.enter_context(corpus.external(
                    RUNTIME/"sources"/known/"manifest.json",
                    audit=lambda row: sink.write(canonical(row)),
                    expected_manifest=(DATA/"manifests"/(known+".json")).read_bytes()))
            else:
                cases = {f"{part}_{name}": data for part in ("discovery", "validation", "test")
                         for name, data in corpus.samples(part).items()}
            half = measure("halfbyte", halfbyte.run)
            decoder = bytes.fromhex(half["layouts"]["optimised"]["decode_hex"])
            if not known:
                for label, module in MODULES.items():
                    if label != "halfbyte":
                        measure(label, module.run)
            measure("purpose-"+(known or "synthetic"), lambda: purpose.evaluate(cases, decoder))
    finally:
        after = snapshot()
        publish(directory/"audit.json", canonical({"before": before, "after": after}))
        if before != after:
            raise ValueError("changed experiment source, reject this run")
    if check:
        expected = json.loads(REFERENCE.read_bytes())
        if expected.get("schema") != "fra01.fringe-ledger/1":
            raise ValueError("unexpected ledger schema")
        entries = expected["runs"][known or "synthetic"]
        if outputs != entries:
            raise ValueError("fringe replay mismatch, inspect private results")
    timing = dict(schema="fra01.fringe-timing/1", python=platform.python_version(),
                  system=platform.system(), machine=platform.machine(), timings=timings,
                  physical_io_bytes=None, energy_joules=None, hardware_cycles=None,
                  scope="one run including JSON serialisation, excluding result writes")
    publish(directory/"cost.json", canonical(timing))
    publish(directory/"complete.json", canonical(outputs))
    return outputs
