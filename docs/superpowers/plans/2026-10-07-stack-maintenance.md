# Full-Stack Maintenance on HP-15

## Status and Outcome

**Execution scope superseded October 12:** the owner stated there is no working
data to preserve and cancelled migrations/preservation rehearsals. Silo's live
technical gates had completed. RabbitMQ had started on 4.2.9; Plane was brought
back up, normal source converged and basic whole-stack readiness passed. No data
was deleted. The remaining flag-transition, broker recovery and full preservation
gates below are cancelled, not marked passed. See the
[development-refresh receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-development-refresh.md).
The original plan below is historical/reference material, not an active mandate
to continue those expensive gates. The owner subsequently chose Plane only;
that fresh reset completed, with the other stacks unchanged. See the
[reset receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-dev-reset.md).

Revised October 11, 2026, America/Toronto. Original research began October 7.
This is the single remaining-work plan, replacing repeated milestone handoffs.
**Approved for execution October 11.** The owner invoked Relay direct with "go"
after reviewing this plan and approving the narrow derived-image patch policy.
All five phases and their scoped live changes are covered; owner final verification
remains pending. Shared prerequisites and Phases 1-2 technically passed October 12.
Phase 3's admitted 4.2.9 candidate passed. On October 12 the owner agreed to
4.2.9 for this release; 4.3.6 is deferred under ADR 020 after its pinned-client
control-queue refusal. Phase 4's live PostgreSQL, Valkey and application stages
passed technical acceptance and normal-source convergence. This paragraph
describes the pre-cancellation plan; current state is in the superseding note.

Finish the five remaining phases, deploy the technically verified Plane stack,
and leave the owner one final verification handoff. Technical gates stay mandatory;
routine successful milestones no longer need an owner response. A completed
implementation is not the owner's final product acceptance.

The intended result preserves accounts, workspace/project/work-item identities,
uploads, queues/jobs, monitor definitions/history and retained telemetry. Existing
host URLs, ports, credentials, private access and optional SDK onboarding remain.

## Completed Work and Evidence

- Kuma 2.5.5 and Homepage 2.4.0 are accepted. The original nine Kuma monitors
  were preserved; refresh the actual inventory rather than assuming it stays nine.
- SigNoz's four live stops through 0.145.0, collector/migrator 0.144.12,
  ClickHouse 25.12.5.44 and reviewed ZooKeeper 3.7.1 are accepted.
  [Live receipt](../../monitoring/maintenance-receipts/2026-10-10-signoz-live.md)
  records preservation, current-stage recovery and source/env convergence.
- Isolated PostgreSQL 15.19 passed catalog repair, native preservation, restart,
  real v1.3.1 application/PNG/task checks and matched eleven-volume recovery.
  See the [database receipt](../../monitoring/maintenance-receipts/2026-10-11-plane-postgresql.md)
  and [application receipt](../../monitoring/maintenance-receipts/2026-10-11-plane-postgresql-application.md).
- Isolated Valkey 7.2.14 passed genuine RDB preservation, cache-only restart,
  database-backed sessions, two-client collaboration and full-family recovery.
  See the [cache receipt](../../monitoring/maintenance-receipts/2026-10-11-plane-valkey.md).
  Plane v1.3.1 deliberately clears cache at API startup; RDB equality is checked
  before app writers, then fresh cache operations and sessions separately.
- Copied Silo storage and RabbitMQ 3.13.6 -> 4.2.9 -> 4.3.6 transport feasibility
  passed, not complete target-Plane integration or live adoption.
  [Earlier execution receipts](../../monitoring/maintenance-receipts/2026-10-07.md)
  preserve original observations, failed checks and historical approvals.
- Plane's current recorded live baseline remains v1.3.1, PostgreSQL 15.7,
  Valkey 7.2.11, RabbitMQ 3.13.6 and original pinned MinIO. No rehearsal is silently
  promoted to live acceptance. Refresh actual live state before mutation.

