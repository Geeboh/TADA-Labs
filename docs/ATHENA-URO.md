# When is a relationship cheaper to store?

**Universal Representational Optimisation · 28 December 2026**

[All 140 directions](URO-REGISTER.md) · [Interactive experiments](representation/uro/index.html) · [Machine-readable register](representation/uro/register.json) · [Evidence](representation/uro/evidence.json) · [Scheduler](ATHENA-RESEARCH.md)

For one synthetic channel pair, the second channel was a transformation of the first with a few corrections. Encoding both directly cost 520 bytes. Storing the first channel, a scale, an offset and exact residuals cost 292. On an exact duplicate the direct method already cost 288 bytes. Even the cheapest rule cost 289. **The strongest control often changes which structure is worth representing.**

## Scope and execution

The owner approved the 140 URO directions as a coordinated programme. The [register](URO-REGISTER.md) keeps every original key, describes overlaps with the existing work and gives each direction a next test. Its **20 pilots** cover all seven groups. **53 related directions** share part of an existing experiment. **67 open directions** have a proposed test. The latter 120 have no dedicated executable comparison in this edition. No new laboratory, TADA IDEA or release commitment was created.

ATHENA-RESEARCH runs these probes through the existing RA, CE, ER and UKR programmes. LAB-004 is a recipient for storage experiments. The 20 original BIT, RAD, NUM and CON comparisons and the FRA1 decoder stay intact. The [previous edition](ATHENA-REPRESENTATION.md) and [FRA-01 research branch](https://github.com/Geeboh/TADA-Labs/tree/adac688e469a72392f74f6f3a670677bfd282dd0/projects/FRA-01) remain distinct evidence. The official LAB-001 qualification, LAB-002 handoff with N and O together, LAB-003 fidelity contracts and offline ARGUS scope are unchanged.

On a new managed build the next-phase queue begins with the two DATA recovery comparisons, BIT-02, exact-reuse, then URO-01. The queue alternates existing technical work with representation studies. Within the representation studies, URO alternates with the earlier atlas. The director runs independent comparisons concurrently within the shared slot budget. It checks available resources and lab pins before admission. No fixed delay separates these studies. No artificial completion records are inserted. These probes require neither a paid model nor external data.

Search [Research activity → Topics](ATHENA.md#research-activity) for `URO` to follow local comparisons on the running build. **ATHENA Intelligence → FRA-01** shows each comparison and the full register by stage after the institutional scan. If the register is unavailable the link opens the committed source. A pilot can be queued, in progress or complete on a given installation. Earlier results in the offline edition never advance that installation's queue.

An active, compatible managed installation with automatic updates enabled checks tested main revisions every 15 minutes. For a deliberate manual upgrade on the installed host, use `athena update --start --auto-update`. It qualifies main, drains active assignments at handover, remembers the dashboard address preference and re-enables automatic checks. Use `athena version`, `athena updates` and **Research activity** for verification. Leave an intentional pause or version pin in place unless the operator chooses to change it. [Operations and rollback](ATHENA.md).

## What the offline experiments measured

Each row compares a control A and candidate B on identical synthetic inputs in A B B A order. Lower is better only for the named metric. Sixteen candidates reduced that metric and four increased it. Comparisons share some fixtures. The counts cannot estimate a probability of success on real data. Open the links in a local copy for case controls, counterexamples, replay commands and the source identities.

| Study | Change | A → B | Boundary |
| --- | --- | ---: | --- |
| [URO-01](representation/uro/URO-01.html) | Byte to 16-bit PCM second differences | 1,583 → 1,094 B | Pairing hurt the byte ramp. |
| [URO-03](representation/uro/URO-03.html) | Previous byte to previous row | 661 → 687 B | One byte saved on columns, 27 lost on rows. |
| [URO-04](representation/uro/URO-04.html) | Add circular motion to frame prediction | 1,849 → 1,392 B | Static and unrelated frames tied. |
| [URO-05](representation/uro/URO-05.html) | Align seven repetitions to a paid template | 1,648 → 834 B | Known 64-byte period. Frequency discovery remains open. |
| [URO-13](representation/uro/URO-13.html) | Interleave eight parity groups | 236 → 47 failures / 275 | At nine missing bytes every tested start failed. |
| [URO-20](representation/uro/URO-20.html) | Vary the decoder used by the second copy | 10 → 9 failures / 15 | Loss of the common reader still defeats both copies. |
| [URO-26](representation/uro/URO-26.html) | Share rotated and reflected tiles | 619 → 419 B | Orientation costs 12 bytes on each bank of 32 tiles. |
| [URO-27](representation/uro/URO-27.html) | Store row transitions | 288 → 686 B | Three wins were outweighed by the alternating grid. |
| [URO-41](representation/uro/URO-41.html) | Search power-of-two strides | 1,698 → 1,203 B | Period 16 explains the entire gain. Period 17 tied. |
| [URO-61](representation/uro/URO-61.html) | Search 455 partitions | 520 → 396 B | Cut metadata penalises an already aligned step. |
| [URO-67](representation/uro/URO-67.html) | Invert an eight-term causal sum | 810 → 1,061 B | A mismatched filter can double coefficient width. |
| [URO-82](representation/uro/URO-82.html) | Allow negative exception lists | 9,784 → 9,288 B | Only masks with fewer than 31 holes benefit. |
| [URO-89](representation/uro/URO-89.html) | List missing graph edges | 313 → 239 B | A packed triangle would use only 92 bytes across all four graphs. |
| [URO-95](representation/uro/URO-95.html) | Propagate requested centres backwards | 2,048 → 788 reductions | Dense demand tied. Planning is extra work. |
| [URO-101](representation/uro/URO-101.html) | Extend difference depth to four | 747 → 372 B | Only the quadratic and cubic blocks improved. |
| [URO-116](representation/uro/URO-116.html) | Search past a tie or loss | 786 → 389 B | Search increased from 18 to 30 frame trials. |
| [URO-121](representation/uro/URO-121.html) | Also allow a rule on the first channel | 2,196 → 1,737 B | Only complements and noisy affine pairs benefited. |
| [URO-123](representation/uro/URO-123.html) | Reversible midpoint and difference | 2,196 → 2,067 B | The odd-period pair grew by 30 bytes. |
| [URO-124](representation/uro/URO-124.html) | Alternate channel bytes | 2,196 → 2,655 B | The odd-period pair saved three bytes. |
| [URO-134](representation/uro/URO-134.html) | Aggregate during reconstruction | 4,608 → 1,536 byte visits | This excludes framing and measures logical visits only. |

## What emerges across experiments

**Price the choice itself.** URO-121, 123 and 124 use the same six inputs. The best fixed candidate costs 1,737 bytes. Summing the cheapest complete frames per pair gives 292 + 289 + 287 + 520 + 55 + 289 = 1,732 bytes. The existing profile can distinguish the modes. A hypothetical extra byte per pair would bring the total to 1,738. Try both calculations on the URO-121 page. A fresh test should budget the extra search and compare an inexpensive selector with trying every mode.

**Keep more than one objective.** URO-124 shows how interleaving can hurt compression. URO-13 shows how spreading adjacent losses can aid recovery. These use different streams, so neither proves a joint benefit. Under URO-137, next run the same stream in both layouts with the same redundancy, a fixed page size and a frozen read trace. Measure full bytes, lost objects, worst-case reads and repairs. Reject any silent wrong answer. Retain non-dominated choices rather than summing unlike metrics.

**Test when to stop.** A URO-116 cubic remained at 264 bytes for three consecutive depths, then fell to 26. A fourth-degree block followed 259, 189, 188, 233, 29. Test one additional trial after a loss on unseen sequences, charge verification and cap total trials. Compare the lost saving with the avoided work. A small residual does not certify that its model is worth keeping.

**Check what a shared dependency costs to lose.** Challenge URO-20 and URO-121 with a missing dictionary, obsolete evaluator, damaged length, unavailable reference and a cold recipient. Record the largest affected region and the cost of the smallest independent recovery package. For URO-17 keep original bytes, mask semantics, decoded values and answers to specific queries as separate identities. Never deduplicate on a geometric or topological fingerprint alone.

## Additional controls for the next cycle

These additions refine existing keys and do not consume new laboratory numbers.

| Work to extend | Missing control and decision |
| --- | --- |
| URO-01, 02, 41, 55 | Change alignment by one byte, include odd tails and partial tiles, sweep prime strides and count padding. Compare native lossless audio codecs and a conventional compressor with equivalent framing. |
| URO-24, 25, 33, 89 | Construct distinct shapes with equal summary statistics. Measure false matches before exact verification. Compare both edge lists with the packed triangle and a direct query. |
| URO-61, 79, 116 | Freeze trial budgets before seeing new families. Report best fixed method, paid selector, oracle, no-op and shuffled controls along with the largest expansion and search time. |
| URO-84, 95, 96 | Preserve masked payloads, signed zero, NaN payloads, unknown support and stale masks. Test narrow requests crossing seams and rereads after edits. Require exact bits where promised. |
| URO-107, 108, 115 | Keep training and evaluation apart by source, place and date. Charge dictionary distribution once per receiver, lost-version recovery and cold lookup. A replayed failure can be a regression test, never a fresh holdout. |
| URO-127, 130, 139, 140 | Reject dependency cycles, unsupported operators and excessive fan-out before evaluation. Compare materialisation, recomputation and fused queries after one source edit. Charge invalidation, migration and rollback. |

Use the existing knowledge transfer process for both successes and failures. Send the selector crossover and forced expansions to FRA-01 and LAB-004, mask and query limits to LAB-001/003 and later TESSERA, correlated fault cases to SISYPHUS, PHOENIX and ARGUS, and expression reuse costs to WEAVE and other matching projects. Every transfer needs the input, operation, scope, counterexample, cost, code version and a receiving oracle. No cross-repository modification or adoption follows from this edition.

## Reproduce and challenge

Use a Linux source checkout with CPython 3.12 and the zlib version recorded in [evidence.json](representation/uro/evidence.json). The offline book is outside the installed runtime. Replay acquires both existing research locks, checks source identities before and after, and executes each arm with the existing 20 second deadline and 256 MiB address-space ceiling. Do not run it concurrently with qualification. It writes no managed outcomes and makes no external calls.

```sh
python3 -B -S -m athena.atlas_replay --uro --check
python3 -B -S -m athena.atlas_replay --topic URO-121 --check
python3 -B -S -m athena.atlas_replay --check
python3 -B -S docs/representation/build_uro.py --check
python3 -B -S docs/representation/build.py --check
python3 -B -S -m unittest discover -s tests -v
```

The third command checks the frozen 20 original results and original kernel identities under the newly recorded engine. Each byte comparison includes its specified frame and corrections. The recovery arms use 32 coded bytes or two 136-byte replicas with intact profile knowledge. They count failures separately and verify each returned answer against the original. The other two work counters measure explicit logical operations. Timings and peak memory in private reports include construction and checks. Physical I/O, joules and real deployment performance remain unmeasured. No parent data, devices, remote codecs or release changes enter these experiments.

The [media](../athena/uro_media.py), [geometry](../athena/uro_geometry.py) and [operation](../athena/uro_operations.py) modules implement the pilots. Retain ties and losses. Before extending a finding, freeze an independent workload and a stronger control. A source or decoder change needs a separate evidence record, with the original edition retained.
