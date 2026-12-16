# Plane Live PostgreSQL 15.19

## Outcome and Scope

**Live PostgreSQL stage technically passed on October 12, 2026. Final owner
acceptance remains pending.** The cache, application, storage and broker live
stages remain separately gated. This is not full-stack completion.

Only `plane-db` was recreated, selecting `postgres:15.19-alpine`, image
`sha256:319d040b5d68e3e5b98a238f0b5d375b4b4d9c5b3a6a9afb0308a8bcf0de72a5`.
The other twelve Plane IDs, including the actual completed legacy migrator,
were retained. Plane still uses v1.3.1, Valkey 7.2.11, old MinIO and RabbitMQ
3.13.6. Outside containers' IDs, images, start times, running states and restart
counts stayed exact. Intentional Plane maintenance windows were not hidden.

## Native and Live Gates

Before writers resumed, all application rows, native roles and sequences matched
the fresh coherent pre-upgrade checkpoint. A fresh live dependency audit proved
852 changed ICU version records belonged only to unused built-in deterministic
collations. One journaled transaction changed exactly those stored versions;
strict catalog validation and all data fingerprints passed. ADR 022 describes
the contract. No generic reindex or blanket collation refresh was used.

Ordered startup checked native inventory, API readiness, worker/beat PID1,
unique control responders, task drain and scheduler hazards before ingress.
The real existing account retained its workspace, MCHK-1 and prior objects.
A new PNG passed exact bytes, MIME, size and owner checks, plus the real worker's
metadata side effect. Anonymous API access returned 401; unsigned storage and
proxy reads returned 403. Old and new normal downloads matched SHA256
`9e51e4eaf6428e6676868b06fc3fa1692881806a11462407aab52254ca12e7ca`.
Two real clients exchanged page edits, retained them after reload, and produced
native saved HTML and nonempty collaboration binary state.

The same PostgreSQL container passed its own restart while all writers were
held. All rows, roles, sequences and strict catalog checks remained exact.

## Current-Stage Cold Recovery

Restricted evidence: `~/ops-board-maintenance/plane-autonomous-20261012/live-db-stage/`.

- Fresh current-stage bundle: `poststage-bundles/plane-20261012T204452Z-a2fbb79b`.
- Foundation manifest SHA256: `2b0e2500683915aa05e3fbe710d0321527289e6b43024c11a2abee06e0b39724`.
- Root index SHA256: `6401325ad1b91f7defe68b3f43e129f58072e3794c835c07400b819c15399f5f`.
- Recovery project: `ops-board-rehearsal-livepg19c12`, loopback 18102.

All eleven imported volumes matched bytes and file metadata. Before writers,
all database/roles/sequences, strict 15.19 catalog, cache and exact legacy app
cohort matched the current-stage checkpoint. The source's actual historical
schema job was referenced, never rerun or manufactured. All six existing-session
auth conditions passed; no new account, key or session was created.

The copy retained both attachment generations and the post-upgrade page edits.
A fresh recovery-only PNG passed worker metadata, native owner/hash/MIME/size,
downloads and denial checks. Two real clients obtained captured 101 connections,
exchanged edits, reloaded successfully and matched native HTML/binary state.
The legacy attachment row requests a new window; where the built-in browser
did not open it, an owned tab followed that exact observed URL. No headers,
signatures or storage policy were rewritten. This browser handling distinction
is not a server-side download workaround.

The copy's twelve roles are cleanly stopped and retained. Owned tabs, bridge
and SSH forward were closed. Previous localhost Plane cookies were restored
exactly, the temporary session removed and live cookies left unchanged.
Reused-session access is not a fresh password-login test.

## Refusals and Source Convergence

The initial unsupported Compose creation option changed no containers. Later
creation/start admission exposed current CLI provenance and native default
encodings. Reviewed explicit phase contracts now bind Compose 5.6.0, dotenv
argument order, replacement marker and only the observed DNS/OOM default
representations. Other host/security changes still refuse. No failed stage was
automatically retried or rolled back. ADR 021 records the durable boundaries.

Original proxy exit 20:05:27 UTC to verified readiness 20:35:40 UTC measured
about 30m13s. Contract corrections extended this maintenance window. The own-
restart checkpoint caused a separate intended pause. These are measured
boundaries, not a claim about complete outage duration; final Kuma history
review remains due.

The version fallback and Plane example now select the accepted 15.19 image.
The manifest retains the original tuple separately from current defaults and
technical stage receipts. Existing live env has no explicit PostgreSQL version
key, so no env bytes or secrets need changing. Full Root source/runtime parity
was verified against all 21 resolved services without redundant recreation.
All thirteen actual Plane contracts were identical and both live env files'
hashes stayed exact. Historical creation labels stay
historical; source convergence does not rewrite them.
