import datetime as dt

import duckdb
import pytest

from fleetpulse.guard import Warehouse
from fleetpulse.semantic import SemanticLayer


@pytest.fixture(scope="session")
def wh(tmp_path_factory):
    """A tiny warehouse with hand-checkable numbers, so tests run without the 92M-row download."""
    p = tmp_path_factory.mktemp("db") / "w.duckdb"
    c = duckdb.connect(str(p))
    c.execute("""CREATE TABLE trips(trip_date DATE, start_hour UTINYINT, bike_type TEXT, rider_type TEXT,
                 start_station_id TEXT, end_station_id TEXT, duration_min FLOAT, is_incident BOOLEAN)""")
    c.execute("CREATE TABLE stations(station_id TEXT, station_name TEXT, lat DOUBLE, lng DOUBLE, first_trip_date DATE, last_trip_date DATE)")
    c.execute("""CREATE TABLE calendar(date DATE, year INT, month INT, year_month TEXT, weekday TEXT, is_weekend BOOLEAN, holiday TEXT,
                 temp_max_c DOUBLE, temp_min_c DOUBLE, rain_mm DOUBLE, snow_mm DOUBLE, snow_depth_mm DOUBLE)""")
    c.execute("INSERT INTO stations VALUES ('0001.01','A St',0,0,NULL,NULL),('0002.02','B''s Ave',0,0,NULL,NULL)")
    for d, rain in ((dt.date(2025, 10, 4), 0), (dt.date(2026, 10, 3), 0), (dt.date(2026, 10, 5), 20)):
        c.execute("INSERT INTO calendar VALUES (?,?,?,?,?,?,NULL,20,10,?,0,0)",
                  [d, d.year, d.month, f"{d:%Y-%m}", f"{d:%A}", d.weekday() >= 5, rain])
    T = [("2025-10-04", 8, "classic", "member", "0001.01", "0002.02", 10, False),
         ("2025-10-04", 9, "electric", "member", "0001.01", "0001.01", 5, False),
         ("2026-10-03", 8, "electric", "member", "0001.01", "0002.02", 6, False),
         ("2026-10-03", 8, "electric", "casual", "0001.01", "0002.02", 20, False),
         ("2026-10-05", 17, "electric", "casual", "0002.02", None, 2000, True)]
    c.executemany("INSERT INTO trips VALUES (?,?,?,?,?,?,?,?)", T)
    c.close()
    return Warehouse(p)


@pytest.fixture
def layer(wh):
    return SemanticLayer(station_names=wh.station_names())
