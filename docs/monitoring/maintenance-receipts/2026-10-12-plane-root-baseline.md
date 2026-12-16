# Plane Root Baseline Recovery and PostgreSQL Qualification

## Outcome and Scope

**Historical baseline checkpoint: coherent recovery passed, October 12, 2026,
before any live version promotion.** PostgreSQL was subsequently upgraded;
see the [live-stage receipt](2026-10-12-plane-live-postgresql.md). Owner final
acceptance remains pending. RabbitMQ's final admitted target is 4.2.9,
not the deferred 4.3.6 release.

At this baseline checkpoint, the live deployment retained v1.3.1, PostgreSQL 15.7, Valkey 7.2.11,
RabbitMQ 3.13.6 and its original MinIO image. Intended backup-only Plane pauses
resumed the original twelve long-lived IDs; the actual historical migrator was
not restarted. Unrelated workload IDs, images, start times, running states and
restart counts stayed exact. Known stopped recovery copies are explicitly
admitted by ID, not excluded wholesale from the Root outside guard.

## Coherent Checkpoint and Recovery

Restricted HP-15 evidence is under
`~/ops-board-maintenance/plane-autonomous-20261012/live-measured-baseline/`.

- Foundation bundle: `bundles/plane-20261012T181645Z-1500dbad`.
- Foundation manifest SHA256: `9434a93c245af1fe055eacf625f1a56d8ad83729312b0a2d743b472a75f816ea`.
- Separate Root index: `source-baseline`.
- Root index SHA256: `c6fcf26512e361978f890f52449d69d5ae11e3b4d13f3e5ef02da3917fbddc5c`.
- Fresh recovery project: `ops-board-rehearsal-livebaseb12`, loopback 18100.

All eleven volumes imported with exact bytes and recorded file metadata.
Before any application writer, every public-table, role and sequence fingerprint
matched, including periodic-task bookkeeping. The copy used the source's exact
legacy application cohort and PostgreSQL version. Its schema proof references
the original completed job rather than manufacturing a copied migrator.

The specifically approved real session existed for the same active owner with
matching auth hash, configured backend and future expiry. The recovered UI
retained the workspace, MCHK-1 and original PNG; normal download matched SHA256
`9e51e4eaf6428e6676868b06fc3fa1692881806a11462407aab52254ca12e7ca`.
A new genuine PNG passed native metadata/task and anonymous-access denial checks.
Two real clients obtained 101 collaboration connections, exchanged edits and
retained them after reload. Native HTML and nonempty collaboration binary state
matched the saved page. The event buffers were truncated; the claim covers the
captured connections, not absence of other traffic.

Both browser clients, the owned loopback bridge and SSH forward were closed.
The agent-installed localhost session was removed, previous localhost Plane
cookies restored exactly and live cookies left unchanged. The recovery family
is cleanly stopped and retained. Session reuse does not prove fresh password
login; the owner's final login remains pending.

## Refusals and Durable Corrections

An earlier running measurement and later cold backup disagreed on beat's real
periodic-task flush. That copy remains refused and retained; no table was excluded
and no expected value replaced from the copy. The corrected boundary holds every
writer before measurement. Two backup attempts also exposed stale stopped-role
health and the vendor's required Django log directory on a read-only client.
Their original live IDs were resumed; ADR 021 records the fixes and guardrails.

The successful backup's recorded proxy exit was 18:15:42 UTC and verified API
readiness was 18:18:31 UTC, about 2m49s apart. This is a measured boundary, not
the complete outage duration: stop initiation preceded exit, and earlier refused
attempts had separate maintenance windows. Final Kuma history review remains due.

## Copied PostgreSQL Catalog Qualification

The fresh diagnostic `pg19-catalog` imported the same complete source without
starting any application or schema job. Native PostgreSQL was 15.19, image
`sha256:319d040b5d68e3e5b98a238f0b5d375b4b4d9c5b3a6a9afb0308a8bcf0de72a5`.
This is database/catalog qualification, not a complete live runtime or app pass.

Native evidence found two repeated `pg_depend` rows and sequences without named
composite row types. ADR 022 now requires full catalog multisets and anonymous
record projections; neither dependency occurrences nor sequence state is skipped.
Regression tests cover both contracts.

All 852 changed ICU versions belonged to freshly proved unused built-in
deterministic collations. One durably journaled transaction changed only their
stored version metadata; complete native post-state matched the precomputed
delta. All application rows, roles and sequence fingerprints remained exact.
Strict catalog checks and the same-container restart passed. The diagnostic is
cleanly stopped and retained. Repeat the dependency proof against the actual live
target before any live DDL; this copied proof is not a waiver.
