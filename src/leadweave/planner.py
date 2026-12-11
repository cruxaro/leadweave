import warnings
from collections import defaultdict
from dataclasses import dataclass
from threading import Lock

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array

from .forecast import predict, quantile
from .model import Network, Scenario, index_by, sha

SOLVER_LIMIT = 7.0
SOLVER_LOCK = Lock()
ALGORITHM = "weekly-allocation-v1"


@dataclass(frozen=True)
class Inputs:
    demand: dict
    forecast: dict
    capacity: dict
    causes: dict
    lanes: dict
    lags: dict
    warnings: tuple[str, ...]
    active_events: tuple[str, ...]


def compile_inputs(network, scenario):
    suppliers = index_by(network.suppliers, "id")
    events = index_by(network.events + scenario.events, "id")
    issues = []
    for entry in events.values():
        if entry.supplier not in suppliers or entry.end > network.periods:
            raise ValueError("scenario event must name a known supplier within the horizon")
    relevant = tuple(event for event in events.values() if event.observed <= scenario.known_on)
    capacity, causes = {}, {}
    for slot in range(network.periods):
        fractions = {}
        for supplier in network.order():
            current = [
                event
                for event in relevant
                if event.supplier == supplier.id
                and event.start <= slot < event.end
                and event.availability < 100
            ]
            inherited = [item for item in supplier.requires if fractions[item] < 100]
            available = min(
                [100]
                + [event.availability for event in current]
                + [fractions[item] for item in inherited]
            )
            fractions[supplier.id] = available
            capacity[supplier.id, slot] = supplier.capacity * available // 100
            causes[supplier.id, slot] = tuple(
                sorted(
                    {event.id for event in current}.union(
                        *(causes[parent, slot] for parent in inherited)
                    )
                )
            )
    forecasts = {
        item.key: predict(item.history, network.season, network.periods) for item in network.items
    }
    for key, forecast in forecasts.items():
        if forecast.missing:
            issues.append(f"{key[0]} at {key[1]} has {forecast.missing} missing demand weeks.")
        if not forecast.calibrated:
            issues.append(
                f"{key[0]} at {key[1]} has too few scored weeks to calibrate a high-demand stress case."
            )
    demand = {
        key: value.high if scenario.demand == "high" else value.point
        for key, value in forecasts.items()
    }
    lanes, lags = {}, {}
    for lane in network.lanes:
        if not lane.lead_samples:
            issues.append(f"{lane.id} excluded because lead-time observations are missing.")
        elif not lane.alternate or scenario.allow_alternates:
            lanes[lane.id] = lane
            lags[lane.id] = quantile(lane.lead_samples, 0.90 if scenario.lead == "slow" else 0.50)
            if len(lane.lead_samples) < 4:
                issues.append(f"{lane.id} has only {len(lane.lead_samples)} observed lead times.")
    return Inputs(
        demand,
        forecasts,
        capacity,
        causes,
        lanes,
        lags,
        tuple(issues),
        tuple(sorted(event.id for event in relevant)),
    )


class Matrix:
    def __init__(self):
        self.cost = []
        self.upper = []
        self.rows = []
        self.columns = []
        self.coefficients = []
        self.low = []
        self.high = []

    def variable(self, cost, limit):
        index = len(self.cost)
        self.cost.append(cost)
        self.upper.append(limit)
        return index

    def constraint(self, terms, low, high):
        for column, weight in terms:
            self.rows.append(len(self.low))
            self.columns.append(column)
            self.coefficients.append(weight)
        self.low.append(low)
        self.high.append(high)

    def optimize(self):
        matrix = coo_array(
            (
                self.coefficients,
                (np.array(self.rows, dtype=np.int32), np.array(self.columns, dtype=np.int32)),
            ),
            shape=(len(self.low), len(self.cost)),
        ).tocsc()
        with SOLVER_LOCK, warnings.catch_warnings():
            # SciPy forwards the HiGHS threads option to its native solver.
            warnings.filterwarnings(
                "ignore",
                message=r"Unrecognized options detected: .*threads.*",
                category=RuntimeWarning,
            )
            value = milp(
                np.asarray(self.cost, dtype=float),
                integrality=np.ones(len(self.cost), dtype=np.uint8),
                bounds=Bounds(np.zeros(len(self.cost)), self.upper),
                constraints=LinearConstraint(matrix, self.low, self.high),
                options={"time_limit": SOLVER_LIMIT, "mip_rel_gap": 0.0, "threads": 1},
            )
        if value.status != 0:
            return value.status, None, None
        rounded = np.rint(value.x)
        if np.max(np.abs(value.x - rounded)) > 1e-5:
            raise ArithmeticError("solver returned a fractional integer plan")
        return 0, rounded.astype(np.int64), value.fun


def _committed(network):
    rows = defaultdict(int)
    for receipt in network.receipts:
        rows[(receipt.sku, receipt.site), receipt.week] += receipt.units
    return rows


