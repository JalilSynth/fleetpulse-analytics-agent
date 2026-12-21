"""Download Citi Bike NYC trip files and NOAA Central Park weather, convert to Parquet.

Sources (both official and public):
  https://s3.amazonaws.com/tripdata          Citi Bike system data (Lyft)
  https://noaa-ghcn-pds.s3.amazonaws.com     NOAA GHCN-Daily, station USW00094728

Raw trips are not redistributed in this repo (Citi Bike data licence); run this to rebuild them.
"""
import argparse
import shutil
import tempfile
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

TRIPS = "https://s3.amazonaws.com/tripdata/{m}-citibike-tripdata.zip"
WEATHER = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/USW00094728.csv"


def months(start: str, end: str) -> list[str]:
    y, m = int(start[:4]), int(start[4:])
    out = []
    while f"{y}{m:02d}" <= end:
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def fetch(url: str, dest: Path, tries: int = 4) -> None:
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
                want = r.headers.get("Content-Length")
            if want and dest.stat().st_size != int(want):
                raise OSError(f"short read: {dest.stat().st_size} of {want}")
            return
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(2 ** (i + 1))


def extract_csvs(zpath: Path, out: Path) -> int:
    """Flatten every trip CSV (some months nest zips), skipping macOS resource forks."""
    n = 0
    with zipfile.ZipFile(zpath) as z:
        for name in z.namelist():
            base = Path(name).name
            if "__MACOSX" in name or base.startswith("._"):
                continue
            if base.endswith(".csv"):
                with z.open(name) as src, open(out / f"{zpath.stem}_{n}.csv", "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                n += 1
            elif base.endswith(".zip"):
                inner = out / base
                with z.open(name) as src, open(inner, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                n += extract_csvs(inner, out)
                inner.unlink()
    return n


def convert(month: str, data: Path) -> str:
    dest = data / "parquet" / f"{month}.parquet"
    if dest.exists():
        return f"{month} cached"
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        t = Path(tmp)
        fetch(TRIPS.format(m=month), t / f"{month}.zip")
        csvs = t / "csv"
        csvs.mkdir()
        n = extract_csvs(t / f"{month}.zip", csvs)
        part = t / "out.parquet"
        con = duckdb.connect(config={"threads": 2, "memory_limit": "3GB", "temp_directory": str(t)})
        rows = con.execute(f"""
            COPY (SELECT ride_id, rideable_type, member_casual,
                         try_cast(started_at AS TIMESTAMP) AS started_at,
                         try_cast(ended_at AS TIMESTAMP) AS ended_at,
                         start_station_id, start_station_name, end_station_id, end_station_name,
                         try_cast(start_lat AS DOUBLE) AS start_lat, try_cast(start_lng AS DOUBLE) AS start_lng,
                         '{month}' AS file_month
                  FROM read_csv('{csvs}/*.csv', all_varchar=true, union_by_name=true, header=true))
            TO '{part}' (FORMAT parquet, COMPRESSION zstd)""").fetchone()[0]
        con.close()
        part.rename(dest)
    return f"{month} files={n} rows={rows:,}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="202412")
    ap.add_argument("--end", default="202611")
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    (a.data / "parquet").mkdir(parents=True, exist_ok=True)
    fetch(WEATHER, a.data / "weather.csv")
    with ThreadPoolExecutor(a.workers) as ex:
        for msg in ex.map(lambda m: convert(m, a.data), months(a.start, a.end)):
            print(msg, flush=True)
