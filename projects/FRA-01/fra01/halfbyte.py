"""Exhaustive 2 × 4 mask experiment. Independent of the FRA1 wire format.

The high nibble is the top row, with the most significant bit at left.
A layout is a 256-byte decoder indexed by transmitted code. A result is
certain only if every completion of the observed code gives that answer.
"""

from collections import Counter, defaultdict
from collections.abc import Hashable, Sequence
from functools import cache
from hashlib import sha256
from itertools import permutations
from math import comb

SCHEMA = "fra01.halfbyte/1"
_DOMAIN = bytes(range(256))
_BITS = tuple(128 >> i for i in range(8))
_WIDTHS = range(9)
_NEIGHBOURS = tuple(tuple(x ^ b for b in _BITS) for x in _DOMAIN)
Answers = Sequence[Hashable]


def _byte(x: int) -> None:
    if type(x) is not int or not 0 <= x <= 255:
        raise ValueError("expected an unsigned byte")


def _reach(mask: int, seeds: int) -> int:
    reached = seeds & mask
    while True:
        # Horizontal moves cannot wrap across the end of a row.
        neighbours = (reached << 4 | reached >> 4 |
                      (reached & 0x77) << 1 | (reached & 0xEE) >> 1)
        new = reached | (mask & neighbours)
        if new == reached:
            return reached
        reached = new


def crossing(mask: int) -> bool:
    """Is there a four-neighbour open path from the left to the right?"""
    _byte(mask)
    return bool(_reach(mask, 0x88) & 0x11)


def _by_column(mask: int) -> bool:
    # Independent check specific to two rows. Adjacent columns must overlap
    # in an open row. Within one column all open cells are connected.
    previous = 3
    for col in range(3, -1, -1):
        current = ((mask >> col) & 1) | ((mask >> (col + 3)) & 2)
        if not current & previous:
            return False
        previous = current
    return True


def query_tables() -> dict[str, tuple]:
    """Return immutable answers in raw-mask order. Closed corners reach zero."""
    path = tuple(map(crossing, _DOMAIN))
    count = tuple(map(int.bit_count, _DOMAIN))
    corners = tuple(tuple(_reach(x, b) & 0x99 for b in (128, 16, 8, 1)) for x in _DOMAIN)
    return {
        "crossing": path, "count": count, "both": tuple(zip(path, count)),
        "top_left": tuple(bool(x & 128) for x in _DOMAIN), "corners": corners,
    }


def inverse(decoder: bytes) -> bytes:
    """Invert a complete byte permutation. Duplicate or missing codes fail."""
    if not isinstance(decoder, bytes) or len(decoder) != 256 or len(set(decoder)) != 256:
        raise ValueError("expected a permutation of all 256 bytes")
    encoder = bytearray(256)
    for code, mask in enumerate(decoder):
        encoder[mask] = code
    return bytes(encoder)


def resolve(decoder: bytes, observed: int, known: int, answers: Answers) -> Hashable | None:
    """Resolve one query after erasures. Bits outside known are ignored.

    Answers are indexed by raw mask. Reserve None for an unresolved result.
    """
    inverse(decoder)
    _byte(observed)
    _byte(known)
    if len(answers) != 256 or any(a is None for a in answers):
        raise ValueError("expected one non-None answer per mask")
    first = answers[decoder[observed & known]]
    for code, mask in enumerate(decoder):
        if (code ^ observed) & known == 0 and answers[mask] != first:
            return None
    return first


def prefix_query(decoder: bytes, prefix: int, width: int, answers: Answers) -> Hashable | None:
    """Resolve a right-aligned prefix. For example, prefix 13 at width 4 means 1101????."""
    if type(width) is not int or width not in _WIDTHS:
        raise ValueError("expected width from 0 to 8")
    if type(prefix) is not int or not 0 <= prefix < 1 << width:
        raise ValueError("prefix does not fit its width")
    return resolve(decoder, prefix << (8 - width), 256 - (256 >> width), answers)


def _classes(answers: Answers) -> dict[Hashable, list[int]]:
    if len(answers) != 256 or any(a is None for a in answers):
        raise ValueError("expected one non-None answer per mask")
    groups = defaultdict(list)
    for x, value in enumerate(answers):
        groups[value].append(x)
    return groups


