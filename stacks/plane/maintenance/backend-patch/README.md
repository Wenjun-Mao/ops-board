# Narrow Plane Backend Patch

Live application technically accepted and source-converged October 12, with
**owner acceptance still pending**. The owner
authorized a tested version-pinned patch for the empty-MIME issue attachment.
See [ADR 016](../../../../docs/adr/016-plane-empty-text-mime.md).
The [application receipt](../../../../docs/monitoring/maintenance-receipts/2026-10-12-plane-application.md)
records real upload, policy denial, task, restart and cold-recovery evidence.
The [live receipt](../../../../docs/monitoring/maintenance-receipts/2026-10-12-plane-live-application.md)
records the current eleven-volume recovery and unchanged-credential rollout.

For **ARM64**, follow [ARM64 preparation](../../../../scripts/maintenance/arm64.md).
Build natively against the reviewed ARM64 base, not the HP-15 archive.
The generated selector uses the exact derived ID for all four roles. A
passing build is not a substitute for a browser attachment round trip.

The HP-15 AMD64 deployment selects the approved local image ID
`sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad`
for all four backend roles. `APP_RELEASE` selects the other five application
images; it does not silently retarget this patch. The exact local artifact must
already be available. On a new Linux/amd64 host, import the retained approved
image archive before bring-up. A rebuild can produce a different image ID and is
a new candidate requiring an explicit selector and qualification, not proof of
the existing sealed artifact. Never replace missing bytes with upstream silently.

The official linux/amd64 v1.4.2 image is frozen by registry digest and image ID in
`build_backend.py`. Its shipped attachment source SHA-256 is
`29e9f89fb261d205f3dfdcf53ff09c000b4eb3570844f855b47bb1c330275183`.
The two Python fixtures preserve the extracted source and upstream notices.
See the [fixture license](fixtures/LICENSE.txt) from
[Plane v1.4.2](https://github.com/makeplane/plane/blob/v1.4.2/LICENSE.txt).
The Git release tag and image are not assumed to be byte-identical.

Only a browser's explicitly empty MIME string for an already-sanitized `.txt`
filename is normalized to `text/plain`. The original allowlist, permissions,
declared-size clamp, persistence and signing remain. Unknown extensions, missing
MIME fields, explicit disallowed MIME and unsafe names do not gain a fallback.
This classifies metadata; it does not inspect bytes or make renamed binary content
safe. Private access and attachment-disposition downloads remain necessary.

```bash
python3 -m unittest discover -s scripts/tests -p 'test_plane_upload_patch.py' -v

# On HP-15, with the frozen official base already pulled and inspected:
python3 stacks/plane/maintenance/backend-patch/build_backend.py \
  --output "$HOME/ops-board-maintenance/<fresh-run>/backend-build" \
  --tag ops-board/plane-backend:v1.4.2-txt-patch-1
```

The build takes the shared lock, changes no container, uses a secret-free build
context and disables build-step networking. It verifies the source preimage,
runs the handler tests against actual shipped source before patching, and retains
input hashes, logs and the resulting local image ID privately. No image registry
push is performed. Existing tags/evidence are never overwritten; rebuilding uses
a new revision tag/output directory. Base/runtime commands, env and layers stay
unchanged; only the metadata normalization and patch/test provenance are added.

Deploy only the sealed ID after the application/migration/restart/cold-recovery
gates. All four backend roles (`api`, `worker`, `beat-worker`, `migrator`) must use
identical bytes, with their original role commands and launchers. Do not bind a
patch into only API, rerun a successful migrator, or label this as an unchanged
official image. Stage/default pin promotion is a separate verified step.

For a future official upgrade: inspect exact image source and upstream resolution,
rerun equivalent upload/negative/storage tests and matched recovery. Remove the
derived image override only after the official replacement proves the contract.
Never silently retarget this patch to a new preimage; update provenance, tests and
revision deliberately. Retain old images/checkpoints for matched recovery, not
automatic downgrade on newer schemas.
