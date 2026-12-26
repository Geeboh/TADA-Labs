# FRA1 experimental packet and trace

The encoder asks whether a fixed map from the preceding byte to the next byte
can describe a block cheaply. It tries each selected map, prices several ways
to record its mistakes and compares the best result with the original block.
A single predictable transition saves nothing on its own. The saving must pay
for the seed, exceptions and framing across a sequence.

For example, take 1,024 bytes that increase by one with wraparound. Program 1
predicts every byte after the first. The complete packet costs 23 bytes,
including a 14-byte header, an 8-byte record wrapper and a 1-byte seed.
If one byte is changed in the middle, two predictions will usually be wrong.
Two 16-bit positions and two literal bytes cost six additional bytes. An
incompressible 1,024-byte block can instead cost 1,046 bytes with raw fallback.

## Wire contract

FRA1 uses unsigned, big-endian fields. Every checksum is the unsigned value
returned by Python's `zlib.crc32` over the stated concatenation, starting at
zero. It detects accidental damage and provides no authentication.

| Part | Fields in order | Bytes |
| --- | --- | ---: |
| Header body H | Magic and version `46 52 41 01`, decoded length S (u32), block size B (u16) | 10 |
| Header check | CRC32(H) | 4 |
| Record body R | Mode (u8), program ID (u8), payload length (u16), payload | 4 + length |
| Record check | CRC32(H concatenated with zero-based record ordinal as u32, then R) | 4 |

Require 0 ≤ S ≤ 67,108,864 and 1 ≤ B ≤ 65,535. The default B is 1,024.
Exactly ⌈S/B⌉ records follow H and its check. Record i produces
n = min(B, S − iB) bytes. An empty object occupies 14 bytes. Complete packet
size is at most 14 + 8⌈S/B⌉ + S. Very small blocks can therefore cost much
more than the source. Both APIs operate in memory. Choose a smaller input or
a smaller output limit on constrained machines.

For prediction use the [atlas](ATLAS.md) grammar frozen at version 1. ID 0
is identity. IDs 1–15 are the ordered primitives below. For ordered primitive
IDs a and b, program 16 + 15(a − 1) + (b − 1) applies a then b. Aliases
remain decodable. The decoder has its own implementation and needs neither
the atlas file nor search history. The wire version must change if an existing
ID acquires different semantics.

| ID | Operation on an unsigned byte x |
| --- | --- |
| 1, 2, 3 | Increment modulo 256, decrement modulo 256, complement |
| 4, 5 | Circular bit rotation one position left, right |
| 6, 7 | XOR with x shifted right by one bit, inverse via XOR of shifts 0 through 7 of x |
| 8, 9, 10 | XOR with 128, swap nibbles, reverse all eight bits |
| 11, 12 | Multiply by 3, by 171, modulo 256 |
| 13, 14 | As 6 and 7 with left shifts, retaining the low byte |
| 15 | XOR with 85 |

Mode 0 uses ID 0 and stores exactly n original bytes. All other modes
start with a one-byte literal seed and must have payload length strictly
less than n. Each following prediction p is the stored program applied to
the last **reconstructed** byte. Errors are relative to that value, including
after an exception. State resets at every block.

| Mode | Tail after seed |
| --- | --- |
| 1 · exact | Empty. Emit predictions until n bytes have been produced. |
| 2 · sparse | One or more position and literal pairs. Use one-byte positions when n ≤ 256, two bytes otherwise. Require strictly increasing positions 1 through n − 1. |
| 3 · bitmap | ⌈(n − 1)/8⌉ bitmap bytes, then one literal per set bit in order. Low bit of the first byte marks position 1. Require at least one literal. |
| 4–10 · bits | Exactly n − 1 residual codes of width mode − 3, least significant bit first in each code and byte. |

Sparse and bitmap literals replace predictions. A literal matching its
prediction is invalid. Unused high bits of the last packed or bitmap byte
must be zero. For bits, define d = ((actual − p + 128) mod 256) − 128.
Even codes 2d represent d ≥ 0. Odd codes −2d − 1 represent d < 0. The
decoder adds d to p modulo 256. Eight-bit residuals cannot beat raw bytes.

The reference encoder breaks equal costs in favour of raw, then the lowest
program ID. Within a program the priority is exact, sparse, bitmap, bits.
Different searches may encode the same data differently. The reference
decoder checks lengths, positions, checksums, modes, IDs, padding and syntax
without rerunning the optimiser. It rejects partial and trailing data on
full decode. [Tests](tests/test_codec.py) include frozen wire vectors.

## Access and failure boundaries

`fra01.codec.decode(packet, max_output=...)` enforces the requested decoded
size cap up to 64 MiB. `decode_block(packet, index, packet_offset, max_output=...)`
checks H and the target record with the requested ordinal. Its cap applies
to the requested block. An intact record can be read after unrelated damage
if its offset is known. Loss of H affects the entire packet. A bad length
can prevent sequential location of later blocks. No repair is attempted.

The packet includes no offset directory. Recording each record's byte
offset as u32 would add 4⌈S/B⌉ bytes before any index framing or protection.
An isolated read uses a resident packet, an external offset, 14 header bytes
and the target record. Its timing excludes locating the offset, persisting
an index and fetching data from storage.

## Instrumentation

Pass a callback as `encode(data, ids=(0, 1, 2), trace=events.append)`.
The callback receives a JSON-compatible dictionary per block. No event is
emitted for an empty packet. For larger runs stream these events to an
ignored Lab-owned destination. Keep traces private because the winning
programs and residual statistics can reveal structure.

| Fields | Meaning |
| --- | --- |
| `block`, `offset`, `input_bytes`, `packet_offset` | Zero-based ordinal, source byte offset, source length and absolute wire record offset |
| `header_bytes`, `record_bytes`, `payload_bytes`, `total_bytes` | Header charged to the first block once, wrapper, selected payload and sum |
| `components` | Payload bytes split by raw, seed, indices, bitmap, literals or packed residuals as applicable |
| `mode`, `id` | Winner and program ID. Raw winners have a null ID in the trace. |
| `trials` | Each tried program in ID order, including aliases when explicitly selected |

Every trial reports `id`, best predictor `mode`, modelled `payload_bytes`,
misprediction count `errors`, maximum required zigzag bit `width`,
`delta_bytes` above the chosen payload and `decision` (`winner`, `tie`,
or `larger`). Only the winner is materialised. A rejected predictor's
projected cost may exceed n. The common framing cancels in the deltas.
An empty ID tuple yields raw-only packets. The wire packet contains neither
the trace nor a learned rule table. Report retained traces and search
costs separately when assessing total research resource use.
