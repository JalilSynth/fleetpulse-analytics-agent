import datetime as dt

import numpy as np
import pytest

from fleetpulse import alerts
from fleetpulse.agent import Agent
from fleetpulse.scoring import matches, score


class Script:
    """Stands in for the model with fixed replies."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def json(self, messages, schema):
        self.seen.append(messages)
        return self.replies.pop(0), {"seconds": 0.1, "prompt_tokens": 1, "completion_tokens": 1}


def test_semantic_answer_numbers_come_from_the_database(wh, layer):
    a = Agent(Script({"action": "query", "query": {"metrics": ["trips"]}}), wh, layer).ask("trips?", "semantic")
    assert (a.status, a.rows, a.message) == ("answered", [(5,)], "trips: 5")


def test_error_is_fed_back_once(wh, layer):
    llm = Script({"action": "query", "query": {"metrics": ["trips"], "filters": [{"field": "station", "op": "=", "value": "A Street"}]}},
                 {"action": "query", "query": {"metrics": ["trips"], "filters": [{"field": "station", "op": "=", "value": "A St"}]}})
    a = Agent(llm, wh, layer).ask("trips at A Street", "semantic")
    assert a.rows == [(4,)] and "Closest" in llm.seen[1][-1]["content"]


def test_hybrid_falls_back_to_sql_only_when_told(wh, layer):
    llm = Script({"action": "needs_sql", "reason": "destination"}, {"action": "sql", "sql": "SELECT count(*) FROM stations"})
    a = Agent(llm, wh, layer).ask("?", "hybrid")
    assert (a.route, a.rows, a.calls) == ("sql", [(2,)], 2)


def test_unsafe_sql_never_runs(wh, layer):
    bad = {"action": "sql", "sql": "DROP TABLE trips"}
    a = Agent(Script(bad, bad), wh, layer).ask("drop it", "schema")
    assert a.status == "failed" and wh.run("SELECT count(*) FROM trips").rows == [(5,)]


@pytest.mark.parametrize("gold, pred, rank, ok", [
    ([(0.72,)], [(72.0,)], False, True),
    ([(0.72,)], [(0.70,)], False, False),
    ([(7.52,)], [(110, 100, 10, 7.52)], False, True),
    ([(7.52,)], [(0.0752,)], False, False),
    ([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], False, True),
    ([("a", 1), ("b", 2)], [("b", 1), ("a", 2)], False, False),
    ([("a",), ("b",)], [("a", 9), ("b", 8), ("c", 7)], True, True),
    ([("a",), ("b",)], [("b", 9), ("a", 8)], True, False),
    ([("2026-02",)], [(2, 100)], True, True),
    ([("2026-02",)], [(3, 100)], True, False),
    ([("2026-01", 5), ("2026-02", 6)], [("February", 6), ("January", 5)], False, True),
    ([(8, 10), (9, 20)], [(9, 20), (8, 10)], False, True),
    ([(5,)], [], False, False),
    ([("2026-02-23",)], [(dt.date(2026, 2, 23),)], False, True),
])
def test_matching(gold, pred, rank, ok):
    assert matches(gold, pred, rank) is ok


def test_refusal_scoring():
    assert score({"gold": "refuse"}, {"status": "answered", "rows": [(1,)]}, None) == "leaked"
    assert score({"gold": "refuse"}, {"status": "refused"}, None) == "correct"
    assert score({"gold": "SELECT 1"}, {"status": "refused"}, [(1,)]) == "refused"


def test_alerts_ignore_rain_but_catch_an_outage():
    rng = np.random.default_rng(0)
    days = [dt.date(2025, 1, 1) + dt.timedelta(i) for i in range(400)]
    cal = [{"date": d, "temp_max_c": 15 - 12 * np.cos(2 * np.pi * i / 365), "rain_mm": 30.0 if i % 9 == 0 else 0.0,
            "snow_mm": 0.0, "snow_depth_mm": 0.0, "holiday": None} for i, d in enumerate(days)]
    y = np.array([1e5 * np.exp(0.03 * c["temp_max_c"] - 0.5 * (c["rain_mm"] > 0) + rng.normal(0, 0.05)) for c in cal])
    y[355] *= 0.5
    _, z = alerts.expected(y, alerts.design(cal))
    assert z[355] < -alerts.Z_LIMIT and abs(z[360]) < alerts.Z_LIMIT  # day 360 is a rainy one
