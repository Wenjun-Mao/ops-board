# Spark H3 Gateway Telegram pilot

December 14, 2026, Toronto. Scope: Uptime Kuma 2.5.5 on HP-15 only.
The owner authorized a temporary backup, five retries and one private
Telegram binding, then deletion of the backup after verification.

## Result

The existing Spark H3 Gateway monitor kept its ID and history. The only
changes to its configuration were zero to five retries and the addition
of one Telegram binding. Checks and retries remain 60 seconds apart.
The provider is non-default and does not apply to existing or new monitors.
No other monitor was enrolled. The external alias is **Media gateway**.
See the [operator runbook](../../../stacks/uptime-kuma/README.md#telegram-alerts-maintainer-only).

## Evidence

- Earlier the owner confirmed the lock-screen test, then both synthetic
  DOWN and RECOVERED messages. See [ADR 028](../../adr/028-opt-in-telegram-alerts.md).
- An isolated copy of the running image used an HTTP fixture, a loopback
  Telegram sink with dummy credentials, embedded MariaDB on tmpfs, and
  two-second intervals. Five failures then success produced no send. Six
  consecutive failures produced one DOWN; the seventh produced no reminder.
  Recovery produced one RECOVERED, and a further success stayed quiet.
  The native renderer returned generic text for missing, foreign and pending
  events. No real endpoint was interrupted to test delivery.
- The live preview selected the single registered target. Fresh reads matched
  the paired chat, expected template and ownership record. Repeating preview
  and apply produced no writes or sends. The other eight monitors, remaining
  Spark fields, core page and 28 non-Kuma container signatures matched baseline.
- Spark recorded UP at 15:40:19, 15:41:19 and 15:42:19, with zero retries used.
  All nine monitors were UP. This verifies configuration and healthy polling,
  not delivery during a real outage.

## Backup and cleanup

The first cold checkpoint was rejected: Kuma exited 1 on SIGTERM. The tool
resumed the original container. InnoDB ran crash recovery; table checks and
monitor comparisons passed. No alert settings were changed during this step.
Do not whitelist exit 1 or use the incomplete checkpoint. Diagnose shutdown
separately before relying on another cold backup.

Before binding, the operator took a private single-transaction MariaDB
dump of the all-InnoDB application database, plus data and configuration
archives. A separate, network-disabled MariaDB 10.11.14 restored the dump
on tmpfs without starting Kuma. All 28 application tables passed checks;
nine monitors and 20,397 heartbeats were present. Extended checksums matched
on nine key tables including monitors, status pages, users and bindings.
This was a logical restore test, not a complete host recovery rehearsal.

Both rehearsal projects were stopped and removed after scoped cleanup
previews. Their scripts, containers and temporary data were removed; no
exclusive images, volumes, networks or archive helpers remained. After the
live checks the operator verified the file identities and hashes, removed
the logical backup and incomplete attempt, and verified the dedicated
directory was absent. No recovery copy from this rollout remains. The
post-cleanup stack readiness check and read-only alert preview passed.
