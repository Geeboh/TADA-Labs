"""Finite geometry, layout and mask comparisons on synthetic observations.

The five storage probes use the eight-byte atlas envelope (profile, selector,
item count and CRC). Each frame is independent and includes its own side data.
No shape label, mask or missing observation is inferred from a fixture name.
"""
from itertools import combinations
from random import Random

from .atlas_radix import _frame, _pack, _read, _unpack

TOPICS = {
    "URO-26": ("UKR", "Dihedral reuse of binary shapes", "Bs", "LAB-F01, FRA-01, LAB-002"),
    "URO-27": ("RA", "Row boundaries versus occupied cells", "Bs", "LAB-F01, LAB-002"),
    "URO-41": ("RA", "Folding a byte stream before prediction", "Bs", "FRA-01, LAB-003"),
    "URO-82": ("RA", "Adaptive mask polarity", "Bs", "LAB-001, LAB-002"),
    "URO-89": ("RA", "Missing edges of labelled graphs", "Bs", "LAB-F01, LAB-004"),
    "URO-95": ("CE", "Propagating masks through neighbourhood queries", "compute", "LAB-001, LAB-003"),
}
CONTRACTS = {
    "URO-26": dict(
        domain="Three sets of 32 binary 8×8 tiles with transformed, identical or unrelated shapes.",
        semantics="Local exact dictionary versus canonical dictionary and three pose bits per reference.",
        limits="Both force dictionary coding. A raw frame costs 264 bytes. No near matches or scaling."),
    "URO-27": dict(
        domain="Four 32×16 occupancy grids including a hole and an alternating grid.",
        semantics="Packed cells versus a row count and ordered toggle positions, one byte per field.",
        limits="Force boundaries even on fragmented rows. Starting state is empty on every row."),
    "URO-41": dict(
        domain="Four streams of 512 bytes, including a period outside the candidate set.",
        semantics="Previous byte versus any power-of-two vertical stride up to 256. Both allow raw.",
        limits="Price initial row and packed modular differences. No search time saving assumed."),
    "URO-82": dict(
        domain="One 256-bit validity mask at each possible weight, equal weight per frame.",
        semantics="Bitmap or positive positions versus also allowing negative positions. Exact masks only.",
        limits="Eight-bit positions and one count byte. No sample payload, hidden values or missingness inference."),
    "URO-89": dict(
        domain="Four simple undirected graphs with 16 labelled vertices, including isolates.",
        semantics="List edges versus list missing edges. Recover every edge and compute degrees from the list.",
        limits="Both force one byte per listed pair. A packed upper triangle costs 23 framed bytes."),
    "URO-95": dict(
        domain="16×16 byte grid with a separate validity mask and four sets of requested centres.",
        semantics="Exact clipped 3×3 valid sums and counts via horizontal then vertical reductions.",
        limits="Count reduction calls only. Compare eager evaluation to backwards demand propagation. "
               "Mask planning and memory costs are outside this count. Empty support stays distinct from valid zero."),
}


def _pose(tile, code):
    # Flip rows first if requested, then rotate clockwise in quarter turns.
    rows = [f"{v:08b}" for v in tile]
    if code & 4:
        rows.reverse()
    for _ in range(code & 3):
        rows = list(zip(*reversed(rows)))
    return bytes(int("".join(row), 2) for row in rows)


def _dictionary(tiles, canonical):
    book, refs = {}, []
    for tile in tiles:
        forms = [_pose(tile, k) for k in range(8)] if canonical else [tile]
        base = min(forms)
        index = book.setdefault(base, len(book))
        # Reflected poses are involutions. Undo pure rotations in reverse.
        k = forms.index(base)
        refs.append(index * 8 + (k if k >= 4 else -k % 4) if canonical else index)
    width = (len(book) - 1).bit_length() + 3 * canonical
    payload = bytes([len(book)]) + b"".join(book) + _pack(refs, width)
    return _frame(26, int(canonical), len(tiles), payload)


def _shapes(packet):
    mode, n, body = _read(packet, 26)
    if mode > 1 or n > 32 or not body or not 1 <= body[0] <= n:
        raise ValueError("Invalid tile book")
    count = body[0]
    refs = _unpack(body[1+8*count:], n, (count-1).bit_length() + 3*mode)
    if len(body) < 1+8*count or max(refs) >= count << (3*mode):
        raise ValueError("Missing tile")
    tiles = []
    for ref in refs:
        idx, pose = divmod(ref, 8) if mode else (ref, 0)
        tiles.append(_pose(body[1+8*idx:9+8*idx], pose))
    return b"".join(tiles)


