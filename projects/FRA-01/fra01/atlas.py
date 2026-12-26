"""FRA-01 finite byte grammar and reproducible representation census."""

from collections import Counter, deque
from functools import cache, reduce
from hashlib import sha256
from itertools import product
import json
from math import lcm
from operator import and_

SCHEMA = "fra01.atlas/1"
NAMES = (
    "identity", "inc", "dec", "complement", "rol1", "ror1", "gray",
    "ungray", "xor80", "swap_nibbles", "reverse_bits", "mul3", "mul171",
    "gray_left", "ungray_left", "xor55",
)
_PRIMITIVES = range(1, len(NAMES))
_DOMAIN = bytes(range(256))


def _column(x: int) -> tuple[int, ...]:
    right = left = x
    for shift in (1, 2, 4):
        right ^= right >> shift
        left ^= left << shift
    return (
        x, (x + 1) & 255, (x - 1) & 255, 255 - x,
        ((x << 1) & 255) | (x >> 7), (x >> 1) | ((x & 1) << 7),
        x ^ (x >> 1), right, x ^ 0x80, ((x & 15) << 4) | (x >> 4),
        int(f"{x:08b}"[::-1], 2), (3 * x) & 255, (171 * x) & 255,
        (x ^ (x << 1)) & 255, left & 255, x ^ 0x55,
    )


@cache
def programs() -> tuple[tuple[int, ...], ...]:
    """Identity, single operations, then ordered pairs (left to right)."""
    singles = tuple((i,) for i in _PRIMITIVES)
    return ((), *singles, *product(_PRIMITIVES, repeat=2))


@cache
def tables() -> tuple[bytes, ...]:
    """Return immutable 256-entry maps in stable wire ID order."""
    ops = tuple(map(bytes, zip(*map(_column, _DOMAIN))))
    if len(ops) != len(NAMES) or any(len(set(t)) != 256 for t in ops):
        raise ValueError("invalid byte primitive")
    return ops + tuple(ops[i].translate(ops[j]) for i, j in programs()[len(ops):])


@cache
def canonical_ids() -> tuple[int, ...]:
    """First ID for each distinct full map, ordered by program length then ID."""
    first = {}
    for i, table in enumerate(tables()):
        first.setdefault(table, i)
    return tuple(first.values())


def _prime_factors(x: int) -> list[int] | None:
    if x == 0:
        return None
    factors = []
    d = 2
    while d * d <= x:
        while x % d == 0:
            factors.append(d)
            x //= d
        d += 1
    if x != 1:
        factors.append(x)
    return factors


def _paths() -> tuple[dict[int, list[int]], Counter]:
    # BFS visits all parents at depth d before expanding any child at d+1.
    paths = {0: []}
    ways = Counter({0: 1})
    pending = deque([0])
    while pending:
        x = pending.popleft()
        for i in _PRIMITIVES:
            y = tables()[i][x]
            if y not in paths:
                pending.append(y)
                paths[y] = [*paths[x], i]
            if len(paths[y]) == len(paths[x]) + 1:
                ways[y] += ways[x]
    return paths, ways


