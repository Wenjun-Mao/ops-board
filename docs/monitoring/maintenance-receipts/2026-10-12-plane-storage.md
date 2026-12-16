# Plane Silo Storage Rehearsal

## Outcome and Scope

**Isolated technical pass, October 12, 2026. Not deployed. Owner acceptance pending.**
The live stack and unrelated container identities, images, start times, running
states and restart counts remained unchanged. Accepted and refused copies remain
stopped and retained; owned browser tabs, loopback bridges and SSH forwards closed.
RabbitMQ qualification and live stages were still pending at this checkpoint.
The subsequently admitted target is 4.2.9, with 4.3.6 deferred; see the
[current Root receipt](2026-10-12-plane-root-baseline.md) for the five live stages.

The accepted source was the sealed v1.4.2-derived application family with
PostgreSQL 15.19, Valkey 7.2.14 and RabbitMQ 3.13.6. Only storage changed.
All four backend roles stayed on the same accepted derived image. Full imports
included every recorded volume, `.minio.sys` and anonymous mounts with exact file
contents/metadata; old/new storage never shared a volume concurrently.

## Artifact Identity

- Original: `quay.io/minio/minio@sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e`.
- Target: `pgsty/silo:RELEASE.2026-09-16T00-00-00Z`.
- Registry digest: `pgsty/silo@sha256:635197cb9f36d01bee221d34d1c7d7960f6a95c48b0b6c01d99cd13bdae51a46`.
- Linux/amd64 ID: `sha256:983b34aec255b1ef414506989ec0106b319aef815a4f6fbaddd57e4d2bf2494f`.
- OCI revision: `2a4d51406b7ed87af5fe6fe0f801f3290f96eb3c`.
- Accepted candidate checkpoint: `475ebb4b978e49cf5c478f85c0cbf59153fe682bd3d32afae8b35675b3b181c9`.
- Accepted post-recovery checkpoint: `6af5a94ef66d2b7fac2af163d1ca97348814f01549d2aaf209a76618dba50f32`.

Restricted evidence is on HP-15 under
`~/ops-board-maintenance/plane-autonomous-20261012/{storage-clean,storage-clean-cold}`.
These complete-family bundles are **not foundation format-1 backups**.
Earlier `storage`/`storage-cold` evidence remains retained as described below.

## Native Acceptance

- All seven predecessor objects retained exact bytes, SHA256, content headers,
  tags, versions and bucket configuration before writers. Database/schema and
  cache state were exact; no schema job was repeated. Configured empty region
  stayed unchanged; discovery alone used the SDK default, recorded separately.
- Genuine browser text had MIME `""`; signed/stored type was `text/plain`.
  Text and PNG names contained spaces/Unicode. New asset owners, hashes, sizes,
  types and real background object-metadata task effects matched exactly.
- New cover and avatar rendered and their persisted references matched. Plane
  v1.4.2's create-project flow stores a legacy static cover URL rather than the
  cover FK; both were read explicitly, not treated as interchangeable fields.
- Anonymous attachment POST returned 401, unsigned S3/proxy object GETs 403.
  Bad signature/type/key policies returned the exact 403 errors; oversized/empty
  content returned the exact 400 errors. No probe object was created. Existing
  static-image routing was preserved; no bucket policy or public port was added.
- Source/candidate IAM reads found zero custom users/groups. Original MinIO had
  five built-in policy names; Silo had eleven, including all five original names.
  Listings are names, not policy-body proof. Complete metadata files were copied.
  No configured bucket policy, multipart uploads, versioning, encryption,
  external identity provider or active external KMS was found in this deployment.
  Explicit private exports from both engines matched every active configuration
  declaration/value exactly; no active identity/encryption subsystem was declared.
  Image-default KMS filename presence was audited separately from an active key.
- Silo-only restart preserved all eleven candidate objects and bucket state,
  exact IAM listing fields by identity, and every other owned service's identity,
  start time and running state. Full cold recovery imported all eleven volumes
  exactly and proved native database/cache/storage/IAM state before writers.
- Retained session, worker/beat PID-1 behavior, actual task drain, fresh cache
  operations, new persisted work-item edit, new text upload and matching browser
  download passed after recovery. Final state has one user/workspace, two owned
  projects, three work items and twelve uploaded assets/objects.

## Retained Refusals and Limits

The initial image canary replaced its generated cover. Plane correctly marked
that disposable cover deleted; the cold scheduler guard refused pending cleanup.
Its object and unconsumed messages remain retained, not discarded or relabeled
as accepted. A fresh complete copy selected its cover before project creation and
passed without clearing flags or changing scheduler behavior.

Native IAM first refused URL-encoded credentials; the pinned parser uses their
encoded text literally. The helper now uses exact JSON values in tmpfs. A second
comparison refused server policy-map ordering; unique-name comparison preserves
all fields and both raw lists. One temporary independent Erlang image probe
tripped the outside-container fence; it exited/removed, exact outside readback
passed again, and subsequent native probes remain serial under the shared lock.

Original and later failed evidence is preserved. Unit tests and these single-node
flows do not prove distributed storage, unused optional features, long-term
reliability, fresh password login, live deployment or owner acceptance.
See [ADR 008](../../adr/008-maintained-plane-object-storage.md).