def _toggles(bits):
    body = bytearray()
    for row in range(16):
        cells = bits[32*row:32*row+32]
        changes = [x for x, v in enumerate(cells) if v != (cells[x-1] if x else 0)]
        body.extend([len(changes), *changes])
    return bytes(body)


def _cells(packet):
    mode, n, body = _read(packet, 27)
    if n != 512 or mode > 1:
        raise ValueError("Invalid occupancy grid")
    if mode == 0:
        return bytes(_unpack(body, n, 1))
    out = bytearray()
    for _ in range(16):
        if not body or len(body) < body[0] + 1:
            raise ValueError("Incomplete row")
        cuts, body = body[1:body[0]+1], body[body[0]+1:]
        if any(x >= 32 for x in cuts) or sorted(set(cuts)) != list(cuts):
            raise ValueError("Invalid boundaries")
        for i, (a, b) in enumerate(zip([0, *cuts], [*cuts, 32])):
            out.extend([i % 2] * (b-a))
    if body:
        raise ValueError("Trailing rows")
    return bytes(out)


def _predict(data, stride):
    if not stride:
        return _frame(41, 0, len(data), data)
    errors = [(x-y+128) % 256 - 128 for x, y in zip(data[stride:], data)]
    codes = [2*d if d >= 0 else -2*d-1 for d in errors]
    width = max(codes).bit_length()
    return _frame(41, stride.bit_length(), len(data), data[:stride] + bytes([width]) + _pack(codes, width))


def _unfold(packet):
    mode, n, body = _read(packet, 41)
    if n != 512 or mode > 9:
        raise ValueError("Invalid fold")
    if not mode:
        return bytes(_unpack(body, n, 8))
    stride = 1 << (mode-1)
    if len(body) <= stride or body[stride] > 8:
        raise ValueError("Missing seed or invalid residual width")
    out = bytearray(body[:stride])
    for code in _unpack(body[stride+1:], n-stride, body[stride]):
        out.append((out[-stride] + ((code >> 1) ^ -(code & 1))) % 256)
    return bytes(out)


def _mask(bits, invert):
    choices = [_frame(82, 0, 256, _pack(bits, 1))]
    for default in range(1 + invert):
        exceptions = bytes(i for i, bit in enumerate(bits) if bit != default)
        if len(exceptions) < 256:
            choices.append(_frame(82, default+1, 256, bytes([len(exceptions)]) + exceptions))
    return min(choices, key=len)


def _restore_mask(packet):
    mode, n, body = _read(packet, 82)
    if n != 256 or mode > 2:
        raise ValueError("Invalid mask")
    if not mode:
        return bytes(_unpack(body, 256, 1))
    if not body or len(body) != body[0]+1 or len(set(body[1:])) != body[0]:
        raise ValueError("Invalid exception list")
    bits = bytearray([mode-1]) * 256
    for i in body[1:]:
        bits[i] ^= 1
    return bytes(bits)


_PAIRS = tuple(16*i+j for i, j in combinations(range(16), 2))


def _graph(packet):
    mode, n, body = _read(packet, 89)
    if n != 16 or mode > 1 or not body or len(body) != body[0]+1:
        raise ValueError("Invalid graph")
    listed = set(body[1:])
    if len(listed) != body[0] or not listed.issubset(_PAIRS):
        raise ValueError("Invalid pair")
    degrees = [15*mode] * 16
    for key in listed:
        for v in divmod(key, 16):
            degrees[v] += 1 - 2*mode
    return bytes((k in listed) ^ mode for k in _PAIRS), degrees


