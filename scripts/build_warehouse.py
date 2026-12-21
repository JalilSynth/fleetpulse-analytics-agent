"""Build the DuckDB warehouse from the Parquet files and run data-quality checks."""
import argparse
import json
from pathlib import Path

import duckdb
import holidays

ROOT = Path(__file__).resolve().parents[1]
START, END = "2024-12-01", "2026-11-30"

CHECKS = {
    "trips": "SELECT count(*) FROM trips",
    "stations": "SELECT count(*) FROM stations",
    "days_without_trips": "SELECT count(*) FROM calendar c WHERE NOT EXISTS (FROM trips t WHERE t.trip_date = c.date)",
    "days_without_weather": "SELECT count(*) FROM calendar WHERE temp_max_c IS NULL OR rain_mm IS NULL",
    "trips_unknown_start_station": "SELECT count(*) FROM trips WHERE start_station_id IS NULL",
    "trips_without_end_station": "SELECT count(*) FROM trips WHERE end_station_id IS NULL",
    "trips_unknown_duration": "SELECT count(*) FROM trips WHERE duration_min IS NULL",
    "duplicate_station_names": "SELECT count(*) FROM (SELECT 1 FROM stations GROUP BY station_name HAVING count(*) > 1)",
}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    a = ap.parse_args()
    db = a.data / "warehouse.duckdb"
    db.unlink(missing_ok=True)
    con = duckdb.connect(str(db), config={"memory_limit": "8GB", "temp_directory": str(a.data / "tmp")})
    us = holidays.US(years=[2024, 2025, 2026], observed=False)
    hol = ", ".join(f"(DATE '{d}', '{n.replace(chr(39), chr(39) * 2)}')" for d, n in sorted(us.items()))
    sql = (ROOT / "src/fleetpulse/warehouse.sql").read_text()
    for k, v in {"parquet": a.data / "parquet/*.parquet", "weather": a.data / "weather.csv",
                 "start": START, "end": END, "holidays": hol}.items():
        sql = sql.replace("{" + k + "}", str(v))
    con.execute(sql)
    report = {k: con.execute(q).fetchone()[0] for k, q in CHECKS.items()}
    con.close()
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/data_quality.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2), f"\n{db} {db.stat().st_size / 1e9:.2f} GB")
