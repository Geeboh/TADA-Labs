"""Private FRX experiment: FRA1-selected predictors with one residual code."""

import struct
from zlib import crc32

from . import codec
from .atlas import tables
from .decoder import MAX_OUTPUT

_HEADER = struct.Struct(">4sIH")
_RECORD = struct.Struct(">BBH")
_U32 = struct.Struct(">I")
HEADER_SIZE = _HEADER.size + _U32.size
RECORD_SIZE = _RECORD.size + _U32.size
_MAGIC = b"FRX\x01"


def _bits(residuals):
    return sum(2 * (value + 1).bit_length() - 1 for value in residuals)


def _pack(residuals, bits):
    value = 0
    for residual in residuals:
        code = residual + 1
        width = 2 * code.bit_length() - 1
        value = (value << width) | code
    padding = (-bits) % 8
    return value << padding, padding


def _get_bit(data, position):
    return (data[position // 8] >> (7 - position % 8)) & 1


def _unpack(data, count):
    available = len(data) * 8
    position = 0
    values = []
    for _ in range(count):
        zeros = 0
        while position < available and not _get_bit(data, position):
            position += 1
            zeros += 1
            if zeros > 8:
                raise ValueError("invalid Exp-Golomb prefix")
        if position == available:
            raise ValueError("truncated Exp-Golomb residual")
        position += 1
        code = 1
        for _ in range(zeros):
            if position == available:
                raise ValueError("truncated Exp-Golomb residual")
            code = (code << 1) | _get_bit(data, position)
            position += 1
        residual = code - 1
        if residual > 255:
            raise ValueError("residual exceeds byte domain")
        values.append(residual)
    padding = available - position
    if padding > 7 or any(_get_bit(data, i) for i in range(position, available)):
        raise ValueError("invalid Exp-Golomb padding")
    return values


def encode(data: bytes, *, ids: tuple[int, ...] = codec.DEFAULT_IDS,
           block_size: int = 1024, trace=None) -> bytes:
    """Encode with the frozen FRA1 selector; raw-fallback when code is not smaller."""
    if type(data) is not bytes or len(data) > MAX_OUTPUT:
        raise ValueError("expected bytes within FRX size cap")
    if type(block_size) is not int or not 1 <= block_size <= 65535:
        raise ValueError("invalid block size")
    maps = tables()
    if (any(type(i) is not int or not 0 <= i < len(maps) for i in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("expected distinct atlas IDs")

    header = _HEADER.pack(_MAGIC, len(data), block_size)
    packet = bytearray(header + _U32.pack(crc32(header)))
    ordered = sorted(ids)
    for index, offset in enumerate(range(0, len(data), block_size)):
        block = data[offset:offset + block_size]
        winner, best, residuals = None, len(block), b""
        for code in ordered:
            size, _, candidate = codec._evaluate(block, maps[code], None)
            if size < best:
                winner, best, residuals = code, size, candidate

        if winner is not None and not residuals:
            payload, mode, code = block[:1], 1, winner
            components, name = {"seed": 1}, "exact"
        else:
            bits = _bits(residuals) if winner is not None else 0
            payload_size = 1 + (bits + 7) // 8 if winner is not None else len(block)
            if winner is not None and payload_size < len(block):
                packed, padding = _pack(residuals, bits)
                packed_bytes = packed.to_bytes((bits + padding) // 8, "big")
                payload = block[:1] + packed_bytes
                mode, code = 2, winner
                components = {"seed": 1, "residual_bits": bits,
                              "padding_bits": padding, "packed_residuals": len(packed_bytes)}
                name = "exp-golomb"
            else:
                payload = block
                mode, code = 0, 0
                components = {"raw": len(block)}
                name = "raw"

        record = _RECORD.pack(mode, code, len(payload)) + payload
        packet_offset = len(packet)
        packet.extend(record)
        packet.extend(_U32.pack(crc32(header + _U32.pack(index) + record)))
        if trace is not None:
            header_bytes = HEADER_SIZE if index == 0 else 0
            trace({"block": index, "offset": offset, "input_bytes": len(block),
                   "packet_offset": packet_offset, "header_bytes": header_bytes,
                   "record_bytes": RECORD_SIZE, "payload_bytes": len(payload),
                   "total_bytes": header_bytes + RECORD_SIZE + len(payload),
                   "mode": name, "id": winner if mode else None,
                   "selected_id": winner,
                   "components": components})
    return bytes(packet)


def _header(packet, limit):
    if type(limit) is not int or not 0 <= limit <= MAX_OUTPUT:
        raise ValueError("invalid output limit")
    if type(packet) is not bytes or len(packet) < HEADER_SIZE:
        raise ValueError("missing FRX header")
    magic, size, step = _HEADER.unpack_from(packet)
    if magic != _MAGIC or step == 0 or size > MAX_OUTPUT:
        raise ValueError("invalid FRX header")
    header = packet[:_HEADER.size]
    if crc32(header) != _U32.unpack_from(packet, _HEADER.size)[0]:
        raise ValueError("header checksum mismatch")
    return header, size, step


def _restore(mode, code, n, payload):
    if mode == 0:
        if code or len(payload) != n:
            raise ValueError("invalid raw record")
        return payload
    if mode not in (1, 2) or code > 240 or not 0 < len(payload) < n:
        raise ValueError("invalid residual record")
    if mode == 1:
        if len(payload) != 1:
            raise ValueError("invalid exact record")
        mapping = tables()[code]
        output = bytearray(payload)
        for _ in range(1, n):
            output.append(mapping[output[-1]])
        return bytes(output)
    residuals = _unpack(payload[1:], n - 1)
    mapping = tables()[code]
    output = bytearray(payload[:1])
    for residual in residuals:
        delta = (residual >> 1) ^ -(residual & 1)
        output.append((mapping[output[-1]] + delta) & 255)
    return bytes(output)

def _read(packet, header, index, position, n):
    if (type(position) is not int or position < HEADER_SIZE
            or position + RECORD_SIZE > len(packet)):
        raise ValueError("truncated or misplaced block")
    mode, code, length = _RECORD.unpack_from(packet, position)
    end = position + _RECORD.size + length
    if not 0 < length <= n or end + _U32.size > len(packet):
        raise ValueError("invalid block length")
    check = crc32(packet[position:end], crc32(header + _U32.pack(index)))
    if _U32.unpack_from(packet, end)[0] != check:
        raise ValueError("record checksum mismatch")
    return _restore(mode, code, n, packet[position + _RECORD.size:end]), end + _U32.size


def decode_block(packet: bytes, index: int, packet_offset: int, *,
                 max_output: int = MAX_OUTPUT) -> bytes:
    """Verify and decode one block at an externally supplied packet offset."""
    header, size, step = _header(packet, max_output)
    if type(index) is not int or not 0 <= index < (size + step - 1) // step:
        raise ValueError("invalid block index")
    n = min(step, size - index * step)
    if n > max_output:
        raise ValueError("block exceeds output limit")
    return _read(packet, header, index, packet_offset, n)[0]


def decode(packet: bytes, *, max_output: int = MAX_OUTPUT) -> bytes:
    """Decode one complete verified FRX object; reject trailing data."""
    header, size, step = _header(packet, max_output)
    if size > max_output:
        raise ValueError("declared size exceeds output limit")
    count = (size + step - 1) // step
    if not HEADER_SIZE + count * (RECORD_SIZE + 1) <= len(packet) <= (
            HEADER_SIZE + count * RECORD_SIZE + size):
        raise ValueError("invalid overall length")
    position = HEADER_SIZE
    output = bytearray()
    for index in range(count):
        n = min(step, size - index * step)
        block, position = _read(packet, header, index, position, n)
        output.extend(block)
    if position != len(packet):
        raise ValueError("trailing packet data")
    return bytes(output)
