# Kuma: guarded restore qualification

**December 18, 2026, UTC. Passed with synthetic inputs only.** The
[restore command](../../../scripts/maintenance/kuma-restore.md) is installed
on OCI. Its real-host preview passed. No real generation was made or
transferred for this test. [HP-15](http://hp-15:3001/dashboard) is still
the sole live monitor and Telegram notifier.

## Measured runs

Native Uptime Kuma 2.5.5 and embedded MariaDB 10.11.14 on HP-15 (AMD64)
and OCI (ARM64). Times in seconds. The OCI leg **includes** verification,
staging, transport of the synthetic bundle and the final source check.

| Start UTC | Synthetic setup and capture | Verify | Stage | OCI leg | Heartbeats retained |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20:26 | 32.8 | 8.1 | 41.6 | 50.6 | 20,187 / 20,187 |
| 20:35 | 33.6 | 7.7 | 40.6 | 49.1 | 20,187 / 20,187 |

- Generated 27 checks and seeded 20,160 more with non-contiguous IDs.
  Verified the last ID separately from the count and compared the full
  ordered heartbeat history. The disposable source stayed paused.
- Used the real verification and staging functions with a synthetic source
  revision, loopback notification recorder, disposable labelled volume,
  checkout and state. No worker had an external network or published port.
  Verified all 28 tables and byte-identical SQL round trips before app start.
- Logged in with recovered test credentials, changed only the five platform
  URLs through Kuma and verified the nine paused monitors after restart.
  Checked the status page, single Spark binding, retry policy, test upload,
  private file contents and preservation of unrelated environment settings.
  An occupied volume was refused. No real Telegram messages were sent.
- Separately checked the production parser against the tracked HP-15
  configuration at `e8254b6` with generated private inputs. A production
  restore rejects the drill revision. No real credential was copied.
- Repeated the [synthetic reverse drill](2026-12-18-kuma-rehearsal.md)
  after integration. The new rollback volume recovered the ARM copy's
  history and both receivers delivered only to their loopback recorders.

## Closeout

- Scoped cleanup previews and execution removed all disposable containers,
  volumes, synthetic generations and host scratch. Protected inventories
  matched: HP-15 29 containers / 17 volumes / 8 networks / 63 images;
  OCI 76 / 51 / 17 / 332. No existing backups or uploads were retired.
- HP-15 full passive verification passed. Spark #7: five retries every
  60 seconds, no resends, no alert changes or sends.
- OCI Homepage, Plane and SigNoz passed passive verification. Restore
  preview found no Kuma container, volume or staging artifacts. Estimated
  usage 8.22 / 12 GiB; 75.32 GiB free, 20 GiB reserve.
- Local script suite: 770 passed, one optional Foundry check skipped.
  Kuma bootstrap: 67 passed. The focused 63 Kuma maintenance tests also
  passed on OCI and on the Mac with umasks 002, 022 and 077. The initial
  native test run caught group-writable test fixtures under 002; set their
  modes explicitly without weakening the production permission checks.

## Decision

This qualifies offline staging, **not** the actual source snapshot,
real credential recovery, public or tailnet connectivity, phone delivery
or the live switch. Reserve 30 minutes; allow a proposed 2-5 minute gap in
polling. The measured synthetic timings are not a downtime guarantee.
Get approval for private transfer and the separate switch before pausing.
If OCI has not polled by five minutes, stop and follow the
[rollback conditions](../../../scripts/maintenance/kuma-restore.md#stop-conditions).
Do not run both notifiers or remove HP-15's rollback data.
