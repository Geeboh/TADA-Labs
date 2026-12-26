"""Find repeated file identities, weak gains and expansion cases from reports."""

from collections import defaultdict
import json
from .cycle import PROJECT


def analyse(reports):
    groups = defaultdict(list)
    suites = {}
    for name, report in sorted(reports.items()):
        rows = report["cases"]
        gains = {}
        for case, row in rows.items():
            raw = row["raw"]
            if row["fra01"]["exact"] is not True:
                raise ValueError("unverified file")
            groups[(raw["sha256"], raw["bytes"])].append((name, case))
            gains[case] = raw["bytes"] - row["fra01"]["bytes"]
        if sum(gains.values()) != report["totals"]["raw"] - report["totals"]["fra01"]:
            raise ValueError("case totals disagree")
        largest = min(gains, key=lambda k: (-gains[k], k))
        suites[name] = {
            "net_bytes_saved": sum(gains.values()),
            "saved_over_initial": report["initial_bytes"] - report["totals"]["fra01"],
            "largest_gain_case": largest,
            "without_largest_bytes_saved": sum(gains.values()) - gains[largest],
            "expanded": sorted(k for k, n in gains.items() if n < 0),
            "never_won": [i for i in report["ids"] if not report["trials"][str(i)].get("winner")],
            "per_file_bytes_saved": gains,
        }
    duplicates = [{"sha256": h, "bytes": n, "members": sorted(members)}
                  for (h, n), members in sorted(groups.items()) if len(members) > 1]
    return {"schema": "fra01-findings-v1", "suites": suites, "repeated_identities": duplicates}


def frozen_findings():
    reports = {k: json.loads((PROJECT / "evidence" / (k + ".json")).read_bytes())
               for k in ("discovery", "validation", "test", "canterbury", "calgary")}
    return (json.dumps(analyse(reports), indent=2, sort_keys=True) + "\n").encode()
