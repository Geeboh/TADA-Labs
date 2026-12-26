"""Four independent FRA-01N experiments, generated in memory.

Only the alias trial uses actual FRA1 packets. All other bit counts are
ideal packed fields given a fixed model, geometry and known erasure positions.
The decoder never gets the generator of the synthetic fixtures as side data.
"""

from collections import Counter
from math import factorial
from struct import pack
from zlib import crc32

from . import atlas, codec


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _affine():
    """Exhaust every cyclic pair, including position 255 followed by 0."""
    evens = Counter()
    recovered = 0
    for step in range(1, 256, 2):
        base = bytes(i * step & 255 for i in range(256))
        for start in range(256):
            block = base.translate(_SHIFTS[start])
            _require(len(set(block)) == 256, "affine block is not a permutation")
            evens[block[::2]] += 1
            for i, (x, y) in enumerate(zip(block, block[1:] + block[:1])):
                d = (y - x) & 255
                a = (x - i * d) & 255
                if a != start or d != step:
                    raise RuntimeError("wrong adjacent reconstruction")
                recovered += 1
    _require(set(evens.values()) == {2}, "unexpected even-only multiplicity")
    blocks = sum(evens.values())
    return {
        "model": "x[i]=(start+step*i) mod 256, odd step, 256 samples, known positions",
        "blocks": blocks, "cyclic_pairs_recovered": recovered,
        "even_samples_per_block": 128, "distinct_even_observations": len(evens),
        "candidates_per_even_observation": 2,
        "ambiguity": "Steps separated by 128 agree at every even position.",
        "parameter_bits": (blocks - 1).bit_length(),
        "arbitrary_permutation_rank_bits": (factorial(256) - 1).bit_length(),
        "limit": "Every 15-bit parameter word is valid. A changed bit selects a different block.",
    }


_DOMAIN = bytes(range(256))
_SHIFTS = tuple(_DOMAIN[i:] + _DOMAIN[:i] for i in range(256))
_SIDE = 64


def _sums(tile):
    rows = [sum(tile[i:i + _SIDE]) for i in range(0, len(tile), _SIDE)]
    columns = [sum(tile[j::_SIDE]) for j in range(_SIDE)]
    return rows, columns


def _correct_one(tile, rows, columns):
    """Accept only a syndrome consistent with one substitution and intact sums."""
    observed_rows, observed_columns = _sums(tile)
    row = [(i, x - y) for i, (x, y) in enumerate(zip(rows, observed_rows)) if x != y]
    col = [(j, x - y) for j, (x, y) in enumerate(zip(columns, observed_columns)) if x != y]
    if len(row) != 1 or len(col) != 1 or row[0][1] != col[0][1]:
        raise ValueError("expected a single changed byte")
    index = _SIDE * row[0][0] + col[0][0]
    corrected = bytearray(tile)
    corrected[index] += row[0][1]
    return bytes(corrected)


