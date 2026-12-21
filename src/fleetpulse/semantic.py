"""Semantic layer: turns a small, validated metric request into SQL. The model never writes these joins."""
from __future__ import annotations

import datetime as dt
import difflib
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

MODEL_PATH = Path(__file__).resolve().parents[2] / "semantic" / "model.yml"
OPS = {"=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "in": "IN"}
MAX_ROWS = 1000


class SemanticError(ValueError):
    """The request does not fit the governed model. The message is written for the agent to act on."""


class Filter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    op: Literal["=", "!=", ">", ">=", "<", "<=", "in"] = "="
    value: str | int | float | list[str | int | float]


class Period(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: dt.date
    end_date: dt.date


class MetricQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metrics: list[str] = Field(min_length=1)
    group_by: list[str] = []
    filters: list[Filter] = []
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    compare_to: Period | None = None
    order_by: str | None = None
    descending: bool = True
    limit: int | None = Field(default=None, ge=1, le=MAX_ROWS)


def literal(v: Any) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


class SemanticLayer:
    def __init__(self, path: Path = MODEL_PATH, station_names: list[str] | None = None):
        self.model = yaml.safe_load(Path(path).read_text())
        self.metrics: dict = self.model["metrics"]
        self.dimensions: dict = self.model["dimensions"]
        self.start: dt.date = self.model["data_window"]["start"]
        self.end: dt.date = self.model["data_window"]["end"]
        self.station_names = station_names or []

    @cached_property
    def _stations_by_key(self) -> dict[str, str]:
        return {n.casefold(): n for n in self.station_names}

    def describe(self) -> str:
        lines = [f"Data window: {self.start} to {self.end}.", "Metrics:"]
        for k, m in self.metrics.items():
            lines.append(f"- {k}: {m['description']} Also called: {', '.join(m['synonyms'])}.")
        lines.append("Dimensions (for group_by and filters):")
        lines += [f"- {k}: {d['description']}" for k, d in self.dimensions.items()]
        lines.append("Not in the data: " + "; ".join(self.model["not_available"]) + ".")
        return "\n".join(lines)

    # -- validation -----------------------------------------------------------------------------------
    def _known(self, name: str, pool: dict, kind: str) -> str:
        if name not in pool:
            raise SemanticError(f"Unknown {kind} '{name}'. Valid: {', '.join(pool)}.")
        return name

    def _station(self, value: str) -> str:
        if not self.station_names:
            return value
        hit = self._stations_by_key.get(value.casefold())
        if hit:
            return hit
        near = difflib.get_close_matches(value.casefold(), list(self._stations_by_key), n=4, cutoff=0.5)
        names = ", ".join(f"'{self._stations_by_key[n]}'" for n in near)
        raise SemanticError(f"No station named '{value}'." + (f" Closest: {names}." if names else ""))

    def _filter(self, f: Filter) -> str:
        self._known(f.field, self.dimensions, "dimension")
        if (f.op == "in") != isinstance(f.value, list):
            raise SemanticError(f"Filter on '{f.field}': use a list with 'in' and a single value otherwise.")
        values = f.value if isinstance(f.value, list) else [f.value]
        if not values:
            raise SemanticError(f"Filter on '{f.field}' has an empty list.")
        if f.field == "station":
            values = [self._station(str(v)) for v in values]
        rhs = ", ".join(literal(v) for v in values)
        return f"{self.dimensions[f.field]['sql']} {OPS[f.op]} " + (f"({rhs})" if f.op == "in" else rhs)

    def _window(self, start: dt.date | None, end: dt.date | None, strict: bool = False) -> tuple[dt.date, dt.date]:
        s, e = start or self.start, end or self.end
        if s > e:
            raise SemanticError(f"start_date {s} is after end_date {e}.")
        # "2026" while the data ends in November means the year so far. A comparison must not be shortened silently.
        if e < self.start or s > self.end or (strict and (s < self.start or e > self.end)):
            raise SemanticError(f"Data covers {self.start} to {self.end}; asked for {s} to {e}.")
        return max(s, self.start), min(e, self.end)

    def note(self, q: MetricQuery) -> str:
        """Tell the reader when the period asked for is only partly covered."""
        s, e = q.start_date or self.start, q.end_date or self.end
        return f"Data covers {self.start} to {self.end}, so the period is partial." if s < self.start or e > self.end else ""

    def _lint(self, q: MetricQuery) -> None:
        """Requests that would run but cannot mean what was asked. Better an error than a plausible wrong number."""
        if any(f.field == "date" for f in q.filters):
            raise SemanticError("Do not filter on 'date'; set start_date and end_date (both inclusive) instead.")
        fixed = [f.field for f in q.filters if f.op == "="]
        for f in fixed:
            if fixed.count(f) > 1:
                raise SemanticError(f"Two '=' filters on '{f}' can never both hold. Use one filter with op 'in' and a list.")
            if f in q.group_by:
                raise SemanticError(f"Grouping by '{f}' while fixing it to one value gives a single group. To compare "
                                    f"values of '{f}', keep the group_by and use op 'in' with every value, or drop the filter.")
        if q.compare_to:
            if {"month", "year"} & {f.field for f in q.filters}:
                raise SemanticError("With compare_to, set the two periods only with the dates; remove the month or year filters.")
            if not q.start_date or not q.end_date:
                raise SemanticError("compare_to needs start_date and end_date for the later period.")
            if q.compare_to.start_date >= q.start_date:
                raise SemanticError("start_date and end_date must be the later period and compare_to the earlier one; swap them.")

    # -- compilation ----------------------------------------------------------------------------------
    def compile(self, q: MetricQuery) -> str:
        for m in q.metrics:
            self._known(m, self.metrics, "metric")
        for g in q.group_by:
            self._known(g, self.dimensions, "dimension")
        if len(set(q.metrics)) != len(q.metrics) or len(set(q.group_by)) != len(q.group_by):
            raise SemanticError("Repeated metric or dimension.")
        if q.order_by and q.order_by not in q.metrics + q.group_by:
            raise SemanticError(f"order_by must be one of the requested columns: {', '.join(q.metrics + q.group_by)}.")
        self._lint(q)
        win = self._window(q.start_date, q.end_date, strict=q.compare_to is not None)
        conds = [self._filter(f) for f in q.filters]
        if q.compare_to:
            return self._compile_compare(q, win, conds)
        return self._select(q, win, conds) + self._tail(q)

    def _tail(self, q: MetricQuery, default: str | None = None) -> str:
        if not q.group_by:
            return ""
        time_dims = [g for g in q.group_by if g in ("date", "month", "year", "hour")]
        if q.order_by:
            order = f"{q.order_by} {'DESC' if q.descending else 'ASC'} NULLS LAST"
        elif time_dims and not q.limit:
            order = ", ".join(time_dims)
        else:
            order = f"{default or q.metrics[0]} {'DESC' if q.descending else 'ASC'} NULLS LAST"
        ties = "".join(f", {g}" for g in q.group_by if g not in order)
        return f"\nORDER BY {order}{ties}\nLIMIT {q.limit or MAX_ROWS}"

    def _select(self, q: MetricQuery, win: tuple, conds: list[str]) -> str:
        if any(self.metrics[m].get("kind") == "station_flow" for m in q.metrics):
            return self._station_flow(q, win, conds)
        dims = [f"{self.dimensions[g]['sql']} AS {g}" for g in q.group_by]
        cols = dims + [f"{self.metrics[m]['sql']} AS {m}" for m in q.metrics]
        used = " ".join(cols + conds)
        joins = ""
        if "c." in used:
            joins += "\nJOIN calendar c ON c.date = t.trip_date"
        if "s." in used:
            joins += "\nJOIN stations s ON s.station_id = t.start_station_id"
        where = [f"t.trip_date BETWEEN DATE '{win[0]}' AND DATE '{win[1]}'"] + conds
        sql = "SELECT " + ",\n       ".join(cols) + f"\nFROM trips t{joins}\nWHERE " + "\n  AND ".join(where)
        return sql + ("\nGROUP BY ALL" if dims else "")

    def _station_flow(self, q: MetricQuery, win: tuple, conds: list[str]) -> str:
        if q.metrics != ["net_outflow"]:
            raise SemanticError("net_outflow cannot be combined with other metrics; ask for it on its own.")
        stations = [f for f in q.filters if f.field == "station"]
        if q.group_by != ["station"] and not (stations and not q.group_by):
            raise SemanticError("net_outflow only works with group_by ['station'], or with a station filter.")
        other = [self._filter(f) for f in q.filters if f.field != "station"]
        where = "\n    AND ".join([f"t.trip_date BETWEEN DATE '{win[0]}' AND DATE '{win[1]}'"] + other)
        cal = "\n    JOIN calendar c ON c.date = t.trip_date" if any("c." in c for c in other) else ""
        having = "".join(f"\nWHERE {self._filter(f)}" if i == 0 else f" AND {self._filter(f)}" for i, f in enumerate(stations))
        dim = "s.station_name AS station, " if q.group_by else ""
        return (f"WITH flow AS (\n    SELECT t.start_station_id AS id, 1 AS n FROM trips t{cal}\n    WHERE {where}\n"
                f"    UNION ALL\n    SELECT t.end_station_id, -1 FROM trips t{cal}\n    WHERE {where})\n"
                f"SELECT {dim}sum(f.n)::BIGINT AS net_outflow\nFROM flow f JOIN stations s ON s.station_id = f.id{having}"
                + ("\nGROUP BY ALL" if q.group_by else ""))

    def _compile_compare(self, q: MetricQuery, win: tuple, conds: list[str]) -> str:
        if len(q.metrics) != 1:
            raise SemanticError("compare_to works with exactly one metric.")
        if {"date", "month", "year"} & set(q.group_by):
            raise SemanticError("compare_to already compares two periods; do not group by date, month or year.")
        m = q.metrics[0]
        prev = self._window(q.compare_to.start_date, q.compare_to.end_date, strict=True)
        keys = ", ".join(q.group_by)
        join = f"FULL JOIN previous b USING ({keys})" if keys else "CROSS JOIN previous b"
        if q.order_by and q.order_by not in q.group_by:
            q = q.model_copy(update={"order_by": "change"})
        return (f"WITH current AS (\n{self._select(q, win, conds)}\n),\nprevious AS (\n{self._select(q, prev, conds)}\n)\n"
                f"SELECT {keys + ', ' if keys else ''}a.{m} AS current, b.{m} AS previous,\n"
                f"       a.{m} - b.{m} AS change, round(100.0 * (a.{m} - b.{m}) / nullif(b.{m}, 0), 2) AS pct_change\n"
                f"FROM current a {join}" + self._tail(q, default="change"))
