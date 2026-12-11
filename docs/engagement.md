# Simulated North Quay engagement

North Quay Components is a synthetic parts distributor with two depots, multiple suppliers and alternate capacity secured on a shared expedite lane. A tier-two alloy interruption reaches the primary vendor. The planner compares the sourcing response before inventory actually runs out.

## Discovery and pilot

Collect warehouse opening positions, the unit and price conventions, lane cutoff times, committed arrivals and season lengths. Ask procurement which suppliers share upstream capacity and when the disruption became observable. Ask transport owners which lanes share a cap. Validate that sales history distinguishes missing observations from zero demand and that shortage penalties reflect plausible trade-offs.

Import a snapshot, explain the assumptions, and compare the no-alert case with the same dates after the disruption becomes known. Inspect the 19 modeled unserved units and the affected dispatch weeks. Let alternate lanes incur their stated price and shared freight limits. Review the stress replay before making real commitments. Agree on a cost and service floor, then intentionally set a contradictory floor and purchasing budget to train viewers on an infeasible result.

In a pilot, document cutover, snapshot retention, data ownership, exception handling, and fallback operations with procurement and transport stakeholders. Compare forecasts against withheld actual weeks and track plan revisions and material-balance exceptions. This example is generated data. The measured outcomes describe the supplied model and fixture.

## Interview walkthrough

In 30 seconds, explain time-indexed replenishment and why tier-two supplier events affect shipments before stockouts. In two minutes, show a replay cutoff, compare two plans, name the storage and freight constraints, and open the recommendation assumptions. Be prepared to explain why integer units matter, why costs are represented in cents, how you would add backlog or customer-level penalties, and why the held-out forecast error is separate from the procurement objective.

- Built forecast-driven supply allocation with upstream outage propagation and independent integer conservation checks.
- Verified optimization against 100 exhaustively enumerated reference cases and replayed exact recorded scenario inputs.
