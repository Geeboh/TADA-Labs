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
    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    from athena.intelligence import analyze
    report = analyze(Path(sys.argv[1]), json.load(sys.stdin))
    report["cpuMs"] = round(time.process_time()*1000, 1)
    print(json.dumps(report, allow_nan=False, separators=(",",":")))
