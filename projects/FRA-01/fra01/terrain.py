"""Query-first byte pairs and terrain connectivity, separate from FRA1 packets.

run() is a deterministic, in-memory experiment. No external data is read.
"""
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations_with_replacement
from math import isqrt
from random import Random

N = 1 << 16
THRESHOLDS = range(-256, 256)  # Includes always true and always false.


def _unsigned(x, bits):
    if type(x) is not int or not 0 <= x < 1 << bits:
        raise ValueError(f"expected unsigned {bits}-bit integer")
    return x


def rank_pair(a: int, b: int) -> int:
    """Unsigned bytes sorted by descending signed b-a, then ascending a."""
    d = _unsigned(b, 8) - _unsigned(a, 8)
    n = 255 - abs(d)
    start = n * (n + 1) // 2
    return start + a if d >= 0 else N - 1 - (start + 255 - a)


def unrank_pair(word: int) -> tuple[int, int]:
    """Invert triangular row offsets exactly, reflecting the second half."""
    x = _unsigned(word, 16)
    r = min(x, N - 1 - x)
    row = (isqrt(8 * r + 1) - 1) // 2
    a = r - row * (row + 1) // 2
    b = a + 255 - row
    return (a, b) if x == r else (255 - a, 255 - b)


def difference_bounds(prefix: int, bits: int) -> tuple[int, int]:
    """Tight [min,max] signed differences for a trusted MSB-first rank prefix."""
    if type(bits) is not int or not 0 <= bits <= 16:
        raise ValueError("expected 0 through 16 bits")
    size = 1 << (16 - bits)
    start = _unsigned(prefix, bits) * size
    a, b = unrank_pair(start)
    c, d = unrank_pair(start + size - 1)
    return d - c, b - a


def decide(prefix: int, bits: int, threshold: int) -> bool | None:
    """Whether b-a > threshold. None means the prefix permits both answers."""
    if type(threshold) is not int:
        raise ValueError("expected integer threshold")
    lo, hi = difference_bounds(prefix, bits)
    return True if lo > threshold else False if hi <= threshold else None


def _layouts():
    # Word-indexed original pairs as (a << 8) | b. Interleave a7,b7,...,a0,b0.
    raw = list(range(N))
    interleaved = [0] * N
    ranked = [0] * N
    spread = [sum(((x >> i) & 1) << (2 * i) for i in range(8)) for x in range(256)]
    for pair in raw:
        a, b = divmod(pair, 256)
        interleaved[2 * spread[a] + spread[b]] = pair
        word = rank_pair(a, b)
        if unrank_pair(word) != (a, b):
            raise ArithmeticError("pair inverse mismatch")
        ranked[word] = pair
    return {"raw": raw, "interleaved": interleaved, "ranked": ranked}


def _scan(events):
    """Interval histogram. Each [lo,hi) event covers thresholds lo <= t < hi."""
    count = 0
    result = []
    for delta in events:
        count += delta
        result.append(count)
    if count:
        raise ArithmeticError("unbalanced interval events")
    return result


def _prefixes(words, differences, true_counts, ranked):
    # A class of m pairs supplies at most floor(m/group_size) pure prefixes.
    # Sorted differences attain this binary-query bound at every threshold.
    mins, maxes = differences, differences
    first_min = first_max = [p >> 8 for p in words]
    rows = []
    for bits in range(16, -1, -1):
        size = N >> bits
        events = [0] * 512
        for prefix, (lo, hi) in enumerate(zip(mins, maxes, strict=True)):
            events[lo + 256] += size
            events[hi + 256] -= size
            if ranked and difference_bounds(prefix, bits) != (lo, hi):
                raise ArithmeticError("prefix extrema mismatch")
        known = [N - n for n in _scan(events)]
        optima = sum(count == (N if m % size == 0 else N - size)
                     for count, m in zip(known, true_counts, strict=True))
        if ranked and optima != 512:
            raise ArithmeticError("ranked prefix bound failed")
        rows.append({
            "bits": bits, "gt0_definite": known[256],
            "gt0_unknown": N - known[256], "all_thresholds_definite_sum": sum(known),
            "thresholds_attaining_bound": optima,
            "first_byte_recoverable": size * sum(lo == hi for lo, hi in zip(first_min, first_max)),
        })
        if bits:
            mins = list(map(min, mins[::2], mins[1::2]))
            maxes = list(map(max, maxes[::2], maxes[1::2]))
            first_min = list(map(min, first_min[::2], first_min[1::2]))
            first_max = list(map(max, first_max[::2], first_max[1::2]))
    return rows[::-1]


