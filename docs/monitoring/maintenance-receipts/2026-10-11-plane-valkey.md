# Plane Valkey 7.2.14 Rehearsal

## Status and Scope

**Isolated cache-engine, application and matched full-family recovery checks
passed. Live Plane is unchanged; complete Plane release acceptance remains
blocked.** Source commit is `38222f6`. This follows the
[PostgreSQL application rehearsal](2026-10-11-plane-postgresql-application.md)
and retains its proved PostgreSQL 15.19 image and read-only Celery exec launcher.
Plane remains v1.3.1 with RabbitMQ 3.13.6 and the original pinned MinIO.
No migrator ran, account/session was manufactured, or credential was changed.

Only the cache image and its image-version environment metadata changed from
7.2.11 to **7.2.14-alpine**. The linux/amd64 target was frozen as:

- Image ID: `sha256:7ba307602b551e4d72af2604b562fa84d3d4d1f9d4d162bd7f81af7bc824c23d`.
- Registry digest: `valkey/valkey@sha256:c6c2f0020be34bbf684a53a0ef716ab16ff70295186d4d9f2518435beb7afbff`.
- Prior image ID: `sha256:f69cdf2891276d59f53825fff84f1401af9455a5a7be9f3cf21848c360e8de65`.

Intervening official [7.2.12](https://github.com/valkey-io/valkey/releases/tag/7.2.12),
[7.2.13](https://github.com/valkey-io/valkey/releases/tag/7.2.13) and
[7.2.14](https://github.com/valkey-io/valkey/releases/tag/7.2.14) notes were reviewed.
Compatibility testing is not proof of reproducing every fixed security defect.

The known empty-browser-MIME text-file upload limitation is **unfixed and
unwaived**. `application_rehearsal_passed` remains false. This receipt does not
accept v1.4.2, Silo, Rabbit upgrades or live database/cache promotion.

## Runtime Contract and Cache Preservation

The frozen v1.3.1 API entrypoint calls `python manage.py clear_cache` before
Gunicorn; the command calls Django's default `cache.clear()`. This is intentional
application startup behavior, not Valkey data loss. It was not bypassed. The
actual Django backend is `django_redis.cache.RedisCache`, while
`plane.db.models.session.SessionStore` extends Django's database session store.
Sessions must be checked in PostgreSQL and through normal browser access, not
assumed to live in Redis.

The original copied cache had no keys, RDB persistence enabled and AOF disabled.
Seven early fixtures were cleared by the unchanged API startup, before any cache
version change. That observation is retained, not reported as preserved data.
The actual first image replacement preserved both keys present at its final
pre-change checkpoint, before restarting API writers.

To prove more than those two keys, separate old/new cache-only copies exercised
a genuine 7.2.11 RDB save, clean stop, full cache-volume archive and 7.2.14 reload.
All nine keys survived: the two prior keys plus seven fixtures covering Unicode
string, binary hash, list, set, sorted set, absolute expiry, and a stream with
consumer group and pending entry. Serialized-value hashes, types, unexpired
deadlines, stream entries/groups and pending identity/delivery count matched.
Elapsed stream-consumer idle time was not treated as persisted-state equality.
Configuration and ACLs matched; no expiry was excused in this run.

The candidate's own cache stop/restart preserved all nine keys, using the same
container ID. The other eleven application-family containers retained their
IDs, images, start times and running states. Real Django set/get and independent
publish/subscriber clients passed. Fixtures were seeded after API startup, so
this restart test did not silently depend on disabling startup cache clearing.

## Application and Full-Family Recovery

Fresh application and cold-recovery projects used owned internal networks,
isolated bridge gateway modes, no Docker published ports, and no shared/live
volumes. Browser access used an owned loopback relay and SSH forward.

The existing in-app-browser session accessed the retained account/workspace.
Two normal editor clients synchronized an owned Page before and after the cache
patch, after its own restart, and after full cold recovery. A new recovered-copy
edit persisted as native Page HTML/binary and rendered after reopening the page.
A fresh password-form login was not retested. The complete three-row database
session table and role fingerprints remained exact, not just account counts.

Before scheduling, native checks found no soft-deleted fixtures, unuploaded
assets, outbound webhooks or mail records; telemetry was disabled. Worker and
scheduler ran Celery as PID 1 using the retained exec launcher. Active, reserved
and scheduled tasks, plus ready/unacknowledged queues in every actual Rabbit
vhost, were empty at quiescence. This does not assert that every periodic task
or external integration was exercised.

The held-writer candidate checkpoint contains all eleven volumes, ten immutable
image IDs, exact configuration/launcher bytes and eighteen checksummed payload
files, including a separate pre-writer cache snapshot. No writer resumed during
its capture. Manifest SHA-256:
`3e0b8fe61cc475ac4117225d97c8e1ce54c9be3cd61af6ac3dd5774f31a6a04f`.
The separately sealed prior-image checkpoint is also retained. These are private
`private-isolated-plane-family-1` bundles, not foundation-format-1 backups.

The full cold copy restored into eleven fresh owned volumes. Contents and
recorded metadata matched before startup. Before app writers, all 110 public
table fingerprints, 13 role rows, 13 sequence states and the complete collation
catalog matched; all nine cache keys/configuration/ACLs also matched.
Normal API startup then cleared cache as specified above, and new Django cache
writes/reads, pub/sub, existing-session access and collaborative editing passed.
Native reads preserved one user, one workspace, one project, two work items,
three uploaded assets and all three stored objects' metadata/content hashes.

All 26 test containers are cleanly stopped and retained: two twelve-role
families and two cache-only engines, exit zero with no OOM. Owned browser tabs,
Plane relays and SSH forward were closed. All outside containers retained their
IDs, images, start times and running states. The full live stack's passive
readiness verification passed. No retained state/image/network was deleted.

## Evidence Corrections and Follow-Up

The initial private scheduling preflight imported `Instance` from the wrong
module and failed before jobs started. Using the actual `license.Instance`
registry model corrected the adapter; no gate was relaxed. A browser edit also
used visual-line `End`, inserting text mid-paragraph. Both clients agreed; the
exact expected-text matcher did not. Only the owned fixture was normalized
through the editor, then native persistence and peer synchronization passed.

Retained Docker networks exhausted HP-15's automatic subnet pools. The failed
cache-only creation attempt, untouched prepared volume and original config were
retained. Three new test-only networks received explicit private `/24` ranges
after checking every Docker IPAM range and every host IPv4 route for overlap.
Existing-network reuse and unsafe ranges were refused. Internal/isolated modes
remained mandatory; no global Docker setting, live network or egress changed.

**Open tooling follow-up: recovery-network capacity preflight.** The shared
maintenance CLI does not yet implement this private adapter's guarded IPAM
selection. Before another restore, inventory network capacity and choose a
reviewed nonoverlapping isolated range, or separately authorize owned-resource
cleanup. Do not prune retained evidence or copy these addresses blindly.

All 30 private focused tests passed on both Mac and HP-15, including cache-state
equality/expiry, version-only changes, ownership and network-overlap refusals.
All 17 committed Plane release/lifecycle tests passed. Documentation whitespace
and changed relative links were checked.

Restricted evidence root:
`~/ops-board-maintenance/plane-valkey-20261011`.
`result.json` records scoped passing checks separately from false complete Plane
acceptance. Native cache/database observations, failed attempts, broker/task
proof, private config, both checkpoints and browser readbacks remain retained.

Next is the separate isolated Plane application/migration rehearsal with the
proved DB/cache candidates, retaining current storage/broker. The text-upload
limitation and owner/live-promotion gates remain open.
