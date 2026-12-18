import itertools
import json
import random
import re
import subprocess
import sys

import pytest
from pydantic import ValidationError

from leadweave.demo import example
from leadweave.forecast import fit, predict
from leadweave.model import Network, Scenario, strict_json
from leadweave.planner import compile_inputs, solve
from leadweave.store import Store
from leadweave.web import app_for


def sample(name="Outage", **kwargs):
    return Scenario.model_validate({"name": name, "known_on": "2027-01-06"} | kwargs)


def test_ripple_effect_and_alternate_constrained_supply():
    n = example()
    before = solve(n, sample("Before", known_on="2027-01-04"))
    outage = solve(n, sample())
    backup = solve(n, sample("Backup", allow_alternates=True))
    assert before["totals"]["shortage"] == 0
    assert outage["totals"]["shortage"] == 19
    assert backup["totals"]["shortage"] == 0
    assert backup["totals"]["purchase"] > outage["totals"]["purchase"]
    row = next(x for x in outage["capacity"] if x["supplier"] == "primary" and x["week"] == 2)
    assert row["units"] == 0 and row["causes"] == ("mill-outage",)
    assert any(x["alternate"] for x in backup["shipments"])
    assert not any(x["supplier"] == "primary" and 2 <= x["depart"] < 5 for x in outage["shipments"])


def test_infeasible_and_time_variability():
    n = example()
    constrained = solve(n, sample(min_service=100, spend_limit=0))
    assert constrained["status"] == "infeasible"
    assert "shipments" not in constrained and "ledger" not in constrained
    late = solve(n, sample(lead="slow"))
    base = solve(n, sample())
    assert late["totals"]["shortage"] > base["totals"]["shortage"]
    assert any(e["lead"] >= 2 for e in late["lanes"])


def test_unknown_lead_and_decision_dates():
    body = example().model_dump(mode="json")
    body["lanes"][0]["lead_samples"] = []
    body["events"][0]["observed"] = "2027-01-12"
    n = Network.model_validate(body)
    inputs = compile_inputs(n, sample())
    assert not inputs.active_events and "P-E-S" not in inputs.lanes
    assert any("P-E-S excluded" in issue for issue in inputs.warnings)
    result = solve(n, sample(known_on="2027-01-13"))
    assert result["event_ids"] == ("mill-outage",)


def tiny(a, b, stock, cost, capacity):
    return Network.model_validate(
        {
            "name": "Reference fixture",
            "start": "2027-01-04",
            "periods": 2,
            "season": 2,
            "suppliers": [{"id": "vendor", "name": "Vendor", "capacity": capacity}],
            "sites": [{"id": "dock", "name": "Dock", "capacity": 20}],
            "freight": [{"id": "ship", "name": "Shipping", "capacity": capacity}],
            "items": [
                {
                    "sku": "part",
                    "site": "dock",
                    "opening": stock,
                    "holding": 2,
                    "shortage": 11,
                    "history": [a, b],
                }
            ],
            "lanes": [
                {
                    "id": "direct",
                    "supplier": "vendor",
                    "freight": "ship",
                    "sku": "part",
                    "site": "dock",
                    "capacity": capacity,
                    "unit_cost": cost,
                    "lead_samples": [0, 0],
                }
            ],
        }
    )


def brute(demand, opening, cost, capacity, budget, min_pct):
    best = None
    for first, second in itertools.product(range(capacity + 1), repeat=2):
        spent = (first + second) * cost
        if budget is not None and spent > budget:
            continue
        for served_a, served_b in itertools.product(range(demand[0] + 1), range(demand[1] + 1)):
            end_a = opening + first - served_a
            end_b = end_a + second - served_b
            if min(end_a, end_b) < 0 or max(end_a, end_b) > 20:
                continue
            served = served_a + served_b
            if served * 100 < sum(demand) * min_pct:
                continue
            value = spent + 2 * (end_a + end_b) + 11 * (sum(demand) - served)
            if best is None or value < best:
                best = value
    return best


