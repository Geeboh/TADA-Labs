# Progressive constraint reconstruction and adaptive property synthesis

**Owner decision:** “Everything Approved! Open the labs!” (30 December 2026).
PCGR and AMPS are cross-laboratory coordination programmes, not new lab IDs.
FRA-01 supplies bounded mathematical witnesses; LAB-F01 studies rules;
LAB-001/002/003 may later test real numerical, imagery and multidimensional
fixtures; LAB-004 evaluates storage, selective access and joint recovery cost.
SISYPHUS, PHOENIX, ARGUS and every other appropriate project may receive
qualified findings under STD-KTR-01, not code deployment or scope changes.

## Hypothesis and limits

Recover the smallest set of unknown values by intersecting *independently
surviving exact* properties, deriving new consequences, and enumerating only
the residue. A checksum can verify a candidate but a cryptographic digest
does not give a meaningful numerical distance. CRCs admit algebraic inversion
in certain known-erasure models. A finite candidate set C has residual
log2(|C|) bits under a uniform candidate interpretation; this is a count
reduction, not entropy under an arbitrary prior or the size of metadata.
The marginal value of a new property is conditional on all existing ones.
Duplicated or derived properties do not supply independent information.
Probabilistic predictions may rank but cannot eliminate exact candidates.
No algorithm can guarantee recovery when surviving observations do not
distinguish the originals. Missing, corrupt and contradictory witnesses, weak
checksums, incomplete searches, ambiguous candidate sets and verified exact
matches remain distinct. Never trust the first matching candidate as unique.

Four nibbles (65,536 ordered sequences) anchor the original discussion:
(2,5,9,12) has sum 28, product 1080, range 2–12, sum of squares 254.
The initial experiment compares complete candidate sets at every stage;
the final intact SHA-256 is a practical verification witness, not a proof
against arbitrary collisions. Retain all ambiguous/contradictory classes.
The 12-bit CRC experiment enumerates 4,096 possible missing bit strings in A,
and solves the affine CRC equations through GF(2) elimination in B.
The separate 32-bit check samples four source values; it does not enumerate
all 2^32 cases. Neither CRC nor a single fixed digest authenticates metadata.

## Work plan and reconciliation