@cache
def _covers() -> tuple[int, ...]:
    # Bit s in reach[x] says that primitive subset s reaches x from zero.
    # An edge labelled i can advance just the subsets with bit i-1 set.
    count = 1 << len(_PRIMITIVES)
    enabled = []
    for i in _PRIMITIVES:
        run = 1 << (i - 1)
        enabled.append(int(("1" * run + "0" * run) * (count // (2 * run)), 2))
    reach = [(1 << count) - 1] + [0] * 255
    covers = [0]
    for _ in range(11):
        following = reach.copy()
        for i, mask in enumerate(enabled, 1):
            for x, y in enumerate(tables()[i]):
                following[y] |= reach[x] & mask
        reach = following
        covers.append(reduce(and_, reach))
    return tuple(covers)


@cache
def minimal_bases(steps: int = 5) -> tuple[tuple[int, ...], ...]:
    """All smallest primitive subsets reaching every byte in at most steps."""
    if type(steps) is not int or not 0 <= steps <= 11:
        raise ValueError("atlas v1 basis census covers step budgets 0 through 11")
    width = 1 << len(_PRIMITIVES)
    covers = _covers()[steps].to_bytes(width // 8, "little")
    winners = [s for s in range(width) if covers[s // 8] & (1 << (s % 8))]
    size = min(map(int.bit_count, winners), default=0)
    return tuple(
        tuple(i for i in _PRIMITIVES if s & (1 << (i - 1)))
        for s in winners if s.bit_count() == size
    )


def _bracelet(x: int) -> int:
    # Representative under cyclic bit rotations and bit reversal.
    s = f"{x:08b}"
    return min(int(t[k:] + t[:k], 2) for t in (s, s[::-1]) for k in range(8))


def _cycles(table: bytes) -> list[list[int]]:
    seen = set()
    lengths = Counter()
    for x in _DOMAIN:
        if x not in seen:
            length = 0
            while x not in seen:
                seen.add(x)
                length += 1
                x = table[x]
            lengths[length] += 1
    return [[length, n] for length, n in sorted(lengths.items())]


def _affine_columns(table: bytes) -> list[int] | None:
    # Determine basis images, then verify the affine map over all 256 inputs.
    offset = table[0]
    columns = [table[1 << i] ^ offset for i in range(8)]
    outputs = [offset]
    for c in columns:
        outputs += [y ^ c for y in outputs]
    return columns if bytes(outputs) == table else None


def dataset() -> dict:
    """Build a fresh JSON-ready dataset. No file or network access."""
    maps = tables()
    first = {maps[i]: i for i in canonical_ids()}
    records = []
    for i, t in enumerate(maps):
        inv = bytes(t.index(x) for x in _DOMAIN)
        cycles = _cycles(t)
        row = {
            "id": i, "ops": list(programs()[i]), "first": first[t],
            "inverse": first[inv], "cycles": cycles,
            "order": lcm(*(length for length, _ in cycles)),
        }
        columns = _affine_columns(t)
        if columns is not None:
            row["gf2"] = [t[0], *columns]
        records.append(row)
    paths, ways = _paths()
    values = []
    for x in _DOMAIN:
        values.append({
            "value": x, "bits": f"{x:08b}", "ones": x.bit_count(),
            "factors": _prime_factors(x), "bracelet": _bracelet(x),
            "path": paths[x], "ways": ways[x],
            "images": len({t[x] for t in first}),
            "fixed_by": [i for t, i in first.items() if t[x] == x],
        })
    distances = Counter(map(len, paths.values()))
    basis = []
    for steps, covers in enumerate(_covers()):
        if covers:
            best = minimal_bases(steps)
            basis.append({
                "steps": steps, "covers": covers.bit_count(),
                "ties": len(best), "example": list(best[0]),
            })
    return {
        "schema": SCHEMA, "names": list(NAMES), "max_ops": 2,
        "summary": {
            "evaluations": len(maps) * len(_DOMAIN), "distinct_maps": len(first),
            "affine_maps": sum("gf2" in records[i] for i in first.values()),
            "distance_counts": [distances[k] for k in range(max(distances) + 1)],
            "bracelets": len({v["bracelet"] for v in values}),
            "maps_sha256": sha256(b"".join(maps)).hexdigest(),
        },
        "basis": basis, "programs": records, "values": values,
    }


def serialize() -> bytes:
    """Canonical UTF-8 JSON, one record per line for small, reviewable diffs."""
    data = dataset()
    lines = ["{"]
    for key, value in data.items():
        if key in ("values", "programs"):
            records = [json.dumps(row, separators=(",", ":")) for row in value]
            value_text = "[\n    " + ",\n    ".join(records) + "\n  ]"
        else:
            value_text = json.dumps(value, separators=(",", ":"))
        lines.append(f'  "{key}":{value_text},')
    lines[-1] = lines[-1][:-1]
    return ("\n".join(lines) + "\n}\n").encode("utf-8")
