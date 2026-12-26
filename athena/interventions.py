"""Invent matched edit experiments. A large cost difference is sensitivity, not a saving."""
from hashlib import sha256
from heapq import nlargest
from random import Random

from . import method_checks, synthesis


def _mask(scores):
    """Rank by descending score, then ascending row-major index."""
    chosen = set(nlargest(len(scores) // 8, range(len(scores)), key=lambda i: (scores[i], -i)))
    return bytes(i in chosen for i in range(len(scores)))


def _flip(raw, mask):
    return bytes(value ^ (bit << 7) for value, bit in zip(raw, mask))


def apply(program, expression, raw, width):
    """Verify ranking, edit count and reversal before costing both full synthetic frames."""
    synthesis.validate(expression)
    if (type(width) is not int or not 1 <= width <= 255 or type(raw) is not bytes
            or not 8 <= len(raw) <= width * 255 or len(raw) % width):
        raise ValueError("need complete rows with at least eight samples")
    count = len(raw) // 8
    contexts = [(i % width, i // width, value) for i, value in enumerate(raw)]
    mask = _mask([synthesis.predict(expression, *point) for point in contexts])
    suffix = bytes(len(raw) - count) + b"\x01" * count
    # A second interpreter and stable sort check both byte arithmetic and tie breaking.
    reference = method_checks._reference(expression)
    expected = sorted(range(len(raw)), key=lambda i: -reference(contexts[i]))[:count]

    def measure(bits, indices):
        edited = _flip(raw, bits)
        restored = bytearray(edited)
        for i in indices:
            restored[i] ^= 128
        if sum(a != b for a, b in zip(raw, edited)) != count or restored != raw:
            raise ValueError("wrong edit count, position or value")
        return method_checks.cost(program, edited, width)

    return dict(count=count, control=measure(suffix, range(len(raw)-count, len(raw))),
                intervention=measure(mask, expected), mask_sha256=sha256(mask).hexdigest(),
                input_sha256=sha256(raw).hexdigest(), width=width)


# Two fixed probe tiles, one spanning byte values and one close to coordinate scale.
_PROBES = (Random("rank/full").randbytes(256), bytes((i*7 + i//16) % 19 for i in range(256)))


def _fingerprint(expression):
    """Compare actual masks and require evidence that each of x, y and value matters."""
    synthesis.validate(expression)
    rank = method_checks._reference(expression)
    masks, influences = [], set()
    for tile in _PROBES:
        points = [(i % 16, i // 16, value) for i, value in enumerate(tile)]
        mask = _mask([rank(p) for p in points])
        masks.append(mask)
        for k in range(3):
            if k not in influences and mask != _mask([rank(p[:k]+(0,)+p[k+1:]) for p in points]):
                influences.add(k)
    return sha256(b"".join(masks)).hexdigest() if len(influences) == 3 else None


def _candidates(rng, parents):
    for _ in range(12):
        x, y, z = rng.sample(synthesis.INPUTS, 3)
        formula = [x, y, rng.choice(synthesis.OPS), z, rng.choice(synthesis.OPS)]
        for _ in range(rng.randrange(4)):
            formula += [rng.choice(synthesis.INPUTS), rng.choice(synthesis.OPS)]
        yield formula, None
    for parent, key in parents:
        for _ in range(2):
            child = parent.copy()
            if len(child) < 11 and rng.randrange(2):
                child += [rng.choice(synthesis.INPUTS), rng.choice(synthesis.OPS)]
            else:
                i = rng.choice([i for i, token in enumerate(child) if token in synthesis.OPS])
                child[i] = rng.choice([token for token in synthesis.OPS if token != child[i]])
            yield child, key


def _fixtures(generation):
    rng = Random(f"edit/training/{generation}")
    for jump in (0, 49):
        phase, dx, dy = rng.randrange(256), rng.randrange(1, 8), rng.randrange(1, 8)
        yield bytes((phase + x*dx + y*dy + jump*(x < y)) % 256
                    for y in range(16) for x in range(16))


def design(program, generation, seen, parents):
    """Select by total absolute frame-size difference. Validate only the winner."""
    synthesis.validate(program)
    if type(generation) is not int or generation < 1:
        raise ValueError("invalid generation")
    seeds = [(p, _fingerprint(p)) for p in parents[:8]]
    excluded = {None, *(key for _, key in seeds)}
    rng = Random(f"edit/search/{generation}")
    training = list(_fixtures(generation))
    best = None
    for expression, parent in _candidates(rng, [(p, key) for p, key in seeds if key]):
        key = _fingerprint(expression)
        if key in seen or key in excluded:
            continue
        excluded.add(key)
        rows = [apply(program, expression, data, 16) for data in training]
        score = sum(abs(r["intervention"] - r["control"]) for r in rows)
        if score and (not best or score > best["score"]):
            best = dict(expression=expression, signature=key, parent=parent, score=score, training=rows)
    if not best:
        return None
    phase = Random(f"edit/validation/{generation}").randrange(256)
    raw = bytes((phase + x*y + 11*(x//3) + y) % 256 for y in range(16) for x in range(16))
    check = apply(program, best["expression"], raw, 16)
    if check != apply(program, best["expression"], raw, 16):
        raise ValueError("inconsistent intervention replay")
    if check["intervention"] == check["control"]:
        return None
    return dict(best, validation=check, reason="Equal edit counts changed frame cost on held-out data.")