def replay(network, demand, shipments, lags, *, strict):
    """Apply committed receipts, scheduled arrivals and demand in week order."""
    tenders = defaultdict(int)
    for shipment in shipments:
        arrival = shipment["depart"] + lags[shipment["lane"]]
        tenders[(shipment["sku"], shipment["site"]), arrival] += shipment["units"]
    committed = _committed(network)
    stock = {item.key: item.opening for item in network.items}
    site_limits = {site.id: site.capacity for site in network.sites}
    rows, overflow = [], []
    for week in range(network.periods):
        sites = defaultdict(int)
        for item in network.items:
            internal_key = item.key, week
            opening = stock[item.key]
            transit = tenders[internal_key]
            actual = demand[item.key][week]
            present = opening + committed[internal_key] + transit
            served = min(present, actual)
            close = present - served
            # An optimum may hold back lower-cost demand for later higher
            # marginal value only if supply is carried for that same item.
            stock[item.key] = close
            sites[item.site] += close
            rows.append(
                dict(
                    sku=item.sku,
                    site=item.site,
                    week=week,
                    opening=opening,
                    committed=committed[internal_key],
                    planned=transit,
                    demand=actual,
                    served=served,
                    shortage=actual - served,
                    closing=close,
                )
            )
        for site, amount in sites.items():
            if amount > site_limits[site]:
                overflow.append(dict(site=site, week=week, units=amount - site_limits[site]))
    if strict and overflow:
        raise ArithmeticError("replay exceeds storage capacity")
    return rows, overflow


def audit(network, scenario, inputs, shipments, rows):
    sources, freight, caps = defaultdict(int), defaultdict(int), defaultdict(int)
    receipt_units = _committed(network)
    arrivals = defaultdict(int)
    purchase = 0
    for row in shipments:
        lane = inputs.lanes[row["lane"]]
        w, units = row["depart"], row["units"]
        if (
            lane.key != (row["sku"], row["site"])
            or lane.supplier != row["supplier"]
            or lane.freight != row["freight"]
            or units <= 0
            or w < 0
            or w >= network.periods
            or row["arrive"] != w + inputs.lags[lane.id]
            or row["arrive"] >= network.periods
            or row["cost"] != lane.unit_cost * units
        ):
            raise ArithmeticError("shipment violates its route identity, lead time or price")
        sources[lane.supplier, w] += units
        freight[lane.freight, w] += units
        caps[lane.id, w] += units
        arrivals[lane.key, row["arrive"]] += units
        purchase += units * lane.unit_cost
    freight_limits = {item.id: item.capacity for item in network.freight}
    if (
        any(value > inputs.capacity[key] for key, value in sources.items())
        or any(value > freight_limits[key[0]] for key, value in freight.items())
        or any(value > inputs.lanes[key[0]].capacity for key, value in caps.items())
    ):
        raise ArithmeticError("plan exceeds supplier or transport capacity")
    if scenario.spend_limit is not None and purchase > scenario.spend_limit:
        raise ArithmeticError("plan exceeds spend limit")
    items = index_by(network.items, "key")
    totals = {"demand": 0, "shortage": 0, "purchase": purchase, "holding": 0, "shortage_cost": 0}
    limits = {site.id: site.capacity for site in network.sites}
    stock = {item.key: item.opening for item in network.items}
    capacity = defaultdict(int)
    for row in rows:
        key = row["sku"], row["site"]
        week = row["week"]
        item = items[key]
        if (
            row["demand"] != inputs.demand[key][week]
            or row["committed"] != receipt_units[key, week]
            or row["planned"] != arrivals[key, week]
            or row["opening"] != stock[key]
            or row["shortage"] + row["served"] != row["demand"]
            or row["closing"] != row["opening"] + row["committed"] + row["planned"] - row["served"]
            or min(row["served"], row["closing"], row["shortage"]) < 0
        ):
            raise ArithmeticError("material balance failed")
        stock[key] = row["closing"]
        capacity[row["site"], week] += row["closing"]
        totals["demand"] += row["demand"]
        totals["shortage"] += row["shortage"]
        totals["holding"] += item.holding * row["closing"]
        totals["shortage_cost"] += item.shortage * row["shortage"]
    if any(value > limits[key[0]] for key, value in capacity.items()):
        raise ArithmeticError("plan exceeds end-of-week storage")
    totals["served"] = totals["demand"] - totals["shortage"]
    if totals["served"] * 100 < totals["demand"] * scenario.min_service:
        raise ArithmeticError("plan is below its service floor")
    totals["fill_pct"] = (
        round(100 * totals["served"] / totals["demand"], 2) if totals["demand"] else None
    )
    totals["objective"] = totals["purchase"] + totals["holding"] + totals["shortage_cost"]
    return totals