def prefix_bounds(answers: Answers) -> list[int]:
    """Maximum number of certain masks at each prefix width for this query alone."""
    sizes = list(map(len, _classes(answers).values()))
    return [sum(s - s % (256 >> k) for s in sizes) for k in _WIDTHS]


def packed_layout(answers: Answers) -> bytes:
    """Attain all single-query bounds by aligned power-of-two groups.

    At group size g, every class of size s supplies floor(s/g) pure groups.
    Ties use first occurrence of the class, then ascending mask.
    """
    chunks = []
    for members in _classes(answers).values():
        while members:
            size = 1 << (len(members).bit_length() - 1)
            chunks.append(bytes(members[:size]))
            members = members[size:]
    return b"".join(sorted(chunks, key=len, reverse=True))


@cache
def _groups(known: int) -> tuple[tuple[int, ...], ...]:
    groups = defaultdict(list)
    for code in _DOMAIN:
        groups[code & known].append(code)
    return tuple(map(tuple, groups.values()))


def _certain(values: Answers, known: int) -> int:
    return sum(len(group) for group in _groups(known)
               if all(values[x] == values[group[0]] for x in group))


def probe_limits(answers: Answers) -> dict:
    """Exact fixed and adaptive raw-cell controls, optimised separately per budget."""
    _classes(answers)
    fixed = [_certain(answers, m) for m in _DOMAIN]
    best = [max(fixed[m] for m in _DOMAIN if m.bit_count() == k) for k in _WIDTHS]

    @cache
    def branch(known: int, value: int) -> tuple[int, ...]:
        # Score all possible remaining budgets in one traversal. A branch
        # that already agrees earns its full mass without another probe.
        remaining = 8 - known.bit_count()
        if all(answers[x] == answers[value] for x in _DOMAIN if x & known == value):
            return (1 << remaining,) * (remaining + 1)
        scores = [0] * (remaining + 1)
        for b in _BITS:
            if not b & known:
                low = branch(known | b, value)
                high = branch(known | b, value | b)
                for i in range(remaining):
                    scores[i+1] = max(scores[i+1], low[i] + high[i])
        return tuple(scores)

    adaptive = list(branch(0, 0))
    branch.cache_clear()
    return {
        "fixed": best, "adaptive": adaptive,
        "fixed_witness_masks": [next(m for m in _DOMAIN if m.bit_count() == k
                                     and fixed[m] == best[k]) for k in _WIDTHS],
    }


def _prefix(values: Answers) -> dict:
    certain = [_certain(values, 256 - (256 >> k)) for k in _WIDTHS]
    first = [certain[0], *(b - a for a, b in zip(certain, certain[1:]))]
    return {"certain": certain, "first": first, "total_bits": sum(k*n for k, n in enumerate(first))}


