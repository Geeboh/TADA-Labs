"""Small portable metamorphic sweeps. Supply pure operations on immutable fixtures.

No dynamic import of untrusted adapters, evaluation of input code or file mutation.
Results show tested invariance only. Retain negative controls and witnesses.
"""
from hashlib import sha256
import json


def _observation(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _id(value):
    return sha256(_observation(value)).hexdigest()


def sweep(*, source, target, inputs, operations, changes, expected=None, budget=1000000):
    """Cross every operation with every mutation on every labelled input.

    expected maps (operation, change) to 'same' or 'sensitive'. A sensitivity
    control must change at least one answer. Missing expectations are exploratory.
    Use typed JSON observations (hex-encode raw bytes or floats as needed).
    """
    if not all((source, target, inputs, operations, changes)):
        raise ValueError("missing experiment dimension")
    if len(inputs) * len(operations) * (1 + len(changes)) > budget:
        raise ValueError("observation budget exceeded")
    expected = {} if expected is None else expected
    slots = {}
    for q in sorted(operations):
        for t in sorted(changes):
            slots[q, t] = dict(operation=q, change=t, equal=0, different=0,
                               expectation=expected.get((q, t), "explore"))
    if set(expected) - slots.keys() or set(expected.values()) - {"same", "sensitive"}:
        raise ValueError("unknown operation, change or expectation")
    for label, x in sorted(inputs.items()):
        original = _id(x)
        before = {q: _observation(op(x)) for q, op in operations.items()}
        for t, transform in sorted(changes.items()):
            y = transform(x)
            changed_id = _id(y)
            for q, op in operations.items():
                after = _observation(op(y))
                row = slots[q, t]
                field = "equal" if before[q] == after else "different"
                row[field] += 1
                if field == "different" and "witness" not in row:
                    row["witness"] = dict(case=label, input_sha256=original, changed_sha256=changed_id,
                                          before=sha256(before[q]).hexdigest(),
                                          after=sha256(after).hexdigest())
            if _id(x) != original or _id(y) != changed_id:
                raise ValueError("adapter mutated its input")
    for row in slots.values():
        row["violation"] = bool((row["expectation"] == "same" and row["different"]) or
                                (row["expectation"] == "sensitive" and not row["different"]))
    return dict(source=source, target=target, inputs=len(inputs), input_set_sha256=_id(inputs),
                checks=len(inputs)*len(slots), rows=list(slots.values()),
                violations=sum(r["violation"] for r in slots.values()))


def run():
    from . import atlas, codec, decoder
    import importlib.util
    from pathlib import Path
    from struct import pack

    # Use the actual Labs query with a tiny generated fixture. Never load parent datasets.
    path = Path(__file__).resolve().parents[2] / "LAB-001" / "terrain_query.py"
    spec = importlib.util.spec_from_file_location("lab001_terrain", path)
    terrain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(terrain)
    geometry = [{"outer": ((0, 0), (2, 0), (2, 2), (0, 2)), "holes": []}]

    def count(values):
        return terrain.scalar_query(pack("<4f", *values), 2, 2, bytes([255, 0, 255, 255]),
                                    geometry, 0)["count"]

    mask = sweep(source="LAB-001.scalar_query", target="LAB-002 / TADA",
                 inputs={str(i): (i, -10, 1, -1) for i in range(-3, 4)},
                 changes={"hidden": lambda x: (x[0], 1000000, *x[2:]),
                          "visible": lambda x: (*x[:3], 10)},
                 operations={"count": count, "full_words": list},
                 expected={("count", "hidden"): "same", ("count", "visible"): "sensitive",
                           ("full_words", "hidden"): "sensitive"})

    # All 241 atlas programs receive all 256 values under every canonical transform.
    # Count equality directly. Derive additional invariants mechanically from the tables.
    domain = bytes(range(256))
    tables = atlas.tables()
    observations = {"value": domain, "popcount": bytes(map(int.bit_count, domain)),
                    "msb": bytes(i >> 7 for i in domain), "parity": bytes(i & 1 for i in domain)}
    stable = {q: [] for q in observations}
    rows = []
    for i, table in enumerate(tables):
        if table != decoder._translation(i):
            raise ValueError("decoder map disagreement")
        stable_under = {}
        for q, obs in observations.items():
            baseline = table.translate(obs)
            ids = [j for j in atlas.canonical_ids() if tables[j].translate(baseline) == baseline]
            stable_under[q] = ids
            if table.translate(obs) == obs:
                stable[q].append(i)
        rows.append(dict(program=i, preserved_by=stable_under))
    # Trace/no-trace and canonicalisation on real encoder paths.
    first = {table: tables.index(table) for table in tables}

    def packet(pair):
        program, traced = pair
        result = codec.encode(bytes([3])*15, ids=(program,), trace=(lambda row: None) if traced else None)
        return result

    aliases = sweep(source="FRA-01.programs", target="PRISM / VIGIL / SISYPHUS",
                    inputs={str(i): (i, False) for i in range(len(tables))},
                    operations={"payload": lambda p: codec.decode(packet(p)).hex(),
                                "wire": lambda p: packet(p).hex()},
                    changes={"canonicalise": lambda p: (first[tables[p[0]]], p[1]),
                             "trace": lambda p: (p[0], True)},
                    expected={("wire", "trace"): "same", ("payload", "trace"): "same",
                              ("payload", "canonicalise"): "same",
                              ("wire", "canonicalise"): "sensitive"})
    if aliases["violations"] or mask["violations"]:
        raise ValueError("failed metamorphic control")
    return dict(schema="fra01.invariance/1", mask=mask, aliases=aliases,
                domain_size=256, program_count=len(tables), changes=len(atlas.canonical_ids()),
                observation_comparisons=len(tables)*len(atlas.canonical_ids())*len(observations),
                stable_ids=stable, by_program=rows)


def campaign_probes(ids):
    """Record bounded observations for each bank, without feeding them to selection."""
    from . import atlas, codec

    def encode(x, bank):
        return codec.encode(bytes.fromhex(x), ids=bank)

    data = {str(i): bytes(range(256)).translate(atlas.tables()[i]).hex() for i in ids}
    result = sweep(
        source="FRA-01.cycle", target="LAB-F01",
        inputs={name: (value, ids) for name, value in data.items()},
        operations={"wire": lambda p: encode(*p).hex(),
                    "source": lambda p: codec.decode(encode(*p)).hex(),
                    "size": lambda p: len(encode(*p))},
        changes={"reverse_bank": lambda p: (p[0], tuple(reversed(p[1]))),
                 "reverse_source": lambda p: (bytes.fromhex(p[0])[::-1].hex(), p[1])},
        expected={("wire", "reverse_bank"): "same", ("source", "reverse_bank"): "same",
                  ("size", "reverse_bank"): "same", ("source", "reverse_source"): "sensitive"})
    if result["violations"]:
        raise RuntimeError("cycle metamorphic control failed")
    return result