def _aggregates():
    """Keep the original bytes plus either one sum or both line-sum families."""
    n = _SIDE
    tile = bytearray((73*r + 11*c + 3*r*c + 19) & 255 for r in range(n) for c in range(n))
    corners = (0, n - 1, n * (n - 1), n*n - 1)
    for index, value in zip(corners, (1, 2, 2, 1)):
        tile[index] = value
    total = sum(tile)
    rows, columns = _sums(tile)
    _require(total == sum(rows) == sum(columns), "query mismatch")
    for i in range(len(tile)):
        damaged = tile.copy()
        damaged[i] = 0
        damaged[i] = total - sum(damaged)
        _require(damaged == tile, "single erasure failed")
        damaged[i] ^= 255
        _require(_correct_one(damaged, rows, columns) == tile, "single substitution failed")
    for r in range(n):
        damaged = tile.copy()
        damaged[r*n:r*n+n] = bytes(n)
        surviving = _sums(damaged)[1]
        damaged[r*n:r*n+n] = bytes(x - y for x, y in zip(columns, surviving))
        _require(damaged == tile, "whole row erasure failed")
    alternative = tile.copy()
    for index, value in zip(corners, (2, 1, 1, 2)):
        alternative[index] = value
    _require(tile != alternative and _sums(alternative) == (rows, columns),
             "expected indistinguishable corners")
    return {
        "assumptions": "Unsigned bytes, intact exact sums, no model of the tile values.",
        "side": n, "raw_bytes": len(tile), "exact_mean": total / len(tile),
        "single_sum": {
            "packed_bits": (255 * n * n).bit_length(),
            "known_single_erasures_repaired": len(tile),
            "surviving_samples_per_repair": len(tile) - 1,
            "control": "A sum modulo 256 costs 8 bits and suffices for repair alone.",
        },
        "line_sums": {
            "packed_bits": 2 * n * (255 * n).bit_length(),
            "whole_row_erasures_repaired": n, "samples_per_row": n,
            "substitutions_repaired": len(tile), "substitution": "XOR 255 at each site in turn",
            "corner_witnesses": [[tile[k] for k in corners], [alternative[k] for k in corners]],
            "limit": "Same intact rows, columns and total for both four-corner assignments.",
        },
    }


# Three exact constant records. Each full identity program ID carries four
# choice bits. Distribute the XOR of all three seeds as H, L, H XOR L.
_IDENTITY = tuple(i for i, table in enumerate(atlas.tables()) if table == _DOMAIN)
_HEADER = codec.HEADER_SIZE
_STRIDE = codec.RECORD_SIZE + 1


def _source(seeds):
    return b"".join(bytes([s]) * _SIDE for s in seeds)


def _spell(seeds):
    packet = bytearray(codec.encode(_source(seeds), block_size=_SIDE, ids=(0,)))
    high, low = divmod(seeds[0] ^ seeds[1] ^ seeds[2], 16)
    for i, symbol in enumerate((high, low, high ^ low)):
        pos = _HEADER + _STRIDE * i
        packet[pos + 1] = _IDENTITY[symbol]
        check = crc32(packet[:_HEADER - 4] + pack(">I", i) + packet[pos:pos+5])
        packet[pos+5:pos+9] = pack(">I", check)
    return bytes(packet)


def _erase(packet, index):
    pos = _HEADER + _STRIDE * index
    return packet[:pos] + bytes(_STRIDE) + packet[pos + _STRIDE:]


def _restore_alias(packet, missing):
    """Only for the externally agreed profile. Ordinary FRA1 is ambiguous."""
    if len(packet) != _HEADER + 3 * _STRIDE or missing not in range(3):
        raise ValueError("wrong record geometry")
    if packet[4:10] != pack(">IH", 3 * _SIDE, _SIDE):
        raise ValueError("wrong profile")
    seeds = [0] * 3
    symbols = [0] * 3
    for i in range(3):
        if i == missing:
            continue
        pos = _HEADER + i * _STRIDE
        block = codec.decode_block(packet, i, pos)
        if packet[pos] != 1 or packet[pos+2:pos+4] != b"\x00\x01":
            raise ValueError("expected exact seed only")
        seeds[i] = block[0]
        symbols[i] = _IDENTITY.index(packet[pos + 1])
    symbols[missing] = symbols[0] ^ symbols[1] ^ symbols[2]
    parity = (symbols[0] << 4) | symbols[1]
    seeds[missing] = parity ^ seeds[0] ^ seeds[1] ^ seeds[2]
    return _spell(seeds)


