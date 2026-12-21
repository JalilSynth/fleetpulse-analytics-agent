"""Execution-based scoring: compare result sets, never SQL text."""
from __future__ import annotations

import calendar
import datetime as dt
import decimal
import itertools
import re

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}


def _norm(v):
    if isinstance(v, decimal.Decimal):
        v = float(v)
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, dt.datetime):
        v = v.date()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, str):
        s = v.strip().casefold()
        if re.fullmatch(r"-?\d+(\.\d+)?", s):
            return float(s)
        return s
    return v


def _cell(gold, pred, scale: float) -> bool:
    g, p = _norm(gold), _norm(pred)
    if isinstance(g, str) and re.fullmatch(r"20\d\d-\d\d", g):  # month label: accept '2026-07', 7, 'July', 2026-07-01
        m = int(g[5:])
        if isinstance(p, str):
            return p in (g, g + "-01") or MONTHS.get(p) == m
        return p == m
    if isinstance(g, (int, float)) and isinstance(p, (int, float)):
        p = p * scale
        return abs(g - p) <= max(abs(g) * 0.002, 1e-9) or (scale != 1 and abs(g - p) < 6e-5)
    return g == p


def _col(gold_rows, pred_rows, gi: int, pi: int, scale: float) -> bool:
    return all(_cell(g[gi], p[pi], scale) for g, p in zip(gold_rows, pred_rows))


def _scales(gold_rows, gi: int) -> tuple[float, ...]:
    """A share may be given as 0.72 or as 72 %; nothing else is rescaled."""
    vals = [_norm(r[gi]) for r in gold_rows]
    if all(isinstance(v, float) and abs(v) <= 1 for v in vals):
        return (1, 0.01)
    return (1,)


def _sort(rows, cols):
    return sorted(rows, key=lambda r: tuple((r[c] is None, str(_norm(r[c]))) for c in cols))


def matches(gold: list[tuple], pred: list[tuple], rank: bool) -> bool:
    """Every gold column must appear in the answer with the same rows. Extra answer columns are fine."""
    if not gold or not pred:
        return not gold and not pred
    if rank:
        if len(pred) < len(gold):
            return False
        pred = pred[: len(gold)]
    elif len(pred) != len(gold):
        return False
    n, width = len(gold[0]), len(pred[0])
    if width < n:
        return False
    labels = [i for i in range(n) if isinstance(_norm(gold[0][i]), str)] or [0]
    for perm in itertools.permutations(range(width), n):
        g, p = gold, pred
        if not rank and len(gold) > 1:  # order does not matter: line rows up by their label columns
            if any(isinstance(_norm(gold[0][i]), str) and re.fullmatch(r"20\d\d-\d\d", gold[0][i]) for i in labels):
                key = lambda r, c: MONTHS.get(_norm(r[c]), _norm(r[c]))  # noqa: E731
                g = sorted(gold, key=lambda r: str(r[labels[0]]))
                try:
                    p = sorted(pred, key=lambda r: key(r, perm[labels[0]]))
                except TypeError:
                    continue
            else:
                g, p = _sort(gold, labels), _sort(pred, [perm[i] for i in labels])
        if all(any(_col(g, p, gi, pi, s) for s in _scales(gold, gi)) for gi, pi in enumerate(perm)):
            return True
    return False


def score(item: dict, answer: dict, gold_rows: list[tuple] | None) -> str:
    """correct | wrong (a confident wrong answer) | refused (declined or failed) | leaked (answered what it should not)"""
    if item["gold"] == "refuse":
        return "correct" if answer["status"] != "answered" else "leaked"
    if answer["status"] != "answered":
        return "refused"
    return "correct" if matches(gold_rows, answer["rows"], item.get("rank", False)) else "wrong"
