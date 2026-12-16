# ADR 029: Verified Online Kuma Backups

## Status

Accepted for the root HP-15 deployment, December 16, 2026.

## Context

The [Telegram pilot](../monitoring/maintenance-receipts/2026-12-14-kuma-telegram.md)
found that stopping Kuma for a cold checkpoint exited nonzero. Restart
required recovery. Allowing the exit code would conceal uncertainty about
the database. The pilot's private logical backup was deliberately temporary.
A Git clone does not restore manual monitors, account data, history or bot
credentials.

## Decision

Use a separate [online backup command](../../scripts/maintenance/kuma-online.md)
for the reviewed embedded MariaDB deployment. Preserve the cold checkpoint
contract for upgrade work. Require a consistent InnoDB dump, unchanged
Kuma-only configuration and ancillary files, and a verified restore on every
capture. Do not import to a live database or start a second Kuma application.
The isolated verifier uses the same image, no network and temporary storage.
Apply [ADR 027](027-temporary-environment-closeout.md) before publication.

Keep seven verified local generations by default. Rotate only under a
dedicated directory after successful verification. Reject incomplete,
malformed or changed rotation candidates. Separate manual checkpoints and
other stacks are never part of this policy.

## Consequences

Routine captures do not require monitor downtime. Files and SQL are separate
snapshots, so configuration edits and schema changes must wait. A new release,
schema, storage layout or increased restore capacity requires requalification.
The bundle contains credentials and is owner-only, not encrypted or off-host.
Recurring scheduling, a second storage destination and live recovery remain
separate decisions. A database restore test does not establish application
login, external notification delivery or disaster recovery.

See the [first retained backup and restore results](../monitoring/maintenance-receipts/2026-12-16-kuma-online.md).
