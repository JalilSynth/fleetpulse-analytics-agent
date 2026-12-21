"""Guardrails for SQL written by the model: one read-only SELECT over known tables, bounded in time and rows."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

TABLES = {"trips", "stations", "calendar"}
FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Copy,
             exp.Attach, exp.Detach, exp.Pragma, exp.Set, exp.Merge, exp.TruncateTable, exp.Use)
# Table functions and settings readers that reach outside the three tables.
BLOCKED_FUNCTIONS = ("read_", "glob", "parquet_", "duckdb_", "pragma_", "getenv", "current_setting", "sniff_",
                     "query", "query_table", "iceberg_", "sqlite_", "postgres_", "mysql_", "http_", "which_secret")


class GuardError(ValueError):
    pass


def check_sql(sql: str) -> str:
    try:
        parsed = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as e:
        raise GuardError(f"SQL does not parse: {str(e).splitlines()[0][:200]}") from e
    if len(parsed) != 1:
        raise GuardError("Exactly one statement is allowed.")
    tree = parsed[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)) or tree.find(*FORBIDDEN):
        raise GuardError("Only SELECT queries are allowed.")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        if isinstance(t.this, exp.Func):
            continue  # checked below by function name
        if t.db or t.catalog:
            raise GuardError(f"Table '{t.sql()}' is not allowed; use {', '.join(sorted(TABLES))}.")
        if t.name.lower() not in TABLES | ctes:
            raise GuardError(f"Unknown table '{t.name}'. Available: {', '.join(sorted(TABLES))}.")
    for f in tree.find_all(exp.Func):
        name = (f.name if isinstance(f, exp.Anonymous) else f.sql_name()).lower()
        if name.startswith(BLOCKED_FUNCTIONS):
            raise GuardError(f"Function '{name}' is not allowed.")
    return sql.strip().rstrip(";")


@dataclass
class Result:
    columns: list[str]
    rows: list[tuple]
    truncated: bool = False


class Warehouse:
    """Read-only connection. External file and network access is off at the engine level as a second barrier."""

    def __init__(self, path: str | Path, timeout_s: float = 30, max_rows: int = 1000):
        self.con = duckdb.connect(str(path), read_only=True, config={"memory_limit": "5GB"})
        self.con.execute("SET enable_external_access = false; SET lock_configuration = true")
        self.timeout_s, self.max_rows = timeout_s, max_rows

    def station_names(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT station_name FROM stations").fetchall()]

    def run(self, sql: str) -> Result:
        cur = self.con.cursor()
        timer = threading.Timer(self.timeout_s, cur.interrupt)
        timer.start()
        try:
            cur.execute(sql)
            rows = cur.fetchmany(self.max_rows + 1)
            cols = [d[0] for d in cur.description]
        except duckdb.InterruptException as e:
            raise GuardError(f"Query stopped after {self.timeout_s:.0f} s.") from e
        except duckdb.Error as e:
            raise GuardError(str(e).split("\n\n")[0][:300]) from e
        finally:
            timer.cancel()
            cur.close()
        return Result(cols, rows[: self.max_rows], len(rows) > self.max_rows)

    def run_untrusted(self, sql: str) -> Result:
        return self.run(check_sql(sql))