def _flips(words, differences, boundaries):
    # Visit each undirected cube edge once, count both directed perturbations.
    events = [0] * 512
    hamming = peak = changed_a = 0
    by_bit = []
    for bit in range(16):
        step = 1 << bit
        changes = 0
        for start in range(0, N, 2 * step):
            for u in range(start, start + step):
                v = u + step
                xor = words[u] ^ words[v]
                hamming += xor.bit_count()
                changed_a += xor >= 256
                lo, hi = differences[u], differences[v]
                if lo > hi:
                    lo, hi = hi, lo
                events[lo + 256] += 2
                events[hi + 256] -= 2
                changes += lo <= 0 < hi
                if hi - lo > peak:
                    peak = hi - lo
        by_bit.append(2 * changes)
    changed = _scan(events)
    return {
        "directed_trials": 16 * N, "detected_by_layout": 0,
        "gt0_changes": changed[256], "gt0_changes_by_bit_lsb_first": by_bit,
        "signed_difference_abs_error_sum": sum(changed),
        "signed_difference_abs_error_max": peak,
        "decoded_hamming_sum": 2 * hamming, "first_byte_changes": 2 * changed_a,
        "thresholds_matching_initial_segment_boundary": sum(
            x == y for x, y in zip(changed, boundaries, strict=True)
        ),
    }


def pair_run() -> dict:
    """Uniform exhaustive census. Threshold counts include both trivial cases."""
    true_counts = [sum(256 - abs(d) for d in range(t + 1, 256)) for t in THRESHOLDS]
    # Initial binary segment of length m: each word has popcount(word)
    # neighbors below it. Subtract twice these internal edges from 16*m.
    internal = [0]
    for x in range(N):
        internal.append(internal[-1] + x.bit_count())
    boundaries = [2 * (16 * m - 2 * internal[m]) for m in true_counts]
    layouts = {}
    for name, words in _layouts().items():
        if len(set(words)) != N:
            raise ArithmeticError("layout is not bijective")
        ds = [(w & 255) - (w >> 8) for w in words]
        prefixes = _prefixes(words, ds, true_counts, name == "ranked")
        flips = _flips(words, ds, boundaries)
        if name == "ranked" and flips["thresholds_matching_initial_segment_boundary"] != 512:
            raise ArithmeticError("ranked perturbation boundary failed")
        layouts[name] = {"prefixes": prefixes, "one_bit": flips}
    return {
        "ordered_pairs": N, "round_trips": N, "thresholds_inclusive": [-256, 255],
        "nonconstant_thresholds": 510, "gt0_true": true_counts[256],
        "ranked_prefix_threshold_checks": 17 * len(THRESHOLDS),
        "layouts": layouts,
        "limits": [
            "Uniform unsigned pairs. Predicate b-a > t uses signed, nonwrapping subtraction.",
            "Prefixes start at the MSB. Unknown suffixes and undetected bit flips differ.",
            "Every 16-bit word is valid. No compression, detection or correction is implied.",
            "Counts exclude framing, decoder work and arbitrary erasure patterns.",
        ],
    }


# A grid consists of rows of unsigned heights. None is a KNOWN exclusion.
# Edges are (activation height, left cell ID, right cell ID). IDs are row-major.
@dataclass(frozen=True)
class Skeleton:
    nodes: dict[int, int]
    edges: tuple[tuple[int, int, int], ...]
    terminals: tuple[int, ...]

    def levels(self) -> dict[tuple[int, int], int]:
        """First connecting level per ordered-by-ID terminal pair, including self.

        A missing pair is disconnected even at 255 in the specified closed domain.
        """
        adjacent = {u: [] for u in self.nodes}
        for level, u, v in self.edges:
            adjacent[u].append((v, level))
            adjacent[v].append((u, level))
        result = {}
        selected = set(self.terminals)
        for start in self.terminals:
            todo = [(start, None, self.nodes[start])]
            while todo:
                u, parent, level = todo.pop()
                if u >= start and u in selected:
                    result[start, u] = level
                for v, weight in adjacent[u]:
                    if v != parent:
                        todo.append((v, u, max(level, weight)))
        return result


