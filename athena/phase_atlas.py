"""Representation studies share the established ATHENA-RESEARCH protocol."""
from hashlib import sha256
from itertools import zip_longest
import json
import resource
import time

from . import atlas_algebra, atlas_bits, atlas_constants, atlas_radix, atlas_composition

MODULES = (atlas_bits, atlas_radix, atlas_constants, atlas_algebra, atlas_composition)
_KERNELS = {key: m for m in MODULES for key in m.TOPICS}
if len(_KERNELS) != sum(len(m.TOPICS) for m in MODULES):
    raise ValueError("Duplicate atlas comparison")
# Alternate the four families. No change to DATA priority or lab pins.
TOPICS = {k: _KERNELS[k].TOPICS[k] for row in zip_longest(*(m.TOPICS for m in MODULES))
          for k in row if k}
CONTRACTS = {key: m.CONTRACTS[key] for key, m in _KERNELS.items()}
PROFILE = "fra-atlas-v1"


def digest(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode()).hexdigest()


def probe(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown atlas comparison")
    wall, cpu = time.perf_counter(), time.process_time()
    sample = _KERNELS[topic].evaluate(topic, arm)
    contract = CONTRACTS[topic]
    work = {k:sample.get(k) for k in ("compute","touched")}
    if TOPICS[topic][2] == "undetected":
        work["undetected"] = sample["undetected"]
    report = dict(protocol="next-phase-1", profile=PROFILE, topic=topic, arm=arm,
                  contract=dict(contract), source=digest([PROFILE, topic, contract, sample["source"]]),
                  output=digest(sample["output"]), checks=sample["checks"] is True,
                  details=sample["details"], work=work)
    report["cost"] = dict(Bs=sample.get("Bs"), Bt=None, Bio=None, E=None, R=None,
                          Tcpu=time.process_time()-cpu, Twall=time.perf_counter()-wall,
                          M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return report


def consistent(topic, arms):
    """Do not relabel evidence or accept differing deterministic observations."""
    for a in arms:
        if (a.get("profile") != PROFILE or a.get("topic") != topic
                or a.get("contract") != CONTRACTS[topic] or not isinstance(a.get("details"),dict)):
            return False
    for first, second in ((arms[0], arms[3]), (arms[1], arms[2])):
        if any(first[k] != second[k] for k in ("details", "work")) or first["cost"]["Bs"] != second["cost"]["Bs"]:
            return False
    return True
