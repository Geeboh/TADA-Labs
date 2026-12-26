# TADA Labs

**The TADA Idea Lab** — *Experiment. Validate. Adapt.*

TADA Labs is an independent research, experimentation, and incubation project associated with [The Adaptive Disaster Appliance (TADA)](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance). Experimental work is isolated from TADA production and release commitments.

## Discovery library

Open [the interactive library](projects/FRA-01/discoveries/index.html) locally from the checkout or extracted archive. Change the data, test a boundary and follow the evidence. Start with [What survives half a byte?](projects/FRA-01/discoveries/half-byte.html)

[Research index](projects/FRA-01/discoveries/research.html) · [Cross-project standard](docs/STD-BDL-01.md) · [Generate and verify pages](projects/FRA-01/library/README.md) · [Machine-readable catalogue](projects/FRA-01/discoveries/catalog.json)

## Founding project

**[LAB-001 / IDEA-034 — Universal Numerical Data Storage & Adaptive Terrain Compression](projects/LAB-001/CHARTER.md)**

The original idea and IDEA-034A–P roadmap are approved for incubation. Implementation findings, benchmarks, and integration decisions must remain evidence-based; approval of the research agenda does not certify a particular codec, format, or deployment.

## Next LAB-002 — queued after LAB-001

**[LAB-002 / IDEA-042 — TESSERA: Contextual & Predictive Imagery Compression](projects/LAB-002/CHARTER.md)**

The [42 approved research items](projects/LAB-002/ROADMAP.md) cover IDEA-042A–Z and IDEA-042-AA–AP, including seam-aware coding and task-aware fidelity. Keep LAB-001 active first. At handoff, use the [LAB-002 OMP prompt](prompts/lab-002-tessera.md) to begin **IDEA-042N and IDEA-042O together**. The [pilot and results](projects/LAB-002/BENCHMARK-EVIDENCE.md) cover constant RGB blocks only. The real validity-mask benchmark is pending.

## LAB-F01 · Mathematical representation and algebraic deduplication

[Charter](projects/LAB-F01/CHARTER.md) · [Approved F01-A–AV](projects/LAB-F01/ROADMAP.md) · [Cross-project invariance and transfer](projects/LAB-F01/TRANSFER.md)

The [FRA-01 experiments](projects/FRA-01/FRINGE.md) measure earlier answers, mathematical resilience and failure cases. Replay with `(cd projects/FRA-01 && python3 -B -S -m fra01 fringe --check)`.

## FRA-01 · 8-bit representation atlas and lossless compressor

[Run the offline experiment](projects/FRA-01/README.md) · [First measurements](projects/FRA-01/BENCHMARK-EVIDENCE.md) · [OMP handoff](prompts/fra-01.md)

This independent research branch preserves the LAB-001 and LAB-002 queue. The atlas, selector and reference decoder use Python 3.12. The optional local worker resumes bounded experiments without an AI service.

```sh
(cd projects/FRA-01 && python3 -B -m fra01 start)
```

## Start here

- [Lab Charter](CHARTER.md) — boundaries, authority, and graduation.
- [Project Registry](docs/PROJECT-REGISTRY.md) — project IDs and status.

- [LAB-001 Charter](projects/LAB-001/CHARTER.md) — first project.
- [LAB-001 Roadmap](projects/LAB-001/ROADMAP.md) — phased, verification-driven execution.
- [OMP Kickoff](prompts/00-OMP-KICKOFF.md) — inspect, reconcile, plan and build.
## Development

Prerequisites: CPython 3.12 on Linux x86_64 with system OSGeo GDAL Python bindings. Keep system GDAL and NumPy unchanged; use one ignored LAB-001 environment with system packages visible.

```sh
/usr/bin/python3 -m venv --system-site-packages projects/LAB-001/.venv
projects/LAB-001/.venv/bin/python -m pip install -r projects/LAB-001/requirements.txt -c projects/LAB-001/requirements.lock
projects/LAB-001/.venv/bin/python -c 'from osgeo import gdal; import numpy; print(gdal.VersionInfo("--version"), numpy.__version__)'
```

`requirements.txt` pins direct codec dependencies. `requirements.lock` constrains the audited Python 3.12/Linux x86_64 runtime closure; system GDAL 3.13.3 and NumPy 2.5.4 remain visible and unchanged. `LAB001_SOURCE_ROOT` remains optional; the bounded benchmark reads only its five documented remote windows.

Run tests and the existing GeoTIFF baseline with the project environment:

```sh
(cd projects/LAB-001 && ../../projects/LAB-001/.venv/bin/python -m unittest discover -v)
projects/LAB-001/.venv/bin/python projects/LAB-001/benchmark.py
```

Run the new five-window numerical screen:

```sh
projects/LAB-001/.venv/bin/python projects/LAB-001/numeric_benchmark.py --limit-windows=1
projects/LAB-001/.venv/bin/python projects/LAB-001/numeric_benchmark.py
```

The first command is a one-window smoke; the second reads each of the five bounded windows once. Existing GeoTIFF `completed_unqualified` returns exit code 2 when a trial completes without qualification. Exit 0 means its checks passed; it does not establish full benchmark qualification. Exit 1 means failure.
## Working principles

Preserve durable progress, observable execution, reproducible benchmarks, recovery-aware design, resource-conscious development, and isolated repositories. Keep the original IDEA number alongside the internal LAB project identifier. A lab result is not automatically a TADA implementation or release.
