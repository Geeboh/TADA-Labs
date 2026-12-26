# FRA-01 benchmark protocol

Run from `projects/FRA-01` on Linux with Python 3.12. The generator, codec and core controls use only the standard library. The optional Zstandard comparison runs automatically when the Python package `zstandard` is available. For parity with the pilot, use version 0.25.0 in a separate Lab environment. Never change LAB-001's environment.

## Choose the question before the data

| Partition | Bytes | Purpose |
| --- | ---: | --- |
| `discovery` | 12,288 | A designed affine orbit, ascending counter, alternating pair and seeded uniform pseudorandom bytes. Search may inspect these. |
| `validation` | 12,285 | A second orbit with injected errors, descending counter, constant runs and a small alphabet. Reusing it for decisions makes it development data. |
| `test` | 12,930 | Modular Fibonacci, sensor text, a curved height grid and sparse flags. Score after freezing the selector. |
| Licensed local manifest | Per manifest | Report each corpus separately. Keep files out of search, tuning and automatic promotion. |

The synthetic generator is `fra01-synthetic-v1` in [corpus.py](fra01/corpus.py). Its tests pin the bytes. The affine positive control applies `x → (3x + 1) mod 256`. The seed 0 orbit stays in residue classes 0 and 1 modulo 4. The seed 2 orbit stays in classes 2 and 3 before independent bit flips every 137 bytes starting at offset 131. The second case tests generalisation **within the same designed family**. The uniform control uses seed 4242 and the small-alphabet control uses seed 87. These are reproducible control distributions. No entropy guarantee follows from one sample.

Freeze the protocol, grammar, IDs and code revision before examining test scores. A published test becomes a regression fixture. Once results guide design changes, use a fresh, independently chosen holdout for the next generalisation claim. Check duplicates and source families across corpora before pooling anything.

```sh
python3 -B -m fra01 bench --split discovery --repeats 3 --trace
python3 -B -m fra01 bench --split validation --repeats 3
python3 -B -m fra01 bench --split test
python3 -B -m fra01 bench --manifest /absolute/path/to/manifest.json --repeats 3
```

Each command writes under the repository's ignored `.runtime/fra-01/runs/<unique>/`. Add `--trace` to retain one JSONL event per block, with case ID, every candidate trial, observed errors, cost gap, selected mode and payload components. Start with a small run. A trace may exceed both the source and the encoded packet. Treat even aggregate statistics and file hashes as sensitive on private data.

## Optional download of pinned inputs

