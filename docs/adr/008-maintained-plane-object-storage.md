# 008. Maintained Local Plane Object Storage

## Status

Accepted October 12, 2026 for Silo selection and technically accepted live
adoption, including matched eleven-volume recovery. Owner acceptance remains
pending. See the [live receipt](../monitoring/maintenance-receipts/2026-10-12-plane-live-storage.md).

## Context

Plane's original MinIO deployment needs a maintained storage path without losing
uploads or changing its S3 provider contract. A standalone S3 smoke test is not
enough: Plane signs requests, stores asset references and uses background tasks.
The approved maintenance plan permits evaluating the maintained local fork, not
building archived MinIO from source or silently selecting another engine.

## Decision

Use the frozen linux/amd64 Silo `RELEASE.2026-09-16T00-00-00Z` artifact only after
the complete-family preservation, actual Plane flows and recovery gates pass.
Keep existing endpoint, bucket, credentials, mounts and unpublished console.
Retain its image entrypoint and explicit `server /export --console-address :9090`
command. Never run original and replacement engines against the same data volume.

Copy all storage bytes, including `.minio.sys` and the anonymous image volume,
with recorded file metadata. Compare complete bucket settings, every object's
bytes/SHA256/head/tags, versions, deletion markers and multipart state. Preserve
database references and prove actual authenticated proxy uploads/downloads and
background metadata effects. Unsigned object access and unauthorized attachment
writes must remain denied; Plane's existing static-image route is not a public
bucket and must not be misrepresented as attachment authorization.

Inspect IAM privately using the frozen bundled `mcli`. Its `MC_HOST` parser does
not URL-unescape keys, so exact existing credentials use documented v10 JSON
configuration piped into an ephemeral helper's tmpfs. No credential argv, ambient
aliases, actor data mounts or persistent helper config. Keep raw listings; compare
user/policy records by unique identity without dropping fields. Policy list order
is not stable; names-only listings do not prove policy bodies or IAM history.
An explicitly selected configuration export stays private and unchanged. Parse
active declarations with unique subsystem/field identities; comments are inactive
defaults/environment annotations, not substitutes for captured environment checks.
Native exports from both tested engines had identical active declarations/values.

The actual tested deployment has one bucket, root credentials, no custom IAM
users/groups/policies, no configured bucket policy or active external KMS key,
and no multipart/versioned/encrypted objects. Silo exposes six additional built-in
policy names and an unused `consoleAdmin` S3 Tables statement; those are recorded,
not called identical IAM or a new grant. The live policy-body comparison and
closed feature scope are in [ADR 026](026-root-storage-audit-and-policy-sets.md).
Additional
features, custom principals or encrypted data require their own explicit audit.

## Consequences and Guardrails

- A maintained fork still needs pinned provenance, release/security review and
  repeated native recovery checks. Single-node proof is not distributed/HA proof.
- Retain old complete state and images. After target writes, reverting an image
  is not a supported lossless rollback; use a proved matched recovery boundary.
- Do not infer active KMS from an image-default key filename when the file and
  encrypted objects are absent. Do not introduce optional storage modes or TLS
  validation exceptions to make a test pass.
- Select a canary cover before creating its project. Replacing Plane's generated
  cover soft-deletes that fixture and schedules cleanup. Retain refused copies;
  do not clear deletion flags or weaken scheduler safety to obtain acceptance.
- Test real empty-MIME text, PNG, Unicode/space names, cover/avatar references,
  invalid signatures/size/type/key policies, engine restart, all-eleven-volume
  cold recovery and fresh restored-copy writes. Mocks do not close native gates.

Keeping archived MinIO indefinitely defers the maintenance problem. Building it
from source adds a separate upstream-maintenance obligation. Unrelated S3 engines
would need a new migration design and are outside this decision.

## Primary References

- [Pinned Silo release](https://github.com/pgsty/silo/releases/tag/RELEASE.2026-09-16T00-00-00Z).
- [IAM upgrade boundaries](https://silo.pgsty.com/operations/replication/iam-upgrade/).
- [Pinned mcli configuration schema](https://github.com/pgsty/mc/blob/RELEASE.2026-09-16T00-00-00Z/cmd/config-v10.go).
