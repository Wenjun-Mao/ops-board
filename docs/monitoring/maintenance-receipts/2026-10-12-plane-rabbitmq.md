# Plane RabbitMQ Integrated Rehearsal

## Outcome and Scope

**4.2.9 isolated technical pass, October 12, 2026. Not deployed.**
The separate 4.3.6 integration/recovery gate failed the frozen client's transient
control queues. The owner subsequently chose 4.2.9 as this release's final target
under ADR 020. The admitted combined candidate has passed; 4.3 remains deferred,
not relabeled as a passing hop. Live Plane and
all outside container identities, images, start times and running states remain
unchanged. Owner acceptance remains pending.

The source is the accepted full family: Plane v1.4.2 derived backend, PostgreSQL
15.19, Valkey 7.2.14 and September Silo. Every cold import includes all eleven
volumes and exact archived file contents/metadata, not broker definitions alone.
Private evidence lives under
`~/ops-board-maintenance/plane-autonomous-20261012` on HP-15.

## Frozen Bridge Identity

- Source RabbitMQ 3.13.6; actual Erlang/OTP 26, ERTS 14.2.5.2.
- Target `rabbitmq:4.2.9-management-alpine`.
- Registry digest: `rabbitmq@sha256:2b5d3d29f4dde853995aac1bfbdd71c7efc764dea6409c14e2f355a79a946998`.
- Linux/amd64 ID: `sha256:c7142e661193458058b41c70ecda60aac4a85e6f2a3657ae7ef45ff582f84e2a`.
- Actual target Erlang/OTP 27, ERTS 15.2.7.13; full native runtime strings retained.
- Node `rabbit@3bb3429c1ce3`, hostname `3bb3429c1ce3`, cookie hash and credentials
  remained exact. The actual vhost is `plane`, not an assumed `/`.
- Source nonempty checkpoint: `854d00f4a5998ddc5b0d52b985e4e142702e772051410482d80f07be9fba5c7e`.
- Pre-flag matched checkpoint: `9e4d13b9f98c10a8a54a384cf9d8009f644702d24574358238e55060c5d477e1`.
- Post-restart cold source: `974ac2a3d645da063e1d1650c5faa8c562e0e8f345a7303f5781b9ac6972a335`.
- Accepted post-cold checkpoint for the separate final hop:
  `77d4fc77ae9e562bc97dba154f6663b6226ce6cdb52ac178de6b2c72684be035`.

These bundles use `private-isolated-plane-family-1`, not foundation format 1.
Actors `bridge`, `bridge-hop` and `bridge-cold` are stopped and retained. Their
owned tabs, loopback bridges and SSH forwards are closed.

## Native Acceptance

- Exact database/schema/cache/storage state passed before application writers.
  No schema job was repeated. Original application objects remained byte/type
  exact through the hop and full cold recovery.
- Two separate persistent canaries survived the hop and target cold recovery.
  Original bodies, SHA256, MIME/encoding, headers, properties, exchange and route
  matched before acknowledgment. Every other actual queue was empty with no
  consumer at each sealed nonempty checkpoint. No purge or queue deletion.
- Frozen clients are Kombu 5.5.4, Celery 5.5.3 and amqp 5.3.1 from the actual
  derived backend. No probe-installed client substitutes for the application.
- All users, permissions, policies, bindings and persistent topology matched.
  Exact version/feature-flag changes and three directional vendor export changes
  are retained in the private bridge change contract, not broadly ignored.
- Five reviewed stable flags were enabled: `khepri_db`,
  `rabbit_exchange_type_local_random`, `rabbitmq_4.0.0`, `rabbitmq_4.1.0` and
  `rabbitmq_4.2.0`. All stable/required flags are enabled. The 3.13 source did not
  enable its experimental Khepri flag. Target Khepri state survived its own
  broker restart and complete cold recovery.
- Actual worker/beat PID-1 behavior, worker control reply, safe task drain and
  scheduler ordering passed. Fresh genuine browser uploads caused native
  background object-metadata side effects; persisted edits and exact browser
  downloads passed again after full recovery. Anonymous attachment POST was
  denied, and unsigned object/proxy GETs returned 403.
