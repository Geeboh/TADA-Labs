# Submit new science without a release

The live private science register is separate from the fixed historic
representation editions. Submit a question, hypothesis, or source URL:

```sh
athena research submit "Investigate mathematically derivable allocation"
athena research list
athena research import-issue 106
athena research nominate FULL_SUBMISSION_ID
```

The issue number above is illustrative: use a **research issue**, not a PR.
The issue importer explicitly reads one public TADA-Labs issue; it does not
poll GitHub automatically or fetch arbitrary URLs. The GitHub issue template
describes this route. All question text is limited to 1,200 UTF-8 bytes.
Use Intelligence → Submit science to submit, refresh the paged register and
nominate a question for review. The same-origin dashboard API is
GET /api/science?after=ID and POST /api/science with JSON {"text":"..."} or
{"nominate":"FULL_SUBMISSION_ID"}, using the existing Origin and X-Athena
control token obtained from the printed dashboard URL. LAN controls retain
the existing explicit private-network trust boundary.

No Git commit, worker restart, production database mutation or archive scrub
is needed to submit. A submission is unverified. Nomination creates a
deduplicated Proposed record in the existing Research Decision Centre;
owner approval, exact scope, selected model and spend/time policy are
required before the already-guarded no-tool planning session runs. The
result remains unverified and must be converted into bounded, executable,
independently qualified experiments via existing science admission. No
historical trial counts are invented. STD-KTR-01 and STD-KSE-01 apply to
the proposed falsifiers, provenance, negative outcomes and receiving
qualification. New arbitrary executable algorithms still require review
and an appropriate protocol. No cross-project deployment is authorized.

## Boundaries and concurrency

The canonical private inbox holds immutable content-addressed records and
separate exact source/channel receipts. Unicode NFC, line endings and outer
whitespace normalize; case and internal whitespace are retained because
they can be mathematical semantics. Similar wording is not proof of
scientific identity. The same normalized question never creates another
nomination, even across CLI, HTTP, autonomous calls or GitHub imports.
No semantic-equivalence claim is made. Edited issues preserve previous
submissions and create new IDs when the text differs.

Submission publication is serialized by science-inbox.lock and atomic
no-replace hard-link publication of a flushed temporary file; fsync of
the containing directory precedes acknowledgement. The installation lock
is acquired before inbox/deep-dive locks by CLI and HTTP controls. Issue
network fetch happens outside lifecycle lock. Nomination reads immutable
intake before the existing deep-dive-state lock, then publishes the
decision record using its existing durable mechanism. Repeated requests
recover after ambiguous acknowledgement; if a crash occurs between receipt
and record, retry publishes the record from the retained receipt. No destructive rollback,
ledger migration or shared dataset manipulation is required.

The explicitly refreshed, paged inbox scans only private intake filenames
with bounded result memory, not the scientific archive. It does not run in
the live director/status path. This increment is qualified at 1,000 records;
higher cardinalities need indexed pagination qualification. Instrumentation
records submission/nomination/import latency and failure without payloads.

## Frozen replay dependency closure

The exact archived Python source closure comes from main
9c58b0156ecf777da4cfd3006f033bdc3d3d044a (including the Furl inventory).
The existing URO manifest and both evidence files are unchanged. The
archive digest and per-file historical manifest are checked before running
an isolated copy, with the same shared next-phase and qualification locks,
ABBA order, guardian, comparison and evidence checks. The live modules
are not imported by checked replay. The historic bytes are not regenerated
when live research changes. The archive is inactive outside explicit
historical checks. The zlib runtime still must match the historical edition.
Interrupted replay scratch is disposable, not published evidence.

The installer now materializes the complete tracked runtime, tests and documentation namespaces instead
of a rendered-library-only documentation subset; unrelated project data stays outside the installed runtime. This fixes the missing docs/ATHENA-FURL-RESEARCH.md
failure in the installed qualification of 9c58b015. Every staged blob is
verified against its Git object identity; qualification still precedes
activation. No active release is altered by a failed stage.
