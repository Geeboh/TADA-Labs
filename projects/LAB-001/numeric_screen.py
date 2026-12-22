"""Deterministic Float32 characterization and framed lossless screening."""

import math
import struct
import zlib
from collections import Counter
_HEADER = struct.Struct("<4sBIIIII")
_MAGIC = b"LNS1"
_CODEC_IDS = {"zlib": 0, "byte-shuffle+zlib": 1, "xor-previous+zlib": 2}


def _entropy(counts, count):
    return -sum((n / count) * math.log2(n / count) for n in counts if n) if count else 0.0


def _symbol_summary(values):
    counts = Counter(values)
    return {"count": sum(counts.values()), "unique": len(counts),
            "entropy_bits_per_symbol": _entropy(counts.values(), sum(counts.values()))}


def _numeric_summary(values):
    counts = Counter(values)
    count = sum(counts.values())
    if not count:
        return {"count": 0, "unique": 0, "entropy_bits_per_symbol": 0.0}
    total = sum(value * frequency for value, frequency in counts.items())
    squares = sum(value * value * frequency for value, frequency in counts.items())
    mean_absolute = sum(abs(value) * frequency for value, frequency in counts.items()) / count
    return {"count": count, "minimum": min(counts), "maximum": max(counts),
            "mean": total / count, "mean_absolute": mean_absolute,
            "rms": math.sqrt(squares / count), "unique": len(counts),
            "entropy_bits_per_symbol": _entropy(counts.values(), count)}


def _scaled_integer_summary(values):
    scale_power = max((value.as_integer_ratio()[1].bit_length() - 1 for value in values), default=0)
    minimum = maximum = None
    for value in values:
        numerator, denominator = value.as_integer_ratio()
        scaled = numerator << (scale_power - denominator.bit_length() + 1)
        minimum = scaled if minimum is None else min(minimum, scaled)
        maximum = scaled if maximum is None else max(maximum, scaled)
    minimum = minimum or 0
    maximum = maximum or 0
    bits = 1
    while minimum < -(1 << (bits - 1)) or maximum > (1 << (bits - 1)) - 1:
        bits += 1
    return {"exact_scale": f"2^{scale_power}", "minimum_integer": minimum,
            "maximum_integer": maximum, "signed_bit_width": bits}


def characterize(raw, mask=None, width=None, height=None):
    """Describe valid samples and exact bit/residual behavior for Float32 bytes."""
    if len(raw) % 4:
        raise ValueError("Float32 byte length must be divisible by four")
    count = len(raw) // 4
    if mask is None:
        mask = bytes([255]) * count
    if len(mask) != count:
        raise ValueError("mask length must match Float32 sample count")
    if width is None:
        width = count
    if height is None:
        if width <= 0 or count % width:
            raise ValueError("width must divide Float32 sample count")
        height = count // width
    if width * height != count:
        raise ValueError("width and height must match Float32 sample count")
    bits = struct.unpack("<" + "I" * count, raw)
    numbers = struct.unpack("<" + "f" * count, raw)
    valid = [mask[index] != 0 for index in range(count)]
    valid_bits = [bits[index] for index in range(count) if valid[index]]
    valid_values = [numbers[index] for index in range(count) if valid[index]]
    finite = [value for value in valid_values if math.isfinite(value)]
    exponent_counts = [0] * 256
    mantissa_popcount_counts = [0] * 24
    mantissa_trailing_zero_counts = [0] * 24
    for word in valid_bits:
        exponent_counts[(word >> 23) & 0xFF] += 1
        mantissa = word & 0x7FFFFF
        mantissa_popcount_counts[mantissa.bit_count()] += 1
        mantissa_trailing_zero_counts[23 if mantissa == 0 else (mantissa & -mantissa).bit_length() - 1] += 1

    def pairs(dx, dy):
        for y in range(height):
            for x in range(width):
                x2, y2 = x + dx, y + dy
                if x2 < width and y2 < height:
                    a, b = y * width + x, y2 * width + x2
                    if valid[a] and valid[b] and math.isfinite(numbers[a]) and math.isfinite(numbers[b]):
                        yield a, b

    def second_differences(dx, dy):
        for y in range(height):
            for x in range(width):
                x2, y2 = x + 2 * dx, y + 2 * dy
                if x2 < width and y2 < height:
                    a, b, c = y * width + x, (y + dy) * width + x + dx, y2 * width + x2
                    if all(valid[i] and math.isfinite(numbers[i]) for i in (a, b, c)):
                        yield numbers[a] - 2 * numbers[b] + numbers[c]

    def differences(dx, dy):
        for a, b in pairs(dx, dy):
            yield numbers[b] - numbers[a]

    def xor_residuals(dx, dy):
        for a, b in pairs(dx, dy):
            yield bits[b] ^ bits[a]

    H = (1, 0)
    V = (0, 1)
    return {
        "count": count, "valid_count": sum(valid), "nodata_count": count - sum(valid),
        "finite_valid_count": len(finite),
        "nan_valid_count": sum(math.isnan(value) for value in valid_values),
        "positive_infinity_valid_count": sum(value == math.inf for value in valid_values),
        "negative_infinity_valid_count": sum(value == -math.inf for value in valid_values),
        "positive_zero_valid_count": sum(word == 0 for word in valid_bits),
        "negative_zero_valid_count": sum(word == 0x80000000 for word in valid_bits),
        "unique_valid_bit_patterns": len(set(valid_bits)),
        "valid_minimum": min(finite) if finite else None,
        "valid_maximum": max(finite) if finite else None,
        "exponent_counts_valid": exponent_counts,
        "mantissa_popcount_counts_valid": mantissa_popcount_counts,
        "mantissa_trailing_zero_counts_valid": mantissa_trailing_zero_counts,
        "exact_integer_scaling_valid_finite": _scaled_integer_summary(finite),
        "differences": {
            "horizontal": _numeric_summary(differences(*H)),
            "vertical": _numeric_summary(differences(*V)),
            "horizontal_second_order": _numeric_summary(second_differences(*H)),
            "vertical_second_order": _numeric_summary(second_differences(*V)),
        },
        "xor_residuals": {
            "horizontal": _symbol_summary(xor_residuals(*H)),
            "vertical": _symbol_summary(xor_residuals(*V)),
        },
    }


