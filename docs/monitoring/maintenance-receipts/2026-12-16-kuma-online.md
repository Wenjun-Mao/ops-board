# First retained online Kuma backup

December 16, 2026, Toronto. Scope: the root Uptime Kuma 2.5.5 deployment
on HP-15. See [ADR 029](../../adr/029-online-kuma-backups.md) and the
[operator runbook](../../../scripts/maintenance/kuma-online.md).

## Recovery evidence

At 16:46 Toronto time, the operator ran `./scripts/backup-kuma.sh create`
after a successful preview. The saved generation passed a second, independent
`./scripts/backup-kuma.sh verify`. Each run restored the SQL into a fresh
network-disabled MariaDB 10.11.14 instance on temporary storage, without
starting another Kuma application. Both runs checked all 28 tables and
reproduced the SQL byte for byte. The snapshot contained one user, nine
monitors, one notification binding and 21,001 heartbeats. The private
configuration and data archives also passed extraction and byte checks.

One owner-only generation remained in the managed directory outside Git
(0700 directories, five 0600 files). Retention was seven; no previous
generation was retired. The manifest's Git HEAD is the base checkout,
not a revision containing the then-uncommitted backup command.

## Failure and retention checks

- A separate temporary destination with a limit of two retained the newest
  two of three verified generations, preserved an unrelated manual directory
  and passed another restore. The temporary destination was removed.
- An interrupted verifier did not publish a generation. A deliberately
  damaged test copy failed before import. Neither test used the retained
  backup as its target.
- On macOS and HP-15, 65 Kuma tests passed and 716 of 717 script tests passed.
  The optional SigNoz forge comparison was skipped on both. The Linux
  operator shell suite passed on both, including its repeat of maintenance tests.

## Closeout

All temporary verifiers were removed by scoped cleanup. No associated
volumes, networks, exclusive images or staging directories remained.
The 29 protected containers kept their identities and restart counts.
The root stack passed passive readiness, all nine monitors had recent UP
heartbeats, and the read-only Telegram preview confirmed Spark H3 Gateway
still had five retries. No alert configuration changed or test message was sent.

This is a local logical recovery check, not an application login test or a
repair of the [earlier cold shutdown failure](2026-12-14-kuma-telegram.md).
The copy is not encrypted or off-host. Rotation runs after a successful
capture; no recurring job was installed.
