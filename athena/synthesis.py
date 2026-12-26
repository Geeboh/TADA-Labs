"""Evolve byte predictors with a bounded, data-only postfix grammar.

A behavioural match on the fixed probe bank rules out a proposal. A difference
is a witness of novelty relative to that bank, not a claim of invention priority.
"""
from hashlib import sha256
from itertools import product
from random import Random
from zlib import compress

INPUTS = ("L", "U", "D")
OPS = ("add", "sub", "avg", "min", "max")
LIMIT = 23


def validate(program):
    if type(program) is not list or not 1 <= len(program) <= LIMIT:
        raise ValueError("invalid predictor length")
    size = 0
    for token in program:
        if type(token) is not str:
            raise ValueError("invalid predictor token")
        if token in INPUTS:
            size += 1
        elif token in OPS and size >= 2:
            size -= 1
        else:
            raise ValueError("unknown operator or missing operand")
    if size != 1:
        raise ValueError("unused predictor operands")


def _run(program, left, up, diag):
    stack = []
    for op in program:
        if op == "L":
            stack.append(left)
        elif op == "U":
            stack.append(up)
        elif op == "D":
            stack.append(diag)
        else:
            b, a = stack.pop(), stack.pop()
            value = (a + b if op == "add" else a - b if op == "sub" else
                     (a + b) // 2 if op == "avg" else min(a, b) if op == "min" else max(a, b))
            stack.append(value & 255)
    return stack[0]


def predict(program, left, up, diag):
    validate(program)
    if any(type(x) is not int or not 0 <= x <= 255 for x in (left, up, diag)):
        raise ValueError("expected byte neighbours")
    return _run(program, left, up, diag)


def _transform(program, data, width, inverse):
    validate(program)
    if type(width) is not int or width <= 0 or type(data) is not bytes or not data or len(data) % width:
        raise ValueError("expected complete byte rows")
    out = bytearray()
    source = out if inverse else data
    for i, value in enumerate(data):
        left = source[i-1] if i % width else 0
        up = source[i-width] if i >= width else 0
        diag = source[i-width-1] if i >= width and i % width else 0
        guess = _run(program, left, up, diag)
        out.append((value + guess if inverse else value - guess) & 255)
    return bytes(out)


def encode(program, raw, width):
    return _transform(program, raw, width, False)


def decode(program, residual, width):
    return _transform(program, residual, width, True)


def _probes():
    yield from product((0, 1, 127, 128, 255), repeat=3)
    for i in range(64):
        yield tuple(sha256(bytes([i])).digest()[:3])


PROBES = tuple(_probes())


def signature(program):
    validate(program)
    return sha256(bytes(_run(program, *xyz) for xyz in PROBES)).hexdigest()


def _baselines():
    # Rule out every one-operator expression, including aliases of L, U, D,
    # zero and mean prediction, as well as several familiar image predictors.
    for a, b, op in product(INPUTS, INPUTS, OPS):
        yield signature([a, b, op])
    for fn in (
        lambda l, u, d: (l + u - d) & 255,
        lambda l, u, d: sorted((l, u, l + u - d))[1],  # median edge detector
        lambda l, u, d: min((l, u, d), key=lambda x: abs(l + u - d - x)),  # Paeth
        lambda l, u, d: (l * 2 & 255) | (l >> 7),
    ):
        yield sha256(bytes(fn(*xyz) for xyz in PROBES)).hexdigest()


BASELINES = frozenset(_baselines())


def _training(generation):
    rng = Random(f"training-{generation}")
    for label, jump in (("ramp", 0), ("edge", 73)):
        dx, dy = rng.randint(1, 8), rng.randint(1, 8)
        block = bytes((x*dx + y*dy + jump*(x > y) + rng.randrange(3)) & 255
                      for y in range(12) for x in range(12))
        yield block, dict(label=label, width=12, input_sha256=sha256(block).hexdigest(),
                          raw_zlib=len(compress(block, 6)))


def _fresh(rng, operators):
    if operators == 0:
        return [rng.choice(INPUTS)]
    left = rng.randrange(operators)
    return _fresh(rng, left) + _fresh(rng, operators-1-left) + [rng.choice(OPS)]


def _simplify(program):
    """Remove repeated identical operands before charging description length."""
    stack = []
    for op in program:
        if op in INPUTS:
            stack.append([op])
        else:
            b, a = stack.pop(), stack.pop()
            stack.append(a if a == b and op in ("avg", "min", "max") else a + b + [op])
    return stack[0]


def _mutate(rng, program):
    i = rng.randrange(len(program))
    if program[i] in OPS:
        new = [rng.choice(OPS)]
    else:
        # Grow a leaf into a subtree, keeping the complete expression bounded.
        new = _fresh(rng, rng.randint(0, min(3, (LIMIT-len(program))//2)))
    return program[:i] + new + program[i+1:]


def invent(generation, seen, parents):
    """Screen fresh trees and inherited mutations, then refine the best four.

    Minimise the total residual zlib bytes plus one length byte and one byte
    per token on each training tile. Both sides omit common frame fields.
    """
    if type(generation) is not int or generation < 1:
        raise ValueError("invalid generation")
    rng = Random(f"search-{generation}")
    training = list(_training(generation))
    seeds = [(p, signature(p)) for p in parents[:8]]
    excluded = BASELINES.union(sig for _, sig in seeds)
    pool = {}

    def rank(candidate):
        return candidate["score"], len(candidate["program"]), candidate["program"]

    def screen(program, parent=None):
        program = _simplify(program)
        key = signature(program)
        if key in excluded or key in seen:
            return
        rows = []
        for block, info in training:
            residual = encode(program, block, info["width"])
            rows.append(dict(info, predicted=len(compress(residual, 6)) + len(program) + 1))
        trial = dict(program=program, signature=key, parent=parent, training=rows,
                     score=sum(row["predicted"] for row in rows))
        if key not in pool or rank(trial) < rank(pool[key]):
            pool[key] = trial

    for _ in range(48):
        screen(_fresh(rng, rng.randint(2, 6)))
    if seeds:
        for _ in range(32):
            program, parent = rng.choice(seeds)
            screen(_mutate(rng, program), parent)
    for item in sorted(pool.values(), key=rank)[:4]:
        for _ in range(8):
            screen(_mutate(rng, item["program"]), item["parent"])
    return sorted(pool.values(), key=rank)[:4]
