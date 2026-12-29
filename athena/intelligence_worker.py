"""A disposable process for read-only history analysis. Never load lab branch code."""
import json
import os
from pathlib import Path
import resource
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.nice(10)
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    from athena.intelligence import analyze
    started = previous = time.monotonic()
    current = "worker setup"
    stages = {}

    def progress(stage, rows=None):
        global current, previous
        now = time.monotonic()
        if stage != current:
            stages[current] = round((now-previous)*1000, 2)
            current, previous = stage, now
        detail = f" {rows} rows" if rows is not None else ""
        print(f"META stage {stage}{detail} at {round((now-started)*1000)}ms",
              file=sys.stderr, flush=True)

    report = analyze(Path(sys.argv[1]), json.load(sys.stdin), progress=progress)
    progress("report serialization")
    report["analysis_stages_ms"] = stages
    report["cpuMs"] = round(time.process_time()*1000, 1)
    print(json.dumps(report, allow_nan=False, separators=(",",":")))
