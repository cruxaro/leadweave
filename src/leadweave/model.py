import hashlib
import json
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=88)]
Units = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
Week = Annotated[int, Field(strict=True, ge=0, le=23)]
Lag = Annotated[int, Field(strict=True, ge=0, le=16)]
Pct = Annotated[int, Field(strict=True, ge=0, le=100)]
Money = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
MAX_INPUT = 192_000


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Supplier(Contract):
    id: Key
    name: Label
    capacity: Units
    requires: Annotated[tuple[Key, ...], Field(max_length=12)] = ()


class Resource(Contract):
    id: Key
    name: Label
    capacity: Units


class Item(Contract):
    sku: Key
    site: Key
    opening: Units
    holding: Money
    shortage: Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
    history: Annotated[tuple[Units | None, ...], Field(min_length=1, max_length=144)]

    @property
    def key(self):
        return self.sku, self.site


class Lane(Contract):
    id: Key
    supplier: Key
    freight: Key
    sku: Key
    site: Key
    capacity: Units
    unit_cost: Money
    lead_samples: Annotated[tuple[Lag, ...], Field(max_length=32)]
    alternate: Annotated[bool, Field(strict=True)] = False

    @property
    def key(self):
        return self.sku, self.site


class Receipt(Contract):
    id: Key
    sku: Key
    site: Key
    week: Week
    units: Units


class Event(Contract):
    id: Key
    supplier: Key
    start: Week
    end: Annotated[int, Field(strict=True, ge=1, le=24)]
    availability: Pct
    observed: date

    @model_validator(mode="after")
    def bounded_interval(self):
        if self.start >= self.end:
            raise ValueError("disruption end must follow start")
        return self


def index_by(items, attribute):
    result = {getattr(item, attribute): item for item in items}
    if len(result) != len(items):
        raise ValueError(f"duplicate {attribute}")
    return result


class Network(Contract):
    name: Label
    start: date
    periods: Annotated[int, Field(strict=True, ge=2, le=24)]
    season: Annotated[int, Field(strict=True, ge=2, le=14)]
    suppliers: Annotated[tuple[Supplier, ...], Field(min_length=1, max_length=48)]
    sites: Annotated[tuple[Resource, ...], Field(min_length=1, max_length=12)]
    freight: Annotated[tuple[Resource, ...], Field(min_length=1, max_length=24)]
    items: Annotated[tuple[Item, ...], Field(min_length=1, max_length=40)]
    lanes: Annotated[tuple[Lane, ...], Field(max_length=100)]
    receipts: Annotated[tuple[Receipt, ...], Field(max_length=200)] = ()
    events: Annotated[tuple[Event, ...], Field(max_length=120)] = ()

    @model_validator(mode="after")
    def inventory_network(self):
        if self.start.weekday() != 0 or self.start.year > 9998:
            raise ValueError("the planning start must be a Monday within the supported date range")
        suppliers = index_by(self.suppliers, "id")
        sites = index_by(self.sites, "id")
        freight = index_by(self.freight, "id")
        items = index_by(self.items, "key")
        for item in self.items:
            if item.site not in sites or all(value is None for value in item.history):
                raise ValueError("demand items need a known site and at least one observation")
        for row in suppliers.values():
            if len(set(row.requires)) != len(row.requires) or set(row.requires) - suppliers.keys():
                raise ValueError("dependencies must refer to distinct known suppliers")
        self.order()
        for lane in index_by(self.lanes, "id").values():
            if (
                lane.supplier not in suppliers
                or lane.freight not in freight
                or lane.key not in items
            ):
                raise ValueError(
                    "lane does not match a known supplier, freight pool and demand item"
                )
        for entry in index_by(self.receipts, "id").values():
            if (entry.sku, entry.site) not in items or entry.week >= self.periods:
                raise ValueError("committed receipt must match a demand item within the horizon")
        for event in index_by(self.events, "id").values():
            if event.supplier not in suppliers or event.end > self.periods:
                raise ValueError("disruption must reference a known supplier within the horizon")
        return self

    def order(self):
        items = index_by(self.suppliers, "id")
        active, finished, ordered = set(), set(), []

        def visit(key):
            if key in active:
                raise ValueError("supplier dependencies contain a cycle")
            if key in finished:
                return
            active.add(key)
            for dependency in items[key].requires:
                visit(dependency)
            active.remove(key)
            finished.add(key)
            ordered.append(items[key])

        for key in items:
            visit(key)
        return ordered

    def week_date(self, week):
        return self.start + timedelta(weeks=week)


class Scenario(Contract):
    name: Label
    known_on: date
    allow_alternates: Annotated[bool, Field(strict=True)] = False
    lead: Literal["median", "slow"] = "median"
    demand: Literal["point", "high"] = "point"
    spend_limit: Annotated[int, Field(strict=True, ge=0, le=10**12)] | None = None
    min_service: Pct = 0
    events: Annotated[tuple[Event, ...], Field(max_length=12)] = ()


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def strict_json(raw, *, limit=MAX_INPUT):
    if len(raw) > limit:
        raise ValueError(f"JSON input exceeds {limit:,} bytes")

    def pairs(entries):
        obj = dict(entries)
        if len(obj) != len(entries):
            raise ValueError("duplicate JSON field")
        return obj

    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda value: int(value))

        # The decoder's own recursion limit varies by Python version. Bound
        # nesting before passing any record to validation or canonicalization.
        def check_depth(item, depth):
            if depth > 128:
                raise ValueError("excessive nesting")
            if isinstance(item, dict):
                item = item.values()
            elif not isinstance(item, list):
                return
            for child in item:
                check_depth(child, depth + 1)

        check_depth(value, 0)
        return value
    except (RecursionError, UnicodeError, ValueError) as exc:
        raise ValueError("JSON is invalid, too deeply nested or contains duplicate fields") from exc