def _xor_previous(raw):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    previous = 0
    for index, word in enumerate(words):
        struct.pack_into("<I", out, index * 4, word ^ previous)
        previous = word
    return bytes(out)


def _unxor_previous(raw):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw)
    out = bytearray(len(raw))
    previous = 0
    for index, delta in enumerate(words):
        previous ^= delta
        struct.pack_into("<I", out, index * 4, previous)
    return bytes(out)


def _shuffle(raw):
    count = len(raw) // 4
    return bytes(raw[index * 4 + lane] for lane in range(4) for index in range(count))


def _unshuffle(raw):
    count = len(raw) // 4
    out = bytearray(len(raw))
    for lane in range(4):
        out[lane::4] = raw[lane * count:(lane + 1) * count]
    return bytes(out)


def _frame(codec, width, height, payload, mask):
    count = width * height
    header = _HEADER.pack(_MAGIC, codec, width, height, count * 4, len(mask), len(payload))
    body = header + payload + mask
    return body + struct.pack("<I", zlib.crc32(body))


def screen_candidate(raw, name, width=None, height=None, mask=None, level=6):
    if len(raw) % 4:
        raise ValueError("Float32 byte length must be divisible by four")
    count = len(raw) // 4
    width = count if width is None else width
    height = 1 if height is None else height
    if width <= 0 or height <= 0 or width * height != count:
        raise ValueError("block dimensions must match Float32 samples")
    if mask is None:
        mask = bytes([255]) * count
    if len(mask) != count:
        raise ValueError("mask length must match block dimensions")
    if name == "zlib":
        data = raw
    elif name == "byte-shuffle+zlib":
        data = _shuffle(raw)
    elif name == "xor-previous+zlib":
        data = _xor_previous(raw)
    else:
        raise ValueError("unknown screening candidate")
    return _frame(_CODEC_IDS[name], width, height, zlib.compress(data, level), mask)

def screen(raw, width=None, height=None, mask=None, level=6):
    """Return complete block frames with dimensions and validity masks."""
    count = len(raw) // 4
    width = count if width is None else width
    height = 1 if height is None else height
    if mask is None:
        mask = bytes([255]) * count
    return {name: screen_candidate(raw, name, width, height, mask, level)
            for name in _CODEC_IDS}


def decode(frame):
    if len(frame) < _HEADER.size + 4:
        raise ValueError("truncated frame")
    header = frame[:_HEADER.size]
    magic, codec, width, height, raw_size, mask_size, payload_size = _HEADER.unpack(header)
    if (magic != _MAGIC or codec not in (0, 1, 2) or width <= 0 or height <= 0
            or raw_size != width * height * 4 or mask_size != width * height):
        raise ValueError("invalid frame metadata")
    expected = _HEADER.size + payload_size + mask_size + 4
    if len(frame) != expected:
        raise ValueError("invalid frame length")
    payload_end = _HEADER.size + payload_size
    payload = frame[_HEADER.size:payload_end]
    mask = frame[payload_end:-4]
    if struct.unpack("<I", frame[-4:])[0] != zlib.crc32(header + payload + mask):
        raise ValueError("frame checksum mismatch")
    try:
        inflater = zlib.decompressobj()
        data = inflater.decompress(payload, raw_size + 1)
        if len(data) > raw_size or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
            raise ValueError("decoded size mismatch")
    except zlib.error as error:
        raise ValueError("invalid compressed payload") from error
    if len(data) != raw_size:
        raise ValueError("decoded size mismatch")
    if codec == 1:
        data = _unshuffle(data)
    elif codec == 2:
        data = _unxor_previous(data)
    return {"width": width, "height": height, "sample": data, "mask": mask}