def _reduce(nodes, edges, keep):
    """Kruskal preserves components at every threshold, including tied levels."""
    if not keep <= nodes.keys():
        raise ValueError("a terminal is outside the grid or masked")
    parents = {u: u for u in nodes}
    graph = {u: {} for u in nodes}

    def root(u):
        while parents[u] != u:
            parents[u] = parents[parents[u]]
            u = parents[u]
        return u

    for w, u, v in sorted(edges):
        a, b = root(u), root(v)
        if a != b:
            parents[a] = b
            graph[u][v] = graph[v][u] = w
    # Prune irrelevant branches. A degree-two path activates at its highest pass.
    pending = sorted(set(nodes) - keep)
    while pending:
        u = pending.pop()
        if u not in graph or len(graph[u]) > 2:
            continue
        adjacent = graph.pop(u)
        for v in adjacent:
            del graph[v][u]
        if len(adjacent) == 2:
            a, b = adjacent
            graph[a][b] = graph[b][a] = max(adjacent.values())
        elif adjacent:
            v = next(iter(adjacent))
            if v not in keep:
                pending.append(v)
    links = tuple(sorted((w, u, v) for u, row in graph.items() for v, w in row.items() if u < v))
    return Skeleton({u: nodes[u] for u in graph}, links, tuple(sorted(keep)))


def _graph(grid):
    if not grid or not grid[0] or any(len(row) != len(grid[0]) for row in grid):
        raise ValueError("expected nonempty rectangular grid")
    width = len(grid[0])
    nodes = {}
    edges = []
    for y, row in enumerate(grid):
        for x, z in enumerate(row):
            if z is None:
                continue
            v = y * width + x
            nodes[v] = _unsigned(z, 8)
            if x and v - 1 in nodes:
                edges.append((max(z, nodes[v - 1]), v - 1, v))
            if v - width in nodes:
                edges.append((max(z, nodes[v - width]), v - width, v))
    return nodes, edges


def _terminal_ids(terminals):
    keep = set()
    for u in terminals:
        if type(u) is not int:
            raise ValueError("expected integer cell ID")
        keep.add(u)
    return keep


def skeleton(grid, terminals) -> Skeleton:
    """Reduce a closed 4-neighbor grid to exact selected-terminal connectivity."""
    return _reduce(*_graph(grid), _terminal_ids(terminals))


def split_skeleton(grid, terminals, split: int):
    """Cut before column split. Preserve BOTH endpoints of every valid seam edge.

    Returns the two local forests together, the seam edges, and the reduced join.
    """
    nodes, edges = _graph(grid)
    width = len(grid[0])
    if type(split) is not int or not 0 < split < width:
        raise ValueError("split must be inside the grid")
    seam, local = [], []
    keep = _terminal_ids(terminals)
    for edge in edges:
        _, u, v = edge
        if u % width < split <= v % width:
            seam.append(edge)
        else:
            local.append(edge)
    portals = {v for _, a, b in seam for v in (a, b)}
    halves = _reduce(nodes, local, keep | portals)
    joined = _reduce(halves.nodes, halves.edges + tuple(seam), keep)
    return halves, tuple(seam), joined


def _flood(grid, terminals, level):
    """Independent reference: flood active cells with row/column coordinates."""
    height, width = len(grid), len(grid[0])
    unseen = {divmod(t, width) for t in terminals}
    connected = set()
    while unseen:
        start = unseen.pop()
        y, x = start
        if grid[y][x] > level:
            continue
        reached = {start}
        todo = [start]
        while todo:
            y, x = todo.pop()
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if not (0 <= yy < height and 0 <= xx < width) or (yy, xx) in reached:
                    continue
                z = grid[yy][xx]
                if z is not None and z <= level:
                    reached.add((yy, xx))
                    todo.append((yy, xx))
        group = (unseen & reached) | {start}
        unseen -= group
        ids = sorted(y * width + x for y, x in group)
        connected.update(combinations_with_replacement(ids, 2))
    return connected


