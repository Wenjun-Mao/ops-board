# ADR 028: Opt-in Telegram Alerts

## Status

Accepted for the Spark H3 Gateway pilot, December 14, 2026.

## Context

Kuma already monitors the endpoint. The owner needs an iPhone notification
without watching a dashboard or changing the service. The ntfy pilot did
not show a lock-screen alert. The owner confirmed Telegram delivery for
both a direct test and synthetic incident and recovery messages.

## Decision

Use the native Kuma Telegram provider with one private, non-default
destination. Only a stable project ID in the separate alert policy opts in.
Keep retries in the monitor registry so bootstrap and explicit alert
configuration agree. Bootstrap does not create providers or enroll monitors.

Spark uses five retries at one-minute intervals and no reminders. This also
delays the dashboard's DOWN transition. Use scheduled maintenance for known
interruptions. A recovery before the sixth failure stays quiet.

Cloud messages carry a fixed alias and state, never raw monitor details.
The pairing and provider ownership record stay private on the deployment
host. Kuma persists credentials in its database, so protect backups and
prevent restored copies from contacting external destinations.

## Consequences

Kuma cannot report an outage of its own host. Independent coverage and
additional recipients or monitors require separate decisions. See the
[runbook](../../stacks/uptime-kuma/README.md#telegram-alerts-maintainer-only)
and [verification receipt](../monitoring/maintenance-receipts/2026-12-14-kuma-telegram.md).
