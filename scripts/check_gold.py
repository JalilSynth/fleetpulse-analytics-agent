"""Run every gold query once, store the expected rows, and print them for review."""
import json
from pathlib import Path

import yaml

from fleetpulse.guard import Warehouse

ROOT = Path(__file__).resolve().parents[1]
wh = Warehouse(ROOT / "data/warehouse.duckdb", timeout_s=120)
out = {}
for it in yaml.safe_load((ROOT / "evals/questions.yml").read_text()):
    if it["gold"] != "refuse":
        rows = wh.run(it["gold"]).rows
        out[it["id"]] = [[str(v) if not isinstance(v, (int, float, str, type(None))) else v for v in r] for r in rows]
        print(it["id"], it["q"][:60], "|", len(rows), out[it["id"]][:3])
(ROOT / "evals/gold.json").write_text(json.dumps(out, ensure_ascii=False, indent=0) + "\n")
