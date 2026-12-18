# Uptime Kuma: HP-15 to OCI

**December 18, 2026, UTC. Completed at the owner's request.**
[OCI](http://oci-arm:3001/dashboard) is the only active poller and Telegram
sender. Use the existing Kuma login. HP-15 is running with **all nine checks
paused**, not a second active board. This supersedes the pre-transfer state
in the [launch](2026-12-16-oci-launch.md), [synthetic rehearsal](2026-12-18-kuma-rehearsal.md)
and [restore qualification](2026-12-18-kuma-restore.md) records.

## Transfer

| Time | Observation |
| --- | --- |
| 21:00:45 to 21:01:21 | Last successful samples on HP-15, including Spark at 21:01:21. |
| 21:01:41 | Started pausing through Kuma. Confirmed all nine inactive with stable history. |
| 21:01:48 | New HP-15 online generation: 20,602 heartbeats, maximum ID 1,209,430. |
| 21:03:17 | First OCI checks on all nine: all UP. |
| 21:03:48 | First OCI backup generation: 20,611 heartbeats. |
| 21:12:17 | First ten complete rounds: 90/90 UP, 20,692 total. HP-15 stayed paused. |

From starting the pause to first new results took about **96 seconds**.
Including the previous polling intervals, individual gaps were **116 to
152 seconds**. No historical samples were lost; there were no checks to
detect short outages during the gap.

- Uptime Kuma 2.5.5, embedded MariaDB 10.11.14, native AMD64 to ARM64.
  Both checkouts were based on `e8254b6`; OCI also had the reviewed
  unpublished ARM and restore files. Git HEAD alone is not the deployed tree.
- Verified the paused source generation and relayed the five files over
  host-key-checked SSH without a Mac archive. The three payloads totaled
  2,929,839 bytes. Compared the source digest independently. Private
  directories used 0700, files 0600. No other stack's data was transferred.
- The [guarded restore](../../../scripts/maintenance/kuma-restore.md)
  checked all 28 tables and byte-identical SQL re-export offline, restored
  into a fresh labeled volume and verified the account, settings, files and
  pairing. Verified the full ordered heartbeat history against the source
  before activation and after new writes, not just the count or last ID.
- Preserved IDs 1-5 and 7-10. Repointed only the five platform URLs via
  Kuma. Kept Spark and the three manual project monitors unchanged. Pauses
  survived the isolated destination restart. No replacement bootstrap.
- Checked the original login and all nine HTTP targets (200) from the
  paused OCI deployment. Rechecked the HP-15 pause and history before
  resuming only OCI. Port 3001 is bound to Tailscale and IPv4 loopback.

## Acceptance and cleanup

- [Homepage](http://oci-arm:3002) showed five sites up, none down. The
  [status page](http://oci-arm:3001/status/ops-board) contained only the
  five platform monitors. Verified tailnet access to the board, SigNoz,
  collector health and Plane. Grafana retained port 3000.
- One admin, one Telegram provider, one binding (Spark #7). Five retries at
  60 seconds, zero resends. Alert preview: no changes. Telegram TLS
  connectivity passed. No notification history entries, test message,
  forced outage or claim of phone delivery.
- The OCI [online backup](../../../scripts/maintenance/kuma-online.md)
  (2,929,727 payload bytes) passed both creation-time and separate saved
  generation verification in fresh isolated databases. Nothing retired.
  Backups are local and on demand. The incoming transfer is separate.
- Scoped [cleanup](../../../scripts/maintenance/README.md#close-temporary-environments)
  removed the temporary workers and scratch. HP-15: 29 containers, 17
  volumes, 8 networks, 63 images. OCI: 77 / 52 / 17 / 332. Only the live
  Kuma container and volume were added. Non-Kuma inventories matched.
- Full passive readiness passed on both hosts after cleanup. OCI: 18
  running, three successful init jobs, no restarts. Estimated 8.45 / 12 GiB,
  75.10 GiB free against a 20 GiB reserve. Recheck after a representative
  week. Local operator suite: 770 passed, one optional check skipped;
  Kuma bootstrap suite: 67 passed.

## Recovery boundary

Do not run bootstrap or Day-1 smoke on HP-15. Keep its original volume
and the private generations. Since OCI has polled, **do not simply resume
HP-15**: pause OCI first, verify no new writes, capture a fresh verified
generation and preserve its history. A separately reviewed reverse restore
must use fresh storage, reverse only the five platform routes and prove a
single notifier before resuming. The one-way staging command is not a
rollback command. No host reboot, retirement or client reconfiguration
was performed. See the [current operating checks](../../../scripts/maintenance/arm64.md#check-the-running-oci-services).