def solve(network: Network, scenario: Scenario):
    inputs = compile_inputs(network, scenario)
    m = Matrix()
    inbound = _committed(network)
    source_pool, freight_pool, arrival_pool = (
        defaultdict(list),
        defaultdict(list),
        defaultdict(list),
    )
    departures = {}
    for lane in inputs.lanes.values():
        lag = inputs.lags[lane.id]
        for week in range(max(0, network.periods - lag)):
            cap = min(lane.capacity, inputs.capacity[lane.supplier, week])
            if cap:
                col = m.variable(lane.unit_cost, cap)
                departures[lane.id, week] = col
                source_pool[lane.supplier, week].append((col, 1))
                freight_pool[lane.freight, week].append((col, 1))
                arrival_pool[lane.key, week + lag].append((col, -1))
    sites = {site.id: site.capacity for site in network.sites}
    freight = {pool.id: pool.capacity for pool in network.freight}
    short, stock, store = {}, {}, defaultdict(list)
    demand_total = 0
    for item in network.items:
        for week, num in enumerate(inputs.demand[item.key]):
            demand_total += num
            key = item.key, week
            short[key] = m.variable(item.shortage, num)
            stock[key] = m.variable(item.holding, sites[item.site])
            store[item.site, week].append((stock[key], 1))
            known = inbound[key] + (item.opening if week == 0 else 0) - num
            terms = [(stock[key], 1), (short[key], -1)] + arrival_pool[key]
            if week:
                terms.append((stock[item.key, week - 1], -1))
            m.constraint(terms, known, known)
    for pool, limits in ((source_pool, inputs.capacity), (freight_pool, freight), (store, sites)):
        for key, terms in pool.items():
            m.constraint(terms, 0, limits[key] if pool is source_pool else limits[key[0]])
    if scenario.spend_limit is not None:
        m.constraint(
            [(col, inputs.lanes[key[0]].unit_cost) for key, col in departures.items()],
            0,
            scenario.spend_limit,
        )
    if scenario.min_service:
        max_short = demand_total * (100 - scenario.min_service) // 100
        m.constraint([(col, 1) for col in short.values()], 0, max_short)
    code, values, objective = m.optimize()
    context = {
        "algorithm": ALGORITHM,
        "inputs_hash": sha([network.model_dump(mode="json"), scenario.model_dump(mode="json")]),
        "event_ids": inputs.active_events,
        "warnings": inputs.warnings,
        "forecasts": [
            dict(sku=key[0], site=key[1], **fc.serialize()) for key, fc in inputs.forecast.items()
        ],
        "capacity": [
            dict(supplier=supplier, week=week, units=value, causes=inputs.causes[supplier, week])
            for (supplier, week), value in inputs.capacity.items()
        ],
        "lanes": [
            dict(
                id=lane.id,
                supplier=lane.supplier,
                sku=lane.sku,
                site=lane.site,
                lead=inputs.lags[lane.id],
                samples=lane.lead_samples,
                cap=lane.capacity,
                alternate=lane.alternate,
                unit_cost=lane.unit_cost,
            )
            for lane in inputs.lanes.values()
        ],
    }
    if code:
        status, detail = {
            1: ("limit", "A solve limit was reached. No verified optimum is available."),
            2: (
                "infeasible",
                "The configured service, spend, storage and supply constraints have no joint solution.",
            ),
        }.get(code, ("error", "The solver terminated without a verified plan."))
        return context | {"status": status, "detail": detail}
    tx = []
    for (lane_id, week), col in departures.items():
        qty = int(values[col])
        lane = inputs.lanes[lane_id]
        if qty:
            tx.append(
                dict(
                    lane=lane.id,
                    sku=lane.sku,
                    site=lane.site,
                    supplier=lane.supplier,
                    freight=lane.freight,
                    depart=week,
                    arrive=week + inputs.lags[lane.id],
                    units=qty,
                    cost=qty * lane.unit_cost,
                    alternate=lane.alternate,
                )
            )
    arrivals = defaultdict(int)
    for row in tx:
        arrivals[(row["sku"], row["site"]), row["arrive"]] += row["units"]
    ledger = []
    for week in range(network.periods):
        for item in network.items:
            key = item.key, week
            closing, unmet = int(values[stock[key]]), int(values[short[key]])
            num = inputs.demand[item.key][week]
            ledger.append(
                dict(
                    sku=item.sku,
                    site=item.site,
                    week=week,
                    opening=int(values[stock[item.key, week - 1]]) if week else item.opening,
                    committed=inbound[key],
                    planned=arrivals[key],
                    demand=num,
                    served=num - unmet,
                    shortage=unmet,
                    closing=closing,
                )
            )
    totals = audit(network, scenario, inputs, tx, ledger)
    if abs(totals["objective"] - objective) > 0.1:
        raise ArithmeticError("independent cost calculation disagrees with the optimizer")
    # Stress the fixed orders, without allowing the solver to react with hindsight.
    stress_demand = {key: fc.high for key, fc in inputs.forecast.items()}
    stress_lags = {lane.id: quantile(lane.lead_samples, 0.90) for lane in inputs.lanes.values()}
    stress, overflow = replay(network, stress_demand, tx, stress_lags, strict=False)
    return context | {
        "status": "optimal",
        "totals": totals,
        "shipments": tx,
        "ledger": ledger,
        "stress": {
            "ledger": stress,
            "shortage": sum(row["shortage"] for row in stress),
            "overflow": overflow,
        },
    }
