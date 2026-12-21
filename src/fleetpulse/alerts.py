"""Alerts that know about the weather.

A plain "trips fell 40 % vs last week" rule fires on every storm. Here each day is compared with what a
regression, fitted only on earlier days, expects given its temperature, rain, snow, weekday and season.
"""
from __future__ import annotations

import datetime as dt

import numpy as np

MIN_HISTORY = 180  # days before the first alert can fire
Z_LIMIT = 3.5


def _quiet_season(d: dt.date) -> float:
    """Thanksgiving weekend and 23 Dec to 1 Jan: the city empties although most days are not holidays."""
    thanksgiving = dt.date(d.year, 11, 22 + (3 - dt.date(d.year, 11, 22).weekday()) % 7)
    return float(0 <= (d - thanksgiving).days <= 3 or (d.month, d.day) >= (12, 23) or (d.month, d.day) == (1, 1))


def design(cal: list[dict]) -> np.ndarray:
    """One row per day. `cal` holds date, temp_max_c, rain_mm, snow_mm, snow_depth_mm, holiday."""
    t0 = cal[0]["date"]
    rows = []
    for i, c in enumerate(cal):
        tm, rain, snow = c["temp_max_c"], c["rain_mm"], c["snow_mm"] or 0.0
        ang = 2 * np.pi * c["date"].timetuple().tm_yday / 365.25
        dow = [float(c["date"].weekday() == d) for d in range(1, 7)]
        rows.append([1.0, (c["date"] - t0).days / 365.25, *dow, float(bool(c["holiday"])),
                     np.sin(ang), np.cos(ang), np.sin(2 * ang), np.cos(2 * ang),
                     tm / 10, (tm / 10) ** 2, max(tm - 30, 0) / 5,
                     np.log1p(rain), float(rain >= 10), np.log1p(snow), np.log1p(c["snow_depth_mm"]), _quiet_season(c["date"])])
    return np.array(rows)


def _ridge(X: np.ndarray, y: np.ndarray, lam: float = 0.5) -> np.ndarray:
    """Ridge with two reweighting passes so past anomalies do not pull the baseline."""
    pen = lam * np.eye(X.shape[1])
    pen[0, 0] = 0
    w = np.ones(len(y))
    for _ in range(3):
        beta = np.linalg.solve((X * w[:, None]).T @ X + pen, (X * w[:, None]).T @ y)
        r = y - X @ beta
        s = 1.4826 * np.median(np.abs(r - np.median(r))) + 1e-9
        w = np.minimum(1.0, 2.0 / np.maximum(np.abs(r) / s, 1e-9))
    return beta


def expected(trips: np.ndarray, X: np.ndarray, start: int = MIN_HISTORY) -> tuple[np.ndarray, np.ndarray]:
    """Walk forward: day i is predicted from days < i. Returns expected trips and robust z-scores."""
    y = np.log(np.maximum(trips, 1.0))
    exp, z = np.full(len(y), np.nan), np.full(len(y), np.nan)
    for i in range(start, len(y)):
        beta = _ridge(X[:i], y[:i])
        r = (y[:i] - X[:i] @ beta)[-180:]
        s = 1.4826 * np.median(np.abs(r - np.median(r)))
        mu = X[i] @ beta
        exp[i], z[i] = np.exp(mu), (y[i] - mu) / s
    return exp, z


def seasonal_naive(trips: np.ndarray) -> np.ndarray:
    """The usual dashboard rule, change against the same weekday a week before, as a log ratio (symmetric)."""
    out = np.full(len(trips), np.nan)
    out[7:] = np.log(np.maximum(trips[7:], 1) / np.maximum(trips[:-7], 1))
    return out
