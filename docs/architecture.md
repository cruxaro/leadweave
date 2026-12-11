# Planning model

## State and chronology

A network stores a planning Monday, supplier dependency DAG, dated receipts, location/SKU demand history, physical constraints, and a dated event log. Scenarios pin the network document, cutoff and settings. SHA-256 identifies the complete inputs. The cutoff filters the disruption log, while demand history and committed receipts are the fixed snapshot. For historical reconstruction with a different stock position, import the corresponding network snapshot.

The forecast checks seasonal persistence and seasonal persistence with median drift. A drift estimate uses repeated observations in the same seasonal position. Missing weeks preserve their dates. Validation forecasts one week at a time from an expanding origin. Select drift only when it improves validation error and enough targets were scored. High demand adds the nonnegative 90th percentile of scored residuals where enough observations exist. P90 lead time uses the empirical discrete order statistic. These stress inputs measure sensitivity. They do not estimate a joint coverage probability.

## Constrained allocation

Every week and lane has one integer dispatch variable when the shipment can arrive in the horizon and its capacity is positive. Lead time selects the receiving week. Supplier capacity is the product of its nominal cap and the minimum known availability across the supplier and its required upstream paths. Dependencies model capacity propagation, not raw-material quantities or substitution recipes. Shared freight limits couple input lanes. End-of-week storage capacity couples all products at a depot.

At each SKU/site, opening inventory plus commitments and scheduled arrivals equals served demand plus closing inventory. Unserved demand is lost in the modeled week. The service floor is a global unit-weighted fill rate. The spend ceiling constrains purchase and shipping as represented in lane cost. The objective adds purchase, holding and configured shortage penalties. Report the unpenalized spend and units separately. Only a proved optimum passes the independent integer conservation and cost audit. An infeasible case reports no dispatches. A solver limit reports an unavailable solution.

The stress replay keeps all solved dispatches, recomputes arrivals and consumes stock greedily by week. It reports shortfall and excess depot capacity without throwing away arrivals. Median- and slow-lead plans may each be useful assumptions, and the replay supplies a different view by barring replanning after the stress starts.

## Scope

Weekly buckets, one currency, whole units, fixed committed purchase arrivals, and no production recipe, freight mode switching after dispatch, or customer-level backlog. The opportunity cost of carrying risk depends on configured shortage penalties. Combinations of service constraints and cost inputs can produce multiple equal optima. Exact replay evidence is tied to the candidate and locked solver version. Compare objectives and constraints when testing another solver build.

A linear relaxation could permit fractional units on a shared-lane plan. A distributed simulation service adds infrastructure without a requirement for multi-user planning. The local solver uses one native thread and holds persisted snapshots in SQLite.