The empty-browser-MIME text attachment failure was reproduced and corrected by
the approved narrow derived build; its October 12 isolated runtime gates passed.
See the [application receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-application.md).
Live adoption and owner acceptance remain pending. Upstream
[issue 8847](https://github.com/makeplane/plane/issues/8847) remains open at review.
Its suggested fallback is a report, not an approved security/design contract.
Retained networks exhausted HP-15 automatic subnet pools. Shared explicit
recovery-network admission is now implemented, tested and natively used under
[ADR 015](../../adr/015-recovery-network-admission.md); retained networks stay intact.

## Execution Authority

After this revision is approved, execution is serial in the retained Mac checkout
and `hp-15:~/projects/ops-board`, root Docker project `ops-board`. No new task,
worktree, recurring automation or parallel writer is required.

Covered without renewed milestone approval:

- Scoped source/docs/tests and durable root-cause fixes in this repository;
  exact official image pulls, inspection and frozen stage manifests.
- SSH operation, restricted evidence/checkpoints outside the checkout, fresh
  owned recovery volumes/networks, loopback relays and SSH forwards.
- All five phases below, including the five separately checkpointed **live Plane
  changes**, brief Plane maintenance outages, explicit schema jobs and the
  rehearsed stable RabbitMQ feature-flag transitions.
- Selective existing ignored-env version/hostname changes, preserving every other
  byte/value where practical, and source/default promotion after technical pass.
- Clearly named, bounded acceptance fixtures through normal authorized application
  access, safe job/collaboration tests and telemetry canaries. No imported
  rehearsal account, API key, pricing rule or custom mapping enters live.
- Planned lossless recovery when proved safe. Failures do not authorize data loss,
  old binaries on migrated volumes or generic resume of held writers.

Still excluded: commit/push; deleting retained checkpoints/volumes/images/networks;
account creation or credential rotation/permission expansion; new public ports,
public buckets, weakened validation/isolation, cloud/paid services, alternate
storage engines, host OS/Docker upgrades, unrelated workloads and HA redesign.
No `down -v`, prune, factory reset, env regeneration or manual-monitor adoption.

**Approved choice: maintained Plane patch.** On October 11 the owner selected
"Allow a narrowly scoped, tested patch." If official artifacts do not resolve
the upload contract, Phase 1 may use a version-pinned derived image with regression
tests and documented maintenance. This does not authorize a broad fork, security
bypass or silent waiver. The subsequent "go" approved the complete execution plan.

Owner verification moves to the end; it is not replaced by technical acceptance.
Normal status updates continue without questions at successful checkpoints.
Native-required credential entry, legal/security consent or missing access can
still require a human. Use existing authorized sessions/access; do not extract
browser credentials, manufacture sessions or create substitute accounts.

## Frozen Targets and Source Authority

`stacks/plane/maintenance/release.json` and its prepared layers are the starting
authority. Recheck official requirements and actual linux/amd64 image availability,
freeze immutable IDs/digests and asset hashes privately, then keep the chosen
versions fixed. A materially different version/path requires plan revision.

| Live Change | Target | Owning Layer |
| --- | --- | --- |
| PostgreSQL | 15.19-alpine | `stage3-db.yaml` |
| Valkey | 7.2.14-alpine | `stage3-cache.yaml` |
| All nine Plane app/job roles | upstream v1.4.2 | `stage4-app.yaml` |
| Original MinIO replacement | Silo RELEASE.2026-09-16T00-00-00Z | `stage5-storage.yaml` |
| RabbitMQ bridge | 4.2.9-management-alpine | `stage6-rabbit.yaml` |
| RabbitMQ deferred | 4.3.6-management-alpine | not an admitted target; ADR 020 |

If a derived image is needed, all four backend roles use the **same**
frozen v1.4.2-derived image; other app roles remain the matching official v1.4.2.
Record base digest, patch provenance and resulting digest explicitly; never label
a derived image as an unchanged official release or patch only one backend role.

Baseline source defaults and ignored live env remain unchanged until their
respective live stage passes. The prepared manifest is not deployment evidence.
Keep all already applied layers in subsequent resolves/checkpoints; no stage-only
Compose file, implicit pull, blanket `up`, orphan removal or automatic migrator.

## Shared Prerequisites and Maintenance Contract

Relevant entrypoints: `scripts/{status,backup-stack,restore-stack,verify-stack}.sh`,
`scripts/maintenance/{cli,deployment,backup,restore,overlays,credentials,broker}.py`,
and `stacks/plane/maintenance/README.md`. Generic `update-stack.sh` deliberately
does not install stage images or resume held writers; do not weaken it.

1. Refresh deployment/project/checkout labels, current images/commands, all mounts,
   credential/provider fingerprints, broker hostname/node/cookie, queues/vhosts,
   database catalog/data, object/IAM/key inventory and outside container state.
   Capture current source revision plus dirty-source/layer hashes; a commit ID
   alone does not identify the uncommitted executable/configuration bytes.
2. Validate tools, image availability, disk/RAM and space for remaining retained
   images, coherent checkpoints and fresh full-family copies. Do not assume the
   earlier capacity check covers the complete remaining sequence.
3. Promote the proven private recovery-network approach into cohesive shared
   preflight/IPAM support, before volume import. Read structured Docker ranges
   and host routes; refuse overlap, reuse, unsafe ranges or isolation weakening.
   Make explicit allocation auditable and preserve internal/isolated gateway modes.
   Test pool exhaustion, conflicting routes/ranges, dry-run and no-partial-mutation
   refusals. Record the durable contract in the next available three-digit ADR.
4. Keep one mutable active recovery family at a time within measured capacity;
   candidates/checkpoints are retained stopped. Inspect safe scheduler/webhook/mail
   conditions before jobs; isolation does not make failed outbound jobs accepted.
5. Use the shared maintenance lock and exact service selection. Before each
   live change, quiesce ingress/API/live/beat producers; let safe work drain, inspect
   Celery active/reserved/scheduled and every actual Rabbit vhost, then stop workers
   and infrastructure cleanly. Require exit zero/no OOM for Plane's long-lived roles.
6. Capture the **held-stopped** complete family, actual images/config/env/secrets,
   broker identity and all persistent mounts, including anonymous mounts. Foundation
   backup must record no resumed writers. An ordinary running backup resumes its
   own paused IDs and is not this final held-writer checkpoint.
7. Restore matched bytes into fresh owned isolation, verify contents/metadata
   before startup, then native state and normal application behavior. Do not
   pretend private family bundles are foundation-format-1 archives.
8. After schema/format/flag changes, keep ingress/producers held until immediate
   technical gates pass. Any writes invalidate the previous no-loss checkpoint.
   Capture a new coherent stage checkpoint before advancing the next live change.

Durable contracts are [ADR 007](../../adr/007-scoped-maintenance-and-recovery.md),
[009](../../adr/009-plane-prepared-release-layers.md),
[010](../../adr/010-plane-celery-process-and-cold-broker-evidence.md) and
[014](../../adr/014-native-maintenance-measurements.md).
Preserve strict identity/credential guards and typed native measurements.
Implement reusable Plane-specific execution/acceptance helpers beside
`stacks/plane/maintenance/`; keep generic recovery logic in the shared modules.
Private evidence belongs outside Git; reusable source/tests/docs do not stay only
in ignored `temp/`. Keep modules cohesive and preferably below 400 lines.

## Five Remaining Phases

### 1. Plane Application and Migration Rehearsal

Dependencies: shared prerequisites and accepted DB/cache candidate receipts.
Files: `stage4-app.yaml`, `release.json`, focused Plane acceptance/fixture helpers,
`scripts/tests/test_plane_{release,lifecycle}.py`, and maintenance docs/ADRs.

- [x] Validate official assets against recorded hashes, all nine image identities,
  required existing secrets and minimal repository adaptation. Do not redo
  already-proved source preparation or activate official default passwords.
- [x] Create a fresh full-family copy from the sealed DB/cache candidate with
  original storage/broker. Freeze a matched predecessor checkpoint before changing
  app images. Start infrastructure only; explicitly run the target one-shot migrator
  with bounded wait and require actual exit zero/log success before app writers.
- [x] Prove retained account/session/workspace and business records, comparing
  documented schema transformations rather than requiring byte equality across
  intentional migrations. Verify create/edit/reopen, safe worker/beat PID-1 lifecycle,
  actual Celery activity, two-client updates and old/new attachment downloads.
- [x] Diagnose text upload at the browser/request/API boundary before S3 signing,
  comparing the retained native failure with exact target code and upstream fixes.
  A version change, renamed fixture or manufactured MIME request is not a fix.
- [x] If official artifacts do not fix the issue, use the approved narrow shared upload
  contract correction in a reproducible version-pinned build, not runtime monkey
  patching or a lone API bind. Preserve authentication, size and MIME allowlists;
  no blanket binary fallback, explicit-disallowed-type override or arbitrary
  extension acceptance. Inspect exact request/response and stored content headers.
  Test normal empty-MIME text upload, existing PNG flow and negative/unauthorized/
  unsupported cases. Freeze all backend roles to identical patched bytes and
  record rationale, security boundaries, rebuild/upgrade/removal instructions
  in a tested decision record. Do not adopt an issue's suggested code unreviewed.
- [x] Verify Unicode/space filenames, content hashes, old covers/avatars/attachments,
  ordering and actual session storage/cache-startup behavior on v1.4.2.
- [x] Require the candidate's own full stop/restart, new held-writer eleven-volume
  checkpoint, fresh cold recovery and post-recovery access plus new persisted edits.
  Retain failed attempts and stop owned relays/copies after evidence capture.

Exit: migrator zero; native preservation, real upload contract, jobs/collaboration,
restart and **this candidate's** full-family recovery all pass. No waived text
upload, hidden security bypass or fresh-login claim based only on retained sessions.
If this gate blocks, continue independent copied-state work where valid, not live
app promotion or a claim that Phase 1 is complete.

### 2. Plane Storage Integration and Adoption Readiness

Dependencies: Phase 1 candidate for target-Plane integration; safe standalone
copied-storage audits can proceed if Phase 1 is blocked.
Files: `stage5-storage.yaml`, storage probes/acceptance tests, `release.json`,
Plane storage docs and reserved ADR 008, accepted only after proof.

- [x] Refresh actual MinIO object/database references, buckets, bytes, content
  metadata, IAM/policies, multipart state and external encryption keys. Freeze
  original and target identities; assess September Silo's security/TLS/IAM and
  rollback/data-format requirements against the actual configured features.
- [x] Use a new complete cold storage/family copy including `.minio.sys` and
  anonymous mounts. Never attach old/new engines to the same volume concurrently.
  Preserve endpoint/bucket/credentials; no public bucket or new console exposure.
- [x] Verify every existing object's bytes/hash/metadata and references, including
  nonempty retained fixtures. ETags are not universal content hashes.
- [x] Exercise target Plane's real proxy presigned POST/GET, old/new attachments,
  text and PNG files, spaces/Unicode, avatars/covers, denied anonymous access and
  copy/multipart where used. Delete only explicitly disposable owned fixtures,
  subject to native confirmation; leave them retained if deletion needs a human.
- [x] Prove target engine restart, full-family cold recovery and fresh restored-copy
  upload/download. Write ADR 008's tested selection/limitations and scoped receipt.
  [October 12 receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-storage.md)
  records the technical pass and retained cover-fixture refusal. Live adoption is pending.

Exit: copied-state preservation, real target-Plane flows, access controls and
candidate recovery pass. Standalone S3 feasibility is insufficient. Failure
does not authorize building MinIO from source or switching to Garage/SeaweedFS.

### 3. RabbitMQ Integrated Upgrade Rehearsal

Dependencies: Phase 1 for full v1.4.2/Celery acceptance; Phase 2 for the final
combined candidate. Independent copied-broker audits may precede those gates.
Files: `stage6-rabbit.yaml`, broker/task assertions, `release.json`, operator docs.

October 12: the 4.2.9 integrated bridge passed exact nonempty message preservation,
real Plane task effects, stable flags, own restart and full-family cold recovery.
The [bridge receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-rabbitmq.md)
records its exact frozen checkpoints and limits. The separate 4.3.6 integration
gate refused real Celery control readiness: the pinned client declares transient
non-exclusive queues which 4.3 denies by default. Exact pre-writer preservation
and persistent-message consumption passed, but do not close this application
gate. The failed copy and one unconsumed application message are stopped/retained.
No deprecated feature was permitted. The owner subsequently chose 4.2.9 as this
release's final target under [ADR 020](../../adr/020-plane-rabbitmq-42-release-target.md).
Its complete qualified tuple is admitted for Phase 4; 4.3 evidence remains a
retained refusal, not a passing hop. No live stage has started.

- [x] Revalidate official 3.13 -> 4.2 -> 4.3 requirements, exact image/Erlang pairs,
  stable flags and Khepri exceptions. Retain actual node/hostname/cookie and complete
  vhost/user/permission/binding/queue/message inventory, not only definitions.
- [x] Use the fully proved app/DB/cache/storage family and rehearse 4.2.9.
  The attempted 4.3.6 stop is deferred under ADR 020. Add a 3.13 patch only if
  required and separately frozen/rehearsed; no unsupported direct jump.
- [x] Hold producers/scheduling, drain without discarding jobs, checkpoint complete
  broker state and flags before each stop. Require supported runtime, healthy
  diagnostics, no alarms and exact identities/credentials with documented
  vendor representation changes only; don't broadly tolerate topology changes.
- [x] At the admitted hop prove real Plane/Celery publication, consumption, acknowledgment,
  observable native side effect and graceful worker/beat restart. Verify safe
  restored messages plus resulting full-family cold recovery; retain prior images.
- [x] Check the admitted combined candidate's application/storage/job flows again.
  Freeze the complete tested configuration/image tuple for Phase 4.

Exit: the admitted 4.2.9 hop and combined candidate recovery pass. The 4.3.6
deferral is not a waived application gate. Transport-only feasibility cannot
replace real task acceptance or allow experimental/deprecated compatibility flags.

### 4. Five Separately Checkpointed Live Plane Changes

Dependencies: all three candidate phases pass, exact tested tuple frozen and this
plan's live execution authority approved. No further successful-stage owner gate.
Files: stage layers, execution helpers, existing ignored HP-15 version keys,
`stacks/plane/{compose.yaml,plane.env.example}`, `.env.example`, generator/tests.

Source preparation now supports explicit frozen per-actor application cohorts
under [ADR 019](../../adr/019-stage-specific-recovery-app-cohorts.md). This avoids
substituting the modern app in future legacy baseline/PG/cache recovery. It is
not Root adapter completion, native recovery proof or a live-stage pass.

The fresh coherent legacy Root baseline now passed all eleven-volume imports,
all native pre-writer fingerprints, approved existing-session access, PNG/task
checks and two-client persisted collaboration. Copied PostgreSQL 15.19 catalog
qualification also passed the narrow unused-ICU correction and restart under
ADR 022. See the [scoped Root receipt](../../monitoring/maintenance-receipts/2026-10-12-plane-root-baseline.md).
The [live PostgreSQL 15.19 stage](../../monitoring/maintenance-receipts/2026-10-12-plane-live-postgresql.md)
now passed native preservation/catalog, real browser/task/collaboration, own
restart and fresh current-stage eleven-volume recovery. Source convergence
selects 15.19 without redundant recreation. The [live Valkey 7.2.14 stage](../../monitoring/maintenance-receipts/2026-10-12-plane-live-valkey.md)
also passed preservation, cache/session/pub-sub, real browser/task flows, own
restart and current-stage full recovery. Three live version stages remain.

1. **Technically passed:** PostgreSQL 15.19 only: take a fresh live-derived matched baseline recovery,
   re-audit the **live** catalog/collation dependencies and any required repairs.
   Earlier unused-ICU proof is not a waiver for changed live data/catalogs.
2. **Technically passed:** Valkey 7.2.14 only: new coherent checkpoint, compare RDB/config/ACL/expiry
   before writers, then normal startup, sessions/cache/pub-sub/collaboration.
   The old app's recorded text refusal stays a known baseline limitation, not a
   regression or complete application pass, until the proved app fix in stop 3.
3. All v1.4.2 app roles together: new checkpoint, explicit successful migrator,
   then ordered app/worker startup; beat only after safe task consumption passes.
   Use exactly the approved derived backend if Phase 1 required it.
4. Silo only: new checkpoint, actual storage/IAM/object comparisons and real
   Plane upload/download/denial checks before declaring storage adopted.
5. RabbitMQ 4.2.9 only: preserve live node/cookie; rehearse any newly required
   prerequisite against refreshed state, then stable flags, real task and recovery.

RabbitMQ 4.3.6 is explicitly deferred under ADR 020. A future upgrade needs a new
client compatibility decision and fresh rehearsal; it is not part of this rollout.

For **every** live stop: compare with refreshed actual inventory, preserve all
outside containers' identities/images/start times/running states, perform relevant
normal browser/native flows, own restart and current-stage coherent checkpoint
with fresh matched recovery. Scope intended Plane restarts explicitly; Kuma,
Homepage, SigNoz and other workloads must not restart incidentally.

Immediate readiness/preservation checks precede opening ingress; acceptance
writes and normal production writes then make older recovery potentially lossy.
A successful stage may proceed without asking the owner again. Keep outage
windows and unexpected down checks visible; do not disable monitoring to hide them.

After a stage passes, selectively converge source/example/default version pins
and existing live env so baseline Compose resolves the **actual accepted** images,
commands and preserved node without temporary layers. Compare all unrelated
config/secret values; render and verify without a redundant recreation. Update
manifest/schema tests deliberately; its current prepared baseline is not forever.
Record the exact deployed source/layer hashes and update guards against stale
provider-removing overlays, credentials, mixed app versions and accidental reverts.
Clarify ADR 009's promotion authority under this approved mandate, keeping owner
acceptance distinct. Keep deployed stage state identifiable if later work blocks.

Exit: all five live stages technically pass, no unexplained loss or outside restart,
source/env/runtime converge, own recovery evidence retained and no live test copy
left writing. Owner acceptance is still pending until final review.

### 5. Full-Stack Acceptance and Owner Handoff

Dependencies: live rollout; if any gate blocks, report partial scope instead of
marking the whole stack complete.
Files: maintenance receipts/ADRs, root and stack READMEs, `scripts/README.md`,
affected monitoring/onboarding guides and this plan's progress markers.

- [ ] Run passive `./scripts/verify-stack.sh --stack ops-board --context root`.
  Check Homepage tiles/links/widgets and tailnet/browser access, Kuma collector
  reachability, and all actual service/job states. Do not run bootstrap/onboarding
  scripts implicitly or create/replace monitors.
- [ ] Compare refreshed monitor IDs/definitions/ownership/status-page membership
  and histories; explain new checks/retention and maintenance windows. Compare
  Plane's actual account/workspace/object/job inventories and retained telemetry.
- [ ] Run bounded fresh OTLP trace/log/metric canaries with a distinct test service;
  verify native readback and processor configuration without adding production
  pricing/mappings. Run one safe synthetic scheduled-job cycle, not an indefinite
  wait for a colleague's real cron schedule.
- [ ] Observe two full affected stack-monitor intervals plus restart/log/RAM/CPU
  evidence, with a 30-minute observation budget. Report unobserved longer intervals
  and any down external workload honestly; do not alter unrelated services or
  call a short observation proof of no long-term memory leaks.
- [ ] Update only affected manuals/onboarding/version/recovery instructions;
  recapture changed UI screenshots, not every historical screenshot. Keep secrets
  and native dumps private. Reconcile completed plan checkboxes with receipts.
- [ ] Stop and retain owned rehearsal families; close only owned relays/forwards/
  tabs and verify no external side effects or unaccepted writers remain. Preserve
  old images and complete checkpoints; no automatic cleanup/prune.
- [ ] Deliver one concise final report: installed image/version matrix, passing
  checks with evidence paths, outage windows, unresolved limitations/blocked stages,
  recovery points, source/env parity and exact manual final-verification steps.
  Keep source changes reviewable/uncommitted unless commit/push is separately asked.

Owner final check: normal existing-account login, retained Plane workspace/item
and attachment, new text/PNG upload/download, collaboration and safe job behavior;
Kuma's actual monitors and Homepage navigation; SigNoz retained/fresh signals.
Record automated technical completion separately from `owner_acceptance_pending`.
Do not keep the owner waiting on fabricated success or a silently deferred component.

## Failure, Recovery and Continuation Rules

- Diagnose the originating layer before changes. Retain failed observations;
  correct adapter contracts with regression tests, not exclusions or tolerance.
- Bounded safe retries/forward repairs within the approved contract need no new
  approval after their isolated regression/recovery checks pass. Never retry a
  failed migrator blindly or restart a successful one-shot to satisfy a probe.
- If a pre-mutation check/backup fails, restore only the exact IDs paused by that
  invocation and prove readiness. Pre-held writers remain held.
- After mutation, hold affected writers on failure, preserve target-written state,
  and try a scoped proved repair. Never automatically restore an older checkpoint
  once that can discard writes, credentials, objects or messages.
- Stop affected/dependent work for unproved preservation/recovery, missing authority,
  unavoidable loss, capacity exhaustion without safe allocation, required native
  consent, or materially changed release/security requirements. Continue genuinely
  independent approved work where resource/isolation constraints permit.
- If a whole host reboot occurs, refresh boot and outside state; resume only the
  exact owned test cohort after identity/isolation checks. Rehearsal `restart: no`
  remains; a host shutdown is not a clean coordinated checkpoint.
- Keep a restricted stage journal of source/config hashes, predecessor/candidate,
  timestamps, checks, failures, checkpoint paths and next runnable action. States:
  pending, running, blocked, technical-pass, deployed and owner-accepted. A context
  transition can resume from proved state without repeating owner approvals.
  Do not create a scheduler/new task or promise execution after this session stops.

## Verification and Primary References

Start with focused changed-module tests; then relevant complete maintenance and
Plane suites, actual Compose renders and Linux operator checks. Use existing
Python/Bash/uv tooling; no new production dependency without need.

```bash
python3 -m unittest discover -s scripts/tests -p 'test_maintenance*.py' -v
python3 -m unittest discover -s scripts/tests -p 'test_plane*.py' -v
bash scripts/tests/test-linux-operator-scripts.sh
git diff --check
```

Mocks/source renders do not close runtime gates. Validate changed docs' relative
links/anchors, actual stage commands and cumulative layers. Every live/recovery
check uses native observations plus normal application behavior, not HTTP 200,
container-running state, whole-count equality or image-tag reversal alone.

- [Plane v1.4.2 release](https://github.com/makeplane/plane/releases/tag/v1.4.2)
- [Plane official Compose asset](https://github.com/makeplane/plane/releases/download/v1.4.2/docker-compose.yml)
- [Plane storage configuration](https://developers.plane.so/self-hosting/govern/database-and-storage)
- [Silo September release](https://github.com/pgsty/silo/releases/tag/RELEASE.2026-09-16T00-00-00Z)
- [Silo migration and compatibility](https://silo.pgsty.com/compatibility/migration/)
- [RabbitMQ supported upgrade paths](https://www.rabbitmq.com/docs/upgrade)
- [RabbitMQ release/support information](https://www.rabbitmq.com/release-information)
- [PostgreSQL patch policy](https://www.postgresql.org/support/versioning/)
- [Valkey 7.2.14](https://github.com/valkey-io/valkey/releases/tag/7.2.14)
