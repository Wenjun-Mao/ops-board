# Ops Board Work Completion

Follow the project development standards supplied by the user. In addition:

- Temporary Docker environments have a lifecycle, not indefinite retention.
  Stop and remove successful rehearsal/probe environments, including their
  unshared volumes, owned networks and obsolete exclusive images, before handoff.
- Use explicit project ownership and the preview-first
  `scripts/maintenance/cleanup.py` command. Never use global Docker prune or
  delete live/shared resources. See `scripts/maintenance/README.md`.
- If a failed environment must remain for diagnosis, report its exact project,
  reason, and cleanup condition. Unfinished cleanup must be disclosed, including
  when resuming interrupted work; do not silently accumulate environments.
- Checkpoints, uploads and other filesystem archives have a separate retention
  decision. Do not delete them as part of temporary Docker cleanup.
- Verify protected workloads after cleanup. Implementation is not complete
  until cleanup has succeeded or an explicit retention exception is reported.

Rationale and boundaries: `docs/adr/027-temporary-environment-closeout.md`.
