# Corpus-scale release qualification

The previous update path repeatedly moved complete historical trial and direct
receipt payloads into Python, decoded them and recomputed their digests, with
a fixed 600-second deadline. This made even healthy, steadily progressing
qualification fail as the corpus grew.

Native qualification now scans actual stored UTF-8 bytes with PostgreSQL
SHA-256, in a single read-only repeatable-read snapshot. Named cursors bound
metadata transfer; only unseen, changed or expired content is fetched in
bounded batches and subjected to full original identity, canonicality and
digest validation. Current receipt acknowledgement and duplicate identity
checks are never replaced by cached checks. Verification still checks every
completed trial and direct receipt in the snapshot, not a high-water mark.

A disposable, owner-only cache in `.runtime/athena/doctor-proofs-v1` stores
authenticated content proofs scoped to the native authority and verification
contract. Proofs bind the actual content hash and relevant evidence identity;
they expire after seven days and must be revalidated on the next check.
Missing, unsafe, invalid or unavailable proofs do not authorise evidence.
Partial completed proof batches survive an interrupted verification. The cache
is not a research database, is not required for recovery and never changes
the historical evidence or decisions. The SQLite authority retains its
original full verification. To explicitly ignore all previous proof reuse:

```sh
athena doctor --read-only --full
```

There is still a linear read of the historical bytes inside PostgreSQL to
detect changes without trusting a stored checksum. Cold full verification can
be I/O-intensive; this does not claim constant-time qualification or reduce
evidence integrity. Progress reports distinguish authority checks, branch
pins, counts, validated evidence and unchanged proofs. The new installer
supervises progressing checks rather than imposing an absolute corpus-size
deadline; 180 seconds without progress fails closed. It does not relax the
test, GitGuard, branch, evidence, drain or activation gates. Old candidates
retain their legacy deadline.

An already installed launcher predating this repair still has the old deadline.
If it cannot qualify the new release, use the exact reviewed installer blob
from the guarded fetched main revision as a temporary bootstrap, then run the
ordinary installer update. Check the blob identity against the qualified
release and retain the existing canonical checkout, GitGuard, test and
activation procedure. Do not manually switch the active version or suppress
doctor. Thereafter ordinary updates use the new verifier.
