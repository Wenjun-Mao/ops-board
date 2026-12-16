# Plane Development Refresh

## Changed Scope

The owner stated that no working data needs preservation and asked to forget
migrations. The lengthy preservation/recovery workflow was stopped. No data,
volume, image, checkpoint, account or monitor was deleted. Reset scope remains
an explicit owner choice. The owner subsequently selected **Plane only**; see the
[completed fresh reset](2026-10-12-plane-dev-reset.md). This receipt describes the
intermediate bring-up before that reset, not the current owner-data inventory.

At cancellation, the new RabbitMQ 4.2.9 container had genuinely started, before
any stable-feature-flag changes. Its image ID is
`sha256:c7142e661193458058b41c70ecda60aac4a85e6f2a3657ae7ef45ff582f84e2a`;
container ID is
`4cd9599249a7aea94c072056af82db9700cb0cceb56248bbe87b9d1023836112`.
The previous node hostname and credentials remain unchanged. The interrupted
controller was stopped and ended explicitly; it was not allowed to keep advancing.

## Development Checks

The normal source defaults select RabbitMQ 4.2.9. Existing storage is Silo,
already technically accepted by its separate [receipt](2026-10-12-plane-live-storage.md).
The interrupted synthetic message is consumed only by its exact owned byte/hash
proof, not a queue purge. Plane's historical migrator is not repeated while
bringing the existing application back up.

Startup, functional checks and source/runtime readback are recorded privately
under `~/ops-board-maintenance/plane-autonomous-20261012/live-broker-stage/`.
The five stable flags, broker-only restart, matched current cold copy and full
preservation acceptance are **not claimed**. Those old-plan gates were cancelled,
not silently marked passed. Owner reset and fresh-login checks remain separate.

The development resume completed. All thirteen Plane contracts match normal
Root source, with no extra recreation or schema-job rerun. The existing live
work-item page loaded in the authenticated browser and unauthenticated Plane
HTML returned HTTP 200. `verify-stack.sh --stack ops-board --context root`
passed: eighteen long-running services are running, three completed jobs remain
exited, and every Root container has zero automatic restarts. This is basic
development readiness, not the cancelled full migration/recovery certification.
