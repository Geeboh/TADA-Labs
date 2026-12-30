# TADA Labs

**The TADA Idea Lab** — *Experiment. Validate. Adapt.*

TADA Labs is an independent research, experimentation, and incubation project associated with [The Adaptive Disaster Appliance (TADA)](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance). Experimental work is isolated from TADA production and release commitments.

## ATHENA · Research Directorate

[POLYMORPH / IDEA-059 research programme](docs/IDEA-059-POLYMORPH.md) investigates explicit multi-view representations, portable passive data and resilience tradeoffs.

[Adaptive Mathematical Geometry](docs/ATHENA-ADAPTIVE-GEOMETRY.md) connects measured discoveries through transform-dependent seams, hidden dimensions, exact queries and resilience.

[Public activity](https://geeboh.github.io/TADA-Labs/athena/) · [Reviewed trials](https://geeboh.github.io/TADA-Labs/athena/reviewed/) · [Run the director](docs/ATHENA.md) · [Try the first discoveries offline](docs/athena-library/index.html) · [Read the evidence](docs/ATHENA-IMPROVEMENT.md) · [OMP continuation](prompts/athena.md)

ATHENA assigns falsifiable experiments to parallel workers in separate laboratory branches. Its Documentation Department maintains an interactive register. Evidence, user interests and historical results influence the next experiments. The [Research activity](docs/ATHENA.md#research-activity) view shows lab trials and managed studies together, with shared slot counts, follow-up questions and measured results. Idle laboratories collapse under the active controls. The [methods lab](docs/ATHENA.md#how-athena-develops-new-methods) invents and verifies new prediction rules and ways to challenge them, then sends successful pairs back to the labs. A separate improvement lab tests changes to future scheduling while research continues.

The dashboard’s [Foundational Rules](docs/ATHENA.md#foundational-rules) page groups measured relationships by significance. Each entry gives the formula, practical implication, limits and supporting trials. The [relationship extraction lab](docs/ATHENA.md#relationship-extraction-lab) develops new ways to find patterns. Every admitted method revisits the entire trial history and keeps checking future measurements. Open a rule to explore the measured points, including counterexamples.

Open **[ATHENA](docs/ATHENA-INTELLIGENCE.md)** on the dashboard to explore research over time, cross-lab transfers, dead ends, efficiency, system health and repair priorities. ATHENA-META checks proposed directions against later evidence and runs bounded A/B comparisons on eligible queued work. Recurring operational failures move up the improvement queue. The telemetry stays on your installation.

[ATHENA-SYNTHESIS](docs/ATHENA-SYNTHESIS.md) extends the existing historical-learning engine with a bounded, evidence-linked Knowledge & Discoveries Centre, cross-lab relationships, and composite research hypotheses under [STD-KSE-01](docs/STD-KSE-01.md).

[ATHENA-ENGINEERING](docs/ATHENA-ENGINEERING.md) investigates recurring operational faults while labs continue working. It compares bounded source repairs, requests independent OMP review and publishes qualifying changes through GitHub. The **Engineering** tab tracks each investigation and its outcome. Managed engineering can incur model charges.

[ATHENA-RESEARCH](docs/ATHENA-RESEARCH.md) runs permanent local technical studies, including [STD-MFE-01 adaptive memory-first execution](docs/STD-MFE-01.md), and records supported candidates for Engineering and cross-project knowledge transfer without changing production storage. [STD-POC-01](docs/STD-POC-01.md) governs the permanent profile–optimise–confirm cycle. [STD-CSE-01](docs/STD-CSE-01.md) governs concurrency safety, atomic ownership, adversarial qualification and retrospective audits. [STD-ORS-01](docs/STD-ORS-01.md) governs operational responsiveness and service isolation.

Managed ATHENA [updates itself](docs/ATHENA.md#automatic-software-updates) by default. It tests compatible changes from main while labs run, lets active assignments finish and resumes the saved queue on the same dashboard address. Use `athena updates` for status or `athena launch --no-auto-update` to opt out.

When several programmes expose a new question, ATHENA can [commission a field lab](docs/ATHENA.md#new-fields-and-cross-lab-checks) on its own branch. All labs share evidence and compatible experiments can be repeated under another lab’s protocol. Performance reviews compare like workloads and check proposed scheduling changes before applying them.

Open **Discovery library** on the dashboard for one playable example per selected finding. Toggle measurements, explore the graph and see where the explanation stops holding. **Trial archive** lets you search and try any completed experiment. [Explore the latest preliminary findings](https://geeboh.github.io/TADA-Labs/athena/preliminary/).

Continuous mode also checks for [public library updates](docs/ATHENA.md#public-library-updates) every 15 minutes. The Documenter can publish an interactive preliminary finding while the lab is still working. It screens for substantial surprises, collapses repeated findings and keeps independently reviewed trials separate. Set `ATHENA_PAGES=off` before launching to disable publication.

For an [unauthenticated LAN dashboard](docs/ATHENA.md#lan-dashboard), run this in the existing checkout. Open the printed private IPv4 URL from another device on the trusted network. Anyone who can reach the service from a private address can view the research and operate the controls.

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - install --start --lan
```

The [installation guide](docs/ATHENA.md#install-and-start) also covers local access. For a foreground session in this revision with Python 3.12, Git and OMP Bash GitGuard enabled, run the following command.

```sh
python3 -m athena dashboard --start --lan
```

The first campaign runs offline on synthetic data across LAB-001, FRA-01 and [LAB-003](projects/LAB-003/CHARTER.md). The [portfolio](athena/portfolio.json) preserves other programmes and their prerequisites. Keep the process running to continue. The [operations guide](docs/ATHENA.md) covers finite runs, evidence, limits and restart.

## Founding project

**[LAB-001 / IDEA-034 — Universal Numerical Data Storage & Adaptive Terrain Compression](projects/LAB-001/CHARTER.md)**

The original idea and IDEA-034A–P roadmap are approved for incubation. Implementation findings, benchmarks, and integration decisions must remain evidence-based; approval of the research agenda does not certify a particular codec, format, or deployment.

## Next LAB-002 — queued after LAB-001

**[LAB-002 / IDEA-042 — TESSERA: Contextual & Predictive Imagery Compression](projects/LAB-002/CHARTER.md)**

The [42 approved research items](projects/LAB-002/ROADMAP.md) cover IDEA-042A–Z and IDEA-042-AA–AP, including seam-aware coding and task-aware fidelity. Keep LAB-001 active first. At handoff, use the [LAB-002 OMP prompt](prompts/lab-002-tessera.md) to begin **IDEA-042N and IDEA-042O together**. The [pilot and results](projects/LAB-002/BENCHMARK-EVIDENCE.md) cover constant RGB blocks only. The real validity-mask benchmark is pending.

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

See [next-phase research programmes](docs/ATHENA-NEXT-PHASE.md) for computational elimination, adaptive storage, knowledge reuse, resilience and resource tradeoffs.

## FRA-01 representation experiments

[Explore 20 synthetic comparisons offline](docs/representation/v1/index.html) · [Read the findings and 61 research questions](docs/ATHENA-REPRESENTATION.md) · [Reproduce the evidence](docs/ATHENA-REPRESENTATION.md#evidence-measurement-and-decision-rules)

ATHENA-RESEARCH compares bit-aligned copies, signed and mixed radices, complex addressing, constant-derived dictionaries and recovery constraints. The register includes costs that increased or stayed equal. The managed director uses the outcomes of the 20 original studies to [generate follow-up experiments](docs/ATHENA-RESEARCH.md#fra-01-representation-experiments). Search for a topic such as `BIT-02` in **Research activity** to follow its progress.

## Universal Representational Optimisation

[Explore the 20 URO comparisons](docs/representation/uro/index.html) · [Find all 140 approved directions](docs/URO-REGISTER.md) · [Review measurements and limits](docs/ATHENA-URO.md)

ATHENA tests alternative representations, including the cost of encoding one dataset as an operation on another. Filter **Research activity → Topics** by `URO` for local progress. Open **ATHENA Intelligence → FRA-01** to compare results and filter the URO register.
