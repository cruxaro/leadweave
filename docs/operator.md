# Operator guide

## Install

Use Python 3.12 on a system with a supported SciPy wheel. Verified locally on Apple Silicon macOS. Use the SHA-256 manifest to verify the candidate files, then install into a new environment:

```sh
shasum -a 256 -c SHA256SUMS
uv venv --python 3.12
uv pip sync --require-hashes leadweave-runtime.txt
uv pip install --no-deps leadweave-0.1.0rc1-py3-none-any.whl
source .venv/bin/activate
leadweave init --sample
leadweave serve
```

Use `--workspace FILE` before the command to operate a different workspace. Use `serve --port PORT` to change the loopback port. The SQLite file stores immutable JSON network snapshots and completed scenario records. Initialize a clean workspace with `leadweave init`. Back up the database with both writing processes stopped, or use the SQLite online backup API. Replay exports offer a separate audit path.

## Model contract

`leadweave example > network.json` emits the complete sample contract. Import through the browser or with `leadweave import network.json`. Week zero starts on the network's Monday. History values form consecutive weeks ending immediately before that Monday. Use null for unavailable weeks, and put distinct known SKUs at their serving depots. Supplier and shared freight capacities are weekly dispatch units. Storage capacities apply at the end of the week. All costs are integer cents in one currency.

List required suppliers for dependency propagation. Lead samples are whole weeks and may include zero, which means dispatch is available before demand that week. A lane with no observations is excluded and flagged. A committed receipt is already dated. Each outage has a start-inclusive, end-exclusive week interval and observation date. A scenario sees events observed on or before its knowledge cutoff. Export the snapshot and objective before changing assumptions.

For automation, create a JSON scenario with `name`, `known_on`, and optional `allow_alternates`, `lead` (`median` or `slow`), `demand` (`point` or `high`), `spend_limit` in cents, `min_service` in percent, and `events` with the same format as the network disruption log. Run `leadweave plan network.json scenario.json`. Exit status 2 distinguishes an infeasible or unfinished solve from success. The browser's **Export replay record** includes the network, scenario and result. Run `leadweave replay record.json` to compare the replay with the preserved record. The 2 MB replay limit applies to the entire export. Duplicate JSON fields, non-finite constants and nesting beyond 128 levels stop the replay before planning.

## Planning workflow

Check assumptions and warnings. Use the capacity table to trace the event IDs responsible for reduced capacity. Review order recommendations against recorded lane costs and lead samples. Compare at least a baseline, an outage case and an alternate strategy. The fixed-order stress replay holds the dispatches constant and shows what P90 lead times and high demand would do to the plan. Use your sourcing system for decisions and purchasing.
