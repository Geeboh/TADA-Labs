"""Search on development measurements only, in the extraction lab worktree."""
import json
import os
from pathlib import Path
import resource
import sys

if __name__ == "__main__":
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from athena import extraction, extractors, research

    job = json.load(sys.stdin)
    if job["engine"] != extraction.engine():
        raise ValueError("relationship engine changed")
    print(research.dump(extractors.invent(job["generation"], job["training"],
                                         job["parents"], set(job["seen"]))))