def _trial(grid, terminals):
    whole = skeleton(grid, terminals)
    halves, seam, joined = split_skeleton(grid, terminals, len(grid[0]) // 2)
    levels = whole.levels()
    if joined.levels() != levels:
        raise ArithmeticError("seam join changed terminal levels")
    for h in range(256):
        expected = _flood(grid, terminals, h)
        if expected != {pair for pair, z in levels.items() if z <= h}:
            raise ArithmeticError(f"connectivity mismatch at level {h}")
    size = len(grid) * len(grid[0])
    count = len(terminals)
    pairs = count * (count + 1) // 2
    identity = bytes(x for row in grid for z in row for x in (int(z is not None), z or 0))
    report = {
        "grid_validity_value_sha256": sha256(identity).hexdigest(),
        "cells": size, "masked": sum(z is None for row in grid for z in row),
        "terminal_pairs_including_self": pairs, "unreachable": pairs - len(levels),
        "pair_level_checks": 256 * pairs,
        "retained_nodes": len(whole.nodes), "retained_edges": len(whole.edges),
        "seam_edges": len(seam), "local_nodes_including_portals": len(halves.nodes),
        "estimated_bytes": {
            "raw_grid": 12 + size + (size + 7) // 8 + 2 * count,
            "terminal_level_table": 12 + 2 * count + 2 * pairs,
            "whole_forest": 12 + 4 * len(whole.nodes) + 5 * len(whole.edges),
            "local_forests_plus_seam": 24 + 4 * len(halves.nodes) + 5 * (len(halves.edges) + len(seam)),
            "reduced_join": 12 + 4 * len(joined.nodes) + 5 * len(joined.edges),
        },
    }
    return report, levels


def terrain_run(seed: int = 2601) -> dict:
    """Synthetic passes before mountains. None is excluded, unknown is bounded."""
    if type(seed) is not int:
        raise ValueError("expected integer seed")
    rng = Random(seed)
    width = 24
    grid = [[4 + abs(y - 12) // 4 + rng.randrange(4) for _ in range(width)]
            for y in range(width)]
    for row in grid:
        row[11] = 180 + rng.randrange(60)
        row[12] = 180 + rng.randrange(60)
    grid[18][11] = grid[18][12] = 17
    grid[4][4] = 255
    terminals = tuple(y * width + x for y in (2, 9, 16, 21) for x in (2, 9, 14, 21))
    # Losing column 11 could hide a pass. Exclusion is a different model.
    trials = {}
    levels = {}
    for name, fill in (("intact", "keep"), ("barrier", None), ("lower", 0), ("upper", 255)):
        case = [row[:] for row in grid]
        if fill != "keep":
            for row in case:
                row[11] = fill
        trials[name], levels[name] = _trial(case, terminals)
    unknown = 0
    for pair, actual in levels["intact"].items():
        lo, hi = levels["lower"][pair], levels["upper"][pair]
        if not lo <= actual <= hi:
            raise ArithmeticError("missing-column envelope failed")
        unknown += hi - lo  # Exactly the levels lo <= h < hi.
    example = (terminals[0], terminals[3])
    # A clipped domain may omit a cheaper path through an adjacent row.
    open_edge = {}
    for name, rows in (("clipped", [[1, 9, 1]]), ("outside_low", [[1, 9, 1], [1, 1, 1]]),
                       ("outside_high", [[1, 9, 1], [9, 9, 9]])):
        open_edge[name] = skeleton(rows, [0, 2]).levels()[0, 2]
    return {
        "seed": seed, "shape": [width, width], "terminals": list(terminals),
        "trials": trials, "example_pair": list(example),
        "example_levels": {key: values.get(example) for key, values in levels.items()},
        "missing_column_unknown_pair_levels": unknown,
        "clipped_domain_example_levels": open_edge,
        "estimate_model": [
            "12 B header per grid, forest or table. Raw grid has uint8 cells, one validity bit per cell.",
            "Raw and table carry uint16 terminal IDs. Table uses uint16 levels including self and unreachable.",
            "Forest nodes cost 4 B (uint16 ID, height, terminal flag), edges 5 B (two IDs, height).",
            "Local estimate assumes a known split and appends the seam edges. No index, integrity or transport.",
        ],
        "limits": [
            "Static four-neighbor threshold connectivity, synthetic uint8 data, fixed terminals, closed domain.",
            "The forest does not recover the raster, path geometry or hydrology. Estimates are not wire lengths.",
            "None excludes a cell. Missing heights in column 11 use bounds 0 and 255, with topology fixed.",
            "Without outside connectivity information a clipped negative answer may be unknown.",
        ],
    }


def run() -> dict:
    return {"schema": "fra01.terrain/1", "pairs": pair_run(), "terrain": terrain_run()}
