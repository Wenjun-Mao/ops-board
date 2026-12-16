# 020. Plane RabbitMQ 4.2 Release Target

## Status

Accepted October 12, 2026. The owner agreed to RabbitMQ 4.2.9 for this release.
Live deployment and owner product acceptance remain separate gates.

### Disposable Development Scope

On October 12 the owner stated there is no working data to preserve and cancelled
the migration/preservation workflow. Subsequent development refreshes in this
run use startup and functional checks, not further full-family recovery rehearsals.
This does not declare the earlier preservation protocol complete, make other
deployments disposable, or authorize deleting Kuma's monitors without a chosen
reset scope. RabbitMQ had already started on 4.2.9; normal defaults pin that
version to prevent an older binary from later using target-written data.
The owner then explicitly selected a Plane-only reset. Its fresh broker enabled
the supported flags during empty-state initialization; that is not a claimed
completion of the cancelled old-data metadata-transition/recovery gates. The
[reset receipt](../monitoring/maintenance-receipts/2026-10-12-plane-dev-reset.md)
records the current deployment separately from historical preservation evidence.

## Context

The integrated 4.2.9 candidate passed actual Plane tasks, worker control, stable
flags, persistent-message preservation, own restart and full cold recovery.
The separate 4.3.6 copy preserved infrastructure and a synthetic message but
failed normal Celery control readiness. Its new default denies transient,
non-exclusive queues declared by Plane's pinned Celery 5.5.3 / Kombu 5.5.4 client.
The failed copy and its unconsumed application message remain stopped/retained.

## Decision

Use `rabbitmq:4.2.9-management-alpine` as this release's final broker target.
Defer 4.3.6 rather than opting into deprecated queue behavior, disabling control,
changing application dependencies or broadly patching the client. The approved
live sequence now has five separately checkpointed changes: PostgreSQL, Valkey,
Plane, Silo and RabbitMQ 4.2.9. Every other preservation/recovery gate remains.

Keep 4.3's candidate identity, failed evidence and deferred stage in the release
manifest. Manifest schema 2 distinguishes admitted stages from deferred stages;
deferred entries are not runnable release targets. Do not erase the historical
failed hop or describe 4.2 as a successful 4.3 deployment.

## Consequences and Guardrails

The admitted tuple is the qualified v1.4.2 derived backend, PostgreSQL 15.19,
Valkey 7.2.14, September Silo and RabbitMQ 4.2.9. Source defaults remain the live
baseline until each live stage passes; no implicit deployment or env regeneration.
Preserve all old images/checkpoints and exact live broker hostname/node/cookie.

Revisit 4.3 when a maintained Plane/client release supports its queue contract.
Require fresh native worker/control, real task, restart and cold-recovery proof.
A future explicit compatibility exception requires its own recorded decision,
maintenance boundary and tests; this record does not authorize one.

See the [integrated receipt](../monitoring/maintenance-receipts/2026-10-12-plane-rabbitmq.md)
and [RabbitMQ 4.3 compatibility notes](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.3.0).
