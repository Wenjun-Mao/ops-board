# OCI launch: Homepage, Plane and SigNoz

**2026-12-16, Toronto.** Fresh native ARM64 services on `oci-arm`. No HP-15
state, accounts or secrets imported. This is not a monitoring cutover.
[HP-15 Kuma](http://hp-15:3001/dashboard) remains the only notifier.
See the [operator checks](../../../scripts/maintenance/arm64.md#check-the-running-oci-services)
and [earlier rehearsal](2026-12-16-arm64-preflight.md).

## What started

- Private checkout on the mounted data disk, based on `e8254b6` plus local
  ARM changes (launch Git tree `31005526600ed5440c4922735e0f0b152562ea42`,
  before this documentation update). This is not a published commit.
  Generated fresh service secrets on the VM. Verified all 16 upstream image
  digests and native IDs. Built Plane v1.4.2 with eight patch checks; API,
  worker, beat and migrator used the same local image.
- Checked empty stores before the two manual migration jobs. The histogram
  initializer and both jobs exited 0 before their dependents started.
  Final inventory: 17 running, three completed, no unexpected restarts,
  13 named volumes, no anonymous volumes and three project networks.
- Verified all six published TCP ports on the Tailscale address only:
  3002, 8080, 8082, 4317, 4318 and 13133. No Kuma container, data volume
  or listener on 3001. Its image is staged only.

## Verification

- [Homepage](http://oci-arm:3002) served the correct page to a Mac over
  Tailscale, rejected an unapproved Host header and returned the expected
  four links. Its container could reach SigNoz and the Plane proxy.
  Grafana on 3000 still reported a healthy database. The Kuma tile points
  to the future destination and is not usable yet.
- [Plane](http://oci-arm:8082/ops-board/) reported setup complete, usage
  events off and one matching workspace. The Celery worker replied through
  RabbitMQ; the queue had one consumer and no outstanding messages.
  Plane's shipped signer issued a short-lived upload and download for a
  synthetic text object. From the Mac, the proxy returned 204 then 200
  with the expected attachment filename and identical 93 bytes. Confirmed
  the object was removed from Silo. The signed-in test followed on December 18.
- [SigNoz](http://oci-arm:8080) reported first signup complete. Started
  the managed collector after organization creation. From the Mac, sent
  one log, one span and one metric over OTLP/HTTP on 4318. Queried each
  in ClickHouse. Restarted only Homepage and the collector, confirmed
  the samples persisted and queried a separate OTLP/gRPC log sent on
  4317. The health endpoint on 13133 also passed. No host reboot.
- Passive root checks passed separately for each OCI group and for
  HP-15's full stack. All 56 pre-existing OCI container identities and
  runtime signatures, 315 image identities and tags, 38 volumes and 14
  networks were preserved. All five prior running workloads retained
  their state. No disposable Docker project or probe object remains.
  Synthetic telemetry follows normal retention.

## Plane browser acceptance, December 18

The owner signed in to the OCI workspace, separately from instance admin.
In a private, disposable project, the built-in browser created a work item
and attached a 99-byte `.txt` file. After a full reload Plane still showed
one attachment. Clicking it downloaded a file with the original name and
byte-identical contents. Both SHA-256 values were
`c97be3e91c899923cccf29cae902f97fdb77312c343757733657be5e397e7401`.
The database recorded `text/plain` and the worker processed attachment activity.

Removed the attachment and test project through Plane. Verified zero active
projects, work items or file records. Silo still held two test objects.
Checked their exclusive ownership, deleted records and exact hashes before
removing the text and auto-generated cover via Plane's storage helper.
Confirmed both objects absent. Removed both local copies. Left the normal
60-day deleted-record policy in place; no database purge or retention change.

## Storage and remaining checks

Data disk free: 83.30 GiB before launch, 75.83 GiB after ingestion.
The project estimate was **7.67 / 12 GiB**, including 734 MiB of log
allowance. The 20 GiB free-space reserve is separate. Ten diagnostic log
policies use daily partitions and seven-day expiry, not a byte quota.
On December 18, after about 40 hours, the estimate was **8.26 / 12 GiB**
with **75.48 GiB free**. Active ClickHouse diagnostic parts occupied
470.7 MiB, including 356.6 MiB in `system.trace_log`. Verified seven-day
expiry metadata on every active diagnostic part and all ten configured
policies. A recent metric was less than a minute old. This is an early
sample, not steady state. Recheck after a real OCI backup and a representative
week of traffic.

After cleanup the three OCI checks and full HP-15 readiness check passed.
All 76 OCI containers matched their pre-test runtime signatures, including
mount sets, bindings, health and start times. No test environment was created.
Leave the existing clients, monitors and Telegram binding on HP-15. A Kuma
restore, notifier switch and retirement of HP-15 are separate decisions.
Do not bootstrap a new Kuma or rerun initialization.
