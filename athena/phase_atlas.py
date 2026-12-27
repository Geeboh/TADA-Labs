"""Representation studies share the established ATHENA-RESEARCH protocol."""
from hashlib import sha256
from itertools import zip_longest
import json
import resource
import time

from . import atlas_algebra, atlas_bits, atlas_constants, atlas_radix, atlas_composition
from . import uro_media, uro_geometry, uro_operations

ORIGINAL = (atlas_bits, atlas_radix, atlas_constants, atlas_algebra, atlas_composition)
URO = (uro_media, uro_geometry, uro_operations)
MODULES = ORIGINAL + URO
_KERNELS = {key: m for m in MODULES for key in m.TOPICS}
if len(_KERNELS) != sum(len(m.TOPICS) for m in MODULES):
    raise ValueError("Duplicate atlas comparison")


# Weave the new pilots through the existing atlas, retaining its internal order.
def _alternate(*groups):
    return [key for row in zip_longest(*groups) for key in row if key]


ORIGINAL_IDS = _alternate(*(m.TOPICS for m in ORIGINAL))
URO_IDS = _alternate(*(m.TOPICS for m in URO))
TOPICS = {key: _KERNELS[key].TOPICS[key] for key in _alternate(ORIGINAL_IDS, URO_IDS)}
CONTRACTS = {key: m.CONTRACTS[key] for key, m in _KERNELS.items()}
PROFILE = "fra-atlas-v1"
URO_PROFILE = "uro-v1"


def profile(topic):
    return URO_PROFILE if topic in URO_IDS else PROFILE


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
    metric = TOPICS[topic][2]
    if metric in ("undetected", "unrecovered"):
        work[metric] = sample[metric]
    report = dict(protocol="next-phase-1", profile=profile(topic), topic=topic, arm=arm,
                  contract=dict(contract), source=digest([profile(topic), topic, contract, sample["source"]]),
                  output=digest(sample["output"]), checks=sample["checks"] is True,
                  details=sample["details"], work=work)
    report["cost"] = dict(Bs=sample.get("Bs"), Bt=None, Bio=None, E=None, R=None,
                          Tcpu=time.process_time()-cpu, Twall=time.perf_counter()-wall,
                          M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return report


def consistent(topic, arms):
    """Do not relabel evidence or accept differing deterministic observations."""
    for a in arms:
        if (a.get("profile") != profile(topic) or a.get("topic") != topic
                or a.get("contract") != CONTRACTS[topic] or not isinstance(a.get("details"),dict)):
            return False
        if TOPICS[topic][2] == "unrecovered":
            details = a["details"]
            count = a["work"]["unrecovered"]
            if (type(count) is not int or not 0 <= count <= details["trials"]
                    or a["cost"]["Bs"] != details["coded_bytes"]):
                return False
            if topic == "URO-13":
                if (details["trials"] != 275 or details["coded_bytes"] != 32
                        or count != sum(details["failed"].values())):
                    return False
            elif (details["trials"] != 15 or details["coded_bytes"] != 272
                    or count != len(details["failed"])):
                return False
    for first, second in ((arms[0], arms[3]), (arms[1], arms[2])):
        if any(first[k] != second[k] for k in ("details", "work")) or first["cost"]["Bs"] != second["cost"]["Bs"]:
            return False
    return True
