"""FRA1 experimental encoder. Trials change search effort, never decoder state."""

from struct import pack
from zlib import crc32

from .atlas import tables
from .decoder import HEADER_SIZE, MAX_OUTPUT, RECORD_SIZE, decode, decode_block

__all__ = ("encode", "decode", "decode_block", "HEADER_SIZE", "RECORD_SIZE",
           "DEFAULT_IDS", "MAX_OUTPUT")
DEFAULT_IDS = (0, 1, 2, 3, 4, 5)
_MODES = ("raw", "exact", "sparse", "bitmap") + ("bits",) * 7
# Signed circular difference -> unsigned zigzag. -128 maps to 255.
_ZIGZAG = bytes(2 * x if x < 128 else 511 - 2 * x for x in range(256))


def _evaluate(block, mapping, trial):
    n = len(block)
    actual = block[1:]
    predicted = block[:-1].translate(mapping)
    if predicted == actual:
        residuals = b""
        errors = width = 0
        mode, length = 1, 1
    else:
        residuals = bytes((y - p) & 255 for y, p in zip(actual, predicted)).translate(_ZIGZAG)
        errors = n - 1 - residuals.count(0)
        width = max(residuals).bit_length()
        mode, length = 2, 1 + errors * (2 if n <= 256 else 3)
        bitmap_length = 1 + (n - 1 + 7) // 8 + errors
        if bitmap_length < length:
            mode, length = 3, bitmap_length
        packed_length = 1 + (width * (n - 1) + 7) // 8
        if width < 8 and packed_length < length:
            mode, length = 3 + width, packed_length
    if trial is not None:
        trial.update(mode=_MODES[mode], payload_bytes=length, errors=errors, width=width)
    return length, mode, residuals


def _payload(block, mode, residuals):
    if mode == 0:
        return block, {"raw": len(block)}
    if mode == 1:
        return block[:1], {"seed": 1}
    if mode == 2:
        width = 1 if len(block) <= 256 else 2
        payload = bytearray(block[:1])
        for i, r in enumerate(residuals, 1):
            if r:
                payload.extend(i.to_bytes(width, "big"))
                payload.append(block[i])
        count = (len(payload) - 1) // (width + 1)
        parts = {"seed": 1, "indices": count * width, "literals": count}
        return bytes(payload), parts
    if mode == 3:
        bitmap = bytearray((len(residuals) + 7) // 8)
        literals = bytearray()
        for j, r in enumerate(residuals):
            if r:
                bitmap[j // 8] |= 1 << (j % 8)
                literals.append(block[j + 1])
        parts = {"seed": 1, "bitmap": len(bitmap), "literals": len(literals)}
        return block[:1] + bitmap + literals, parts
    width = mode - 3
    packed = bytearray()
    bits = pending = 0
    for value in residuals:
        pending |= value << bits
        bits += width
        if bits >= 8:
            packed.append(pending & 255)
            pending >>= 8
            bits -= 8
    if bits:
        packed.append(pending)
    return block[:1] + packed, {"seed": 1, "residuals": len(packed)}


def encode(data: bytes, *, ids: tuple[int, ...] = DEFAULT_IDS,
           block_size: int = 1024, trace=None) -> bytes:
    """Emit the smallest payload found per block, charging all framing.

    A trace callback receives one JSON-ready event per block. An empty set of
    candidates forces raw records. Ties favour raw, then lower program ID.
    """
    if type(data) is not bytes or len(data) > MAX_OUTPUT:
        raise ValueError("expected bytes within FRA1 size cap")
    if type(block_size) is not int or not 1 <= block_size <= 65535:
        raise ValueError("invalid block size")
    maps = tables()
    if (any(type(i) is not int or not 0 <= i < len(maps) for i in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("expected distinct atlas IDs")
    ordered = sorted(ids)
    header = pack(">4sIH", b"FRA\x01", len(data), block_size)
    packet = bytearray(header + pack(">I", crc32(header)))
    for i, offset in enumerate(range(0, len(data), block_size)):
        block = data[offset:offset + block_size]
        winner, best, mode, residuals = None, len(block), 0, b""
        trials = []
        for code in ordered:
            trial = {"id": code} if trace is not None else None
            size, method, diffs = _evaluate(block, maps[code], trial)
            if trial is not None:
                trials.append(trial)
            if size < best:
                winner, best, mode, residuals = code, size, method, diffs
        payload, parts = _payload(block, mode, residuals)
        if len(payload) != best:
            raise RuntimeError("candidate length drift")
        record = pack(">BBH", mode, winner or 0, best) + payload
        position = len(packet)
        packet.extend(record)
        packet.extend(pack(">I", crc32(header + pack(">I", i) + record)))
        if trace is not None:
            for trial in trials:
                delta = trial["payload_bytes"] - best
                trial["delta_bytes"] = delta
                trial["decision"] = ("winner" if trial["id"] == winner
                                     else "larger" if delta else "tie")
            overhead = HEADER_SIZE if i == 0 else 0
            trace(dict(block=i, offset=offset, input_bytes=len(block),
                       packet_offset=position, header_bytes=overhead,
                       record_bytes=RECORD_SIZE, payload_bytes=best,
                       total_bytes=overhead + RECORD_SIZE + best,
                       mode=_MODES[mode], id=winner, components=parts, trials=trials))
    return bytes(packet)
