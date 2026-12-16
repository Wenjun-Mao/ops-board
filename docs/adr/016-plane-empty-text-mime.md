# 016. Empty Plain-Text Upload Metadata

## Status

Accepted for the narrow source contract and owner-authorized derived build.
Runtime compatibility, deployed adoption and complete Plane acceptance still
require their own migration/application/restart/cold-recovery evidence.
The [October 12 isolated receipt](../monitoring/maintenance-receipts/2026-10-12-plane-application.md)
passed those runtime gates. Live adoption and owner acceptance remain pending.

## Context

Native Safari and the built-in browser submitted an empty MIME value for a text
attachment. Plane rejected the metadata request before asset creation or S3
signing. The frozen v1.4.2 image retains that nonempty-allowlisted-type requirement;
changing versions or storage does not fix missing client metadata.

## Decision

At the existing authenticated issue-attachment metadata boundary, normalize only
an explicitly empty string with a string filename that is unchanged by upstream
sanitization and whose final suffix is `.txt` (case-insensitive). The canonical
value `text/plain` then passes through the unchanged configured allowlist before
the same asset attributes and presigned fields are produced. Removing that type
from the allowlist still denies the operation.

Do not infer a type for unknown extensions, absent/null/non-string MIME, explicit
disallowed values or sanitization-altered names. No generic binary fallback,
broader text-extension inference, browser-specific branch, avatar/cover endpoint
change or content-security promise is introduced.

Build reproducibly from the exact inspected official v1.4.2 linux/amd64 digest.
Require the shipped-source hash/anchors, preserve permission decorators and all
post-normalization behavior, and run tests inside the build. All four backend
roles use the same sealed derived ID; retain existing role commands, initializer
flags, explicit schema job ordering and secrets. Record source/patch/base/result
provenance without describing derived bytes as official unmodified artifacts.

## Alternatives and Consequences

- Fabricating a MIME in the test request would conceal the real browser failure.
- A broad octet-stream or extension fallback expands acceptance without evidence.
- Patching one frontend or API runtime bind creates client/role divergence.
- A small derived image adds rebuild/upgrade maintenance. Preserve the original
  license notices/source and documented removal path; reevaluate on official fix.
- Filename inference is metadata classification, not inspection of file content.
  Existing private access and attachment download disposition remain unchanged.

## Guardrails

Frozen-image source fixtures and eight daemon-free/build-time test cases cover
safe text/Unicode/space names, unsafe names, malformed/missing/disallowed metadata,
other suffixes, explicit allowed behavior, configured-type removal, original size
clamping and source drift. Handler-body fakes do not certify real authentication
or S3 enforcement. Native untouched browser upload, unauthorized/invalid-policy
checks, exact object bytes/type, background metadata, restart and cold recovery
remain mandatory before runtime acceptance. See the
[patch workflow](../../stacks/plane/maintenance/backend-patch/README.md).
