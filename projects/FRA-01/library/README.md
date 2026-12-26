# Interactive discovery library

[STD-BDL-01](../../../docs/STD-BDL-01.md) · [Original half-byte note](../demos/FRA-01-Half-a-Byte.html) · [Catalogue](../discoveries/catalog.json) · [Campaign v1](../evidence/fra01-campaign-v1.md)

## Read it

Open [discoveries/index.html](../discoveries/index.html) in a browser from a local checkout or extracted repository archive. GitHub's file viewer displays the HTML source. No server, installation or connection is needed. Search for a question, recipient or project. Filter by topic or outcome. Each page carries its own controls, evidence identities and limitations. Copy the folder to keep navigation between pages.

Try **Can one fax flip the verdict?** Choose the apparent win and add the source. Canterbury without the shared image goes from 6,705 B saved to 1,590 B extra. The full comparison rejected integration. **Who loses when a code improves?** lets you step through 280 swaps to see what the optimiser sacrificed.

## Research index and GitHub Pages

Open the [research index](../discoveries/research.html) to filter by status, programme or evidence level. Link directly to `research.html#tested`, `#underway`, `#todo` or an ID such as `#F01-X`. The two registers have 74 directions between them. A single discovery can help explain several directions.

[research.py](research.py) reads the [FRA-01 register](../ROADMAP.md) and [LAB-F01 register](../../LAB-F01/ROADMAP.md). Measured and Pilot are tested at different depths. Open means the broader question remains to do. An experiment counts as underway only when a named current activity is recorded in the `underway` object of [research.json](research.json). Use its direction ID as the key and a brief, publicly shareable description as the value. Clear that entry once the work stops or finishes. Update the review date, evidence, related links and tests together. The index counts an active item once and preserves its evidence level. It is a dated snapshot.

For public distribution, the dedicated `gh-pages` branch serves its root. GitHub Pages must be enabled for that source in [repository settings](https://github.com/Geeboh/TADA-Labs/settings/pages). The intended project URL is [geeboh.github.io/TADA-Labs/](https://geeboh.github.io/TADA-Labs/). Check the actual deployment before announcing it.

Run `python3 -B -S -m library.pages` from FRA-01. It exports a fresh private directory containing only the generated static pages, two JSON indexes and a `.nojekyll` marker. [public-v1.json](public-v1.json) records the reviewed file digests. Never stage the repository root or runtime tree for Pages. A new edition requires reviewing the public text, controls, links and digests, then updating the publication manifest and testing again. Keep publication separate from generation. For an approved update, publish the verified directory contents as the complete next tree on the existing Pages branch with a checked parent. Verify the site and its research index over HTTPS. Preserve earlier editions in Git.

## Produce and check FRA-01 pages

Use CPython 3.12 from `projects/FRA-01`.

```sh
python3 -B -S -m library --check
python3 -B -S -m fra01 fringe --check
python3 -B -S -m unittest discover -s tests -v
```

The first command rebuilds in memory and rejects stale, missing or unexpected files. The offline workflow runs this comparison through `tests/test_library.py`. The second command writes a fresh, verified library under the run directory and emits the index path and fresh evidence names. Each successful checked arm, including `--known canterbury` and `--known calgary`, uses its own verified outputs and the pinned historical evidence for other pages. An unchecked run does not publish pages. `complete.json` records experiment completion. Only the separate `library` output indicates successful page generation. A fresh copy is byte-identical to the reviewed edition for matching inputs.

For an authorised editorial update, run `python3 -B -S -m library` to regenerate the tracked edition and inspect the diff. Do not hand-edit output or change historical pins to silence drift. Keep earlier editions in Git and version changed experiments separately. [build.py](build.py) checks the [v1 ledger](../data/fringe-v1.json), all eight fringe evidence files, the atlas, the original demonstration and both historical reports. The report pages recalculate from published numbers. Raw private runners, individual timing traces and hardware measurements are outside this edition.

**Evidence clarification · 27 December 2026.** The historical campaign notes for F02 and F01-Y say that ID 209 was absent. The [pinned recovery file](../evidence/fringe/recovery.json) actually lists 16 IDs including 209. The library checks the list against all 241 atlas maps on all 256 inputs. Preserve the report as written. Evidence revisions on the pages identify the inputs. Run generator commands from the library edition checkout.

The CLI change affects the existing worker's implementation fingerprint. Retain old campaigns with their original revision. Use a fresh campaign name for new work.

## Add a discovery without writing HTML

1. Adapt [hidden-cell.json](records/hidden-cell.json) with a fresh stable lower-case slug. Put the reviewed file in `library/records/<slug>.json`. Keep the full field set. `revision` identifies the source, `replay` gives the method and `cases` gives at least two distinct recorded scenarios. All case fields are text, including units. `result` is `Positive`, `Mixed`, `Negative` or `Inconclusive`. Use other local slugs for `related`.
2. Compare the cases to the original evidence. Keep the reference, domain, denominator, limits, control, failure and transfer test explicit. Include only data safe to distribute. Review the scientific interpretation independently of the rendering.
3. Regenerate and check. [render.py](render.py) discovers new records automatically, hashes each input and produces a case selector, an index entry, a page and catalogue metadata. JSON cannot supply executable markup or scripts. More elaborate demonstrations live in reviewed Python adapters. Add an oracle and browser checks for each new calculation.

For a **different project**, copy only [render.py](render.py), [style.css](style.css) and your own reviewed records into its tools and input directories, or implement the standard locally. This example builds the portable single-record edition in a new directory. It is separate from the FRA-01 edition.

```sh
mkdir -p ../../.runtime
out=$(mktemp -d ../../.runtime/discovery-example.XXXXXXXX)
python3 -B -S library/render.py library/records "$out" --brand "Example research"
python3 -B -S library/render.py library/records "$out" --brand "Example research" --check
```

Choose a dedicated empty destination for a new library. Do not point it at evidence, shared data or a working directory. Unknown output files cause a stop for inspection. Generated copies use no package manager or build service.

## Check browser behaviour

When Chromium and `playwright-core` are available, run `node tests/discovery-browser.mjs`. Set `CHROMIUM_PATH` to the local executable and `NODE_PATH` to the module directory if needed. The optional test opens local files, blocks outside requests, exercises the index, calculator controls and negative cases at widths 360 and 1050, and checks errors and horizontal overflow. Record unavailable browser coverage explicitly. This tooling is unnecessary for reading the pages.
