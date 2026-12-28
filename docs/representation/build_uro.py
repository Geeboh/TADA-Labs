"""Rebuild URO edition one, preserving the original FRA-01 edition."""
import argparse
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

import build
from uro_notes import NOTES

FOLDER = Path(__file__).resolve().parent / "uro"
EVIDENCE = "4a929f567c85d06167d43a9667f892aa05e3eb55b554b907be88b8f94a632ab5"
UNITS = dict(Bs="bytes", touched="logical byte visits", compute="reductions", unrecovered="failed recoveries")
# A trial without a failure has two zero bars.
SCRIPT = build.SCRIPT.replace("Math.max(o.a,o.b)", "Math.max(1,o.a,o.b)")


def components(key, report):
    if key in ("URO-01","URO-03","URO-04","URO-05"):
        return report["bytes"]
    if key == "URO-13":
        return report["failed"]
    if key == "URO-20":
        faults = ("copy0","copy1","delta","xor","reader")
        return {"+".join(loss):int(list(loss) in report["failed"])
                for size in (1,2) for loss in combinations(faults,size)}
    if key == "URO-95":
        return report["reductions"]
    if key == "URO-134":
        return {name:sum(info.values()) for name,info in report.items()}
    return {name:info.get("bytes",info.get("stored_bytes")) for name,info in report.items()}


def cases(key, row):
    unit = UNITS[row["metric"]]
    a,b,b2,a2 = row["values"]
    left,right = (components(key,row[k]) for k in ("control","candidate"))
    if (left.keys()!=right.keys() or a!=a2 or b!=b2 or (b<a)!=row["lower"]
            or (sum(left.values()),sum(right.values()))!=(a,b)):
        raise ValueError("Failed component or repeat verification for "+key)
    choices = [("Primary comparison",a,b,unit,"Recorded · "+row["contract"]["domain"])]
    for name in sorted(left,key=int if key=="URO-13" else str):
        caption = "One synthetic case. "+row["contract"]["semantics"]
        if key == "URO-13":
            caption = f"Burst length {name} bytes, {33-int(name)} possible starts. One erasure per parity group can be repaired."
        elif key == "URO-20":
            caption = "Lost "+name+". Zero means the object was recovered. One means no working copy and decoder remained."
        elif key == "URO-82":
            caption = {"middle":"31 to 225", "sparse":"0 to 30", "dense":"226 to 256"}[name]+" set bits. One mask at every weight."
        elif key in ("URO-101","URO-116"):
            path = row["candidate"][name]["tried_bytes"]
            caption = "Candidate sizes in bytes from depth zero through four, in order. "+", ".join(map(str,path))+"."
        choices.append((name,left[name],right[name],unit,"Recorded · "+caption))
    return choices


def check_register():
    path = FOLDER.parents[1]/"URO-REGISTER.md"
    rows = [[part.strip() for part in line[1:-1].split("|")] for line in path.read_text().splitlines()
            if line.startswith("| URO-")]
    if (len(rows)!=140 or any(len(r)!=5 or not all(r) or r[0]!=f"URO-{i:02}"
            or r[2] not in ("Pilot","Related","Open") for i,r in enumerate(rows,1))):
        raise ValueError("URO register missing, duplicated or out of order")
    if {r[0] for r in rows if r[2]=="Pilot"} != set(NOTES):
        raise ValueError("Unmatched URO pilots")
    return rows


def joint_choices(rows):
    # Compare the same six pairs, keeping the result separate from measured A/B arms.
    keys = ("URO-121","URO-123","URO-124")
    if any(rows[k]["control"] != rows[keys[0]]["control"] for k in keys):
        raise ValueError("Channel controls differ")
    by_method = [components(k, rows[k]["candidate"]) for k in keys]
    fixed = min(sum(r.values()) for r in by_method)
    mixed = sum(min(r[name] for r in by_method) for name in by_method[0])
    return [("Shared selector",fixed,mixed,"bytes",
             "Calculated from URO-121, 123 and 124. Compare the best fixed method with the cheapest frame for each pair using its existing mode byte."),
            ("Extra selector",fixed,mixed+len(by_method[0]),"bytes",
             "Hypothetical. One additional selector byte per pair reverses the result. Excludes the cost of searching for the best frame.")]


def edition(raw):
    if sha256(raw).hexdigest()!=EVIDENCE:
        raise ValueError("URO evidence changed. Review a new edition separately.")
    evidence = json.loads(raw)
    if set(evidence["studies"])!=set(NOTES) or evidence["profile"]!="uro-v1":
        raise ValueError("Unexpected URO study identities")
    root = FOLDER.parents[2]
    # The historical edition and all rendered bytes remain immutable. A
    # separate exact-source engine manifest covers the AMG dispatch extension
    # only after replaying the original comparison rows.
    import sys
    sys.path.insert(0,str(root))
    from athena.atlas_replay import qualified_software
    qualified_software(root,raw)
    rows = check_register()
    files,records = {},[]
    def choices(topic,row):
        options = cases(topic,row)
        if topic=="URO-121":
            options.extend(joint_choices(evidence["studies"]))
        return options

    for key in NOTES:
        record,html = build.entry(key,evidence["studies"][key],evidence,notes=NOTES,
                                  cases_for=choices,groups={"URO":"Representation and recovery"},
                                  evidence_id=EVIDENCE,builder="build_uro.py",script=SCRIPT)
        records.append(record)
        files[record["file"]] = html
    files["index.html"] = build.index(records,title="When is a relationship cheaper to store?",
        edition="URO · Offline edition 01",example="Try phase, URO-121 or recovery",
        intro="Try changing the shape, the prediction rule or the failure. Look for cases where the result reverses.")
    catalogue = dict(project="FRA-01",parent="LAB-F01",version=1,profile=evidence["profile"],
                     order="ABBA",scope=evidence["scope"],evidence_sha256=EVIDENCE,studies=records,
                     directions=[dict(zip(("id","title","stage","references","challenge"),r)) for r in rows])
    files["register.json"] = json.dumps(catalogue,ensure_ascii=False,sort_keys=True,indent=2)+"\n"
    return {name:text.encode("utf-8") for name,text in files.items()}


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    build.render(FOLDER,edition,parser.parse_args().check)
