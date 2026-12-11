import json
import platform
from time import perf_counter

import scipy

from leadweave.demo import example
from leadweave.forecast import fit, predict, quantile
from leadweave.model import Scenario
from leadweave.planner import solve


def main():
    model = example()
    cases = [
        Scenario(name=name, known_on=known, allow_alternates=alts)
        for name, known, alts in [
            ("Before", "2027-01-04", False),
            ("Outage", "2027-01-06", False),
            ("Alternate", "2027-01-06", True),
        ]
    ]
    measurements = {}
    for case in cases:
        first = solve(model, case)
        samples = []
        for _ in range(15):
            start = perf_counter()
            result = solve(model, case)
            samples.append(round((perf_counter() - start) * 1000, 3))
            assert result == first
        measurements[case.name] = {
            "status": first["status"],
            "p50_ms": quantile(samples, 0.50),
            "p95_ms": quantile(samples, 0.95),
            "samples_ms": samples,
            "totals": first.get("totals"),
            "stress_shortage": first.get("stress", {}).get("shortage"),
        }
    held = []
    for item in model.items:
        errors = [[], []]
        for origin in range(32, len(item.history)):
            actual = item.history[origin]
            if actual is None:
                continue
            forecast = predict(item.history[:origin], model.season, 1).point[0]
            baseline = fit(item.history[:origin], model.season, 1)[0]
            errors[0].append(abs(baseline - actual))
            errors[1].append(abs(forecast - actual))
        held.append(
            {
                "sku": item.sku,
                "site": item.site,
                "scored": len(errors[0]),
                "persistence_mae": sum(errors[0]) / len(errors[0]),
                "selected_mae": sum(errors[1]) / len(errors[1]),
            }
        )
    print(
        json.dumps(
            {
                "system": platform.platform(),
                "python": platform.python_version(),
                "scipy": scipy.__version__,
                "scenarios": measurements,
                "holdout": held,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
