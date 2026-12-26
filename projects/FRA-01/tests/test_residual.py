"""Focused safety and wire-accounting tests for the private FRX candidate."""

import struct
import unittest
from zlib import crc32

from fra01 import codec, residual


HEADER = struct.Struct(">4sIH")
RECORD = struct.Struct(">BBH")
U32 = struct.Struct(">I")


def refresh_record(packet, index, offset, record):
    header = packet[:HEADER.size]
    header_check = packet[HEADER.size:HEADER.size + U32.size]
    end = offset + len(record)
    return (packet[:offset] + record
            + U32.pack(crc32(header + U32.pack(index) + record))
            + packet[end + U32.size:])


class ResidualTests(unittest.TestCase):
    def test_round_trip_and_legacy_wire_recovery(self):
        source = bytes(range(256)) * 4
        packet = residual.encode(source, ids=(0, 1))
        self.assertEqual(residual.decode(packet), source)
        old = bytes.fromhex("4652410100000003040009e0c4fb0101000178eaf07161")
        self.assertEqual(codec.decode(old), b"xyz")

    def test_selector_matches_fra1_and_trace_charges_full_packet(self):
        source = bytes(range(256)) * 4
        old_events, new_events = [], []
        old = codec.encode(source, ids=(0, 1), trace=old_events.append)
        new = residual.encode(source, ids=(0, 1), trace=new_events.append)
        self.assertEqual([e["id"] for e in old_events], [e["selected_id"] for e in new_events])
        self.assertEqual(sum(e["total_bytes"] for e in new_events), len(new))
        self.assertEqual(new_events[0]["header_bytes"], residual.HEADER_SIZE)
        self.assertTrue(all(e["record_bytes"] == residual.RECORD_SIZE for e in new_events))
        self.assertEqual(residual.decode(new), source)

    def test_raw_fallback_and_empty_input(self):
        events = []
        source = b"xyz"
        packet = residual.encode(source, ids=(0, 1), block_size=1, trace=events.append)
        self.assertEqual(residual.decode(packet), source)
        self.assertTrue(all(event["mode"] == "raw" for event in events))
        self.assertEqual(residual.decode(residual.encode(b"")), b"")

    def test_truncation_corruption_and_resource_cap_rejected(self):
        source = bytes(range(256)) * 4
        packet = residual.encode(source, ids=(1,))
        for damaged in (packet[:-1], packet[:residual.HEADER_SIZE - 1], packet[:residual.HEADER_SIZE]):
            with self.subTest(length=len(damaged)), self.assertRaises(ValueError):
                residual.decode(damaged)
        damaged = bytearray(packet)
        damaged[0] ^= 1
        with self.assertRaises(ValueError):
            residual.decode(bytes(damaged))
        with self.assertRaises(ValueError):
            residual.decode(packet, max_output=len(source) - 1)

    def test_rejects_extra_residual_bits_even_with_valid_record_crc(self):
        source = bytearray(bytes(range(256)) * 4)
        source[1] = (source[1] + 1) & 255
        source = bytes(source)
        events = []
        packet = residual.encode(source, ids=(1,), trace=events.append)
        event = events[0]
        self.assertEqual(event["mode"], "exp-golomb")
        offset = event["packet_offset"]
        mode, code, length = RECORD.unpack_from(packet, offset)
        self.assertEqual(mode, 2)
        body_start = offset + RECORD.size
        record = packet[offset:body_start + length] + b"\0"
        record = bytearray(record)
        RECORD.pack_into(record, 0, mode, code, length + 1)
        malformed = refresh_record(packet, 0, offset, bytes(record))
        with self.assertRaises(ValueError):
            residual.decode(malformed)

    def test_independent_read_and_exact_restore(self):
        source = bytes(range(256)) * 4
        events = []
        packet = residual.encode(source, ids=(1,), block_size=256, trace=events.append)
        self.assertEqual(residual.decode(packet), source)
        for event in events:
            offset = event["packet_offset"]
            self.assertEqual(
                residual.decode_block(packet, event["block"], offset),
                source[event["offset"]:event["offset"] + event["input_bytes"]],
            )
        first = events[0]
        damaged = bytearray(packet)
        damaged[first["packet_offset"] + RECORD.size] ^= 1
        last = events[-1]
        self.assertEqual(
            residual.decode_block(bytes(damaged), last["block"], last["packet_offset"]),
            source[last["offset"]:last["offset"] + last["input_bytes"]],
        )

    def test_argument_and_block_limits(self):
        for value in (bytearray(b"x"), "x"):
            with self.subTest(value=type(value)), self.assertRaises(ValueError):
                residual.encode(value)
        with self.assertRaises(ValueError):
            residual.encode(b"x", ids=(1, 1))
        with self.assertRaises(ValueError):
            residual.encode(b"x", block_size=0)
        packet = residual.encode(bytes(range(256)), ids=(1,), block_size=128)
        with self.assertRaises(ValueError):
            residual.decode_block(packet, 0, residual.HEADER_SIZE, max_output=127)
        with self.assertRaises(ValueError):
            residual.decode_block(packet, 2, residual.HEADER_SIZE)


if __name__ == "__main__":
    unittest.main()
