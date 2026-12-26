"""Standalone FRA1 reference decoder. No encoder, atlas files or model state."""

import struct
from functools import lru_cache
from zlib import crc32

_HEADER = struct.Struct(">4sIH")
_RECORD = struct.Struct(">BBH")
_U32 = struct.Struct(">I")
HEADER_SIZE = _HEADER.size + _U32.size
RECORD_SIZE = _RECORD.size + _U32.size
MAX_OUTPUT = 64 * 1024 * 1024


def _primitive(op, x):
    if op == 0:
        return x
    if op == 1:
        return (x + 1) % 256
    if op == 2:
        return (x - 1) % 256
    if op == 3:
        return 255 ^ x
    if op == 4:
        return x * 2 % 256 + x // 128
    if op == 5:
        return x // 2 + 128 * (x % 2)
    if op == 6:
        return x ^ (x // 2)
    if op in (7, 14):
        result = 0
        for k in range(8):
            result ^= x >> k if op == 7 else x << k
        return result & 255
    if op == 8:
        return x ^ 128
    if op == 9:
        return x // 16 + 16 * (x % 16)
    if op == 10:
        return sum(((x >> k) & 1) << (7 - k) for k in range(8))
    if op == 11:
        return (3 * x) % 256
    if op == 12:
        return (171 * x) % 256
    if op == 13:
        return (x ^ (2 * x)) % 256
    if op == 15:
        return x ^ 85
    raise ValueError("unknown primitive")


@lru_cache(maxsize=241)
def _translation(code):
    if code < 16:
        return bytes(_primitive(code, x) for x in range(256))
    first, second = divmod(code - 16, 15)
    left, right = _translation(first + 1), _translation(second + 1)
    return bytes(right[y] for y in left)


def _header(packet, limit):
    if type(limit) is not int or not 0 <= limit <= MAX_OUTPUT:
        raise ValueError("invalid output limit")
    if type(packet) is not bytes or len(packet) < HEADER_SIZE:
        raise ValueError("missing FRA1 header")
    magic, size, step = _HEADER.unpack_from(packet)
    if magic != b"FRA\x01" or step == 0 or size > MAX_OUTPUT:
        raise ValueError("invalid FRA1 header")
    header = packet[:_HEADER.size]
    if crc32(header) != _U32.unpack_from(packet, _HEADER.size)[0]:
        raise ValueError("header checksum mismatch")
    return header, size, step


def _exceptions(mode, n, body):
    """Yield validated positions and literal values in increasing order."""
    if mode == 2:
        stride = 2 if n <= 256 else 3
        if not body or len(body) % stride:
            raise ValueError("bad sparse length")
        previous = 0
        for pos in range(0, len(body), stride):
            index = int.from_bytes(body[pos:pos + stride - 1], "big")
            if not previous < index < n:
                raise ValueError("bad sparse index")
            yield index, body[pos + stride - 1]
            previous = index
    else:
        count = (n - 1 + 7) // 8
        bitmap, literals = body[:count], body[count:]
        if not literals or sum(x.bit_count() for x in bitmap) != len(literals):
            raise ValueError("bad bitmap length")
        if (n - 1) % 8 and bitmap[-1] >> ((n - 1) % 8):
            raise ValueError("bad bitmap padding")
        k = 0
        for j in range(n - 1):
            if (bitmap[j // 8] >> (j % 8)) & 1:
                yield j + 1, literals[k]
                k += 1


def _restore(mode, code, n, payload):
    if mode == 0:
        if code or len(payload) != n:
            raise ValueError("invalid raw record")
        return payload
    if mode > 10 or code > 240 or not 0 < len(payload) < n:
        raise ValueError("invalid predictor record")
    mapping = _translation(code)
    out = bytearray(payload[:1])
    body = payload[1:]
    if mode == 1:
        if body:
            raise ValueError("unexpected exact data")
        for _ in range(1, n):
            out.append(mapping[out[-1]])
    elif mode in (2, 3):
        for index, value in _exceptions(mode, n, body):
            while len(out) < index:
                out.append(mapping[out[-1]])
            if value == mapping[out[-1]]:
                raise ValueError("redundant exception")
            out.append(value)
        while len(out) < n:
            out.append(mapping[out[-1]])
    else:
        width = mode - 3
        bits = width * (n - 1)
        if len(body) != (bits + 7) // 8 or (bits % 8 and body[-1] >> (bits % 8)):
            raise ValueError("bad residual length or padding")
        mask = (1 << width) - 1
        for bit in range(0, bits, width):
            pos, shift = divmod(bit, 8)
            packed = body[pos]
            if shift + width > 8:
                packed |= body[pos + 1] << 8
            codeword = (packed >> shift) & mask
            delta = (codeword >> 1) ^ -(codeword & 1)
            out.append((mapping[out[-1]] + delta) % 256)
    return bytes(out)


def _read(packet, header, index, pos, n):
    if type(pos) is not int or pos < HEADER_SIZE or pos + RECORD_SIZE > len(packet):
        raise ValueError("truncated or misplaced block")
    mode, code, length = _RECORD.unpack_from(packet, pos)
    end = pos + _RECORD.size + length
    if not 0 < length <= n or end + 4 > len(packet):
        raise ValueError("invalid block length")
    check = crc32(packet[pos:end], crc32(header + _U32.pack(index)))
    if _U32.unpack_from(packet, end)[0] != check:
        raise ValueError("record checksum mismatch")
    return _restore(mode, code, n, packet[pos + _RECORD.size:end]), end + 4


def decode_block(packet: bytes, index: int, packet_offset: int, *,
                 max_output: int = MAX_OUTPUT) -> bytes:
    """Check and read exactly one block at an externally supplied byte offset."""
    header, size, step = _header(packet, max_output)
    if type(index) is not int or not 0 <= index < (size + step - 1) // step:
        raise ValueError("invalid block index")
    n = min(step, size - index * step)
    if n > max_output:
        raise ValueError("block exceeds output limit")
    return _read(packet, header, index, packet_offset, n)[0]


def decode(packet: bytes, *, max_output: int = MAX_OUTPUT) -> bytes:
    """Return one complete verified object, rejecting trailing bytes."""
    header, size, step = _header(packet, max_output)
    if size > max_output:
        raise ValueError("declared size exceeds output limit")
    count = (size + step - 1) // step
    if not HEADER_SIZE + count * (RECORD_SIZE + 1) <= len(packet) <= (
            HEADER_SIZE + count * RECORD_SIZE + size):
        raise ValueError("invalid overall length")
    pos = HEADER_SIZE
    out = bytearray()
    for i in range(count):
        n = min(step, size - i * step)
        chunk, pos = _read(packet, header, i, pos, n)
        out.extend(chunk)
    if pos != len(packet):
        raise ValueError("trailing packet data")
    return bytes(out)
