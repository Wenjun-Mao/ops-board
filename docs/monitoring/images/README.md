# Monitoring Images

These screenshots support `docs/monitoring/ops-board-user-manual.md`.

Capture them from the repo root after the board is running:

```bash
OPS_BOARD_HOST="${OPS_BOARD_HOST:-oci-arm}"
npx playwright screenshot --viewport-size "1365,900" --wait-for-timeout 3000 "http://$OPS_BOARD_HOST:3002" docs/monitoring/images/homepage-overview.png
npx playwright screenshot --viewport-size "1365,900" --wait-for-timeout 3000 "http://$OPS_BOARD_HOST:3001/status/ops-board" docs/monitoring/images/uptime-kuma-first-run.png
npx playwright screenshot --viewport-size "1365,900" --wait-for-timeout 3000 "http://$OPS_BOARD_HOST:8080" docs/monitoring/images/signoz-first-run.png
npx playwright screenshot --viewport-size "1365,900" --wait-for-timeout 3000 "http://$OPS_BOARD_HOST:8082" docs/monitoring/images/plane-first-run.png
```

Authenticated reference screenshots are captured after the local admin/workspace setup:

- `signoz-home.png` shows the SigNoz home dashboard after smoke telemetry is present.
- `plane-workspace.png` shows the Plane `Ops Board` workspace home after onboarding prompts are dismissed.

SigNoz and Plane screenshots may show setup, login, or dashboard states depending on whether the local runtime has been initialized. Do not commit screenshots that expose credentials, tokens, auth state, or private project data.
