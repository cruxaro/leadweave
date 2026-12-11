from dataclasses import asdict, dataclass
from math import ceil
from statistics import median


@dataclass(frozen=True)
class Forecast:
    method: str
    baseline_mae: float | None
    drift_mae: float | None
    evaluation_count: int
    observed: int
    missing: int
    point: tuple[int, ...]
    high: tuple[int, ...]
    high_residual: int
    calibrated: bool

    def serialize(self):
        return asdict(self)


def quantile(values, probability):
    return sorted(values)[max(0, ceil(probability * len(values)) - 1)]


def fit(history, season, periods, drift=False):
    observed = [(i, value) for i, value in enumerate(history) if value is not None]
    if not observed:
        raise ValueError("forecast needs an observation")
    differences = [
        value - history[i - season]
        for i, value in observed
        if i >= season and history[i - season] is not None
    ]
    shift = median(differences[-3 * season :]) if drift and len(differences) >= season else 0
    seasonal = {i % season: (i, value) for i, value in observed}
    last = observed[-1]
    return tuple(
        min(1_000_000, max(0, round(value + shift * round((target - anchor) / season))))
        for target in range(len(history), len(history) + periods)
        for anchor, value in [seasonal.get(target % season, last)]
    )


def predict(history, season, periods):
    # Each scored forecast uses only the observations preceding the target.
    start = max(2 * season, len(history) - 3 * season)
    scores = [[], []]
    for target in range(start, len(history)):
        if history[target] is None or all(value is None for value in history[:target]):
            continue
        for index, drift in enumerate((False, True)):
            prediction = fit(history[:target], season, 1, drift)[0]
            scores[index].append(history[target] - prediction)
    maes = [round(sum(map(abs, errors)) / len(errors), 3) if errors else None for errors in scores]
    advanced = len(scores[0]) >= 4 and maes[1] < maes[0]
    residuals = scores[advanced]
    # A stress input, calibrated on one-week errors. It is not a coverage claim.
    calibrated = len(residuals) >= 4
    padding = max(0, quantile(residuals, 0.90)) if calibrated else 0
    result = fit(history, season, periods, advanced)
    return Forecast(
        "seasonal_drift" if advanced else "seasonal_persistence",
        *maes,
        len(residuals),
        len(history) - history.count(None),
        history.count(None),
        result,
        tuple(min(1_000_000, value + padding) for value in result),
        padding,
        calibrated,
    )