- Final recovered application state: one user/workspace, two owned projects,
  three work items and fourteen uploaded assets/objects. A third confirmed
  synthetic message is deliberately retained in the accepted checkpoint for
  the separate 4.3 hop, not counted as an application job.
- The broker-only restart left other owned service IDs/start states unchanged.
  Outside live workloads remained unchanged throughout the native fences.

## Refusals and Limits

The first cold source lost two exact unbound non-durable Celery control exchanges.
That was recorded as pending runtime redeclaration, not a full preservation pass.
Normal worker/control startup recreated both; the complete strict comparison then
passed. Khepri cold recovery retained them directly. See
[ADR 018](../../adr/018-owned-broker-message-checkpoints.md).

The first fixture client-version assertion refused before queue/message creation:
earlier feasibility used another Kombu version. Actual image metadata established
5.5.4; helper source/tests now bind that version. Native bridge export used empty
`cluster_tags: []`, not `{}`; the exact comparator was corrected and tested.
Original refusals remain retained.

The pre-final-hop local and HP-15 suites passed 170 Plane-focused tests, including
39 broker helper tests. Later cohort guard tests are separate source evidence;
none replace native application, restart, message or recovery proof. Fresh
password login, long-term reliability, the final hop, live adoption and owner
product acceptance are not certified.

## 4.3.6 Compatibility Refusal

Only `plane-mq` changed in a fresh full-family copy of the accepted bridge
checkpoint. Frozen target ID:
`sha256:2214b2ab489a7df5bd3ad3361717375c32df86f1fe8cf465760733c27cd38759`;
registry digest:
`rabbitmq@sha256:3ef7f7e89fed709a78f79b8b5f4e30e1312a1d4089da752e23595566d9d61a95`.
Actual RabbitMQ 4.3.6 used the same Erlang/OTP 27 / ERTS 15.2.7.13 pair.

All eleven imports, native database/schema/cache/storage, broker node/cookie,
credentials and topology passed before writers. The native comparator admitted
only the exact RabbitMQ version and thirteen named feature-flag row changes:
eight existing flags became required, and five new stable flags appeared disabled.
No deprecated feature opt-in or experimental flag was enabled. The original
retained synthetic message's bytes/properties/route matched before acknowledgment.

The normal worker start then failed the real Celery control-readiness gate.
Its retained log reports `transient_nonexcl_queues` as deprecated and no longer
permitted by default. Celery 5.5.3's control client uses Kombu 5.5.4 mailbox queues
with `durable=False`, `auto_delete=True` and no exclusive opt-in. RabbitMQ 4.3's
new default denies that declaration. A running broker or successful persistent
canary cannot certify compatibility with the application's control queues.

The originating contract is the pinned client/broker queue declaration, not a
readiness timeout. Do not retry the probe, accept a missing control response,
discard queues, disable worker control or silently permit deprecated features.
The owner agreed to 4.2.9 for this release on October 12, recorded in
[ADR 020](../../adr/020-plane-rabbitmq-42-release-target.md). No temporary broker
compatibility exception is authorized. Live rollout has not begun.

Actor `final` is stopped and retained without a successful candidate checkpoint.
Beat never started. One real application message remains ready, unconsumed and
retained in its target-written broker volume; no purge, deletion or rollback to
older binaries occurred. Failed logs, native snapshots and stop states remain
private. `final-cold` was not allocated. All owned copies are stopped; passive
live readiness and exact outside-state readback passed after the refusal.

Primary client contracts: [Celery 5.5.3 control](https://github.com/celery/celery/blob/v5.5.3/celery/app/control.py)
and [Kombu 5.5.4 mailbox](https://github.com/celery/kombu/blob/v5.5.4/kombu/pidbox.py).
The [4.3.0 compatibility notes](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.3.0)
document the denied queue type; [4.3.6 notes](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.3.6)
require reading those earlier breaking changes.

Primary upgrade contracts: [4.2 upgrading guide](https://www.rabbitmq.com/docs/4.2/upgrade),
[Erlang compatibility](https://www.rabbitmq.com/docs/4.2/which-erlang), and
[4.3.0 compatibility notes](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.3.0).
