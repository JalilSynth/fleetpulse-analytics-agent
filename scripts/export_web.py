"""Copy the test results and a few recorded agent answers to web/ for the static dashboard."""
import json
import sys
from pathlib import Path

import yaml

from fleetpulse.agent import Agent
from fleetpulse.guard import Warehouse
from fleetpulse.llm import LLM
from fleetpulse.semantic import SemanticLayer

ROOT = Path(__file__).resolve().parents[1]
# Picked to show both routes, both languages, a refusal and, on purpose, one miss.
SHOW = sys.argv[1:] or ["t31", "t29", "t37", "t16", "t40", "t23", "t48"]

if __name__ == "__main__":
    model = LLM(mode="replay").model
    llm = LLM(log=ROOT / "runs" / f"{model}.jsonl", mode="replay")
    wh = Warehouse(ROOT / "data/warehouse.duckdb")
    agent = Agent(llm, wh, SemanticLayer(station_names=wh.station_names()))
    ev = json.loads((ROOT / "results" / f"eval_test_{model}.json").read_text())
    outcome = {r["id"]: r["outcome"] for r in ev["rows"] if r["strategy"] == "hybrid"}
    qs = {q["id"]: q["q"] for q in yaml.safe_load((ROOT / "evals/questions.yml").read_text())}
    out = [agent.ask(qs[i], "hybrid").to_dict() | {"outcome": outcome[i]} for i in SHOW]
    (ROOT / "web/examples.json").write_text(json.dumps(out, ensure_ascii=False, default=str))
    (ROOT / "web/eval.json").write_text(json.dumps({"model": ev["model"], "summary": ev["summary"]}))
    print([(i, outcome[i]) for i in SHOW])
