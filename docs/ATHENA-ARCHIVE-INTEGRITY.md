# Archive integrity independent of release qualification

Owner-approved separation, 31 December 2026. The old gates hashed every
registered compacted Parquet file in the candidate doctor **and** again at
director startup. The previous incremental verifier deliberately retained
these reads. The owner approved moving detection of latent physical
corruption in unused segments to independent full scrubs, while preserving
authenticated science, physical read-time hashes, backup, authority,
lifecycle and full-audit safeguards.

## Contract and one-time activation

The archive remains content-addressed by exact SHA-256 with the existing
PostgreSQL append-only registry, private authority key, authenticated
references, canonical object validation and database mutation tracking.
No authority or data format migration. The private HMAC receipt binds
authority, archive placement, registered metadata, digest, checked time
and identity of the opened inode **while kernel immutability is enforced**.
No path, size, timestamp, permission or claimed hash alone authorizes reuse.
Missing seal, changed identity, missing/tampered/expired receipt or busy
receipt cache forces actual hashing; unsafe evidence fails closed. A
receipt does not certify the current health of unread physical sectors.

Linux OpenZFS implements immutable inode flags, but actual pool features
and service privileges (particularly inside containers) must be tested.
The archive tier must pass a scratch-inode probe: flag readback, rejected
new and pre-existing writable handles, and changed sealed identity after
unseal/rewrite/reseal with mtime restored. The capability policy is bound to the kernel release and actual private archive directory device/inode; a change requires requalification. A failed explicit re-sealing probe revokes the previous policy. No pool, dataset, kernel or
machine-wide setting is changed. No capability or flag setting is bypassed.

After installing the qualified release, in a maintenance window with
verified recoverable backup of PostgreSQL, the archive and runtime:

    athena shutdown
    athena storage cold-seal --backup-confirmed
    athena launch

This explicitly stopped operation tests the actual tier, seals registered
files, hashes their actual sealed bytes and durably publishes authenticated
receipts. No source bytes or names are deleted, moved or rewritten. Older
releases can still read sealed files; they use their old full scans.
Immutable files cannot ordinarily be changed, unlinked, renamed or linked,
even by the owner; a privileged operator must deliberately clear a flag
for a necessary repair. Never clear archive flags for routine updates.
A cancelled or failed seal may leave a subset immutable; rerun under the
same exclusive maintenance contract. If a capability probe fails, retain
full checks. Future guarded offline publications inherit explicit policy
after durable linking, before registry commit; newly sealed files are
hashed on admission. An external/relocated tier needs its own one-time
qualification. `athena storage status` reports the explicit policy, not
a claim of current proof coverage. Actual seal/hash counts appear in
progress. No live archive was modified during development.

## STD-CSE-01 / STD-ORS-01

- Only a matching authenticated receipt for a currently kernel-immutable
  inode can substitute for a routine hash at the two admission gates.
  Existing native catalog, trial and receipt qualification still runs.
  Cold-object retrieval still hashes the actual file and object bytes
  and checks reconstruction. Explicit full doctor, cold audit, compaction,
  restoration and relocation retain full checks.
- Seal activation uses existing installation, updater, dashboard, director,
  exclusive native authority and priority admission lock order, drained
  claims/journals and confirmed backup. Publication seals only already
  verified durable final names before SQL commit; no online archive write.
- Private per-authority/tier nonblocking receipt flock follows authority
  acquisition. No candidate waits for a receipt writer; contention falls
  back to full reads. Before physical work old receipts are durably
  invalidated. Atomic replacement and file/directory fsync precede success.
  A separate HMAC-authenticated random failure generation is written on
  detected registered-segment read failures; each scan captures it and
  checks it before/after publication and before admission. No busy-cache
  fallback skips the fence. Failure generations are not cleared by success. On a failed atomic marker write, poison the marker and invalidate the receipt; total inability to persist any local state remains a storage durability failure, not an integrity guarantee.
  Subsequent admission must hash the entire archive to renew receipts.
- A separate, bounded health subprocess monitors the generation every 30 seconds, independently of another subprocess performing full physical scrubs on a 24-hour cadence derived from the
  oldest actual check, not restarted by software updates. Scrubs use their
  own read-only verified authority and exact inventory, release the database snapshot before file reads while retaining session authority, and work one file at a time
  with nominal 32 MiB/s pacing. Seven days is the hard freshness ceiling;
  live scheduling is monotonic. Failure, health-check stall or expiry
  holds new science and drains durable obligations using the existing stop
  path and Engineering incident. Shutdown cancels the child with bounded
  escalation; a kernel-stuck reader retains its own native authority lock
  rather than obstructing the director drain or forcing a storage mutation.
- Detection on retrieval and scrubs does not claim immediate detection of
  unread latent media damage. Kernel and storage administrator remain
  trusted, as with the existing private key and authority. Deliberate
  privileged raw-media, clock or snapshot manipulation is not attested by
  a local HMAC. Receiving-host backups and ZFS scrubs remain important.
  No parent data, GitGuard, authority, update/rollback, or approval controls
  are bypassed.

## STD-POC-01 and STD-KTR-01

Inventory scans report actual hashed bytes and reused seals separately from
hot and metadata qualification. Tests exercise zero-payload matching-seal
checks at update/startup, new segments, expired/tampered receipts,
same-size restored-mtime changes, failure-generation interleavings,
lock contention, cancellation, explicit scrub and separate worker shutdown.
Real Linux immutable enforcement is an additional mandatory CI fixture,
not a substitution for the actual ZFS host probe. The exact source context
for old partition proofs changes; independently unchanged current hot-byte
paths alone retain their exact-reviewed previous hot namespace. No changed
validator or claim is reused. Physical reads continue for unsupported and
unsealed segments, periodic scrubs and explicit full audits.

Host ZFS privilege, real scrub load and end-to-end update timing require
receiving-host measurement. Transfer independent immutable admission and
physical scrubbing as a candidate pattern under STD-KTR-01, not a
cross-repository rollout.


Local generated segment-count comparison: 2,859 files x 128 KiB
(374,734,848 payload bytes), counterbalanced full/reuse/reuse/full elapsed
0.8818/0.2450/0.2192/0.8167 seconds, with identical segment counts and
374,734,848/0/0/374,734,848 actual bytes read. Simulated kernel flags
only; excludes actual ZFS trace, database and installation. Native CI
repeats this count with real Linux immutable flags and actual full hashes.
