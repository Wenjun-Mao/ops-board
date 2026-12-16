# Plane Live Valkey 7.2.14

## Outcome and Scope

**Live cache stage technically passed on October 12, 2026. Owner acceptance
remains pending.** PostgreSQL remains 15.19. At this checkpoint the application,
storage and broker live stages remained pending. The later
[application receipt](2026-10-12-plane-live-application.md) records its completion;
this cache receipt is not complete Plane acceptance.

Only `plane-redis` was recreated, selecting `valkey/valkey:7.2.14-alpine`, image
`sha256:7ba307602b551e4d72af2604b562fa84d3d4d1f9d4d162bd7f81af7bc824c23d`.
Its new native ID is `47f853c6f2b45d3a8f601696a82f2a25512055de70cc090855c939ed6e3094a9`.
The other twelve Plane contracts, including the actual legacy schema job,
remained exact. All unrelated container identities, images, start times,
running states and restart counts were preserved.

## Native and Live Gates

All writers stopped and real work drained before the coherent checkpoint.
Before any resumed writer, cache configuration, ACLs, the unexpired key's type,
dump and absolute expiry matched. Independent publish/subscribe passed. All
native database rows, roles and sequences, strict 15.19 catalog and application
object inventory matched the frozen source. No schema job was rerun.

Normal legacy API startup intentionally clears cache. Sessions remain
PostgreSQL-backed. Separate tests passed fresh Django cache write/read, existing
account access, retained objects, new PNG upload and real worker metadata,
owner/hash/MIME/size, downloads and anonymous-access denials. Old and new PNGs
matched SHA256 `9e51e4eaf6428e6676868b06fc3fa1692881806a11462407aab52254ca12e7ca`.
Two real clients exchanged edits and retained them after reload; native HTML and
nonempty binary collaboration state matched. Specific 101 connections were
captured; truncated event buffers do not prove absence of other traffic.

Valkey's own same-ID/image restart preserved all unexpired cache state while
every application writer stayed held. Native database fingerprints remained
exact. Ordered startup again checked real readiness, PID1/control/task drain
and scheduler hazards before opening ingress last.

## Current-Stage Cold Recovery

Restricted evidence: `~/ops-board-maintenance/plane-autonomous-20261012/live-cache-stage/`.

- Current-stage bundle: `poststage-bundles/plane-20261012T215357Z-757fe935`.
- Foundation SHA256: `dbc81bf296a3b4ae574e2dd410373fbc319e9e2c3c2cfe6bb74bd7956a95b7d5`.
- Root index SHA256: `403ec21d5eb7c984e6a6a77903102eabb83e937c2f2845c3bf333b8c47edcea2`.
- Copy: `ops-board-rehearsal-livecachec12`, loopback 18104.

All eleven volumes matched bytes and file metadata. Full database, roles,
sequences, catalog and cache passed before writers, using the exact source
application cohort. The actual source job was referenced, never fabricated.
All six same-existing-session conditions passed without new credentials.

The copy retained all four prior objects and the post-upgrade page edits. A new
recovery-only PNG passed normal download, native owner/hash/MIME/size, worker
metadata and denials. Both clients synchronized new edits, survived reload and
matched native HTML/binary state. Previous localhost Plane cookies were restored
exactly, temporary cookies removed and live cookies unchanged. Owned tabs,
bridge and forward were closed; all twelve copy roles are cleanly stopped and
retained. Fresh password login remains the final owner's gate.

## Refusals and Source Convergence

Two operator calls used nonexistent helper names. The live checkpoint refusal
changed no version; the original cohort was explicitly resumed before a fresh
checkpoint. The copy refusal occurred after exact imports but before any start;
reviewed continuation used the actual explicit-service `Family.compose` API and
did not repeat imports. Both attempts remain retained, not silently retried.

First-start admission also exposed a representation bug: generated mount
defaults replaced authored mount syntax. Native physical contracts were exact,
but subsequent strict source readback refused before writers resumed. The shared
contract now preserves authored syntax and adds only genuinely inherited mounts;
authored Compose-secret binds retain their own authority, without duplicate
volume declarations. Re-admission changed no container or data. ADR 021 and
cross-stage regressions record the fix. Unrepresented inherited storage mounts
now refuse before native recreation; Silo still needs its explicit source gate.

The accepted Valkey fallback/example selects 7.2.14. Existing live env has no
explicit Valkey version key and remains untouched. Full Root source/runtime
parity passed without recreation, with historical creation labels preserved.
The private `cache-source-convergence-proof.json` and
`accepted-current-source-capture.json` retain the verified bindings.
Planned pauses and these extended validation windows are preserved
in the private stop/readiness evidence; final Kuma history review remains due.
