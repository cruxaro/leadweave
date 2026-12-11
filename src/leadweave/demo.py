from .model import Network


def example():
    def item(sku, site, opening, base, trend, penalty):
        history = [base + (week // 4) * trend + (0, 3, -1, 5)[week % 4] for week in range(40)]
        if sku == "Valve":
            history[34] = None
        return dict(
            sku=sku, site=site, opening=opening, holding=19, shortage=penalty, history=history
        )

    def lane(id, supplier, freight, sku, site, capacity, cost, leads, alternate=False):
        return dict(
            id=id,
            supplier=supplier,
            freight=freight,
            sku=sku,
            site=site,
            capacity=capacity,
            unit_cost=cost,
            lead_samples=leads,
            alternate=alternate,
        )

    return Network.model_validate(
        {
            "name": "North Quay Components",
            "start": "2027-01-04",
            "periods": 8,
            "season": 4,
            "suppliers": [
                dict(id="smelter", name="Marten Alloy", capacity=300),
                dict(id="primary", name="Ridgeline Works", capacity=95, requires=["smelter"]),
                dict(id="coastal", name="Coastal Fabrication", capacity=80),
                dict(id="backup", name="North Basin Parts", capacity=75),
            ],
            "sites": [
                dict(id="east", name="East depot", capacity=160),
                dict(id="west", name="West depot", capacity=130),
            ],
            "freight": [
                dict(id="ground", name="Ground allocation", capacity=150),
                dict(id="expedite", name="Expedite allocation", capacity=48),
            ],
            "items": [
                item("Seal", "east", 30, 18, 1, 1750),
                item("Valve", "east", 35, 19, 0, 2350),
                item("Seal", "west", 20, 16, 0, 1650),
            ],
            "lanes": [
                lane("P-E-S", "primary", "ground", "Seal", "east", 42, 340, [1, 1, 1, 2, 2]),
                lane("P-E-V", "primary", "ground", "Valve", "east", 35, 525, [1, 1, 1, 1, 2]),
                lane("P-W-S", "primary", "ground", "Seal", "west", 25, 386, [1, 1, 1, 2, 2]),
                lane("C-W-S", "coastal", "ground", "Seal", "west", 24, 425, [1, 2, 1, 2, 2]),
                lane("C-E-S", "coastal", "ground", "Seal", "east", 26, 410, [2, 2, 2, 2, 3]),
                lane(
                    "B-E-V", "backup", "expedite", "Valve", "east", 29, 810, [0, 1, 0, 0, 1], True
                ),
                lane("B-E-S", "backup", "expedite", "Seal", "east", 26, 620, [0, 0, 1, 0, 1], True),
                lane("B-W-S", "backup", "expedite", "Seal", "west", 23, 750, [0, 0, 0, 1, 1], True),
            ],
            "receipts": [dict(id="inbound-01", sku="Seal", site="east", week=0, units=20)],
            "events": [
                dict(
                    id="mill-outage",
                    supplier="smelter",
                    start=2,
                    end=5,
                    availability=0,
                    observed="2027-01-06",
                )
            ],
        }
    )