def test_differential_exhaustive_integer_allocations():
    rng = random.Random(941)
    for _ in range(100):
        a, b, stock, cost, cap = (rng.randint(0, 4) for _ in range(5))
        floor = rng.choice((0, 50, 100))
        budget = rng.choice((None, 0, 6, 20))
        result = solve(tiny(a, b, stock, cost, cap), sample(spend_limit=budget, min_service=floor))
        reference = brute((a, b), stock, cost, cap, budget, floor)
        if reference is None:
            assert result["status"] == "infeasible"
        else:
            assert result["status"] == "optimal"
            assert result["totals"]["objective"] == reference


def test_validation_and_no_lookahead():
    body = example().model_dump(mode="json")
    body["suppliers"][0]["requires"] = ["primary"]
    with pytest.raises(ValidationError, match="cycle"):
        Network.model_validate(body)
    with pytest.raises(ValueError, match="duplicate"):
        strict_json(b'{"a":1,"a":2}')
    with pytest.raises(ValidationError):
        sample(min_service=True)
    series = tuple(8 + i + i % 4 for i in range(48))
    origin = 36
    prediction = fit(series[:origin], 4, 1, True)[0]
    altered = series[:origin] + (999,) * 12
    assert prediction == fit(altered[:origin], 4, 1, True)[0]
    ref = predict(series, 4, 5)
    assert ref.method == "seasonal_drift" and ref.drift_mae < ref.baseline_mae
    sparse = predict((None, 3, None), 4, 2)
    assert sparse.point == (3, 3) and not sparse.calibrated


def test_persistence_signed_form_compare_and_cli_replay(tmp_path):
    s = Store(tmp_path / "workspace.sqlite")
    s.init()
    key = s.put_training(example())
    first = {v["name"]: v["id"] for v in s.recent(key)[1]}
    assert len(first) == 3
    restore = Store(s.path)
    assert restore.put_training(example()) == key
    assert len(restore.recent(key)[1]) == 3
    c = app_for(restore, hosts=("localhost",)).test_client()
    page = c.get("/network/" + key)
    token = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
    form = {
        "name": "Floor conflict",
        "known_on": "2027-01-06",
        "service": "100",
        "spend_limit": "0",
    }
    assert c.post("/network/" + key + "/run", data=form).status_code == 403
    post = c.post("/network/" + key + "/run", data=form | {"csrf": token})
    assert post.status_code == 303
    assert b"Infeasible" in c.get(post.location).data
    after = c.get(
        "/compare", query_string={"left": first["Outage"], "right": first["Alternate sourcing"]}
    )
    assert after.status_code == 200 and b"Scenario comparison" in after.data
    saved = c.get("/run/" + first["Alternate sourcing"] + "/record.json")
    history = tmp_path / "record.json"
    history.write_bytes(saved.data)
    cmd = [sys.executable, "-m", "leadweave.cli", "replay", str(history)]
    assert subprocess.check_output(cmd, text=True).strip() == first["Alternate sourcing"]
    altered = saved.json
    altered["result"]["totals"]["purchase"] += 1
    history.write_text(json.dumps(altered))
    assert subprocess.run(cmd, check=False, capture_output=True).returncode == 1
    assert c.get("/", base_url="http://elsewhere.invalid").status_code == 400


def test_replay_rejects_a_json_array_without_a_traceback(tmp_path, capsys):
    from leadweave.cli import main

    record = tmp_path / "wrong-replay.json"
    record.write_text("[]", encoding="utf-8")
    assert main(["replay", str(record)]) == 1
    assert (
        capsys.readouterr().err == "replay requires an object with network, scenario and result\n"
    )


def test_replay_rejects_ambiguous_and_deep_records(tmp_path, capsys):
    from leadweave.cli import main

    record = tmp_path / "invalid.json"
    for raw in (
        '{"network":{}, "network":{}, "scenario":{}, "result":{}}',
        '{"network":{}, "scenario":{}, "result":{"cost":1,"cost":2}}',
        '{"network":{}, "scenario":{}, "result":NaN}',
        "[" * 3000 + "]" * 3000,
    ):
        record.write_text(raw, encoding="utf-8")
        assert main(["replay", str(record)]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err.startswith("JSON is invalid")