def _aliases():
    """Cover every parity byte and every seed in each slot, not every triple."""
    _require(len(_IDENTITY) == 16, "identity class changed")
    recovered = rejected_two = silent_wrong = canonical_ambiguous = 0
    for p in range(256):
        a, b = (19*p + 57) & 255, (29*p + 157) & 255
        seeds = [a, b, p ^ a ^ b]
        source = _source(seeds)
        packet = _spell(seeds)
        _require(codec.decode(packet) == source, "ordinary decoder disagrees")
        canonical = codec.encode(codec.decode(packet), block_size=_SIDE, ids=(0,))
        _require(len(canonical) == len(packet), "different packet costs")
        for i in range(3):
            damaged = _erase(packet, i)
            repaired = _restore_alias(damaged, i)
            _require(repaired == packet and codec.decode(repaired) == source, "repair failed")
            recovered += 1
            try:
                _restore_alias(_erase(damaged, (i + 1) % 3), i)
            except ValueError:
                rejected_two += 1
            # Even two distinct sources with identical surviving canonical
            # records suffice to prove that lossless recovery is impossible.
            different = seeds.copy()
            different[i] ^= 1
            other = codec.encode(_source(different), block_size=_SIDE, ids=(0,))
            canonical_ambiguous += _erase(canonical, i) == _erase(other, i)
            # Deliberate protocol violation: assume the profile survived
            # normalization. The new checksum cannot validate the erased seed.
            guessed = _restore_alias(_erase(canonical, i), i)
            silent_wrong += codec.decode(guessed) != source
    classes = Counter(atlas.tables())
    return {
        "assumptions": "Three constant 64-byte records. Known lost slot, trusted header and "
                       "survivors. The alias profile must be agreed and preserved externally.",
        "encoding": "XOR three seeds. Encode high, low and their XOR via identity ID ranks.",
        "identity_ids": list(_IDENTITY),
        "atlas_class_size_counts": {str(k): v for k, v in sorted(Counter(classes.values()).items())},
        "source_bytes": len(source), "canonical_bytes": len(canonical), "alias_bytes": len(packet),
        "canonical_plus_unprotected_xor_bytes": len(canonical) + 1,
        "alias_plus_one_byte_profile_marker_bytes": len(packet) + 1,
        "fixed_geometry_seeds_plus_xor_without_fra1_bytes": len(seeds) + 1,
        "stripes": 256, "single_record_erasures_repaired": recovered,
        "canonical_erasures_with_distinct_source_witness": canonical_ambiguous,
        "double_erasure_attempts_rejected": rejected_two,
        "wrong_after_normalization_if_profile_assumed": silent_wrong,
        "limit": "No new wire bytes given the profile. This spends existing ID slack. "
                 "Re-encoding can discard it without changing the decoded data.",
    }


def _offset():
    """Admit every common integer shift consistent with unsigned-byte bounds."""
    residuals = [3*r + c for r in range(8) for c in range(8)]
    offsets = range(-min(residuals), 256 - max(residuals))
    horizontal = [(i, i + 1) for i in range(64) if i % 8 != 7]
    vertical = [(i, i + 8) for i in range(56)]
    edges = horizontal + vertical
    means, counts, gradients, seams = set(), set(), set(), set()
    for b in offsets:
        tile = [x + b for x in residuals]
        means.add(sum(tile) / len(tile))
        counts.add(sum(x >= 128 for x in tile))
        gradients.add(tuple(tile[j] - tile[i] for i, j in edges))
        # Counterexample: keep a separate left tile fixed at offset zero.
        seams.add(tile[0] - residuals[7])
        anchor = tile[35] - residuals[35]
        _require([anchor + x for x in residuals] == tile, "absolute anchor failed")
    return {
        "assumptions": "8x8 integer residuals 3*r+c, one missing common offset, "
                       "unsigned byte bounds, no clipping, wrap or rounding.",
        "admissible_offsets": len(offsets), "first_differences_per_field": len(edges),
        "distinct_gradient_fields": len(gradients),
        "distinct_means": len(means), "count_at_least_128_range": [min(counts), max(counts)],
        "worlds_restored_by_one_absolute_sample": len(offsets),
        "seam_difference_range_with_independent_left_tile_fixed": [min(seams), max(seams)],
        "limit": "A difference across separately shifted regions also depends on the offset gap.",
    }


def run():
    """Return deterministic evidence. No production, corpus or latency claims."""
    return {"affine": _affine(), "aggregates": _aggregates(),
            "aliases": _aliases(), "offset": _offset()}
