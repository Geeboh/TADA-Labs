"""Exact fixed-point Float32 block frames and integer residual bit packing."""

import math
import struct
import zlib

_HEADER = struct.Struct("<4sBIIbBqI")
_MAGIC = b"NEX1"
_PREDICTORS = {"none": 0, "horizontal": 1, "vertical": 2, "lorenzo": 3}
_ID_PREDICTORS = {value: key for key, value in _PREDICTORS.items()}
_MAX_BITS = 64


def _signed_width(minimum, maximum):
    width = 1
    while minimum < -(1 << (width - 1)) or maximum > (1 << (width - 1)) - 1:
        width += 1
    return width


def _unsigned_width(maximum):
    return max(1, maximum.bit_length())


def _reject(reason):
    return {"accepted": False, "reason": reason, "frame": None}


def _pack_unsigned(values, width):
    if not 1 <= width <= _MAX_BITS:
        raise ValueError("invalid bit width")
    output = bytearray((len(values) * width + 7) // 8)
    bit = 0
    limit = 1 << width
    for value in values:
        if not 0 <= value < limit:
            raise ValueError("integer does not fit bit width")
        remaining = width
        shift = 0
        while remaining:
            byte_index, offset = divmod(bit, 8)
            take = min(remaining, 8 - offset)
            output[byte_index] |= ((value >> shift) & ((1 << take) - 1)) << offset
            bit += take
            shift += take
            remaining -= take
    return bytes(output)


def _unpack_unsigned(data, count, width):
    if not 1 <= width <= _MAX_BITS or count < 0:
        raise ValueError("invalid bit width or count")
    expected = (count * width + 7) // 8
    if len(data) != expected:
        raise ValueError("packed payload length mismatch")
    values = []
    bit = 0
    for _ in range(count):
        value = 0
        shift = 0
        remaining = width
        while remaining:
            byte_index, offset = divmod(bit, 8)
            take = min(remaining, 8 - offset)
            value |= ((data[byte_index] >> offset) & ((1 << take) - 1)) << shift
            bit += take
            shift += take
            remaining -= take
        values.append(value)
    if count * width % 8 and data and data[-1] >> (count * width % 8):
        raise ValueError("nonzero padding bits")
    return values


def _predict(values, width, height, mode):
    result = []
    for y in range(height):
        for x in range(width):
            i = y * width + x
            left = values[i - 1] if x else 0
            up = values[i - width] if y else 0
            if mode == "horizontal":
                prediction = left
            elif mode == "vertical":
                prediction = up
            elif mode == "lorenzo":
                prediction = left + up - (values[i - width - 1] if x and y else 0)
            else:
                prediction = 0
            result.append(values[i] - prediction)
    return result


def _inverse(residuals, width, height, mode):
    values = []
    for y in range(height):
        for x in range(width):
            i = y * width + x
            left = values[i - 1] if x else 0
            up = values[i - width] if y else 0
            if mode == "horizontal":
                prediction = left
            elif mode == "vertical":
                prediction = up
            elif mode == "lorenzo":
                prediction = left + up - (values[i - width - 1] if x and y else 0)
            else:
                prediction = 0
            values.append(residuals[i] + prediction)
    return values


def encode(raw, width, height, mask=None, predictor="lorenzo", max_bits=64):
    """Return accepted frame or explicit fallback reason; bytes are little-endian Float32."""
    if predictor not in _PREDICTORS:
        return _reject("unknown predictor")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return _reject("dimensions must be positive integers")
    if width * height > 0xFFFFFFFF or len(raw) != width * height * 4:
        return _reject("dimensions do not match Float32 byte length")
    if not isinstance(max_bits, int) or not 1 <= max_bits <= _MAX_BITS:
        return _reject("max_bits must be in 1..64")
    count = width * height
    if mask is None:
        mask = bytes([255]) * count
    if len(mask) != count:
        return _reject("mask length does not match dimensions")
    words = struct.unpack("<" + "I" * count, raw)
    values = struct.unpack("<" + "f" * count, raw)
    if any(not mask[i] or not math.isfinite(values[i]) or words[i] == 0x80000000
           for i in range(count)):
        return _reject("masked, non-finite, or negative-zero sample requires raw fallback")
    ratios = [value.as_integer_ratio() for value in values]
    scale_power = max((denominator.bit_length() - 1 for _, denominator in ratios), default=0)
    integers = [numerator << (scale_power - denominator.bit_length() + 1)
                for numerator, denominator in ratios]
    offset = min(integers)
    unsigned = [value - offset for value in integers]
    if predictor == "none":
        residuals = unsigned
        signed = False
        bits = _unsigned_width(max(unsigned, default=0))
    else:
        residuals = _predict(unsigned, width, height, predictor)
        signed = True
        bits = _signed_width(min(residuals, default=0), max(residuals, default=0))
    if scale_power > 127:
        return _reject("fixed-point scale exponent exceeds signed frame field")
    if bits > max_bits:
        return _reject(f"required bit width {bits} exceeds practical limit {max_bits}")
    if not -(1 << 63) <= offset < (1 << 63):
        return _reject("fixed-point offset exceeds signed 64-bit frame limit")
    if signed:
        mapped = [(value << 1) ^ (value >> (bits - 1)) for value in residuals]
        if any(value >= 1 << bits for value in mapped):
            return _reject("signed residual mapping exceeds bit width")
    else:
        mapped = residuals
    payload = _pack_unsigned(mapped, bits)
    header = _HEADER.pack(_MAGIC, _PREDICTORS[predictor], width, height,
                          scale_power, bits, offset, len(payload))
    body = header + payload
    frame = body + struct.pack("<I", zlib.crc32(body))
    return {"accepted": True, "reason": None, "frame": frame,
            "scale_power": scale_power, "offset": offset, "bit_width": bits,
            "predictor": predictor, "signed_residuals": signed}


def decode(frame):
    """Decode exact fixed-point frame to original little-endian Float32 bytes."""
    if len(frame) < _HEADER.size + 4:
        raise ValueError("truncated frame")
    header = frame[:_HEADER.size]
    magic, predictor_id, width, height, scale_power, bits, offset, payload_size = _HEADER.unpack(header)
    if (magic != _MAGIC or predictor_id not in _ID_PREDICTORS or width <= 0 or height <= 0
            or width * height > 0xFFFFFFFF or not 0 <= scale_power <= 149
            or bits < 1 or bits > _MAX_BITS):
        raise ValueError("invalid frame metadata")
    if len(frame) < _HEADER.size + payload_size + 4:
        raise ValueError("truncated frame")
    if len(frame) != _HEADER.size + payload_size + 4:
        raise ValueError("invalid frame length")
    if struct.unpack("<I", frame[-4:])[0] != zlib.crc32(frame[:-4]):
        raise ValueError("frame checksum mismatch")
    count = width * height
    values = _unpack_unsigned(frame[_HEADER.size:-4], count, bits)
    mode = _ID_PREDICTORS[predictor_id]
    if mode != "none":
        signed = [(value >> 1) ^ -(value & 1) for value in values]
        integers = _inverse(signed, width, height, mode)
    else:
        integers = values
    integers = [value + offset for value in integers]
    denominator_shift = scale_power
    packed = []
    for integer in integers:
        value = math.ldexp(integer, -denominator_shift)
        try:
            packed.append(struct.pack("<f", value))
        except OverflowError as error:
            raise ValueError("decoded value outside Float32 range") from error
    raw = b"".join(packed)
    # Repack validation prevents silently accepting values not exactly represented at this scale.
    for word, integer in zip(struct.unpack("<" + "I" * count, raw), integers):
        value = struct.unpack("<f", struct.pack("<I", word))[0]
        if not math.isfinite(value) or value.as_integer_ratio()[0] << (scale_power - (value.as_integer_ratio()[1].bit_length() - 1)) != integer:
            raise ValueError("decoded fixed-point value is not exactly representable")
    return {"width": width, "height": height, "sample": raw}
