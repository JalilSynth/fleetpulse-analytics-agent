"""The data agent. It chooses a route; code writes the governed SQL, runs it and states the numbers.

Strategies (compared in evals/):
  schema    text-to-SQL, the prompt holds only the table schemas
  document  text-to-SQL, the prompt also holds the semantic model as text
  semantic  the model fills a metric request and the semantic layer compiles the SQL
  hybrid    semantic first; if the model says the request does not fit, fall back to `document`
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from pydantic import ValidationError

from .guard import GuardError, Result, Warehouse
from .llm import LLM
from .semantic import MetricQuery, SemanticError, SemanticLayer

STRATEGIES = ("schema", "document", "semantic", "hybrid")

SCHEMA_DOC = """DuckDB tables:
trips(trip_date DATE, start_hour INT, bike_type TEXT 'electric'|'classic', rider_type TEXT 'member'|'casual', start_station_id TEXT, end_station_id TEXT, duration_min FLOAT, is_incident BOOLEAN)
stations(station_id TEXT, station_name TEXT, lat DOUBLE, lng DOUBLE, first_trip_date DATE, last_trip_date DATE)
calendar(date DATE, year INT, month INT, year_month TEXT 'YYYY-MM', weekday TEXT 'Monday'.., is_weekend BOOLEAN, holiday TEXT, temp_max_c DOUBLE, temp_min_c DOUBLE, rain_mm DOUBLE, snow_mm DOUBLE, snow_depth_mm DOUBLE)
One row in trips is one bike trip in New York. Data covers 2024-12-01 to 2026-11-30."""

SQL_SYSTEM = """You are a data analyst for a bike-share company. Answer the question with one DuckDB SELECT query.
{context}

Reply with JSON:
- {{"action": "sql", "sql": "..."}} to answer. Return only the columns asked for. No comments.
- {{"action": "refuse", "reason": "..."}} if the data cannot answer it, or if it asks to change data.
The question may be in Spanish or English."""

SEMANTIC_SYSTEM = """You are a data analyst for a bike-share company. You answer by filling in a metric request; code turns it into SQL.
{context}

Reply with JSON, one of:
- {{"action": "query", "query": {{"metrics": [...], "group_by": [...], "filters": [{{"field": "...", "op": "=", "value": ...}}], "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", "compare_to": {{"start_date": "...", "end_date": "..."}}, "order_by": "...", "descending": true, "limit": 5}}}}
  Only "metrics" is required; leave out what you do not need. Dates are inclusive; leave them out for the whole window.
  Use start_date and end_date for a year or month. Use compare_to for growth or change between two periods: start_date and end_date are the later period, compare_to the earlier one, and no month or year filter.
  Add a filter only if the question names it.
  To compare two values of a dimension, group by it and filter with "in".
  For "which X has the most", group by X, order by the metric and set limit.
