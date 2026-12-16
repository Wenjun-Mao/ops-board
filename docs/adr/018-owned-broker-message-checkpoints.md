# 018. Owned Broker Message Checkpoints

## Status

Root transports may use the existing shared Root network only with peers from
the captured outside baseline that are unselected Root stack roles. Foreign or
new members remain refused. Isolated recovery networks remain exclusive to
their imported family. This distinction is an admission contract, not permission
to attach containers or alter network isolation.

Accepted October 12, 2026 for the bounded isolated measurement contract.
Native hop/recovery and live deployment acceptance remain separate gates.

## Context

A drained broker proves no abandoned application work, but cannot demonstrate
that a nonempty persistent message survived an upgrade and cold recovery.
Calling every queue empty would contradict an intentionally retained canary.
Conversely, broadly ignoring named test queues can hide real messages or consumers.

## Decision

Keep ordinary Plane quiescence strict across every actual vhost. A separate
isolated checkpoint path may retain exactly one confirmed owned synthetic message
after all application roles have cleanly stopped. Require its registered source
actor, nonce, safe dedicated queue/exchange, exact native ready/persistent/byte
counts, zero unacknowledged messages/consumers, durable classic topology and no
policy. Every other actual queue must be empty without consumers. No purge/delete.

The complete cold family is authority for stored messages, cookie and credentials;
exports and publisher acknowledgments alone do not prove preservation. Seal the
fixture proof and native broker/storage evidence inside the immutable checkpoint.
After target startup/import, verify exact state before consuming; only acknowledge
after original body bytes/hash, decoded JSON, MIME, headers/properties and route
match. Unexpected messages remain unacknowledged, not discarded. Keep real Plane
publication/metadata-task effects as an additional independent acceptance gate.

Use the actual frozen v1.4.2 client's Kombu 5.5.4, Celery 5.5.3 and amqp 5.3.1.
The older v1.3.1 transport receipt used different versions; never infer current
client bytes from that receipt or install a different package to satisfy a probe.
The ephemeral probe's version-bound connection wrapper prevents implicit retries;
it does not patch an application process. No unverified TLS mode is introduced.

## Lifecycle Interpretation and Guardrails

Kombu declares `celery.pidbox` and `reply.celery.pidbox` non-durable. Their unbound
absence immediately after cold startup is a pending runtime-redeclaration check,
not evidence of lost durable job data or permission to drop arbitrary topology.
Retain the original refusal and exact missing rows/binding inventory. Normal
worker/control startup must recreate them, then the full strict inventory must
match before advancement. Never relabel an unresolved difference as preserved.
The pre-writer comparator permits only their exact unbound upstream declaration
shapes and leaves the full-redeclaration gate pending. Native definitions omit
`internal`, while the separate live list proves `internal: false`; the exporter
shape is checked exactly, not assumed to contain every list column.

For the frozen 3.13.6 -> 4.2.9 export only, an absent `cluster_tags` global parameter
becomes exactly `{"name":"cluster_tags","value":[]}`. Empty vhost limits become
`{}`, and the existing classic default becomes explicit. Existing/nonempty tags,
permissions, passwords, bindings and every other definition remain exact.

Tests cover typed counts, exact bytes/properties, other-vhost work, foreign actors,
empty readiness, private credentials, unknown library versions and no ack on
mismatch. Mocks do not close native preservation, task, restart or recovery gates.

Primary contracts: [Kombu 5.5.4 publisher](https://docs.celeryq.dev/projects/kombu/en/v5.5.4/_modules/kombu/messaging.html),
[connection](https://github.com/celery/kombu/blob/v5.5.4/kombu/connection.py),
[control exchanges](https://github.com/celery/kombu/blob/v5.5.4/kombu/pidbox.py),
and [RabbitMQ durability](https://www.rabbitmq.com/docs/4.2/exchanges).
