# Plane Application on PostgreSQL 15.19

## Status and Scope

**Isolated application checks and matched full-family cold recovery passed.
Live Plane is unchanged; complete Plane release acceptance remains blocked.**
This follows the [database-only kickoff](2026-10-11-plane-postgresql.md), using
source commit `38222f6`. PostgreSQL 15.19 is the only changed image: Plane remains
v1.3.1, Valkey 7.2.11, RabbitMQ 3.13.6 and original pinned MinIO. No migrator ran.
No live image, account, secret, monitor or restart policy changed. All outside
containers retained their IDs, image IDs, start times and running states; the
full live stack's passive readiness verification passed afterward.

The known empty-browser-MIME text-file upload limitation remains **unfixed and
unwaived**. `application_rehearsal_passed` remains false. These successful PNG,
database and recovery checks do not accept v1.4.2, Silo or a live cutover.

## Fresh Application Copy

Project `ops-board-rehearsal-plane-pg19-app-a` used fresh owned volumes restored
from the refreshed eleven-volume baseline, with PostgreSQL replaced by the
repaired 15.19 candidate's own cold archive. File contents and recorded metadata
matched before startup. Its network was isolated and internal, with no Docker
published ports, external route or shared/live volumes. Browser access used an
owned loopback relay and SSH forward.

Worker and scheduler used the already accepted read-only exec launcher, with
SHA-256 `76dea94ce34fd988cc26a0ab9e5a81434be514c9e39aa548650fa0d4ea8ce5ef`.
They retained upstream initializer flags and ran Celery as PID 1. This applies
the established lifecycle contract, not a new application release.

## Application Checks

- The real instance API returned 200. The existing Safari session accessed the
  retained account/workspace before and after recovery. A fresh password-form
  login was not retested; no account, credential or authenticated session was
  manufactured.
- Real UI actions created and edited a Unicode-titled work item and uploaded a
  PNG with spaces and non-ASCII characters in its filename. Native records and
  worker-produced activities confirmed the changes. Creation-time ordering
  returned the new item before the original item.
- Old and new PNG attachments downloaded through the real browser/proxy flow.
  Each was 208 bytes with SHA-256
  `9e51e4eaf6428e6676868b06fc3fa1692881806a11462407aab52254ca12e7ca`.
  Native object reads also preserved the existing cover and content metadata.
- A bounded 24-string sorting probe compared actual PostgreSQL 15.7 and 15.19
  images with matching `en_US.utf8` locale/ctype and UTF-8 encoding. Case, numeric,
  punctuation, accents, combining characters and Unicode ordering matched. The
  old-image probe used a disposable local database, no TCP listener, no network
  and no existing data mounts. This is not proof for every possible collation.
- Before scheduling, native checks found no soft-deleted/unuploaded fixtures,
  outbound webhooks or unprocessed mail; telemetry was disabled. The stored
  backend-cleanup schedule advanced from 24 to 25 runs. Worker/scheduler logs
  had no errors. This does not assert that every periodic task or external
  integration was exercised.
- Active, reserved and scheduled Celery work was empty at quiescence. Corrected
  broker audits checked every actual vhost's ready/unacknowledged counts before
  the coherent checkpoint. Worker and scheduler stopped cleanly with exit zero.

## Matched Full-Family Recovery

All twelve long-lived roles stopped with exit zero and no OOM. The held-writer
checkpoint captured all eleven volumes, ten immutable image IDs and exact
configuration/launcher bytes. Seventeen payload files had recorded sizes and
SHA-256 checksums. The manifest SHA-256 is
`fa07e3e464ef6f4b923802bbd780c8120204252f8572ea8931d6b75ab47be3e2`.

This is a restricted `private-isolated-plane-family-1` rehearsal bundle, not a
foundation-format-1 backup. The foundation's project identity or restore rules
were not weakened to reuse it.

Fresh project `ops-board-rehearsal-plane-pg19-app-cold-a` restored the complete
family. All volume contents/metadata matched before startup. Before app writers
started, fingerprints of all 110 public tables, 13 role rows and 13 sequence
states matched, as did the complete collation catalog and strict catalog checks.

Native post-start reads retained one user, one workspace, one project, two work
items and three uploaded assets/stored objects. Protected account identities,
credential values and workspace identity matched the prior copy. Existing Safari
access and both PNG downloads passed again; a new comment persisted natively and
rendered after reload. Real worker activity, scheduler lifecycle and all-vhost
queue drain checks passed.

Both twelve-role test families are now cleanly stopped and retained: all 24
containers exited zero with no OOM. The owned Plane relays/SSH forward and test
browser tab were closed. No retained volume, image, archive or failed evidence
was deleted.

## Evidence Correction and Verification

The first private queue adapter queried RabbitMQ's implicit `/` vhost, which was
empty; Plane uses the separate `plane` vhost. That early empty result is invalid
as drain evidence. Copied fixture work was consumed after worker startup, as
native activities and task logs show. This was an evidence-adapter error, not a
demonstrated RabbitMQ message-loss defect; only the owned isolated copy was
affected.

The corrected adapter enumerates actual vhosts and queries each with explicit
`--vhost`. Regression tests require a nonempty inventory and preserve nonempty
alternate-vhost observations. Subsequent checkpoint and cold-recovery gates used
that corrected audit, including pre-app-start inspection of the recovered
broker. Original observations and native task evidence remain retained; the
early result is not silently promoted to acceptance. The operator
[quiescence instructions](../../../stacks/plane/maintenance/README.md#cold-quiesce-and-checkpoint-gate)
now make this requirement explicit.

All 23 private focused tests passed on both Mac and HP-15, covering isolation,
volume imports, state/repair guards, outside-container preservation, relaying and
all-vhost audits. All 17 committed Plane release/lifecycle tests passed, and
`git diff --check` passed for this receipt update.

Restricted evidence root:
`~/ops-board-maintenance/plane-pg19-family-20261011`.
`result.json` distinguishes scoped passing checks from the still-false complete
application acceptance. Native comparisons, resolved private configuration,
broker/task logs, checkpoint payloads and browser readbacks remain restricted.

## Remaining Gates

The PostgreSQL application/recovery slice is technically proved for the recorded
flows. The text-upload limitation still needs a durable fix or an explicitly
reviewed acceptance decision before complete Plane application acceptance.
Live database promotion and separate cache, application, storage and broker
stages remain pending. No live Plane cutover occurred.

Subsequently, the [isolated Valkey rehearsal](2026-10-11-plane-valkey.md) passed
its scoped cache/application/recovery checks on this database candidate. That
later evidence does not change this receipt's historical scope or accept the
text-upload limitation, the complete release or live promotion.