def _search_counts(pairs: Answers) -> tuple[bytes, dict]:
    # Keep all no codes before all yes codes. Require count 5 to meet
    # across their boundary. Search only the 6! × 4! remaining orders.
    sizes = Counter(pairs)

    def coverage(start: int, lengths: list[int]) -> list[int]:
        # Whole aligned prefix groups inside each run of equal counts.
        scores = [0] * 9
        for length in lengths:
            end = start + length
            for k in _WIDTHS:
                g = 256 >> k
                scores[k] += g * max(0, end // g - (start + g - 1) // g)
            start = end
        return scores

    no_end = sum(sizes[False, x] for x in range(7) if x != 5)
    mid = sizes[False, 5] + sizes[True, 5]
    middle = coverage(no_end, [mid])
    right = {}
    for order in permutations((4, 6, 7, 8)):
        right[(5, *order)] = coverage(no_end + mid, [sizes[True, x] for x in order])
    trials = Counter()
    best = ()
    for order in permutations((0, 1, 2, 3, 4, 6)):
        left = coverage(0, [sizes[False, x] for x in order])
        for yes, tail in right.items():
            score = [a + b + c for a, b, c in zip(left, middle, tail)]
            trials[score[4]] += 1
            best = max(best, (score[4], sum(score), score, (*order, 5), yes))
    _, _, scores, no, yes = best

    def key(x: int) -> tuple:
        path, count = pairs[x]
        return path, (yes if path else no).index(count), x

    decoder = bytes(sorted(_DOMAIN, key=key))
    return decoder, {
        "orders": trials.total(), "four_bit_scores": {str(n): trials[n] for n in sorted(trials)},
        "no": list(no), "yes": list(yes), "count_certain": scores,
    }


def _cell_damage(decoder: Sequence[int], i: int) -> int:
    return sum((decoder[i] ^ decoder[j]).bit_count() for j in _NEIGHBOURS[i])


def _improve(initial: bytes, pairs: Answers) -> tuple[bytes, dict]:
    codes = bytearray(initial)
    labels = [pairs[x] for x in codes]
    candidates = [(i, j) for i in _DOMAIN for j in range(i) if labels[i] == labels[j]]
    history = [sum(_cell_damage(codes, i) for i in _DOMAIN)]
    passes, accepted = [], []
    while True:
        start = len(accepted)
        ties = 0
        for i, j in candidates:
            # Every changed edge has exactly one swapped endpoint. A possible
            # i-j edge is unchanged. The full directed score counts both ends.
            before = _cell_damage(codes, i) + _cell_damage(codes, j)
            codes[i], codes[j] = codes[j], codes[i]
            after = _cell_damage(codes, i) + _cell_damage(codes, j)
            if after >= before:
                ties += after == before
                codes[i], codes[j] = codes[j], codes[i]
                continue
            # Compare incident flips at the same code addresses. Positive
            # deltas mean fewer cells changed. Retain gross costs as well.
            deltas = [(codes[other] ^ codes[n]).bit_count() - (codes[x] ^ codes[n]).bit_count()
                      for x, other in ((i, j), (j, i)) for n in _NEIGHBOURS[x] if n != other]
            saved = 2 * sum(d for d in deltas if d > 0)
            lost = -2 * sum(d for d in deltas if d < 0)
            if saved - lost != 2 * (before - after):
                raise ValueError("inconsistent local swap score")
            accepted.append([len(passes) + 1, i, j, saved, lost])
        count = len(accepted) - start
        passes.append({"accepted": count, "tied": ties, "worse": len(candidates) - count - ties})
        damage = sum(_cell_damage(codes, i) for i in _DOMAIN)
        if damage != history[-1] - sum(row[3] - row[4] for row in accepted[start:]):
            raise ValueError("pass score disagrees with full recount")
        if not count:
            break
        history.append(damage)
    return bytes(codes), {
        "candidates_per_pass": len(candidates), "passes": passes, "history": history,
        "swaps": len(accepted), "trace_columns": ["pass", "i", "j", "cells_saved", "cells_lost"],
        "trace": accepted,
    }


def _damage(decoder: bytes, tables: dict) -> dict:
    """Count directed flips and known erasures separately, including every nonempty subset."""
    rows = {}
    for weight in range(1, 9):
        changes = dict.fromkeys(tables, 0)
        certain = dict.fromkeys(tables, 0)
        hist = [0] * 9
        for error in _DOMAIN:
            if error.bit_count() != weight:
                continue
            for x in _DOMAIN:
                hist[(decoder[x] ^ decoder[x ^ error]).bit_count()] += 1
            for q, values in tables.items():
                changes[q] += sum(values[x] != values[x ^ error] for x in _DOMAIN)
                certain[q] += _certain(values, 255 ^ error)
        trials = 256 * comb(8, weight)
        if sum(hist) != trials or hist[0]:
            raise ValueError("non-bijective damage result")
        if weight == 1 and any(changes[q] + certain[q] != trials for q in tables):
            raise ValueError("one-bit erasure and flip results disagree")
        rows[str(weight)] = {
            "trials": trials, "cell_histogram": hist,
            "changed_cells": sum(i * n for i, n in enumerate(hist)),
            "flips": changes, "erasure_certain": certain,
        }
    return rows


def _cost(certain: list[int], classes: int) -> dict:
    # A pre-agreed order and shared decoder let both endpoints drop settled
    # cases identically, so no per-round index is needed in this model.
    bits = [256 - count for count in certain[:-1]]
    return {
        "independent_index_bytes": 32 * (classes - 1).bit_length(),
        "four_bit_then_suffix_bytes": 128 + (256 - certain[4]) // 2,
        "progressive_round_bits": bits,
        "progressive_padded_bytes": sum((n + 7) // 8 for n in bits),
    }


def _rewrite(a: str, b: str, decoders: dict, queries: dict) -> dict:
    # Pair results by original mask, never by the new position of a mask.
    def compare(old: list[int], new: list[int]) -> dict:
        delta = [x - y for x, y in zip(old, new, strict=True)]
        return {"better": sum(d > 0 for d in delta), "worse": sum(d < 0 for d in delta),
                "saved": sum(d for d in delta if d > 0), "lost": -sum(d for d in delta if d < 0)}

    def first(decoder: bytes, values: Answers) -> list[int]:
        lengths = [8] * 256
        for k in reversed(_WIDTHS):
            for group in _groups(256 - (256 >> k)):
                masks = [decoder[x] for x in group]
                if all(values[m] == values[masks[0]] for m in masks):
                    for m in masks:
                        lengths[m] = k
        return lengths

    def damage(decoder: bytes) -> list[int]:
        return [_cell_damage(decoder, i) for i in inverse(decoder)]

    left, right = decoders[a], decoders[b]
    return {
        "from": a, "to": b,
        "identical_at_every_code": [q for q, v in queries.items()
                                    if all(v[x] == v[y] for x, y in zip(left, right))],
        "first_bits_by_mask": {q: compare(first(left, v), first(right, v)) for q, v in queries.items()},
        "single_flip_cells_by_mask": compare(damage(left), damage(right)),
    }


def run() -> dict:
    """Recompute the complete synthetic experiment, with no file, network or clock access."""
    tables = query_tables()
    if tuple(map(_by_column, _DOMAIN)) != tables["crossing"]:
        raise ValueError("crossing algorithms disagree")
    joint, search = _search_counts(tables["both"])
    improved, optimizer = _improve(joint, tables["both"])
    optimizer["count_search"] = search
    decoders = {
        "raw": _DOMAIN,
        "crossing_first": bytes(sorted(_DOMAIN, key=tables["crossing"].__getitem__)),
        "joint": joint, "optimised": improved, "corners": packed_layout(tables["corners"]),
    }
    queries = {}
    for name, values in tables.items():
        bounds = prefix_bounds(values)
        witness = packed_layout(values)
        inverse(witness)
        if _prefix([values[x] for x in witness])["certain"] != bounds:
            raise ValueError("prefix bound witness failed")
        classes = _classes(values)
        queries[name] = {
            "bounds": bounds, "classes": len(classes), "sizes": sorted(map(len, classes.values())),
            **probe_limits(values),
        }

    layouts = {}
    for name, decoder in decoders.items():
        encoder = inverse(decoder)
        if encoder.translate(decoder) != _DOMAIN or decoder.translate(encoder) != _DOMAIN:
            raise ValueError("layout inversion failed")
        aligned = {q: [v[x] for x in decoder] for q, v in tables.items()}
        prefix = {q: _prefix(v) for q, v in aligned.items()}
        for q, stats in prefix.items():
            if any(c > bound for c, bound in zip(stats["certain"], queries[q]["bounds"])):
                raise ValueError("layout exceeds prefix bound")
        layouts[name] = {
            "decode_hex": decoder.hex(), "decode_sha256": sha256(decoder).hexdigest(),
            "prefix": prefix, "damage": _damage(decoder, aligned),
            "lookup_bytes_per_direction": 0 if name == "raw" else len(decoder),
            "transfer": {q: _cost(v["certain"], queries[q]["classes"]) for q, v in prefix.items()},
        }
    if any(tables["both"][x] != tables["both"][y] for x, y in zip(joint, improved)):
        raise ValueError("optimiser changed a protected answer")
    if search["count_certain"] != layouts["joint"]["prefix"]["count"]["certain"]:
        raise ValueError("run alignment search disagrees with prefix enumeration")
    rewrites = [("raw", "crossing_first"), ("crossing_first", "joint"), ("joint", "optimised"),
                ("raw", "optimised"), ("raw", "corners")]
    return {
        "schema": SCHEMA, "queries": queries, "layouts": layouts, "optimizer": optimizer,
        "rewrites": [_rewrite(a, b, decoders, tables) for a, b in rewrites],
        "transfer": {
            "batch_masks": len(_DOMAIN), "complete_bytes": len(_DOMAIN),
            "packed_prefix_bytes": [32*k for k in _WIDTHS],
            "assumptions": "Uniform census, shared rules and order. Payload only. No framing or I/O.",
        },
        "checks": {
            "input_sha256": sha256(_DOMAIN).hexdigest(), "crossing_yes": sum(tables["crossing"]),
            "crossing_agreements": len(_DOMAIN), "round_trips": len(decoders)*len(_DOMAIN),
            "single_query_bound_witnesses": len(queries),
        },
    }