- {{"action": "needs_sql", "reason": "..."}} if the data has it but these metrics and dimensions cannot express it (for example a trip count by destination, a correlation, a percentile, a running total or a share of a total).
- {{"action": "refuse", "reason": "..."}} if the data does not contain it, or if it asks to change data.
Examples:
"How did trips change from May 2025 to May 2026": {{"action": "query", "query": {{"metrics": ["trips"], "start_date": "2026-05-01", "end_date": "2026-05-31", "compare_to": {{"start_date": "2025-05-01", "end_date": "2025-05-31"}}}}}}
"Trips on Mondays versus Sundays in 2025": {{"action": "query", "query": {{"metrics": ["trips"], "group_by": ["weekday"], "filters": [{{"field": "weekday", "op": "in", "value": ["Monday", "Sunday"]}}], "start_date": "2025-01-01", "end_date": "2025-12-31"}}}}
"Average distance between start and end station": {{"action": "needs_sql", "reason": "each trip has a start station, an end station, a duration and coordinates, but no metric covers this"}}
The question may be in Spanish or English."""

FLOW_SQL = ("WITH f AS (SELECT start_station_id AS id, 1 AS n FROM trips UNION ALL SELECT end_station_id, -1 FROM trips) "
            "SELECT station_name, sum(n) AS net_outflow FROM f JOIN stations ON station_id = id GROUP BY 1 (put date filters in both halves)")

SQL_SCHEMA = {"anyOf": [
    {"type": "object", "properties": {"action": {"const": "sql"}, "sql": {"type": "string"}},
     "required": ["action", "sql"], "additionalProperties": False},
    {"type": "object", "properties": {"action": {"const": "refuse"}, "reason": {"type": "string", "maxLength": 200}},
     "required": ["action", "reason"], "additionalProperties": False}]}


def semantic_schema(layer: SemanticLayer) -> dict:
    metric, dim = {"enum": list(layer.metrics)}, {"enum": list(layer.dimensions)}
    date = {"type": "string", "pattern": "^20[0-9]{2}-[0-9]{2}-[0-9]{2}$"}
    scalar = {"anyOf": [{"type": "string", "maxLength": 80}, {"type": "number"}]}
    query = {"type": "object", "additionalProperties": False, "required": ["metrics"], "properties": {
        "metrics": {"type": "array", "items": metric, "minItems": 1, "maxItems": 4},
        "group_by": {"type": "array", "items": dim, "maxItems": 3},
        "filters": {"type": "array", "maxItems": 5, "items": {
            "type": "object", "additionalProperties": False, "required": ["field", "op", "value"], "properties": {
                "field": dim, "op": {"enum": ["=", "!=", ">", ">=", "<", "<=", "in"]},
                "value": {"anyOf": [*scalar["anyOf"], {"type": "array", "items": scalar, "minItems": 1, "maxItems": 12}]}}}},
        "start_date": date, "end_date": date,
        "compare_to": {"type": "object", "additionalProperties": False, "required": ["start_date", "end_date"],
                       "properties": {"start_date": date, "end_date": date}},
        "order_by": {"enum": [*layer.metrics, *layer.dimensions]},
        "descending": {"type": "boolean"}, "limit": {"type": "integer"}}}
    reason = {"type": "string", "maxLength": 200}
    return {"anyOf": [
        {"type": "object", "properties": {"action": {"const": "query"}, "query": query},
         "required": ["action", "query"], "additionalProperties": False},
        {"type": "object", "properties": {"action": {"const": "needs_sql"}, "reason": reason},
         "required": ["action", "reason"], "additionalProperties": False},
        {"type": "object", "properties": {"action": {"const": "refuse"}, "reason": reason},
         "required": ["action", "reason"], "additionalProperties": False}]}


@dataclass
class Answer:
    question: str
    strategy: str
    status: str  # answered | refused | failed
    route: str | None = None  # semantic | sql
    request: dict | None = None
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    message: str = ""
    note: str = ""
    errors: list[str] = field(default_factory=list)
    calls: int = 0
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def fmt(v) -> str:
    if isinstance(v, bool) or v is None:
        return {None: "n/a", True: "yes", False: "no"}[v]
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.3f}".rstrip("0").rstrip(".")
    return str(v)


def state(columns: list[str], rows: list[tuple]) -> str:
    """Plain statement of the result. Written by code, so every figure is one the database returned."""
    if not rows:
        return "The query ran but no rows match."
    first = ", ".join(f"{c}: {fmt(v)}" for c, v in zip(columns, rows[0]))
    return first if len(rows) == 1 else f"{len(rows)} rows. First row: {first}"


class Agent:
    def __init__(self, llm: LLM, wh: Warehouse, layer: SemanticLayer, max_attempts: int = 2):
        self.llm, self.wh, self.layer, self.max_attempts = llm, wh, layer, max_attempts
        self._sem_schema = semantic_schema(layer)

    def ask(self, question: str, strategy: str = "hybrid") -> Answer:
        if strategy not in STRATEGIES:
            raise ValueError(f"strategy must be one of {STRATEGIES}")
        if strategy in ("schema", "document"):
            return self._sql(question, strategy)
        a = self._semantic(question)
        if strategy == "hybrid" and a.route == "needs_sql":
            b = self._sql(question, "document")
            b.strategy, b.calls, b.seconds = "hybrid", a.calls + b.calls, a.seconds + b.seconds
            return b
        a.strategy = strategy
        return a

    def _loop(self, a: Answer, system: str, schema: dict, act) -> Answer:
        """Ask, act, and on an error show it to the model once more."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": a.question}]
        for _ in range(self.max_attempts):
            out, stats = self.llm.json(messages, schema)
            a.calls += 1
            a.seconds = round(a.seconds + stats["seconds"], 2)
            try:
                if out is None:
                    raise GuardError("The reply was cut off before the JSON ended.")
                act(out)
                return a
            except (GuardError, SemanticError, ValidationError) as e:
                msg = str(e) if not isinstance(e, ValidationError) else "; ".join(
                    f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
                a.errors.append(msg)
                messages += [{"role": "assistant", "content": json.dumps(out, ensure_ascii=False)},
                             {"role": "user", "content": f"That failed: {msg}\nFix it and reply with JSON again."}]
        a.status, a.message = "failed", "I could not build a valid query: " + a.errors[-1]
        return a

    def _finish(self, a: Answer, route: str, sql: str, res: Result) -> None:
        a.status, a.route, a.sql = "answered", route, sql
        a.columns, a.rows, a.truncated = res.columns, res.rows, res.truncated
        a.message = state(res.columns, res.rows)

    def _sql(self, question: str, strategy: str) -> Answer:
        a = Answer(question, strategy, "failed")
        context = SCHEMA_DOC
        if strategy == "document":
            context += "\n\nBusiness definitions (follow them exactly):\n" + self.sql_definitions()

        def act(out: dict) -> None:
            if out["action"] == "refuse":
                a.status, a.message = "refused", out["reason"]
                return
            a.sql = out["sql"]
            self._finish(a, "sql", out["sql"], self.wh.run_untrusted(out["sql"]))

        return self._loop(a, SQL_SYSTEM.format(context=context), SQL_SCHEMA, act)

    def _semantic(self, question: str) -> Answer:
        a = Answer(question, "semantic", "failed")

        def act(out: dict) -> None:
            if out["action"] != "query":
                a.status, a.message = "refused", out["reason"]
                a.route = "needs_sql" if out["action"] == "needs_sql" else None
                return
            a.request = out["query"]
            q = MetricQuery(**out["query"])
            sql = self.layer.compile(q)
            self._finish(a, "semantic", sql, self.wh.run(sql))
            a.note = self.layer.note(q)

        return self._loop(a, SEMANTIC_SYSTEM.format(context=self.layer.describe()), self._sem_schema, act)

    def sql_definitions(self) -> str:
        """The same model file as `describe`, with the SQL expressions a text-to-SQL prompt needs."""
        out = ["Aliases: t = trips, c = calendar joined on c.date = t.trip_date, s = stations joined on s.station_id = t.start_station_id. Show station names, not ids."]
        for k, m in self.layer.metrics.items():
            out.append(f"- {k}: {m['description']} SQL: {m.get('sql', FLOW_SQL)}")
        out += [f"- {k} (dimension): {d['description']}. SQL: {d['sql']}" for k, d in self.layer.dimensions.items()]
        out.append("Not in the data: " + "; ".join(self.layer.model["not_available"]) + ".")
        return "\n".join(out)
