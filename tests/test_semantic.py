import pytest

from fleetpulse.semantic import MetricQuery, SemanticError


def run(wh, layer, **q):
    return wh.run(layer.compile(MetricQuery(**q))).rows


def test_every_metric_and_dimension_compiles_and_passes_the_guard(wh, layer):
    from fleetpulse.guard import check_sql
    for m in layer.metrics:
        for d in (["station"] if m == "net_outflow" else layer.dimensions):
            wh.run(check_sql(layer.compile(MetricQuery(metrics=[m], group_by=[d]))))


def test_values(wh, layer):
    assert run(wh, layer, metrics=["trips"]) == [(5,)]
    assert run(wh, layer, metrics=["median_duration_min"]) == [(8.0,)]  # the 2000-minute incident is left out
    assert run(wh, layer, metrics=["incident_rate"]) == [(2000.0,)]
    assert run(wh, layer, metrics=["trips"], filters=[{"field": "rain", "value": "heavy"}]) == [(1,)]


def test_net_outflow_balances(wh, layer):
    rows = dict(run(wh, layer, metrics=["net_outflow"], group_by=["station"]))
    assert rows == {"A St": 3, "B's Ave": -2}
    f = [{"field": "station", "value": "b's ave"}]
    assert run(wh, layer, metrics=["net_outflow"], filters=f) == [(-2,)]


def test_compare(wh, layer):
    rows = run(wh, layer, metrics=["trips"], start_date="2026-10-01", end_date="2026-10-31",
               compare_to={"start_date": "2025-10-01", "end_date": "2025-10-31"})
    assert rows == [(3, 2, 1, 50.0)]


@pytest.mark.parametrize("q, text", [
    ({"metrics": ["revenue"]}, "Unknown metric"),
    ({"metrics": ["trips"], "group_by": ["borough"]}, "Unknown dimension"),
    ({"metrics": ["trips"], "start_date": "2019-01-01", "end_date": "2019-12-31"}, "Data covers"),
    ({"metrics": ["trips"], "filters": [{"field": "station", "value": "A Street"}]}, "Closest: 'A St'"),
    ({"metrics": ["net_outflow", "trips"], "group_by": ["station"]}, "cannot be combined"),
    ({"metrics": ["trips"], "order_by": "member_share"}, "order_by"),
    ({"metrics": ["trips"], "filters": [{"field": "date", "op": "in", "value": ["2026-09-01", "2026-09-30"]}]}, "start_date"),
    ({"metrics": ["trips"], "group_by": ["rain"], "filters": [{"field": "rain", "value": "dry"}]}, "op 'in'"),
    ({"metrics": ["trips"], "filters": [{"field": "month", "value": "2025-10"}, {"field": "month", "value": "2026-10"}]}, "never both hold"),
    ({"metrics": ["trips"], "start_date": "2025-10-01", "end_date": "2025-10-31",
      "compare_to": {"start_date": "2026-10-01", "end_date": "2026-10-31"}}, "swap them"),
])
def test_out_of_model_requests_fail_loudly(layer, q, text):
    with pytest.raises(SemanticError, match=text):
        layer.compile(MetricQuery(**q))


def test_filter_values_cannot_inject_sql(wh, layer):
    q = MetricQuery(metrics=["trips"], filters=[{"field": "rider_type", "value": "x' OR 1=1 --"}])
    assert wh.run(layer.compile(q)).rows == [(0,)]


def test_a_partial_year_is_answered_with_a_note_but_not_compared(wh, layer):
    q = MetricQuery(metrics=["trips"], start_date="2026-01-01", end_date="2026-12-31")
    assert wh.run(layer.compile(q)).rows == [(3,)] and "partial" in layer.note(q)
    q = MetricQuery(metrics=["trips"], start_date="2026-01-01", end_date="2026-12-31",
                    compare_to={"start_date": "2025-01-01", "end_date": "2025-12-31"})
    with pytest.raises(SemanticError, match="Data covers"):
        layer.compile(q)
