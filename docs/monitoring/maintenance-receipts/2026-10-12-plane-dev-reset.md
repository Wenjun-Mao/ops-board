# Plane-Only Development Reset

## Scope And Result

Completed October 12, 2026, America/Toronto, after the owner explicitly chose
**Plane only** in response to the reset-scope question. Thirteen live Root Plane
containers and their eleven exclusively owned persistent volumes were removed.
All thirteen roles now have fresh container identities and fresh storage.

At reset completion, native owner-data counts were zero for users, workspaces,
projects, issues and file assets. The owner subsequently created the new admin
and workspace, as recorded below. Prior Plane accounts, sessions and uploads
are not live data anymore.
Existing ignored environment files remain byte-identical. SigNoz, Kuma, Homepage,
unrelated workloads and retained recovery copies keep their original container
identities, start times, running states and restart counts. No Kuma bootstrap,
monitor/event clearing, credential rotation or other-stack reset was performed.
Old image archives and historical maintenance checkpoints were not pruned.

## Fresh Versions And Verification

- Plane `v1.4.2`, shared text-MIME patch image
  `sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad`.
- PostgreSQL `15.19-alpine`, Valkey `7.2.14-alpine`.
- Silo `RELEASE.2026-09-16T00-00-00Z` and RabbitMQ `4.2.9-management-alpine`.
- Fresh database initialization ran once and exited zero, without retry or OOM.
  It initialized an empty schema; no old owner data was migrated or restored.
- Fresh broker stable/required flags initialized enabled. No old-data flag
  transition or matched recovery is claimed.
- Native PostgreSQL readiness, Valkey ping, Silo HTTP health, real Celery worker
  control and API/frontend reachability passed. The fresh admin form is visible.
- Whole-stack passive verification passed: eighteen long-running services are
  running, three completed jobs remain exited and all restart counts are zero.

Private operator evidence is in `~/ops-board-maintenance/plane-dev-reset-20261012/`.
The first final SQL readback inherited `PGHOST=plane-db` and incorrectly attempted
password authentication. The corrected explicit local-socket read-only query
proved the zero counts. Neither reset nor initialization was repeated.

## Owner Setup Completed

On October 18, 2026, the owner confirmed manual setup and supplied the instance
admin screenshot showing the `Ops Board` workspace with slug `ops-board`.
No account was seeded or credential shared with the operator. The usage-collection
setting is not visible in that screenshot and was not independently rechecked.

The follow-up whole-stack passive verification passed again: eighteen running
services, three completed jobs and zero automatic restarts. The workspace URL
returned HTTP 200. No reset, schema initialization or migration was repeated.
This confirms basic readiness, not a new authenticated upload/work-item test.

Use the [Ops Board workspace](http://hp-15:8082/ops-board/). The
[first-run guide](../first-run-accounts.md#plane-workspace-setup) remains the setup
reference for future fresh instances.
