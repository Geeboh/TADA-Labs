"""Deterministic, evidence-driven predictor selection. No model or code generation."""

from hashlib import sha256
from . import atlas, codec, corpus

MAX_BANK = 16
MAX_ATTEMPTS = 8
MAX_INPUT = 256 * 1024
MAX_CASES = 32


def fingerprint(cases):
    return {k: {"bytes": len(v), "sha256": sha256(v).hexdigest()}
            for k, v in sorted(cases.items())}


def verify_bank(ids):
    if (not isinstance(ids, (tuple, list)) or not 1 <= len(ids) <= MAX_BANK
            or any(type(i) is not int or i not in atlas.canonical_ids() for i in ids)
            or len(set(ids)) != len(ids) or tuple(sorted(ids)) != tuple(ids)):
        raise ValueError("invalid predictor bank")
    return tuple(ids)


def _measure(cases, ids, observe=None):
    sizes = {}
    for name, source in sorted(cases.items()):
        sink = None if observe is None else lambda event: observe(name, event)
        packet = codec.encode(source, ids=ids, trace=sink)
        if codec.decode(packet) != source:
            raise ValueError(f"round trip failed for {name}")
        sizes[name] = len(packet)
    return sizes


def _validate(d, v):
    for split in (d, v):
        if (not 1 <= len(split) <= MAX_CASES or sum(map(len, split.values())) > MAX_INPUT
                or any(not x or type(x) is not bytes for x in split.values())):
            raise ValueError("expected 1..32 nonempty inputs and <=256 KiB per development split")
    if set(d.values()) & set(v.values()):
        raise ValueError("identical content across discovery and validation")


def fit(discovery, validation, ids=codec.DEFAULT_IDS, *, trace=None):
    """Scan full maps once. Rank marginal block gains on discovery, then replay.

    All predictors use the same length ID in the fixed FRA1 decoder. Expanding
    the bank affects encoder effort only. Framing cancels for the ranking.
    """
    _validate(discovery, validation)
    ids = verify_bank(ids)
    pool = atlas.canonical_ids()
    blocks = []

    def observe(name, event):
        sizes = {t["id"]: t["payload_bytes"] for t in event["trials"]}
        blocks.append((event["input_bytes"], sizes))
        if trace is not None:
            trace({"case": name, **event})

    exhaustive = _measure(discovery, pool, observe)
    inputs = {"discovery": discovery, "validation": validation}

    def measure(bank):
        return {key: _measure(cases, bank) for key, cases in inputs.items()}

    best = measure(ids)
    result = {
        "schema": "fra01-search-v1", "initial_ids": list(ids),
        "inputs": {k: fingerprint(v) for k, v in inputs.items()},
        "initial_bytes": best, "discovery_all_maps_bytes": exhaustive,
        "attempts": [], "rankings": [], "maps_tested": len(pool), "blocks": len(blocks),
    }
    rejected = set()
    stop = "attempt_limit"
    for _ in range(MAX_ATTEMPTS):
        if len(ids) >= MAX_BANK:
            stop = "bank_limit"
            break
        gains = {i: 0 for i in pool if i not in ids and i not in rejected}
        for raw, sizes in blocks:
            previous = min(raw, *(sizes[i] for i in ids))
            for i in gains:
                gains[i] += max(0, previous - sizes[i])
        ranked = sorted(gains, key=lambda i: (-gains[i], i))
        result["rankings"].append([[i, gains[i]] for i in ranked])
        if not ranked or gains[ranked[0]] == 0:
            stop = "no_further_discovery_gain"
            break
        code = ranked[0]
        trial = tuple(sorted((*ids, code)))
        new = measure(trial)
        delta = {k: sum(best[k].values()) - sum(new[k].values()) for k in inputs}
        if delta["discovery"] != gains[code] or any(
            new[k][name] > old for k in inputs for name, old in best[k].items()
        ):
            raise ValueError("counterfactual size or monotonicity check failed")
        accepted = delta["validation"] > 0
        result["attempts"].append({
            "id": code, "ops": list(atlas.programs()[code]), "saved_bytes": delta,
            "bytes": new, "decision": "accept" if accepted else "reject_no_validation_gain",
        })
        if accepted:
            ids, best = trial, new
        else:
            rejected.add(code)
    result.update(ids=list(ids), final_bytes=best, stop=stop)
    return result


def first(trace=None):
    return fit(corpus.samples("discovery"), corpus.samples("validation"), trace=trace)
