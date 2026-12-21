-- Star schema for Citi Bike operations. {parquet} and {weather} are filled in by build_warehouse.py.

-- Station ids arrive damaged in the source: "7883.10" is sometimes written "7883.1" (read as a float
-- upstream) and a few carry a trailing "_". Both spellings share one station name, so they are merged.
CREATE OR REPLACE MACRO clean_station_id(id) AS
  CASE WHEN regexp_matches(rtrim(trim(id), '_'), '^\d{4}\.\d$') THEN rtrim(trim(id), '_') || '0'
       ELSE rtrim(trim(id), '_') END;

CREATE OR REPLACE TEMP TABLE obs AS
  SELECT clean_station_id(start_station_id) AS station_id, trim(start_station_name) AS name,
         count(*) AS n, median(start_lat) AS lat, median(start_lng) AS lng,
         min(started_at)::DATE AS first_seen, max(started_at)::DATE AS last_seen
  FROM read_parquet('{parquet}') WHERE start_station_id IS NOT NULL GROUP BY 1, 2;

-- Depots, labs and demo docks (SYS038, "Lab - NYC", "LA Metro Demo 1") are not public stations.
CREATE OR REPLACE TABLE stations AS
  SELECT station_id, arg_max(name, n) AS station_name, round(arg_max(lat, n), 5) AS lat,
         round(arg_max(lng, n), 5) AS lng, min(first_seen) AS first_trip_date, max(last_seen) AS last_trip_date
  FROM obs WHERE regexp_matches(station_id, '^\d{4}\.\d{2}$') GROUP BY 1 ORDER BY 1;

CREATE OR REPLACE TABLE trips AS
  SELECT started_at::DATE AS trip_date,
         hour(started_at)::UTINYINT AS start_hour,
         CASE rideable_type WHEN 'electric_bike' THEN 'electric' ELSE 'classic' END AS bike_type,
         member_casual AS rider_type,
         s.station_id AS start_station_id,
         e.station_id AS end_station_id,
         -- Wall-clock times: trips across the autumn clock change can come out negative. Those are unknown, not zero.
         CASE WHEN ended_at > started_at THEN round(date_diff('second', started_at, ended_at) / 60.0, 2)::FLOAT END
           AS duration_min,
         (t.end_station_id IS NULL OR date_diff('second', started_at, ended_at) >= 86400) AS is_incident
  FROM read_parquet('{parquet}') t
  LEFT JOIN stations s ON s.station_id = clean_station_id(t.start_station_id)
  LEFT JOIN stations e ON e.station_id = clean_station_id(t.end_station_id)
  WHERE started_at >= DATE '{start}' AND started_at < DATE '{end}' + INTERVAL 1 DAY
  ORDER BY trip_date;

CREATE OR REPLACE TABLE calendar AS
  WITH w AS (
    SELECT strptime(column1, '%Y%m%d')::DATE AS date, column2 AS element, column3::DOUBLE / 10 AS v
    FROM read_csv('{weather}', header = false, skip = 1, all_varchar = true)
    WHERE column2 IN ('TMAX', 'TMIN', 'PRCP', 'SNOW', 'SNWD') AND column5 IS NULL),
  h(date, holiday) AS (VALUES {holidays})
  SELECT d::DATE AS date, year(d)::INT AS year, month(d)::INT AS month, strftime(d, '%Y-%m') AS year_month,
         dayname(d) AS weekday, isodow(d) >= 6 AS is_weekend, any_value(h.holiday) AS holiday,
         round(max(v) FILTER (element = 'TMAX'), 1) AS temp_max_c,
         round(max(v) FILTER (element = 'TMIN'), 1) AS temp_min_c,
         round(max(v) FILTER (element = 'PRCP'), 1) AS rain_mm,
         round(max(v) FILTER (element = 'SNOW') * 10, 0) AS snow_mm,
         round(coalesce(max(v) FILTER (element = 'SNWD'), 0) * 10, 0) AS snow_depth_mm
  FROM range(DATE '{start}', DATE '{end}' + INTERVAL 1 DAY, INTERVAL 1 DAY) r(d)
  LEFT JOIN w ON w.date = d::DATE LEFT JOIN h ON h.date = d::DATE
  GROUP BY d ORDER BY d;
