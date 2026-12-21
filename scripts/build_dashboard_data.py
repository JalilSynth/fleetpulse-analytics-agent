"""Pre-compute everything the dashboard shows, through the semantic layer, plus the alert back-test."""
import datetime as dt
import json
from pathlib import Path

import numpy as np

from fleetpulse import alerts
from fleetpulse.guard import Warehouse
from fleetpulse.semantic import MetricQuery, SemanticLayer

ROOT = Path(__file__).resolve().parents[1]
wh = Warehouse(ROOT / "data/warehouse.duckdb", timeout_s=120, max_rows=20000)
layer = SemanticLayer(station_names=wh.station_names())
CORE = ["trips", "member_share", "ebike_share", "median_duration_min", "incident_trips", "incident_rate"]


def metric(**kw) -> list[dict]:
    r = wh.run(layer.compile(MetricQuery(**kw)))
    return [dict(zip(r.columns, row)) for row in r.rows]


def rnd(rows: list[dict]) -> list[dict]:
    return [{k: round(v, 4) if isinstance(v, float) else v.isoformat() if isinstance(v, dt.date) else v
             for k, v in r.items()} for r in rows]


def alert_block() -> tuple[dict, dict]:
    r = wh.run("""SELECT c.date, c.temp_max_c, c.rain_mm, c.snow_mm, c.snow_depth_mm, c.holiday, count(t.trip_date) AS trips
                  FROM calendar c LEFT JOIN trips t ON t.trip_date = c.date GROUP BY ALL ORDER BY c.date""")
    cal = [dict(zip(r.columns, row)) for row in r.rows]
    y = np.array([c["trips"] for c in cal], float)
    X = alerts.design(cal)
    exp, z = alerts.expected(y, X)
    naive = alerts.seasonal_naive(y)
    live = np.arange(alerts.MIN_HISTORY, len(y))
    open_days = live[y[live] > 0]  # one day had no service at all
    ape = np.abs(exp[open_days] / y[open_days] - 1)
    naive_ape = np.abs(y[open_days - 7] / y[open_days] - 1)
    fired = [i for i in live if abs(z[i]) > alerts.Z_LIMIT]
    # Same alert budget for the naive rule, so the comparison is about ranking and not about a threshold.
    thr = np.sort(np.abs(naive[live]))[::-1][len(fired) - 1]

    # Injection test: cut one ordinary day by a known amount and see whether it is caught.
    rng = np.random.default_rng(7)
    ordinary = [i for i in live if abs(z[i]) < 2]
    sample = rng.choice(ordinary, 150, replace=False)
    recall = {}
    for cut in (0.2, 0.3, 0.4, 0.5):
        hit = nhit = 0
        for i in sample:
            y2 = y[i] * (1 - cut)
            s = (np.log(y[i]) - np.log(exp[i])) / z[i]
            hit += abs((np.log(y2) - np.log(exp[i])) / s) > alerts.Z_LIMIT
            nhit += abs(np.log(y2 / max(y[i - 7], 1))) >= thr
        recall[f"{int(cut * 100)}%"] = {"weather_aware": round(hit / len(sample), 3), "vs_last_week": round(nhit / len(sample), 3)}
    bt = {"days_scored": len(live), "alerts": len(fired), "z_limit": alerts.Z_LIMIT,
          "median_abs_pct_error": round(float(np.median(ape)), 4),
          "median_abs_pct_error_last_week": round(float(np.median(naive_ape)), 4),
          "last_week_threshold_same_budget_log": round(float(thr), 3), "injected_days": len(sample), "recall_by_drop": recall}
    days = [{"date": c["date"].isoformat(), "trips": int(c["trips"]), "expected": None if np.isnan(exp[i]) else int(exp[i]),
             "z": None if np.isnan(z[i]) else round(float(z[i]), 2), "tmax": c["temp_max_c"], "rain": c["rain_mm"],
             "snow": c["snow_mm"], "holiday": c["holiday"], "alert": i in set(fired)} for i, c in enumerate(cal)]
    return {"days": days}, bt


if __name__ == "__main__":
    months = [r["month"] for r in metric(metrics=["trips"], group_by=["month"])]
    out = {"window": [str(layer.start), str(layer.end)], "months": months,
           "metrics": {k: {f: m[f] for f in ("label", "description", "format")} for k, m in layer.metrics.items()}}
    # Per month, for all riders and each slice the filter bar offers.
    out["monthly"] = {}
    slices = {"all": [], "member": [("rider_type", "member")], "casual": [("rider_type", "casual")],
              "electric": [("bike_type", "electric")], "classic": [("bike_type", "classic")]}
    for name, fs in slices.items():
        flt = [{"field": f, "value": v} for f, v in fs]
        out["monthly"][name] = rnd(metric(metrics=CORE, group_by=["month"], filters=flt))
    out["active"] = rnd(metric(metrics=["active_stations", "trips_per_day"], group_by=["month"]))
    hours = wh.run("""SELECT c.year_month, t.rider_type, t.bike_type, isodow(t.trip_date) AS d, t.start_hour AS h, count(*) AS n
                      FROM trips t JOIN calendar c ON c.date = t.trip_date GROUP BY ALL""").rows
    heat = {s: {m: [[0] * 24 for _ in range(7)] for m in months} for s in slices}
    for m, rider, bike, d, h, n in hours:
        for s in ("all", rider, bike):
            heat[s][m][d - 1][h] += n
    out["heat"] = heat
    al, bt = alert_block()
    out.update(al)
    out["alert_backtest"] = bt
    # Stations, last month in the window: volume, balance, incidents and change against a year before.
    last = months[-1]
    s0, s1 = dt.date.fromisoformat(last + "-01"), layer.end
    p0, p1 = s0.replace(year=s0.year - 1), s1.replace(year=s1.year - 1)
    per_station = "SELECT station_name, count(*), count(*) FILTER (is_incident) FROM trips JOIN stations ON station_id = start_station_id WHERE trip_date BETWEEN '{}' AND '{}' GROUP BY 1"
    incidents = {r[0]: r[2] for r in wh.run(per_station.format(s0, s1)).rows}
    prev = {r[0]: r[1] for r in wh.run(per_station.format(p0, p1)).rows}
    flow = wh.run(f"""WITH f AS (SELECT start_station_id id, 1 n FROM trips WHERE trip_date BETWEEN '{s0}' AND '{s1}'
                      UNION ALL SELECT end_station_id, -1 FROM trips WHERE trip_date BETWEEN '{s0}' AND '{s1}')
                      SELECT station_name, any_value(lat), any_value(lng), sum(n)::BIGINT, count(*) FILTER (n = 1)
                      FROM f JOIN stations ON station_id = id GROUP BY 1""").rows
    out["stations"] = [[n, lat, lng, int(net), int(t), prev.get(n), incidents.get(n, 0)]
                       for n, lat, lng, net, t in sorted(flow, key=lambda r: -r[4])]
    out["stations_month"] = last
    out["quality"] = json.loads((ROOT / "results/data_quality.json").read_text())
    (ROOT / "web").mkdir(exist_ok=True)
    (ROOT / "web/data.json").write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False))
    (ROOT / "results/alert_backtest.json").write_text(json.dumps(
        bt | {"alerts_fired": [{k: d[k] for k in ("date", "trips", "expected", "z", "tmax", "rain", "snow", "holiday")}
                               for d in out["days"] if d["alert"]]}, indent=2) + "\n")
    print(json.dumps(bt, indent=1))
    for d in out["days"]:
        if d["alert"]:
            print(d)
    print((ROOT / "web/data.json").stat().st_size)