See [the complete direction register](ATHENA-NEXT-PHASE.md#pcgr--progressive-constraint-guided-reconstruction).
The starting studies extend, rather than replace, ER-01/02/04/05/07,
AMG-certainty/resilience, URO-13/20, CE-04/07 and applicable FRA-01/LAB-F01
directions. ER-02 already recovers a known erased row from column sums;
PCGR-03 considers the entire 2x2 grid missing, retaining all ambiguous
solutions. ER-07 uses residues modulo 16 and 17; PCGR-01 investigates
CRC linear algebra and PCGR-06 tests digest-guided bounded search. PCGR-12
tests a different fault model and charges shared query metadata plus an
independent digest. Retain original receipts, negative findings and IDs.

Initial development ABBA structural results (synthetic fixtures only; see the
[portable structural receipts](ATHENA-CONSTRAINT-RECONSTRUCTION-EVIDENCE.json)):


| Study | A | B | Primary unit |
| --- | ---: | ---: | --- |
| PCGR-01 | 16,384 | 56 | CRC evaluations on the 12-bit trials |
| PCGR-02 | 72 | 57 | SHA evaluations; B increases bytes hashed and stored |
| PCGR-03 | 393,216 | 96 | candidate visits |
| PCGR-04 | 393,216 | 1,872 | candidate visits |
| PCGR-05 | 1,966,080 | 333,712 | candidate visits across stages |
| PCGR-06 | 1,280 | 24 | candidate visits |
| PCGR-07 | 1,280 | 5 | candidate visits; wrong relation rejected |
| PCGR-08 | 1,536 | 261 | candidate visits; unsupported class falls back |
| PCGR-09 | 768 | 768 | complete metadata bytes; no saving against strong control |
| PCGR-10 | 16,384 | 64 | candidate visits |
| PCGR-11 | 1,792 | 1,792 | candidate visits; duplicate witness supplies no information |
| PCGR-12 | 400 | 336 | data + query + independent digest + backup bytes |
| AMPS-01 | 320 | 64 | item visits, not CPU operations |
| AMPS-02 | 136 | 72 | complete property-frame bytes |
| AMPS-03 | 4,128,768 | 32,256 | candidate/item visits; indexing uses extra memory |
| AMPS-04 | 1,088 | 1,072 | complete class-tagged metadata bytes |
| AMPS-05 | 1,280 | 768 | complete property-frame bytes |
| AMPS-06 | 16,128 | 8,192 | item visits; direct sum field required |

PCGR-09 uses an already injective sum + weighted-sum control; selecting a new
property set does not beat it on stored bytes. PCGR-11 deliberately retains
ambiguity. PCGR-02 trades extra storage and hashed bytes for fewer hash calls;
not a blanket performance win. AMPS-05 eliminates a derived field, not
independent information. The structural counts exclude fixture generation
and separate correctness controls; CPU/wall/RSS observations include control
work inside each timed function and are not a timing qualification. Physical
I/O, energy and unmeasured recovery/storage costs remain unknown. No metadata
or inverse selector overhead may be omitted from subsequent storage claims.

## Managed execution and ongoing discovery

The dispatcher adds 18 roots to the existing revision-scoped queue; seven
initial roots enter after existing DATA/AMG priorities, with all other root
IDs preserved. Every study executes four guarded, sequential ABBA arms in
an independently claimed slot. The existing director enforces memory,
time, pause, drain, receipt and restart safeguards; no parallel control
path, new daemon, source branch, schema migration, model calls or cooldown.
All results use exact source/output digests, scoped contracts, observation
commitments, and ABBA repeat checks. Complete positive, equal and adverse
measurements remain distinct from failed or incomplete receipts. The first
AMPS-03/06 roots seed additional bounded property experiments after valid
receipts. Adjacent alphabet sizes 4/8/12/16 and classes all/ordered/equal
challenge results in both directions. Existing revision/recipe uniqueness
prevents repeat cycles and convergent duplicate work. These are finite
scientific domains, not limits on the wider autonomous discovery engine.
Future studies should test property kernels, derived-observation graphs,
adaptive subset discovery, differential fault models, corrupted metadata,
cross-dimensional recursive propagation, selective reads, and novel
hypotheses derived from real recipient evidence. Extend only with fair
controls, measured marginal candidate reduction and paid metadata.

**Concurrency / responsiveness:** pure probes use no shared mutations or
operator-path reads. Queue identity, claim stamp, immutable receipt,
transactional completion and descendant deduplication remain the existing
authoritative state; stale or duplicate receipt rejection keeps its current
linearization point. Source work uses bounded guarded subprocesses,
the same lock order and existing observations. No new locks, background
polls, direct SQL producers or synchronous dashboard work are introduced.
See STD-CSE-01, STD-ORS-01, STD-POC-01 and STD-MFE-01. Operational latency
and physical resource savings are unqualified on the deployment host.

## Next experiments and transfer gates

Begin at FRA-01 with exhaustive bounded property and collision census.
Extend to 8/16/32/64-bit words and masked terrain/imagery only after
appropriate proof or sampled controls (do not assert exhaustive wide
coverage). Compare GF(2) rank, uncertainty reduction, metadata bytes,
candidate verification, rule provenance, storage/access/compression cost,
elapsed time, RSS, false match rates, and failure rates against strong
checksums, parity and erasure-code baselines. Measure independent and
correlated loss, metadata loss, inconsistent or stale relationships, and
random/noisy controls. Recursive inference must not reuse a guess as
independent evidence. Keep exact integer semantics, masks and special-value
contracts. Use approved read-only real data only with before/after source
identity checks; no TADA release or dataset mutations. Transfer only
applicable verified evidence, including failures; independent receiving
qualification and production admission are separate.
