# TADA Labs

**The TADA Idea Lab** — *Experiment. Validate. Adapt.*

TADA Labs is an independent research, experimentation, and incubation project associated with [The Adaptive Disaster Appliance (TADA)](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance). Experimental work is isolated from TADA production and release commitments.

## Founding project

**[LAB-001 / IDEA-034 — Universal Numerical Data Storage & Adaptive Terrain Compression](projects/LAB-001/CHARTER.md)**

The original idea and IDEA-034A–P roadmap are approved for incubation. Implementation findings, benchmarks, and integration decisions must remain evidence-based; approval of the research agenda does not certify a particular codec, format, or deployment.

## Next after LAB-001

**[LAB-002 / IDEA-042 — TESSERA: Contextual & Predictive Imagery Compression](projects/LAB-002/CHARTER.md)**

The [42 approved research items](projects/LAB-002/ROADMAP.md) cover IDEA-042A–Z and IDEA-042-AA–AP, including seam-aware coding and task-aware fidelity. Keep LAB-001 active first. At handoff, use the [LAB-002 OMP prompt](prompts/lab-002-tessera.md) to begin **IDEA-042N and IDEA-042O together**. The [pilot and results](projects/LAB-002/BENCHMARK-EVIDENCE.md) cover constant RGB blocks only. The real validity-mask benchmark is pending.

## Start here

- [Lab Charter](CHARTER.md) — boundaries, authority, and graduation.
- [Project Registry](docs/PROJECT-REGISTRY.md) — project IDs and status.

- [LAB-001 Charter](projects/LAB-001/CHARTER.md) — first project.
- [LAB-001 Roadmap](projects/LAB-001/ROADMAP.md) — phased, verification-driven execution.
- [OMP Kickoff](prompts/00-OMP-KICKOFF.md) — inspect, reconcile, plan and build.
## Development
Prerequisites: Python 3 and OSGeo GDAL Python bindings. The current host uses GDAL 3.13.3 and needs no extra package install. Portable bootstrap for a clean host is not yet specified. Optional local-source configuration uses `LAB001_SOURCE_ROOT`; the current benchmark uses the documented remote DEM URL.

Verify GDAL:
```sh
python3 -c 'from osgeo import gdal; print(gdal.VersionInfo("--version"))'
```

Run source tests:
```sh
(cd projects/LAB-001 && python3 -m unittest -v)
```

Run bounded benchmark:
```sh
python3 projects/LAB-001/benchmark.py
```

The benchmark reads small remote windows and uses Lab-temporary outputs. `completed_unqualified` returns exit code 2 (trial completed, qualification incomplete); exit 0 means this run's checks passed; it does not establish full benchmark qualification. Exit 1 means failure.

## Working principles

Preserve durable progress, observable execution, reproducible benchmarks, recovery-aware design, resource-conscious development, and isolated repositories. Keep the original IDEA number alongside the internal LAB project identifier. A lab result is not automatically a TADA implementation or release.
