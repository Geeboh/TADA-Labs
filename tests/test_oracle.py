"""Independent 4 × 4 packet oracle for the row-alignment discovery."""
from binascii import crc32
from hashlib import sha256
import struct
import unittest

from athena import research


def rotate(value):
    bits = f"{value:08b}"
    return int(bits[1:] + bits[0], 2)


def oracle(mode, step, k):
    base = []
    if mode == 1:
        tile = [x for r in range(4) for x in (r, r+step, r, r+step)]
    elif mode == 2:
        tile = []
        for x in range(4):
            for _ in range(4):
                tile.append(x)
                x = (rotate(x) + step) % 256
    else:
        base = [r+c for r in range(4) for c in range(4)]
        tile = [x+step for x in base]
    tile = [(x + (128 if i >= 16-k else 0)) % 256 for i, x in enumerate(tile)]
    data = bytes(base + tile)
    literals = base or tile[::4]
    codes = []
    for i, x in enumerate(tile):
        if not base and i % 4 == 0:
            continue
        pred = base[i] if base else rotate(tile[i-1]) if mode == 2 else tile[i-1]
        d = (x - pred) % 256
        codes.append(2*d if d < 128 else 511 - 2*d)
    width = min(w for w in range(9) if max(codes) < 2**w)
    bits = "".join(f"{x:0{width}b}"[::-1] for x in codes)
    payload = bytes(int(bits[i:i+8][::-1], 2) for i in range(0, len(bits), 8))
    frame = bytes([mode, 4] + literals + [width]) + payload
    packet = frame + struct.pack("<I", crc32(frame))
    row = dict(width=4, step=step, outliers=k, raw=6+len(data), bytes=len(packet),
               bits_per_strip=[width], input_sha256=sha256(data).hexdigest(),
               packet_sha256=sha256(packet).hexdigest())
    return row, packet, data


def unpack(packet):
    mode = packet[0]
    end = 18 if mode == 3 else 6
    literals, radix = packet[2:end], 2**packet[end]
    bits = int.from_bytes(packet[end+1:-4], "little")
    out = []
    for i in range(16):
        if mode != 3 and i % 4 == 0:
            out.append(literals[i//4])
            continue
        pred = literals[i] if mode == 3 else rotate(out[-1]) if mode == 2 else out[-1]
        bits, code = divmod(bits, radix)
        out.append((pred + (code//2 if code % 2 == 0 else -1-code//2)) % 256)
    return (literals if mode == 3 else b"") + bytes(out)


class OracleTests(unittest.TestCase):
    def test_all_102_suffixes_and_24_strict_restoration_decisions(self):
        for mode, lab in enumerate(("LAB-001", "FRA-01", "LAB-003"), 1):
            for step, case in ((1, 281), (64, 344)):
                with self.subTest(lab=lab, step=step):
                    rows = []
                    for k in range(17):
                        row, packet, data = oracle(mode, step, k)
                        self.assertEqual(unpack(packet), data)
                        rows.append(row)
                    self.assertEqual(rows, research.investigate(lab, case)["measurements"])
                    result = research.investigate("INV-" + lab, case)
                    edits = [0, 3, 4, 5, 7, 8, 9, 11, 12, 13, 15, 16]
                    self.assertEqual(result["measurements"], [rows[k] for k in edits])
                    sizes = [r["bytes"] for r in rows]
                    misses = [k for k in (4, 8, 12, 16) if not sizes[k-1] > sizes[k] == sizes[0]]
                    self.assertEqual(result["misses"], misses)
                    self.assertEqual(result["outcome"], "Negative" if misses else "Positive")
                    # At step 64 cross-band prediction beats the initial size on the
                    # final edit. This strict drop also fails the restoration test.
                    expected = {
                        (1, 1): [14, 23, 23, 23]*4 + [14], (1, 64): [23]*17,
                        (2, 1): [14] + [23]*16, (2, 64): [23]*17,
                        (3, 1): [27] + [39]*16, (3, 64): [39]*16 + [37],
                    }
                    self.assertEqual(sizes, expected[mode, step])
                    if mode == 1 and step == 1:
                        seed = research.investigate(lab, 0)
                        self.assertEqual(rows[:2], seed["measurements"])
                        self.assertEqual(seed["outcome"], "Mixed")