def _storage(topic, candidate):
    rng = Random(589)
    if topic == "URO-26":
        base = [rng.randbytes(8) for _ in range(4)]
        groups = dict(poses=[_pose(t, k) for t in base for k in range(8)],
                      repeats=base*8, unrelated=[rng.randbytes(8) for _ in range(32)])
        for name, tiles in groups.items():
            packet = _dictionary(tiles, candidate)
            yield name, b"".join(tiles), packet, _shapes(packet)
    elif topic == "URO-27":
        for name, rule in (("solid", lambda x, y: True), ("wedge", lambda x, y: x < 2*y),
                           ("ring", lambda x, y: 9 <= (x-16)**2+(y-8)**2 <= 49),
                           ("alternating", lambda x, y: (x+y) % 2)):
            bits = bytes(rule(x, y) for y in range(16) for x in range(32))
            packet = _frame(27, int(candidate), 512, _toggles(bits) if candidate else _pack(bits, 1))
            yield name, bits, packet, _cells(packet)
    elif topic == "URO-41":
        groups = dict(ramp=bytes(range(256))*2, period16=rng.randbytes(16)*32,
                      period17=(rng.randbytes(17)*31)[:512], noise=rng.randbytes(512))
        strides = [0, 1] + ([2**i for i in range(1, 9)] if candidate else [])
        for name, data in groups.items():
            packet = min((_predict(data, s) for s in strides), key=len)
            yield name, data, packet, _unfold(packet)
    elif topic == "URO-82":
        for weight in range(257):
            bits = [1]*weight + [0]*(256-weight)
            rng.shuffle(bits)
            packet = _mask(bits, candidate)
            band = "sparse" if weight < 31 else "dense" if weight > 225 else "middle"
            yield band, bytes(bits), packet, _restore_mask(packet)
    elif topic == "URO-89":
        for name, rule in (("complete", lambda i, j: True), ("path", lambda i, j: j == i+1),
                           ("isolates", lambda i, j: j < 13), ("bipartite", lambda i, j: i < 8 <= j)):
            bits = bytes(rule(*divmod(k, 16)) for k in _PAIRS)
            listed = bytes(k for k, bit in zip(_PAIRS, bits) if bit != candidate)
            packet = _frame(89, int(candidate), 16, bytes([len(listed)]) + listed)
            restored, degrees = _graph(packet)
            if degrees != [sum(rule(min(i,j), max(i,j)) for j in range(16) if i != j) for i in range(16)]:
                raise ValueError("Degree query failed")
            yield name, bits, packet, restored


def _query(grid, valid, centres, prune):
    def neighbours(i, step):
        axis = i % 16 if step == 1 else i // 16
        return [i+d*step for d in (-1, 0, 1) if 0 <= axis+d < 16]

    horizontal = {j for i in centres for j in neighbours(i, 16)} if prune else range(256)
    rows = {}
    for i in horizontal:
        samples = [grid[j] for j in neighbours(i, 1) if valid[j]]
        rows[i] = sum(samples), len(samples)
    values = {}
    for i in centres if prune else range(256):
        entries = [rows[j] for j in neighbours(i, 16)]
        values[i] = [sum(v) for v in zip(*entries)]
    return [values[i] for i in centres], len(rows) + len(values)


def _masked_queries(candidate):
    grid = Random(895).randbytes(256)
    valid = [i % 7 != 0 and i // 16 >= 2 for i in range(256)]
    groups = dict(corners=[0, 15, 240, 255], row=list(range(128, 144)),
                  scattered=list(range(0, 256, 5)), full=list(range(256)))
    results, calls = {}, {}
    for name, centres in groups.items():
        results[name], calls[name] = _query(grid, valid, centres, candidate)
        for i, answer in zip(centres, results[name], strict=True):
            direct = [grid[j] for j in range(256) if valid[j] and
                      max(abs(i//16-j//16), abs(i%16-j%16)) <= 1]
            if answer != [sum(direct), len(direct)]:
                raise ValueError("Incorrect masked query")
    return dict(source=[grid.hex(), valid, groups], output=results, checks=True,
                compute=sum(calls.values()), details=dict(reductions=calls))


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown geometry comparison")
    if topic == "URO-95":
        return _masked_queries(arm == "B")
    source, output, details = [], [], {}
    for name, raw, packet, restored in _storage(topic, arm == "B"):
        source.append(raw.hex())
        output.append(restored.hex())
        entry = details.setdefault(name, dict(mode=packet[1], frames=0, bytes=0))
        entry["frames"] += 1
        entry["bytes"] += len(packet)
    return dict(source=source, output=output, checks=bool(source) and source == output,
                Bs=sum(item["bytes"] for item in details.values()), details=details)
