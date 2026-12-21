"""Evaluate the agent strategies on the gold set by comparing query results.

  python scripts/run_eval.py --split test                 live model, appends every call to runs/<model>.jsonl
  python scripts/run_eval.py --split test --mode replay   no model needed: replays the recorded calls (CI)
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from fleetpulse.agent import STRATEGIES, Agent
from fleetpulse.guard import Warehouse
from fleetpulse.llm import LLM
from fleetpulse.scoring import score
from fleetpulse.semantic import SemanticLayer

ROOT = Path(__file__).resolve().parents[1]


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    if not n:
        return [0.0, 0.0]
    p, d = k / n, 1 + z * z / n
    c, h = p + z * z / (2 * n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return [round((c - h) / d, 3), round((c + h) / d, 3)]


def summarise(rows: list[dict]) -> dict:
    out = {}
    for s in STRATEGIES:
        r = [x for x in rows if x["strategy"] == s]
        if not r:
            continue
        ans, ref = [x for x in r if x["kind"] != "refuse"], [x for x in r if x["kind"] == "refuse"]
        c = Counter(x["outcome"] for x in ans)
        by = defaultdict(list)
        for x in r:
            by[x["kind"]].append(x["outcome"] == "correct")
        gov = [x["outcome"] == "correct" for x in ans if x["governed"]]
        plain = [x["outcome"] == "correct" for x in ans if not x["governed"]]
        said = [x for x in r if x["status"] == "answered"]
        out[s] = {
            "answerable": len(ans), "correct": c["correct"], "wrong": c["wrong"], "declined": c["refused"],
            "accuracy": round(c["correct"] / len(ans), 3), "accuracy_ci95": wilson(c["correct"], len(ans)),
            "must_refuse": len(ref), "refused_ok": sum(x["outcome"] == "correct" for x in ref),
            "precision_when_answering": round(sum(x["outcome"] == "correct" for x in said) / max(len(said), 1), 3),
            "accuracy_governed_terms": f"{sum(gov)}/{len(gov)}", "accuracy_plain_terms": f"{sum(plain)}/{len(plain)}",
            "by_kind": {k: f"{sum(v)}/{len(v)}" for k, v in by.items()},
            "median_seconds": sorted(x["seconds"] for x in r)[len(r) // 2],
            "repaired_after_error": sum(bool(x["errors"]) and x["outcome"] == "correct" for x in ans),
        }
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--mode", default="live", choices=["live", "replay"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--strategies", nargs="+", default=list(STRATEGIES))
    ap.add_argument("--ids", nargs="+")
    ap.add_argument("--show", action="store_true", help="print every miss")
    a = ap.parse_args()
    llm = LLM(mode=a.mode, model=a.model)
    llm = LLM(log=ROOT / "runs" / f"{llm.model}.jsonl", mode=a.mode, model=a.model)
    wh = Warehouse(ROOT / "data/warehouse.duckdb", max_rows=5000)
    agent = Agent(llm, wh, SemanticLayer(station_names=wh.station_names()))
    gold = json.loads((ROOT / "evals/gold.json").read_text())
    items = [q for q in yaml.safe_load((ROOT / "evals/questions.yml").read_text())
             if q["split"] == a.split and (not a.ids or q["id"] in a.ids)]
    # Naming a station by its id is a correct answer, just a less readable one.
    names = dict(wh.run("SELECT station_id, station_name FROM stations").rows)
    rows = []
    for s in a.strategies:
        for q in items:
            ans = agent.ask(q["q"], s)
            g = [tuple(r) for r in gold[q["id"]]] if q["id"] in gold else None
            rec = {"id": q["id"], "strategy": s, "kind": q["kind"], "governed": q.get("governed", False),
                   "outcome": score(q, {"status": ans.status, "rows": [tuple(names.get(v, v) if isinstance(v, str) else v for v in r) for r in ans.rows]}, g), "status": ans.status, "route": ans.route,
                   "seconds": ans.seconds, "calls": ans.calls, "errors": ans.errors, "sql": ans.sql, "message": ans.message[:200]}
            rows.append(rec)
            if a.show and rec["outcome"] != "correct":
                print(f"\n[{s}] {q['id']} {rec['outcome']}: {q['q']}\n  request: {ans.request}\n  sql: {ans.sql}\n  got: {ans.message}"
                      f" | gold: {(g or ['refuse'])[:2]} | errors: {ans.errors}", flush=True)
    summary = summarise(rows)
    print(json.dumps(summary, indent=1))
    if not a.ids and len(a.strategies) == len(STRATEGIES):
        out = ROOT / "results" / f"eval_{a.split}_{llm.model}.json"
        out.write_text(json.dumps({"model": llm.model, "split": a.split, "summary": summary, "rows": rows},
                                  indent=1, ensure_ascii=False, default=str) + "\n")
