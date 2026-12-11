# Verification

Run `uv sync --locked`, then `uv run --locked pytest -q` and `uv run --locked ruff check src tests scripts`. Unit and integration checks cover chronology, unknown lead time, dependency cycles, infeasibility, signed form submissions, persistence, replay, and 100 integer programs compared against exhaustive independent search.

Run `uv run --locked python scripts/measure.py` for the recorded native measurements. Each scenario is warmed once, then timed for 15 repeated solves. Holdout origins use only prior weeks. The sample has 23 scored one-week forecast observations. Its East Seal seasonal drift reduced MAE from 1.0 units to zero in this constructed pattern; the other two series remained at zero error. These numbers are not estimates for a production network.

Browser verification uses Node and Playwright with an already installed Chromium. Use `npm ci --ignore-scripts` and `npm run browser`, or set `LEADWEAVE_CHROME` to an installed Chrome executable. The flow compares an outage with alternatives, submits a conflicting requirement, and checks three surfaces with axe on the mobile layout.

[Measured native run](measure-darwin-arm64.json)

## Deferred platform verification

Run the future manually dispatched matrix on Linux and hosted macOS after authorization. Exercise fresh wheel installation, native optimization, CLI replay and browser verification on each supported platform. Compare constraint validity and objective values when another solver package has alternate optimal placements. Windows is unverified.
