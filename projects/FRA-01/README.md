# FRA-01 · 8-bit representation atlas and lossless compressor

**Run the first experiment from a checkout of `research/fra-01`.** Linux and CPython 3.12 are sufficient. No model, server, package install, token or input download is needed for the offline run.

```sh
# From Geeboh/TADA-Labs
cd projects/FRA-01
python3 -B -m fra01 start
python3 -B -m unittest discover -s tests -v
```

`start` prints its private run directory under the repository's ignored `.runtime/fra-01/runs/`. It rebuilds the [dataset](data/atlas.json), selects predictors from discovery and validation, checks [the recorded search](data/search.json), encodes and independently decodes a real example packet, regenerates [cross-corpus findings](data/findings.json) from the five evidence files, then reruns the three synthetic benchmarks. It compares exact packet identities and accounting. Timings vary. The two public suites need their original files to rerun.

| To investigate | Start here |
| --- | --- |
| The rule set, full-table equivalences, factorizations, symmetries, binary matrices and minimum bases | [Atlas](ATLAS.md) |
| Compressed bytes, rejection reasons, direct reads, bounds and damage | [Packet contract](FORMAT.md) and [standalone decoder](fra01/decoder.py) |
| Real benchmark results, including the duplicate that changed their interpretation | [Evidence](BENCHMARK-EVIDENCE.md) and [measurement protocol](BENCHMARK.md) |
| Deterministic self-improvement, queue, checkpoints and stop controls | [Cycle](CYCLE.md) |
| Research intent, next experiments and OMP development handoff | [Charter](CHARTER.md), [roadmap](ROADMAP.md), [OMP prompt](../../prompts/fra-01.md) |

## Play with the discoveries

Open [discoveries/index.html](discoveries/index.html) locally. The [research index](discoveries/research.html) shows tested, underway and open work across FRA-01 and LAB-F01. Each question has its own offline experiment, evidence and limits. The [generator guide](library/README.md) explains automatic publication into checked run directories, how to add a record and how to port the standard. Verify the tracked edition with `python3 -B -S -m library --check`.

[Verified historical campaign](evidence/fra01-campaign-v1.md) · [Why FRX was rejected](discoveries/residual.html) · [Current OMP handoff](../../prompts/fra-01.md)

## Addressing, resilience and automatic discovery

Run `python3 -B -S -m fra01 fringe --check` for all eight [fringe pilots](FRINGE.md), including integer-first encoding and LAB-001 mutation tests. The [interactive note](demos/FRA-01-Half-a-Byte.html) works offline. The two optional pinned arms use `fringe --known canterbury --check` and `fringe --known calgary --check` after acquisition. Each learning job also tests invariants under bank and input reordering. Keep campaigns from earlier revisions with their original implementation.

## Try the codec

From `projects/FRA-01`, run a round trip on a tracked synthetic dataset or substitute an authorised local, operator-owned file.

```sh
python3 -B -m fra01 pack data/atlas.json
# Substitute the packet path printed by pack.
python3 -B -m fra01 unpack /path/to/packet.fra
```

Each command writes to a new run directory. The input stays untouched. The encoder verifies its own output using the independent decoder. Decode needs the packet alone. The learner, corpus, atlas JSON and candidate logs play no role in decoding. Individual source files are capped at 64 MiB. The CLI packet input cap allows the largest default-block packet. Custom tiny blocks can exceed it. The Python API accepts smaller block sizes and a decoded-size limit.

```python
from fra01 import codec, cycle

data = bytes(range(256)) * 4
events = []
packet = codec.encode(data, ids=cycle.frozen(), trace=events.append)
assert codec.decode(packet) == data
print(len(packet), events[0]["id"])  # 23 bytes, predictor 1
```

## Reproduce public results and exercise learning

```sh
# Optional network access, data files only, under .runtime
python3 -B -m fra01 fetch canterbury
python3 -B -m fra01 fetch calgary
python3 -B -m fra01 bench --known canterbury --trace
python3 -B -m fra01 bench --known calgary --trace

# A separate bounded demonstration of learning and restart
python3 -B -m fra01 cycle --campaign demo --generate --limit 2
python3 -B -m fra01 cycle --campaign demo --generate --limit 1
python3 -B -m fra01 status --campaign demo
python3 -B -m fra01 bench --split test --campaign demo --bank current
```

Use `python3 -B -m fra01 --help` for the full command list. The default policy is frozen. `--bank initial` runs the six original predictors. `--bank current` reads one local campaign. Use the [continuous command](CYCLE.md) only when ready to process local jobs. This branch installs no service and makes no change to TADA, LAB-001 or LAB-002.