The ordinary tests and synthetic benchmarks work offline. If authorised to use these datasets, run the following commands from `projects/FRA-01`. Each `fetch` explicitly opts into HTTPS requests to the [pinned mirror revision](https://github.com/pfalcon/canterbury-corpus/tree/c380ef9dc1dc62691757fdfeebdc2f85710e1e46). No tokens or external program are needed.

```sh
python3 -B -m fra01 fetch canterbury
python3 -B -m fra01 fetch calgary
python3 -B -m fra01 bench --manifest ../../.runtime/fra-01/sources/canterbury/manifest.json --repeats 3
python3 -B -m fra01 bench --manifest ../../.runtime/fra-01/sources/calgary/manifest.json --repeats 3
```

The downloader verifies existing files before requesting missing ones, rejects redirects, checks each response against the committed size and SHA-256, and publishes complete files without replacing destinations. Data remains inert, including executable and document samples. No extraction or execution is involved. The manifest is installed last and every file is rechecked. Rerun after interruption to reuse verified members. A mismatching local file, link, permission error or mismatching remote response stops that acquisition. Preserve the evidence and investigate the mismatch. An operator may supply verified files offline as described below.

## Supply a pinned corpus

Use an authorised, stable, operator-owned local copy and keep the manifest in that copy's Lab-owned root. Use one manifest per corpus and edition. Pin the actual member bytes and names, record the archive identity separately, and document any excluded members. A reproducible subset should name its selection rule and coverage denominator. Report source archive compression separately if testing archive bytes. The benchmark reads listed files directly without extracting or fetching anything.

The included [Canterbury pins](data/manifests/canterbury.json) cover 11 files (2,810,784 bytes). The [Calgary pins](data/manifests/calgary.json) cover 14 files (3,141,622 bytes). Use the matching manifest as `manifest.json` beside the files in each separate, ignored corpus directory. Keep the tracked manifest templates free of data. Resolve redistribution rights for individual members before sharing anything beyond the measurements.

**Overlap found in the pilot.** Canterbury `ptt5` and Calgary `pic` matched byte for byte. Each contains 513,216 bytes with SHA-256 `0ec3a75089bb52342813496b17e51377bc9eba3cb519a444d67025354841d650`. Count each once within its own benchmark. They cannot serve as independent train and test examples. A combined unique-file analysis would have 24 files and 5,439,190 source bytes.

Example for a file named `fixtures/abc.bin` containing exactly the three bytes `abc` with no newline.

```json
{
  "schema": "fra01-corpus-v1",
  "files": [
    {
      "id": "abc",
      "path": "fixtures/abc.bin",
      "size": 3,
      "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
      "provenance": "Locally generated three-byte fixture, version 1",
      "licence": "Operator-owned synthetic test fixture"
    }
  ]
}
```

- Use portable case IDs of 1–80 ASCII letters, digits, dots, underscores or hyphens, beginning with a letter or digit. Keep paths relative to the manifest. Use lowercase SHA-256 and a nonempty provenance and licence record for each file.
- Limits are 1 MiB of UTF-8 JSON, 256 files, 16 MiB per member and 64 MiB total in memory before codec buffers. For larger inputs, predeclare bounded samples. State the resulting measurement unit. Chunking changes both the dictionary opportunity and framing cost.
- Only regular files are accepted. Link traversal, repeated ID or path, duplicate JSON keys, ambiguous paths, missing files, malformed pins and unsupported sizes fail the run. Linux opens use `O_NOATIME`, so permission to read a third party's file may be insufficient. Use an authorised Lab copy. Never change a shared source to make the benchmark run.
- The manifest and each successfully opened file are rechecked on context exit, including after an exception. Device, inode, size, change time, modification time and digest changes invalidate the run. This checks observable changes at read boundaries and assumes frozen input throughout. Keep audit events private because they include paths. Never publish incomplete runs or leave a failed input out of the denominator.

For broader testing, keep Canterbury and Calgary as individual historical controls, Silesia for mixed binaries, enwik8/9 for large text and Pizza & Chili for repetitive collections. Use distinct experiments for original firmware or executable bytes, analytical DEM bytes, decoded imagery, masks and already-compressed archives. Never mix their recovery contracts. No provider data or redistribution permission accompanies this protocol.

## Interpret the report

`fra01-benchmark-v1` records the encoder IDs, environment, repeat count, complete bytes in `totals` and per-file measurements in `cases`. Each case is encoded independently, sorted by case ID. The controls are raw bytes, FRA1 at its 1,024-byte block default, zlib level 9, bzip2 level 9, then Zstandard level 3 with frame checksum and content size if available. A missing optional library produces a null version and no Zstandard result. Codec failures interrupt the run. Standalone frames have different access and recovery properties.

1. **Fidelity.** Warm up each encoder and decoder once per file. Compare every measured packet to the warm packet and every decoded byte string to the source. Retain lengths and SHA-256 for input and packets. A successful result requires every verification to pass.
2. **Storage.** Compare sums of complete frame lengths over identical inputs. Savings relative to control C are `(C − FRA1) / C` where C is positive. Negative values are expansion. FRA1 charges headers, record metadata, checksums, seeds, literals, exception indices, bitmaps, residuals and raw fallback as applicable. `byte_components` must sum exactly. The fixed grammar lives in decoder code. No external model or atlas file is required for decoding. Tool binaries, timing logs, source manifests, trace offsets and optional application indexes are outside the packet sizes. Charge any required shared model or durable index separately in a deployment comparison.
3. **Cost.** `encode` and `decode` contain raw wall and process CPU nanosecond arrays. Compare median and range, report sample counts and retain outliers. Input loading, hashing and verification sit outside these timers. For a nonzero time, throughput in bytes/s is raw input bytes times 10⁹ divided by wall nanoseconds. The harness measures warm, in-memory calls in fixed order. Reference Python and native implementations have different engineering maturity.
4. **Observation overhead.** A separate detailed pass must reproduce the exact packet. Repeated `traced_encode_no_io` runs construct each event and use a no-op sink. The signed median wall delta excludes JSON serialization and writes. Timing noise can yield a negative delta.
5. **Access and resources.** `last_block` times an independently verified final block, given its offset from the trace and an already resident packet. Logical bytes count the header plus that record. This probe excludes index construction, offset storage and physical I/O. Empty files have no probe. Linux RSS is the process lifetime high-water mark across all work. Energy, cold reads, physical bytes and unavailable library versions remain null. No per-method memory or speed ranking follows from these screens.

For each anomaly, preserve the split, input identity, revision, candidate IDs, byte deltas, representative decision and a reproducible test. Share applicable findings and failed approaches under STD-KTR-01. Keep raw licensed inputs and machine-specific records out of portable evidence.
