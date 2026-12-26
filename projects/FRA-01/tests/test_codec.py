"""Offline FRA1 lossless, instrumentation and hostile-packet checks."""

import struct
import unittest
from random import Random
from zlib import crc32

from fra01 import atlas, decoder
from fra01.codec import HEADER_SIZE, RECORD_SIZE, decode, decode_block, encode


def packet_for(size, mode, transform, payload):
    """Build a one-block record outside the encoder, including valid checksums."""
    header = struct.pack(">4sIH", b"FRA\x01", size, size)
    record = struct.pack(">BBH", mode, transform, len(payload)) + payload
    return (header + struct.pack(">I", crc32(header)) + record
            + struct.pack(">I", crc32(header + bytes(4) + record)))


class CodecTests(unittest.TestCase):
    def test_frozen_wire_vectors(self):
        for source, encoded in [
            (b"", "465241010000000004000ba67aa2"),
            (b"xyz", "4652410100000003040009e0c4fb0101000178eaf07161"),
            (bytes(range(63, -1, -1)),
             "465241010000004004007b3cf762040000093fffffffffffffff7f58abdd7b"),
        ]:
            packet = bytes.fromhex(encoded)
            self.assertEqual(decode(packet), source)
            self.assertEqual(encode(source, ids=(0, 1)), packet)

    def test_all_maps_against_reference(self):
        for i, expected in enumerate(atlas.tables()):
            self.assertEqual(decoder._translation(i), expected, i)
            data = bytearray([37])
            for _ in range(511):
                data.append(expected[data[-1]])
            encoded = encode(bytes(data), ids=(i,))
            self.assertEqual(encoded[HEADER_SIZE:HEADER_SIZE + 2], bytes([1, i]))
            self.assertEqual(decode(encoded), data)

    def test_exhaustive_byte_pairs(self):
        for i in range(65536):
            data = i.to_bytes(2, "big")
            self.assertEqual(decode(encode(data, ids=(1,))), data)

    def test_edges(self):
        rng = Random(7)
        for length in (0, 1, 2, 255, 256, 257, 1023, 1024, 1025, 65535, 65536):
            for block_size in (256, 1024, 65535):
                data = rng.randbytes(length)
                packet = encode(data, block_size=block_size)
                self.assertEqual(decode(packet, max_output=length), data)
                self.assertLessEqual(len(packet), length + HEADER_SIZE
                                     + (length + block_size - 1) // block_size * RECORD_SIZE)
        self.assertEqual(decode(encode(b"abc", block_size=1)), b"abc")

    def test_modes_and_accounting(self):
        cases = {
            "exact": bytes(range(128)),
            "sparse": bytes(55) + b"\x99" * 50,
            "bitmap": b"".join(bytes([i]) * 4 for i in range(32, 224, 32)),
            "bits": bytes((-i) % 256 for i in range(53)),
            "raw": Random(9).randbytes(512),
        }
        for mode, data in cases.items():
            trace = []
            ids = (1,) if mode == "exact" else (0,)
            packet = encode(data, ids=ids, trace=trace.append)
            self.assertEqual(decode(packet), data)
            self.assertEqual(encode(data, ids=ids), packet)
            self.assertEqual(len(trace), 1)
            event = trace[0]
            self.assertEqual(event["total_bytes"], len(packet))
            self.assertEqual(event["mode"], mode)
            self.assertEqual(event["payload_bytes"] + HEADER_SIZE + RECORD_SIZE, len(packet))
            self.assertEqual(sum(event["components"].values()), event["payload_bytes"])
            self.assertEqual(event["trials"][0]["id"], ids[0])

    def test_every_width_and_wide_sparse(self):
        for width in range(1, 8):
            data = bytes((-i * (1 << (width - 1))) % 256 for i in range(197))
            packet = encode(data, ids=(0,))
            self.assertEqual(packet[HEADER_SIZE], 3 + width)
            self.assertEqual(decode(packet), data)
        data = bytes(1021) + b"\xff" * 3
        packet = encode(data, ids=(0,))
        self.assertEqual(packet[HEADER_SIZE], 2)
        self.assertEqual(decode(packet), data)

    def test_reordering_ties_and_rejected_candidates(self):
        trace = []
        aliases = [i for i, table in enumerate(atlas.tables()) if table == bytes(range(256))]
        data = bytes(100)
        packet = encode(data, ids=(aliases[1], 0, 1), trace=trace.append)
        self.assertEqual(packet, encode(data, ids=(1, 0, aliases[1])))
        self.assertEqual(trace[0]["id"], 0)
        by_id = {t["id"]: t for t in trace[0]["trials"]}
        self.assertEqual(by_id[0]["decision"], "winner")
        self.assertEqual(by_id[aliases[1]]["decision"], "tie")
        self.assertEqual(by_id[1]["decision"], "larger")
        self.assertGreater(by_id[1]["delta_bytes"], 0)
        self.assertEqual(decode(encode(data, ids=())), data)

    def test_independent_reads(self):
        data = bytes(300) + bytes(range(255)) + b"\xaa"
        trace = []
        packet = encode(data, block_size=300, trace=trace.append)
        self.assertEqual(len(packet), sum(t["total_bytes"] for t in trace))
        for i, event in enumerate(trace):
            self.assertEqual(decode_block(packet, i, event["packet_offset"]),
                             data[event["offset"]:event["offset"] + event["input_bytes"]])
        broken = bytearray(packet)
        broken[HEADER_SIZE + 4] ^= 128
        with self.assertRaises(ValueError):
            decode(bytes(broken))
        offset = trace[1]["packet_offset"]
        self.assertEqual(decode_block(bytes(broken), 1, offset), data[300:])
        for i, pos in ((0, offset), (1, HEADER_SIZE), (-1, offset), (2, offset), (1, -1)):
            with self.assertRaises(ValueError):
                decode_block(packet, i, pos)
        with self.assertRaises(ValueError):
            decode_block(packet, 1, offset, max_output=255)

    def test_mutations_and_resource_limits(self):
        packet = encode(bytes(range(128)) * 2, block_size=128)
        for i in range(len(packet)):
            with self.assertRaises(ValueError):
                decode(packet[:i])
            for bit in range(8):
                broken = bytearray(packet)
                broken[i] ^= 1 << bit
                with self.assertRaises(ValueError):
                    decode(bytes(broken))
        # Both blocks contain the same seed and transform. Only the ordinal differs.
        second = HEADER_SIZE + RECORD_SIZE + 1
        with self.assertRaises(ValueError):
            decode(packet[:HEADER_SIZE] + packet[second:] + packet[HEADER_SIZE:second])
        with self.assertRaises(ValueError):
            decode(packet + b"\x00")
        with self.assertRaises(ValueError):
            decode(packet, max_output=255)
        with self.assertRaises(ValueError):
            decode(packet, max_output=-1)

    def test_malformed_even_with_valid_crc(self):
        for size, mode, transform, payload in [
            (9, 0, 1, bytes(9)),        # unused raw ID
            (9, 0, 0, bytes(8)),        # short raw
            (9, 1, 255, bytes(1)),      # invalid program
            (9, 1, 1, bytes(2)),        # trailing exact payload
            (9, 2, 0, b"\x00\x09\x01"),  # outside sparse position
            (9, 2, 0, b"\x00\x01\x01\x01\x02"),  # duplicate
            (9, 2, 0, b"\x00\x01\x00"),  # superfluous literal
            (9, 2, 0, bytes(2)),        # truncated sparse
            (10, 3, 0, b"\x00\x00\x80\x01"),  # nonzero padding
            (10, 3, 0, b"\x00\x01\x00"),  # missing exception
            (10, 4, 0, b"\x00\xff\x80"),  # nonzero packed padding
            (10, 4, 0, bytes(2)),       # short bits
            (9, 11, 0, bytes(1)),       # unknown mode
        ]:
            with self.subTest(mode=mode, payload=payload):
                with self.assertRaises(ValueError):
                    decode(packet_for(size, mode, transform, payload))

    def test_argument_errors(self):
        for block_size in (0, -1, 65536, True):
            with self.assertRaises(ValueError):
                encode(b"x", block_size=block_size)
        for ids in ((-1,), (241,), (True,), (0, 0)):
            with self.assertRaises(ValueError):
                encode(b"x", ids=ids)
