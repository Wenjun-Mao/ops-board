# 023. Created Plane Application First Starts

## Status

Accepted for the approved, serial Plane application maintenance workflow.
Source and focused tests pass; native execution and owner acceptance are separate
gates. This decision does not certify a live application upgrade.

## Context

`RootFamily` admits the actual completed schema job and bound native containers.
`RootStartup` resumes an unchanged, cleanly stopped application cohort. Neither
contract describes nine newly created, never-started application/job containers.
Weakening them would hide job history or admit writers before migration proof.

A native, isolated first-start probe using all nine exact target images exposed
Engine initialization that pure fixtures had omitted: container file/log paths,
the default AppArmor profile, network IDs, DNS names, and OOM-default serialization.
Health probes use offset-aware RFC3339 timestamps, unlike the UTC container/job
timestamps. A real short schema job may finish before its Running state is read.

## Decision

- Use `RootAppPhase` and `RootAppDriver` for the distinct Created application
  cohort, not an invented `RootFamily` capture or a disguised recovery runner.
- Bind the actual completed creation attempt, exact thirteen-role frames, both
  checkpoint seals, source/dotenv/runtime hashes, immutable images, outside
  inventory, and the caller-held maintenance lock. Persist an exclusive durable
  intent before each one-time start; do not retry or resume automatically.
- Validate the creation dependency label as the exact resolved graph restricted
  to the explicitly selected `--no-deps` services, not the predecessor's string
  order. Compose serializes an unordered map after service selection; conditions
  and restart flags remain exact, with malformed/duplicate/extra edges refused.
  [Pinned CLI selection](https://github.com/docker/compose/blob/v5.6.0/cmd/compose/up.go)
  and [label serialization](https://github.com/docker/compose/blob/v5.6.0/pkg/compose/create.go)
  establish this protocol. Preserve the actual label after admission.
- Start existing infrastructure in order. Independently verify native database,
  cache, source checkpoint and old-model application/session state before the
  new schema job. Old models are used only before that real job; new models only
  after its completion, in mount-free clients with read-only PostgreSQL defaults
  set before Django initializes and checked before queries.
- Require the actual new job's clean exit zero, no OOM/retries, real start/finish
  timestamps, and native prior-row/role/sequence/migration-ledger preservation
  before any application writers. The named genuine Created-to-Exited admission
  binds that job's exclusive start intent and post-readiness history; it never
  manufactures a Running frame or bypasses preservation admission.
- Allow only selected Created-app first-start defaults validated against frozen
  actual Engine and source-owned network inspections. Generated paths must bind
  the actual container ID and daemon data root; DNS/network identity must match
  the owned container and network. Retain each initialized raw value thereafter.
  Existing infrastructure, other unstarted roles, unknown/static fields and
  subsequent observations remain strict. AppArmor default/json-file logging is
  the currently qualified default combination; others fail closed.
  Network endpoint membership and typed IP-usage counters are dynamic, not
  configuration. Validate nonnegative integral usage and subnet-size
  reconciliation; retain raw captures and bind all identity/definition/unknown
  fields rather than freezing counts across a stop/start.
- Compare health-log instants with explicit offsets and nanosecond precision,
  retaining raw timestamps. Container/job UTC history remains unchanged.
- Treat Docker `ExecIDs` as transient execution observations: require null or a
  duplicate-free list of native 64-hex execution IDs and retain raw frames.
  Health checks and reviewed readbacks can change that list without changing
  container configuration. All unrecognized and configuration fields remain
  exact; execution IDs do not authorize additional container starts.
- Admit interactive roles, native API/inventory/hazard checks, worker PID-1 and
  control/drain checks, then beat checks. Start ingress last. Only the complete
  actual cohort exposes a new Root capture with genuine job history.

## Consequences

Intermediate private snapshots are interruption evidence, not resume authority.
Failures hold the operation for review; no rollback, schema rerun, credential
creation, generalized drift tolerance, or automatic cleanup follows.
After an independently diagnosed pure postcreate refusal, the named explicit
readmission may bind the original private one-attempt intent and exact cold
checkpoint to the same nine genuine never-started replacements and unchanged
four infrastructure identities/history. It rechecks source/runtime/outside/seals,
records reviewed evidence exclusively, and performs no repeat creation or starts.
It does not admit started/partial cohorts or resume a driver snapshot.

The separate completed-job hold review replays the entire actual private phase
history and exclusive start intents, rechecks the current native thirteen-role
cohort and every source/runtime/seal/outside binding, and admits only a genuinely
completed migrator with eight never-started writers. It starts nothing and still
requires fresh new-model and preservation checks. An opaque snapshot alone,
missing/drifting history, started writer or failed job never grants permission.
The named interactive hold review separately admits an exact `admin-running`
history with five already-started interactive roles, a genuinely completed job,
and worker, scheduler and ingress still never started. It requires the original
creation receipt, every actual phase frame and one-time start intent, prior
preservation/new-model receipts, and fresh native current-state/source/seal/outside
checks. Review starts nothing; fresh interactive readiness is still required
before worker admission. It does not generalize to arbitrary partial cohorts.
Migration ledger sequence allocation must match the preserved prior rows and
exact new appended migration IDs; every other sequence remains exact. Native
ledger cursor/`is_called` and typed nonnegative WAL reservation state are checked.

The disposable native serialization probe qualifies specific Engine fields, not
Root execution or application behavior. Live upload/task/collaboration checks,
own restart, matched eleven-volume cold recovery, source convergence and final
owner verification remain mandatory. Restored session reuse remains scoped by
[ADR 021](021-root-plane-recovery-and-session-reuse.md), not fresh-login proof.

Regression tests cover phase order, real fast completion, malformed/drifting
history, selected-only initialization, post-start immutability, default-context
drift, health timezones, sanitized failures, and held-reader/lifecycle boundaries.
