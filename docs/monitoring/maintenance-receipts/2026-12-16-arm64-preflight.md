# Native ARM64 rehearsal and storage baseline

**December 16, 2026 (Toronto). Preparation passed; no deployment or cutover.**
Source: the ARM changes based on `e8254b6`. See the [operator runbook](../../../scripts/maintenance/arm64.md)
and [image identities](../../../scripts/maintenance/arm64-images.json). HP-15
remained authoritative. No live backup, credential, alert or user data was
transferred. All database records below were synthetic.

## Verified on OCI

- Linux aarch64, Docker 29.5.2, Compose 5.1.4. Checked the mounted data
  disk, Tailscale interface and planned TCP ports. Pulled all 16 pinned
  upstream images by digest and checked each local ARM image ID. Built the
  Plane v1.4.2 backend natively with the eight shipped-source patch checks.
  The temporary build is not a release selector. All four backend roles
  used one derived ID. The histogram binary passed both checksum checks
  and a real ClickHouse query returned 1.5.
- Two fresh rehearsals used separate names, synthetic inputs and internal
  Docker networks, with **no published ports**. The second used 21 services
  including three completed jobs, 14 named volumes, zero anonymous volumes
  and three networks. All services had the 10m x 3 Docker log policy.
  The private published-port plan was verified by rendering, not by binding
  the future host ports.
- Plane API instance response: HTTP 200 JSON through the proxy. RabbitMQ
  4.2.9 retained the intended node name, a worker consumed the queue, and
  the Silo bucket passed a synthetic object write/read. No browser login
  or application attachment claim.
- Embedded MariaDB 10.11.14, five HTTP monitors using the frontend network,
  five successful checks and a five-entry status response. A networkless
  verifier imported and re-exported a 28-table SQL dump with one test user,
  five monitors and retained heartbeat evidence. No real Telegram binding
  or delivery. Tests accept the reviewed HP-15 source ID separately from
  the destination's native ID. No real cross-host restore was attempted.
- SigNoz and collector health returned HTTP 200. Before first signup the
  managed collector reported a missing organization and did **not** accept
  OTLP. A separate isolated collector without the manager proved native
  ingestion: one log, one span and one metric were queried in ClickHouse.
  This was a test only, not a change to the managed collector configuration.
- With clients stopped, the pinned ZooKeeper image passed the existing
  Java/process and quiescence checks. The requested SIGTERM returned 143
  with the required evidence; bare exit 143 remains insufficient. After
  restart, ZooKeeper, ClickHouse and SigNoz recovered and samples remained.

## Storage evidence

| Measurement | Result |
| --- | ---: |
| Data disk free before / after cleanup | 83.30 / 83.30 GiB |
| Lowest observed free space during rehearsal | 75.65 GiB |
| Largest sampled change in host usage | 7.65 GiB |
| Estimated prepared footprint including log allowance | 7.45 GiB |
| Fresh rehearsal volumes, approximate | 393 MiB |

These are samples, not an exact peak or a steady-state projection. The 12 GiB
target includes future volume growth and local backups; 20 GiB free is the
separate reserve. No root filesystem capacity or reclaimable space was credited.

Verified all ten diagnostic policies on ClickHouse 25.12.5.44, including
the span log's different date field, metric merge settings and file rotation.
After flushing disposable logs, all ten tables had the intended DDL.
Temporary copies of query, metric and span log schemas were seeded with ten
dates each. Forced merges on those copies retained today and the previous
six dates, with zero older rows. Normal checks do not force merges or create
lazy tables. Application telemetry TTLs were not modified.

## Regression and cleanup

- The normal HP-15 Compose render matched the original across all 21
  services. HP-15 passive stack verification passed after cleanup.
- On macOS (Python 3.13) and OCI (Python 3.12), locked dependencies checked,
  67 bootstrap tests passed and 738 operator tests passed per host. The
  optional local `FOUNDRYCTL` comparison was skipped. The Linux operator
  shell suite also passed, including a repeat of 189 maintenance tests.
- Scoped preview and removal closed both stack projects, the image-holder
  project, test collector and temporary SQL verifiers. Removed the 17
  rehearsal-only images and 25 attributable build cache records. No shared
  prune. Deleted the private scratch tree and synthetic fixtures separately;
  no existing archives were touched.
- All original 56 containers matched, including start times, restarts,
  bindings and mount sets. The 315 image IDs and their tags/digests, 38
  volumes and 14 networks matched the preflight inventory. All five prior
  running services retained their states. No temporary environment remains.

## Not yet accepted

A future launch must verify actual private bindings from a tailnet client,
first admin accounts, managed SigNoz ingestion, Plane browser attachments,
and storage growth under normal use. Kuma restore, heartbeat reconciliation,
notifier fencing and rollback remain separate gates. Do not start a second
notifier or repoint clients on this evidence.
