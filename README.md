# Leadweave

Leadweave is a local supply planning workbench. It allocates weekly purchases across suppliers, lanes, and depots, then compares costs, inventory, and shortages across recorded disruption scenarios.

![Side-by-side outage and alternate sourcing plans](docs/images/comparison.png)

Use Python 3.12 and uv. From a checkout, run:

```sh
uv sync --locked
uv run --locked leadweave init --sample
uv run --locked leadweave serve
```

Open [the planning desk](http://127.0.0.1:8040). Compare **Outage** with **Alternate sourcing** to see how the same network changes when alternate lanes are eligible. Open **Supplier network** from the scenario breadcrumb to set the event cutoff, lead-time case, alternate lanes, purchase ceiling, and service target.

- [Operator guide](docs/operator.md)
- [Architecture, assumptions, and limitations](docs/architecture.md)
- [Verification and benchmarks](docs/verification.md)
- [Simulated implementation and interview walkthrough](docs/engagement.md)
- [Security](SECURITY.md)
