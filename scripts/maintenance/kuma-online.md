# Online Kuma Backup and Restore Check

**Ops Board maintainer/admin, current source: OCI.** This captures the root deployment
of Uptime Kuma 2.5.5 with embedded MariaDB. It does not stop Kuma, start a
second monitoring application, send Telegram messages, or change a live database.
The [transfer from HP-15](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md)
is complete. Do not run the one-time staging tool on the live destination.
The paused HP-15 copy does not contain new monitoring history.

## Take a backup

From a terminal on OCI, as the checkout owner with Docker access:

```bash
cd /mnt/projects/ops-board
./scripts/backup-kuma.sh preview
./scripts/backup-kuma.sh create
```

Run before a monitor, account or notification change. Avoid editing settings,
changing files, running DDL or upgrading during capture. The shared maintenance
lock excludes other cooperating commands, not users of the web UI.
The default without arguments and `create --dry-run` are previews. They check
the deployment, database schema, capacity and inputs without creating backups or containers.
They are **not proof of a successful backup**.

Expect exit zero, a scoped cleanup preview, `Verified online backup:` with a
new directory, restored row counts, `SQL round trip matched`, and a retention
summary. A retention failure after publication leaves the new verified bundle
in place but returns nonzero. Investigate it before relying on rotation.

No recurring job is installed. Retention is automatic **when create runs**.
Use this before changes even if a recent backup exists.

## Verify an existing backup

The verifier accepts only the reviewed AMD64 and ARM64 image IDs for the same
Kuma 2.5.5 registry digest. It checks the **local** native image independently
of the source ID in the manifest. The separate
[synthetic application rehearsal](arm64.md#rehearse-kuma-without-live-data)
exercises a full handoff and rollback with disposable data. The backup
verifier below never starts the application, restores a live volume or
transfers notifier ownership.

From the same checkout, using the same account:

```bash
./scripts/backup-kuma.sh verify
```

This selects the newest managed generation. To check an older copy, use
`./scripts/backup-kuma.sh verify --backup "$saved"` with `saved` set to the
full directory printed by `create`. An alternate parent requires the same
`--backup-root /absolute/path` for both commands. Keep the directory name
unchanged. A corrupt newest backup fails; there is no silent fallback.

Expect `Verified saved online backup:` and matching counts. No new backup is
created or rotated. This check needs a local Linux Docker Engine, Compose,
Python 3.9+, the matching image and temporary space, **not** a running Kuma.
It reads only trusted, owner-controlled bundles. SHA-256 detects corruption,
not a malicious rewrite of both content and checksums.

## Storage and retention

- On OCI: `/mnt/projects/ops-board-arm64-state/backups/kuma-online/`.
  The separate `kuma-incoming/` transfer copy is not rotated by this command.
- Parent: `--backup-root`, then `OPS_BOARD_BACKUP_ROOT` from the process or
  root `.env`, then `~/ops-board-backups`. It must be an absolute, operator-owned
  directory outside the checkout, without symlinks or group/other write access.
- Generations: `kuma-online/kuma-YYYYMMDDTHHMMSSZ-<random>` beneath that parent.
  Directories are 0700 and files 0600. They contain **unencrypted credentials**,
  private endpoints, notification tokens, account data and history. Do not
  commit, paste, serve, or send them to a third party.
- Keep the newest seven verified generations by default. Override with
  `--keep N` or `OPS_BOARD_KUMA_BACKUP_KEEP=N` (2 through 90). This counts
  backups, not days. Only after successful import, cleanup and publication
  can old managed bundles be retired. The command revalidates the managed set
  before pruning. Unknown directories, manual backups and cold checkpoints
  are not retention targets.

## What recovery proves

1. The command checks the deployment identity and scoped volume, host memory
   and disk. The verifier needs at least 1 GiB available memory. Database
   estimates above 128 MiB require reviewing the 512 MiB tmpfs budget.
2. `database.sql` is a [MariaDB logical dump](https://mariadb.com/docs/server/clients-and-utilities/backup-restore-and-import-clients/mariadb-dump)
   in one streaming InnoDB transaction. The known schema has 28 base tables
   and no triggers, events or routines. No raw live database files are copied.
   `data.tar` contains `db-config.json`, uploads, screenshots and Docker TLS
   files when present, not sockets, transient logs or the database directory.
3. `config.tar` contains the Kuma Compose file, monitor registry, alert
   policy, only Kuma variables in `kuma.env`, the admin password file, and
   private Telegram pairing/ownership files when present. The approved
   default registry and password paths are required. Use plain, single-line
   `UPTIME_KUMA_KEY=value` entries in the root `.env`, without quoting,
   whitespace, expansion or shell overrides. File archives are compared across capture and
   unpacked into private scratch to check the bytes. Other stacks' secrets
   are not part of this backup.
4. A temporary MariaDB process uses the approved local Kuma image by immutable
   ID, without the app, network, ports, persistent volumes or host mounts.
   The command imports SQL, checks every table, compares settings and heartbeat
   bounds, verifies the paired provider if present and confirms a byte-identical
   SQL re-export. Heartbeat counts can increase on the live server meanwhile.
5. The verifier is removed through [scoped cleanup](README.md#close-temporary-environments).
   Only after success does a complete bundle appear, including `manifest.json`
   and `manifest.sha256`. The manifest records the checkout's Git HEAD, image
   identity, verification evidence and artifact hashes. HEAD does not include
   uncommitted operator changes; keep the backup tooling separately.

## When something fails

- **Repeated failure:** keep the last good backup. Check `./scripts/verify-stack.sh
  --stack uptime-kuma --context root`, free space and available memory. Avoid
  repeated capture during upgrades. Never weaken the shutdown gate or retry
  by stopping the live container.
- **Interrupted process:** normal failures and handled signals attempt cleanup.
  After a reboot or hard kill, inspect any reported `.probe-*` directory. Match
  its Compose file and the exact project printed by the command. Stop only
  its verifier if needed; use [the cleanup procedure](README.md#close-temporary-environments)
  with that exact project and the probe directory as the artifact root. Verify
  protected workloads. Review leftover `.building-*`, `.unpack-*` or
  `.retiring-*` directories privately and separately. Never treat them as
  completed backups. New captures refuse to accumulate such leftovers.
- **Recovery after data loss:** preserve the original volume and the selected
  bundle. Use the recorded checkout and matching image from the manifest
  (the image is not bundled). Verify the copy first. On an approved, isolated
  replacement host, prepare fresh embedded MariaDB storage, import the
  verified database and restore the matching application files and private
  settings to their original paths. Merge only Kuma keys from `kuma.env`;
  never overwrite the root `.env`. Keep external access and notifications
  blocked until the old instance is fenced and owner login, history, monitor
  identities and the single alert destination have been checked.
  Live replacement is a separate, explicitly approved operation.

This is a tested **local logical backup**, not an application login rehearsal,
an off-host copy, or a substitute for a matched-image [cold checkpoint](README.md#cold-checkpoint)
during upgrades. Do not pass it to `restore-stack.sh`. See [ADR 029](../../docs/adr/029-online-kuma-backups.md).
