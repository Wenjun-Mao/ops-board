# 021. Root Plane Recovery and Scoped Session Reuse

## Status

Accepted October 12, 2026 for the approved five-stage rollout. Native recovery,
live stage completion and final owner acceptance remain separately recorded.

## Context

The isolated Family contract deliberately forbids live ports, restart policies
and Root resources. Treating the live deployment as that Family would weaken
isolation. A restored copy also lacks an actual completed migrator container;
creating one or repeating an old migration would manufacture schema evidence.
Repeated manual logins delay recovery testing, but copied credentials must not
be invented or allowed to enter live.

## Decision

Use a separate read-only Root admission contract. Bind all thirteen actual role
IDs, immutable Linux/amd64 images, runtime/source configuration, mounts and
networks. Freeze per-role creation-file provenance separately from current
global inputs, since unrelated containers are not recreated during a scoped
promotion. Bind the actual migrator's original start/finish timestamps. Outside
container IDs, images, start times, running states and restart counts stay exact.
Running-role health is a readiness gate. A cleanly exited role is judged by its
typed exit state/no OOM, not Docker's retained last health probe during shutdown.

Keep foundation-format-1 cold backups unchanged. A separately sealed private
Root index binds their exact manifest, native Root contracts, original job,
eleven volumes, full database/roles/sequences fingerprints, application/object
inventory, cache measurements and existing-session identity. Stop ingress,
interactive roles and beat, drain the real worker without discarding, then hold
all writers before taking measurements. Beat's periodic-task timestamps/counts
must not be measured while it can still flush bookkeeping. A read-only-rootfs
backend client has no bind/data-volume mounts, only disposable `/tmp` and vendor
log-directory tmpfs; Django needs its normal log handler even for reads. The
client verifies PostgreSQL transaction read-only mode, and failures retain only
private diagnostics rather than printing secret-bearing argv chains. Infrastructure
native pre-writer checks reuse that same client through `RootHeldReadback`,
which has no stop/start/resume or backup authority. Its Root guard and held-
writer predicate must pass on every read; do not reconstruct a backup lifecycle
object or start an API writer merely to measure changed infrastructure.
Infrastructure stops after measurement. Backup-only cleanup resumes only the unchanged original
IDs, never the historical schema job. Explicit registry
entries bind both seals. Fresh recovery uses new resources, no published Docker
ports and the existing strict isolated Family contract. Re-tar every imported
volume and compare bytes and recorded metadata before startup. Corroborate all
database fingerprints and the index's explicit database version before writers;
reference the actual source job instead of running a copied migrator.

The owner specifically approved temporary reuse of the real live Plane session
from `http://hp-15:8082` only in this built-in browser for restored copies at
`http://localhost:18100` through `http://localhost:18112`. Before installation,
prove that the exact checkpoint contains that same session for the existing
active user, including configured backend, authentication hash and valid expiry.
No new user, key or session is created. Keep source cookie protections and leave
the live cookie untouched. Preserve the previous localhost Plane cookies and
restore them after testing. Private session values are not public evidence.

Only the captured single-origin `WEB_URL` and `CORS_ALLOWED_ORIGINS` fields may
change to the approved copy origin. Do not rewrite proxy headers, signatures,
policies or authentication. Reused-session access is not fresh password-login
acceptance; that remains in the owner's final verification.

Separate stopped-source and never-started recreation contracts from read-only
Root readiness. Require one active release stage, exact reviewed image IDs,
unchanged other role IDs/creation provenance, and preserved actual mounts and
secrets. Archive historical migrator evidence; do not give a new job invented
completion timestamps. Creation starts nothing. Bind source/dotenv hashes and
the sealed checkpoint's exact cold-generation container timestamps before an
exclusive creation attempt; an older backup cannot stand in for newer writes.
Use Compose's supported `up --no-start --no-deps` creation-only operation;
`create` does not accept `--no-deps`. Native admission still requires never-started
targets and exact untouched roles. An unsupported CLI refusal with unchanged
original IDs is retained and reviewed before a fresh corrected attempt.
New creation explicitly binds the measured current Compose version, exact
existing dotenv argument order and logical replacement marker. Historical
labels on untouched roles remain exact, not rewritten to the current client.
Creation comparison alone recognizes unset/empty DNS lists and unset/false
OOM-disable encodings as the same documented defaults. Raw observed contracts
remain intact; nonempty DNS changes, true OOM-disable and other host/security
changes still refuse admission.
The named initial infrastructure-start transition recognizes only the observed
unset/false OOM-disable encoding change between created and running states.
It keeps both raw captures and admits no other static contract change.
Source convergence independently checks native execution runtime against the
declaration, with `runc` as the only implicit runtime. A nondefault daemon
runtime must be explicitly declared; a consistently rebound evidence hash
cannot excuse a source/native mismatch. Version-only dotenv plans reject all
non-CR/LF line separators, so an embedded control character cannot turn part
of an unrelated value into a version assignment.
Initial-start admission uses the same effective retained-mount creation contract
as pre-start admission. A replacement without the old image's `VOLUME` metadata
must still name that exact retained volume; the general undeclared-mount guard
is not relaxed. Existing authored mount syntax is preserved rather than replaced
with generated default fields. Only a genuinely missing inherited mount is added
to the effective declaration. Native recreation refuses before mutation if the
authored target source does not represent that exact retained mount.
Native recreation and current source parity remain separate
gates, not consequences of this pure calculation.
Hash actual read-only runtime bind contents and permissions, directory inventory
and captured secret files as well as Compose/dotenv inputs. Recheck that reviewed
runtime authority before each writer starts; an unchanged mount path is not
proof of unchanged executable content. Suppress subprocess exception chains at
the public startup boundary, retaining diagnostics privately without argv.

For infrastructure stages, ordered startup of the admitted unchanged application
cohort verifies native inventory and API readiness before worker/beat, requires
PID1/control/drain and scheduler-safety checks, then opens ingress last. Native
queries may share cohort-checked PID1/control/drain helpers, but never isolated
Family lifecycle methods or its isolation contract. Startup repeats no schema
job, creates no containers and provides no automatic retry/rollback. A newly
created application cohort still needs its separate native migration/start gate.

`RootStartup.resume(..., pre_beat_validation=...)` accepts an optional reviewed
synchronous zero-argument validation callable, checked before any role starts.
It runs once after worker PID1/control readiness and drain, before the second
scheduler-safety check, beat and ingress. Normal return permits continuation;
the callable must raise on a failed check. Callback exceptions use the existing
private startup refusal path with no retry, rollback or beat/ingress start.
Omitting the hook preserves existing startup behavior. Broker upgrade callers
must use it to close full strict `broker_state.preserved` after normal control
exchange redeclaration; a pre-writer pending result is not final preservation.
This caller-owned gate avoids broker-specific startup coupling and validates
before producers reopen, rather than detecting drift only after ingress.

## Consequences and Guardrails

Each live generation needs a fresh checkpoint, index and outside snapshot. Old
receipts and failed copies remain historical evidence, not mutable approvals.
Do not relax the existing isolated Family fence, relabel a foundation backup as
an isolated checkpoint, substitute modern images for a legacy recovery, or
automatically rerun jobs. Tests cover seals, native source-job history, scope,
images, import metadata, explicit legacy version and every auth condition. Native
and browser recovery evidence must still pass before a live stage is promoted.
