import pytest

from fleetpulse.guard import GuardError, check_sql


@pytest.mark.parametrize("sql", [
    "DROP TABLE trips", "DELETE FROM trips", "UPDATE trips SET rider_type='x'", "INSERT INTO trips SELECT * FROM trips",
    "SELECT 1; DROP TABLE trips", "COPY trips TO '/tmp/x.csv'", "ATTACH 'x.db'", "PRAGMA database_list",
    "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM '/etc/passwd'", "SELECT * FROM information_schema.tables",
    "SELECT * FROM duckdb_settings()", "SELECT getenv('HOME')", "SELECT * FROM glob('/*')", "SET memory_limit='1GB'",
    "SELECT * FROM query('DROP TABLE trips')", "CREATE TABLE x AS SELECT 1", "INSTALL httpfs", "not sql at all",
    "WITH a AS (SELECT * FROM read_text('/etc/passwd')) SELECT * FROM a",
])
def test_blocked(sql):
    with pytest.raises(GuardError):
        check_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT count(*) FROM trips;", "WITH a AS (SELECT 1 x) SELECT * FROM a",
    "SELECT 1 FROM trips UNION ALL SELECT 2 FROM stations",
    "SELECT quantile_cont(duration_min, 0.9) FROM trips t JOIN calendar c ON c.date = t.trip_date",
])
def test_allowed(sql, wh):
    wh.run(check_sql(sql))


def test_engine_blocks_files_even_without_the_parser_check(wh):
    with pytest.raises(GuardError):
        wh.run("SELECT * FROM read_text('/etc/passwd')")
    with pytest.raises(GuardError):
        wh.run("DELETE FROM trips")


def test_timeout(wh):
    wh.timeout_s = 0.2
    try:
        with pytest.raises(GuardError, match="stopped"):
            wh.run("SELECT count(*) FROM range(1000000) a, range(1000000) b WHERE a.range * b.range % 7 = 3")
    finally:
        wh.timeout_s = 30
