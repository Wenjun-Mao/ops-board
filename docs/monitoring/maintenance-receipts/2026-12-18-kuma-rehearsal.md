# Kuma: synthetic handoff and rollback

**December 18, 2026, 20:03-20:06 UTC. Passed.** Executed the
[offline rehearsal](../../../scripts/maintenance/arm64.md#rehearse-kuma-without-live-data)
on HP-15 (AMD64) and OCI (ARM64) using the pinned native Uptime Kuma
2.5.5 images and embedded MariaDB 10.11.14. This did not transfer any
live database, credential or upload. [Kuma on HP-15](http://hp-15:3001/dashboard)
remains the only live notifier.

## Evidence

| Copy | Prior heartbeats retained | Total at pause | Loopback messages |
| --- | ---: | ---: | --- |
| HP-15 synthetic source | 0 | 27 | 0 |
| OCI fresh volume | 27 | 171 | 1 DOWN, 1 RECOVERED |
| HP-15 fresh rollback volume | 171 | 315 | 1 DOWN, 1 RECOVERED |

- Used the bootstrap registry and alert template with a disposable account,
  fictitious pairing, generated upload and simulated endpoints. All test
  containers used Docker network mode `none`, with no published ports.
  No Telegram service, real project endpoint or real user was contacted
  by these copies.
- Each transfer started from nine paused monitors. Verified a stable last
  heartbeat, the complete earlier heartbeat rows and the settings fingerprint.
  Both hosts checked all 28 tables and byte-identical SQL re-export for each
  transfer. The receiver verified the source image against the source
  architecture, then used its **own** native image to import into a new empty
  volume. The application did not run during import.
- Logged in using the recovered synthetic password and checked the upload
  bytes, five status-page members, nine non-contiguous monitor IDs and
  single provider binding on monitor 7. Edited the five platform URLs by ID
  through Kuma while paused. All other monitor fields in Kuma's API matched,
  including the four non-platform monitors. Reversed the URLs on rollback.
- Recovered copies stayed silent for longer than the retry window before
  activation. Each receiver exercised the real notification sender against
  a loopback HTTP recorder. At one-second test intervals, five failures
  then success gave no message; seven failures then success gave one DOWN
  at six, no repeat and one RECOVERED on the first success. Checked the
  rendered request bodies. Live polling intervals were not changed.
- Pausing persisted through clean application restarts. The original
  synthetic source remained running and paused throughout. The ARM copy
  also stayed paused while the rollback copy ran. Both frozen history
  boundaries matched at the end. Rollback used a **new ARM snapshot**;
  simply resuming the old volume would have lost the newer checks.

## Closeout

An earlier attempt stopped before import because it compared the archived
Compose image against the receiver, not the source. A subsequent run
detected a concurrent, unrelated OCI container starting at 20:00 UTC.
Left it untouched. The final run required exact starting and ending
inventories, including protected container state, mounts and bindings.

- HP-15: 29 containers, 17 volumes, 8 networks, 63 images.
- OCI: 76 containers, 51 volumes, 17 networks, 332 images.
- All temporary projects, their volumes, verifier containers, synthetic
  snapshots and host scratch were removed. No images were pulled or removed.
  No existing checkpoints, backups or uploads were removed.
- HP-15 full passive readiness and alert preview passed: Spark #7, five
  retries at 60 seconds, no resends, no change or send. OCI configuration,
  storage, Homepage, Plane and SigNoz checks passed. Estimated 8.31 / 12 GiB
  with 75.22 GiB free. No live OCI Kuma container or volume.
- Local scripts: 750 passed, one optional Foundry comparison skipped.
  Kuma bootstrap: 67 passed.

## Still separate

**Do not switch live monitoring on this evidence alone.** The drill tests
synthetic application recovery, not live restore tooling, public or tailnet
reachability, phone delivery, host reboot or full production data size.
Preserving recorded history does not prevent an observation gap while both
copies are paused. A real rollout needs explicit approval for handling
private data, a verified empty destination, an agreed monitoring gap and
a separately authorized single-notifier switch. Keep HP-15 intact.
