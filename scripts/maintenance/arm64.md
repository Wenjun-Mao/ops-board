# Native ARM64 operations

**Ops Board maintainer/admin.** All four stacks are live on OCI. Since the
[Kuma transfer](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-cutover.md),
only OCI polls and sends alerts. HP-15 remains available for recovery with
all checks paused. Never resume its monitors or run bootstrap or Day-1
smoke there. See the [launch record](../../docs/monitoring/maintenance-receipts/2026-12-16-oci-launch.md)
and [native rehearsal](../../docs/monitoring/maintenance-receipts/2026-12-16-arm64-preflight.md).

## Check the running OCI services

SSH to the OCI VM as the checkout owner. Stop on any failure. These checks
do not start services, reconcile monitors, send messages or run migrations.

```bash
cd /mnt/projects/ops-board
./scripts/smoke-day1.sh
./scripts/kuma-alerts.sh preview
```

ARM smoke runs the native image, disk and binding checks and full root
readiness. Expect 18 running services and three completed jobs (histogram
initializer and two migrators, exit 0). Do not repeat initialization. Alert
preview should show only Spark, five retries, no resends and no changes.

From a tailnet device, open [Homepage](http://oci-arm:3002),
[Kuma](http://oci-arm:3001/dashboard), [SigNoz](http://oci-arm:8080)
and [Plane](http://oci-arm:8082/ops-board/). Use the original Kuma login.
Check fresh results in the dashboard. The [status page](http://oci-arm:3001/status/ops-board)
and Homepage widget show only the five platform monitors. Use
`http://oci-arm:4318` for OTLP/HTTP, even on the host. Take a
[verified backup](kuma-online.md) on OCI before editing monitors or alerts.

## Rehearse Kuma without live data

**Historical, before cutover only.** Do not use the live destination as an empty host.
From the operator's checkout root on
the Mac, use the SSH aliases that already reach each Docker host. See the
[December 18 results](../../docs/monitoring/maintenance-receipts/2026-12-18-kuma-rehearsal.md).
The OCI SSH alias may differ from its browser hostname. Replace `YOUR_OCI_SSH_ALIAS`
below. Use the normal checkout owner accounts, not root. Both hosts need
the reviewed native Kuma image locally, the existing maintenance state
directories and no concurrent Docker maintenance.

```bash
target=YOUR_OCI_SSH_ALIAS
uv run --locked --project stacks/uptime-kuma/bootstrap python -B scripts/maintenance/kuma_rehearsal.py --source hp-15 --target "$target"
```

Expect both native engine checks and unchanged inventories. This preview
stages only the worker code in private scratch and takes the maintenance
locks. It creates no Docker resources. For an authorized **synthetic** run:

```bash
uv run --locked --project stacks/uptime-kuma/bootstrap python -B scripts/maintenance/kuma_rehearsal.py --source hp-15 --target "$target" --run
```

The operator relays generated data over SSH. The tool has no live backup
input. It creates private, networkless Compose projects with fresh volumes,
one-second checks, a generated login and a loopback Telegram recorder. The
five platform routes are aliases for loopback, not probes of real services.
It pauses the source through restart, restores to ARM, exercises retries and
recovery, then repeats in reverse using a **new** snapshot of the ARM copy.
Restarting the original source instead would lose the intervening history.

Require exit zero, two loopback messages on each activated receiver, none
while paused, cleanup previews and both unchanged inventory reports.
On failure, stop and inspect the printed project and scratch location.
Follow [scoped cleanup](README.md#close-temporary-environments) if needed.
Do not remove unrelated resources to make the inventory comparison pass.
Repeat the [OCI checks](#check-the-running-oci-services) and verify HP-15
with `./scripts/verify-stack.sh --context root --stack ops-board` from its
checkout. This drill neither installs a live restore tool nor authorizes
copying credentials, switching notifiers or retiring HP-15. For the
production-path qualification using a larger synthetic history, see the
[guarded staging procedure](kuma-restore.md#safe-before-the-window).

## Prepare a separate checkout

Use the SSH account that owns the checkout and can run Docker on the target.
Keep the repository and Docker root on the **mounted data disk**, not `/`.
Use a new checkout (including the ARM changes) directly below an owner-controlled
directory. No symlinks, spaces, previous environment, secrets, volumes or
existing Ops Board project. Never copy the HP-15 environment here.

Tested on Ubuntu ARM64 with Python 3.12, PyYAML, local Docker Engine with
BuildKit, Compose supporting root includes and [`!override`](https://docs.docker.com/reference/compose-file/merge/),
Tailscale/MagicDNS, `ip`, `ss` and GNU `du`. The operator must be able to read
`tailscale status --json`; do not share its output. Leave the normal tracked
file modes intact for container reads. Do not export application, Compose,
platform or remote Docker settings.

From the **new checkout root**, not from HP-15:

```bash
chmod 700 .
python3 -c 'import yaml'
./scripts/init-local-config.sh --arm64 preview
```

Preview is read-only. Check the printed MagicDNS name, private sibling path
and disk budget. It checks for local ARM64, a live address on `tailscale0`,
port conflicts, and a fresh deployment. Stop on any conflict. Do not stop
another workload to clear a port. The default mount is `/mnt/projects`;
for a different dedicated mount pass `--mount /absolute/path` to each step.

When authorized to stage the host, run in order, stopping on any error:

```bash
./scripts/init-local-config.sh --arm64 pull
./scripts/init-local-config.sh --arm64 prepare
./scripts/init-local-config.sh --arm64 check
```

- **pull** fetches the [16 pinned upstream images](arm64-images.json) by
  index digest and checks native config IDs. It does not update floating tags.
- **prepare** builds and tests the [Plane patch](../../stacks/plane/maintenance/backend-patch/README.md)
  on that engine. It checks the ARM64 histogram archive and binary, generates
  fresh Plane and SigNoz service secrets, renders Homepage from tracked files
  without the demo, and writes `.env` last. It does not generate a Kuma
  password. Private build evidence, lock and backup parent belong in the
  sibling `<checkout>-arm64-state/`. Keep them out of Git.
- **check** is repeatable. It validates the build evidence, images, helper,
  configuration, bindings and storage estimate without starting a service.
  On failure inspect the specific input. Do not use `--force`, replace a
  build tag or discard state to get past a failed check. Never share raw
  Compose config, environment files, Docker inspect output or build logs.

**Stop here for preparation.** The test build was disposable; do not reuse
its ID. The sealed local ID in this checkout must match all four Plane
backend roles. Recheck it after any rebuild.

## Storage limits

Keep **20 GiB actually free** on the data disk. Fresh preparation reserves
another 16 GiB for projected work (minimum 36 GiB free, rechecked before each
pull). The online Kuma path also checks temporary space above the reserve.
For future upgrades account for coexisting images, restores, exports and
builder cache before starting. Never count reclaimable space as free.

`--arm64 check` fails above the **12 GiB planning target**. The estimate
includes installed images (the patched base is not counted twice), configured
volumes, project writable layers, checkout, sibling state including backups,
and a full log allowance. It is not a quota. Docker rounds volume sizes;
other image sharing, shared build cache and unrelated disk changes can make
the host delta differ. Check both the report and `df -h /mnt/projects`
after staging, first ingestion, backup and a representative week of traffic.

- All 21 services use [Docker log rotation](https://docs.docker.com/engine/logging/drivers/json-file/)
  at 10 MiB per file, three files. Homepage logs to stdout. ClickHouse file
  logs rotate at 10M with three retained. Plane also rotates its own files.
- On **new ARM stores only**, ten ClickHouse internal diagnostic logs have
  daily partitions and seven-day [merge-driven expiry](https://clickhouse.com/docs/guides/developer/ttl).
  This does not shorten application telemetry retention. Expiry is not an
  immediate delete or a size cap. Keep the [metric merge protections](../../docs/adr/013-bounded-clickhouse-diagnostic-merges.md).
  Do not apply these settings to existing HP-15 tables.
- If growth threatens either budget, stop new work. Identify the growing
  volumes, tables or files and review retention separately. Use only
  [owned, previewed cleanup](README.md#close-temporary-environments) for
  temporary environments. No global prune or archive deletion.

## Launch and cutover gates

Host publications use the node's Tailscale IPv4 only, except that Kuma
also uses `127.0.0.1:3001` for local tools.
Do not open public ports. The internal URLs are for containers, not browsers.

| Service | Tailnet client | Internal Kuma target |
| --- | --- | --- |
| Homepage | `http://oci-arm:3002` | `http://homepage:3000` |
| Kuma | `http://oci-arm:3001` | `http://uptime-kuma:3001` |
| SigNoz | `http://oci-arm:8080` | `http://signoz:8080/api/v1/health` |
| Collector | `http://oci-arm:13133/` | `http://otel-collector:13133/` |
| Plane | `http://oci-arm:8082` | `http://proxy:80` |

**First launch and transfer only (already completed on OCI).** These are acceptance checks, not routine
restart instructions. Do not repeat initialization on populated stores.

1. Use the generated `COMPOSE_FILE` from the checkout root. Never pass only
   `-f compose.yaml`, activate all profiles for startup, or use standalone
   stacks on this host. The default set is Homepage, backing services and
   histogram initialization. Verify init exit zero and database readiness.
   Run the two `manual-jobs` migrators once against **empty** stores. Keep
   their successful exits as evidence before selecting `initialized` services.
2. Start the SigNoz server before its collector. Have the owner complete
   [first-admin setup](../../docs/monitoring/first-run-accounts.md) at the
   new addresses (Plane: `/god-mode/`, workspace slug `ops-board`). Before
   the first SigNoz organization exists, collector HTTP health can be green
   with **no OTLP receivers**. Check managed registration, gRPC 4317 and
   HTTP 4318. From a different tailnet device check the actual URLs, send
   identified test telemetry to `http://oci-arm:4318` and query logs, metrics
   and traces. Test Plane text upload/download and worker processing.
3. Run `./scripts/verify-stack.sh --context root --stack NAME` separately
   for `homepage`, `plane` and `signoz`. Inspect actual bindings and confirm
   Grafana is still on 3000. Verify the private URLs after restarts.
4. Leave `restored-kuma` off until a **separately approved** restore and
   notifier switch. An external volume named `uptime-kuma-data` with project
   label `ops-board` and volume label `uptime-kuma-data` must already contain
   verified restored state. Never substitute an empty volume. The
   [logical verifier](kuma-online.md) does not perform this restore. Use
   the [OCI staging procedure](kuma-restore.md) only with approval. Fence
   the old notifier across restarts first. Preserve existing monitor IDs,
   history, project endpoints, status page and the sole Spark Telegram
   binding. Change only the five verified old platform URLs in place.
5. Only after that switch, run `./scripts/smoke-day1.sh` (passive on ARM).
   Check the restored login, recent results across polling intervals,
   status page/widget and alert preview separately. Do not bootstrap a
   replacement admin. Require a new verified backup on the destination.
