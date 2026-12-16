# Plane Live Application v1.4.2

## Outcome and Scope

**Live application technically passed and normal source converged October 12,
2026, America/Toronto. Owner acceptance remains pending.** PostgreSQL 15.19 and
Valkey 7.2.14 stay accepted. Storage and RabbitMQ live upgrades remain pending.

Five official application roles select v1.4.2. API, worker, scheduler and migrator
use the same approved derived image
`sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad`.
See [ADR 016](../../adr/016-plane-empty-text-mime.md) for the narrow patch.
Only those nine application roles were recreated. Infrastructure identities and
all unrelated containers stayed preserved; no credential was rotated.

## Migration and User Flows

The genuine migrator completed once with exit zero, no OOM and no retries.
Prior application rows and database roles survived. Two real appended migration
ledger rows explained its sequence allocation; all other sequence state stayed
exact. Old/new model readers and native preservation passed before application
writers. Interactive readiness, worker PID1/control/drain and scheduler safety
passed before ingress started last.

The existing live account, workspace, project, work item, page and prior objects
survived. Real text and PNG uploads passed API completion, native owner, exact
bytes/hash/MIME and background metadata tasks. The browser actually sent empty
MIME for the Unicode `.txt` filename; stored MIME became `text/plain`.
HTML and unknown empty-MIME extensions returned HTTP 400 without creating assets.
Anonymous API and unsigned object/proxy access were denied. Fresh Django cache
read/write passed. Two real clients exchanged edits over captured 101 connections,
retained them after reload and matched persisted HTML/nonempty binary state.

The unchanged observed attachment URL returned its normal API redirect. The
built-in browser blocked the object navigation with `ERR_BLOCKED_BY_CLIENT`.
The exact unmodified signed URL, with no added session or rewritten headers,
returned HTTP 200 and the expected PNG bytes/MIME in the protocol check. This
is not claimed as successful browser download; final owner browser verification
and fresh password login remain pending.

## Restart and Current Cold Recovery

The application's same-ID restart passed with infrastructure start times and the
completed migration job unchanged. All objects, task metadata, page text/binary
and the six existing-session conditions remained exact.

Restricted evidence is under `~/ops-board-maintenance/plane-autonomous-20261012/live-app-stage/`.

- Current bundle: `current-checkpoint-1/bundles/plane-20261013T003508Z-8c0533fa`.
- Foundation SHA256: `4ebfb4c638d8ea6519e6e96fa872474e59095397743112fa4386dda875a05050`.
- Root index SHA256: `6f5b5be3dc73e64d622f5112679c5829181f2cba441ad6714b93cdb844257164`.
- Matched copy: `ops-board-rehearsal-liveapp142c12`, loopback 18106, isolated `/24`.

All eleven volume imports matched bytes and recorded file metadata. Native full
database rows/fingerprints/catalog, application objects, cache and the same real
session matched before writers. The copy referenced the genuine source job;
no copied migrator, users, keys or sessions were manufactured. Existing-session
reuse followed [ADR 021](../../adr/021-root-plane-recovery-and-session-reuse.md).

Fresh recovery-only text/PNG uploads passed bytes/MIME/owner/task/denial checks
and preserved all six prior objects. Publish/subscribe and two-client edits,
reload and native document/binary persistence passed. Both rejected file types
again returned 400 without changing native inventory. Every prior localhost
Plane cookie field was restored and every HP-15 cookie field stayed unchanged.
Owned tabs, bridge and SSH forward closed. All twelve copy roles are cleanly
stopped and retained; live thirteen-role contracts and outside state stayed exact.

## Source Convergence and Refusals

[ADR 023](../../adr/023-created-plane-application-first-starts.md) records the
native creation/start contracts and reviewed holds. No failed attempt caused an
automatic retry, schema rerun or lossy rollback. Original private observations
and refusals remain retained. A source-plan refusal also caught normalized empty
fields and mount ordering; the corrected raw-source delta passed unchanged guards.

The separate [application convergence contract](../../adr/024-plane-application-source-convergence.md)
admitted all nine normal-source selectors, existing dotenv value replacement,
authentication rate and manual/non-retrying migrator. Applying it recreated no
container and preserved all thirteen native contracts and historical role paths.
No secret or unrelated source setting was replaced.

- Technical acceptance SHA256: `9f8f8928aa7b4f462886cb76bc5c3ecfb93a8db137ccea0299a329288100c25f`.
- Current-source capture SHA256: `b2f598a672989b626dfe5c0e5e9816da7ac13a0fbce03006225d16e107839da7`.
- Source result SHA256: `d31eca514b33e28a65529667d570f4207c7b106c4a85a21b35aca46f7d1dedf8`.

These are technical application-stage evidence, not owner or full-stack acceptance.
