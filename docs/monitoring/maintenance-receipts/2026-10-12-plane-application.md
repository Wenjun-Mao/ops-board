# Plane v1.4.2 Application Rehearsal

## Outcome and Scope

**Isolated technical pass, October 12, 2026. Not deployed. Owner acceptance pending.**
The full live stack and unrelated container identities, images, start times,
running states and restart counts remained unchanged. All owned copies, browser
clients, loopback bridges and SSH forwards were stopped after evidence capture.
Storage subsequently passed its [isolated integration/recovery gates](2026-10-12-plane-storage.md).
Both RabbitMQ integrated upgrade phases and live Plane adoption still remain.

The complete source was the sealed PostgreSQL 15.19 / Valkey 7.2.14 candidate,
with original MinIO and RabbitMQ 3.13.6. Its eleven volumes, recorded file metadata,
110 public tables, role rows and sequences were preserved before migration.
The explicit target migrator exited zero without OOM; its log recorded successful
`db.0122` and `django_celery_beat.0019`. Every prior row/column value remained exact;
only migration-history additions were allowed. No writer ran before these gates.

## Artifact Identity

- Official backend base: `makeplane/plane-backend@sha256:90032ce088708889b60c00d491897916f4deb882facda27db59fd10fb68729ef`.
- Derived backend ID: `sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad`.
- All four backend roles used those identical derived bytes. Web, admin, space,
  live and proxy used matching inspected upstream v1.4.2 images.
- Official release-asset hashes were refreshed and matched `release.json`.
- Candidate checkpoint SHA256: `d67287e26166efb23972d6e24b66504cf267f9908738c676e8e1bbb5281dbffd`.
- Accepted post-recovery checkpoint SHA256: `2bf41291f436808ff4700ed6f28ff542c35058bafae99f52b8cb4760d5188472`.

Restricted evidence is on HP-15 under
`~/ops-board-maintenance/plane-autonomous-20261012/{app,app-cold}`.
These are private complete-family checkpoints, **not foundation format-1 backups**.
They retain actual image archives, all eleven volumes, config, launchers, native
database/cache/object inventories, clean container states and migration ancestry.

## Native Acceptance

- Untouched browser text requests had `type: ""`; signing and stored metadata
  became `text/plain`. Downloads matched source SHA256 byte-for-byte, including
  a new text upload after full recovery. No manufactured browser MIME was used.
- Space/Unicode text and PNG filenames passed. Every old object's bytes/type
  stayed exact; all new asset owners, lengths and hashes matched, with real
  background object-metadata task results persisted in PostgreSQL.
- Unknown and HTML empty-MIME files returned HTTP 400 before asset creation.
  Explicit disallowed values, malformed metadata, unsafe names, source drift and
  allowlist/size behavior passed eight shipped-handler regression cases in-build.
- Anonymous attachment POST returned 401; unsigned object and proxy GETs returned
  403. Native presigned signature, MIME and key tampering returned the exact 403
  errors; oversized and empty files returned the exact 400 size errors. No probe
  object was created. Probes used the unchanged shipped signer method bodies in
  an isolated client, not a patched application module or manufactured session.
- Normal retained sessions worked; all three database session rows and database
  role rows remained exact. **Fresh password login was not retested.**
- Create/edit/reopen passed for a named owned work-item fixture. Two normal editor
  clients had captured 101 handshakes and synchronized without reload; PostgreSQL
  confirmed the final HTML/binary state. Shared browser storage was not sole proof.
- Worker and beat were actual Celery PID 1. Worker control readiness and real task
  drain preceded beat; active/reserved/scheduled tasks and every actual broker
  vhost drained. Fresh Django cache read/write and distinct-client pub/sub passed.
- Own full stop/restart preserved the complete held-writer database and unexpired
  cache state before writers. Fresh full-family recovery imported every recorded
  volume exactly, proved native database/schema/cache equality, then passed new
  upload/download and persisted edits. The completed migrator was never rerun.

## Retained Refusals and Boundaries

Compose's generated network-name mismatch, JSON escaping in the audit reader,
early worker RPC, reused-origin IndexedDB content, an unsupported create flag and
the standalone signer's coupled Celery import were diagnosed at their own layers.
Their failed evidence was retained; no broad tolerance or production bypass remained.
An early phase-pass marker omitted native invalid-policy checks and was retained
as premature, corrected before any promotion, then superseded after all five passed.

Only named maintenance fixtures changed. An earlier owned canary edit replayed
from the reused browser origin; it was recorded, not called source preservation
or erased. Subsequent actors used distinct origins and native server readback.
See [ADR 016](../../adr/016-plane-empty-text-mime.md) and
[ADR 017](../../adr/017-recovery-browser-state-boundary.md).
These technical checks do not replace the owner's final verification.
