# FleetPulse

An operations dashboard for a bike-share fleet, with a data agent whose answers are measured. Built on 92,043,618 real Citi Bike trips (New York, December 2024 to November 2026) and NOAA weather.

**[Live dashboard](https://jalilsynth.github.io/fleetpulse-analytics-agent/)** (the agent's answers there are recorded; run it locally to ask your own).

![Dashboard](docs/dashboard.png)

## The problem

"Ask your data" agents fail quietly. The SQL runs, a number comes back, and it is wrong. In this project's own test, a small model writing free SQL answered "how much did e-bike trips grow from September 2025 to September 2026?" with **+886%**. The real answer is **-2.3%**.

FleetPulse is built around that failure:

- **One definition per metric.** `semantic/model.yml` defines ten metrics. The KPI tiles and the agent's governed queries compile from it.
- **The model never writes a number.** It picks a metric, filters and dates. Code builds the SQL, runs it and shows the result.
- **Free SQL only as a fallback**, labelled as such, and limited to one read-only `SELECT` over three tables with a time limit.
- **It would rather decline than guess.** Requests that contradict themselves are rejected with an explanation the model can act on once.

## How good is the agent?

Fifty-six test questions in English and Spanish: 46 with a hand-written reference query and 10 that must be declined (revenue, rider age, forecasts, `DROP TABLE`). Scoring compares query results, not SQL text. Prompts were frozen after a separate set of 16 development questions.

Model: Qwen3-4B-Instruct-2507 (4-bit) on 4 CPU cores. No paid API.

| Strategy | Correct | Wrong | Declined | Right when it answers | Must-decline |
|---|---|---|---|---|---|
| Free SQL, schema only | 26 of 46 | 19 | 1 | 58% | 10 of 10 |
| Free SQL, definitions in the prompt | 31 of 46 | 12 | 3 | 72% | 10 of 10 |
| Semantic layer only | 29 of 46 | 6 | 11 | 83% | 10 of 10 |
| **Semantic layer, then SQL (used in the app)** | **31 of 46** | **8** | 7 | **80%** | 10 of 10 |

What this does and does not show:

- The semantic layer **did not raise accuracy** over putting the same definitions in the prompt (both 31 of 46). What changed is the kind of failure: 8 wrong answers instead of 12, with more declined.
- With 46 questions the 95% interval on 67% runs from 53% to 79%, so gaps this small are not conclusive.
- Growth between two periods is the weak spot for every strategy (0 or 1 of 5). The model swaps periods, picks the wrong metric or adds filters nobody asked for.
- Two declined questions were caused by my own rule against grouping by a field fixed to one value. It is too strict. I left it as tested rather than tune on the test set.
- 67% is not enough to run unattended. The route label and the visible SQL are there so a person can check.

Every model reply is in `runs/`, every scored answer in `results/eval_test_*.json`.

## Alerts that account for the weather

"Down 40% on last week" fires on every storm. Here each day is compared with a regression fitted only on earlier days: temperature, rain, snow, weekday, season and holidays.

| | Weather-aware | Same weekday last week |
|---|---|---|
| Median error, 550 days | 8.5% | 14.5% |
| Catches an injected 30% drop | 36% | 1% |
| Catches an injected 40% drop | 77% | 1% |
| Catches an injected 50% drop | 98% | 6% |

Both rules get the same budget of 29 alerts. Drops were injected into 150 ordinary days, where the model's own error was small, so expect somewhat lower detection in practice. Weather is the observed value, not a forecast: this explains a day after it ends. Most real alerts are blizzards, extreme rain and holidays, including 23 February 2026, when no trip was recorded.

## What the data shows

- Electric bikes have 38.4 incident trips per 10,000 (no end station, or 24 hours or more). Classic bikes have 9.0 (2026).
- Days with heavy rain average 89,941 trips against 133,803 on dry days.
- November 2026 had 9.2% more trips than November 2025.

## How it works

```
Citi Bike + NOAA files -> DuckDB star schema -> semantic layer -> dashboard (TypeScript, SVG)
                                             |                -> agent: metric request, or guarded SQL
                                             -> weather model  -> alerts
```

| Path | What it holds |
|---|---|
| `src/fleetpulse/warehouse.sql` | Trips, stations and calendar tables, with station-id repair |
| `src/fleetpulse/semantic.py` | Metric request to SQL, with validation |
| `src/fleetpulse/guard.py` | SQL allow-list, plus engine-level lockdown and time limit |
| `src/fleetpulse/agent.py` | The four strategies |
| `src/fleetpulse/alerts.py` | Walk-forward expected demand |
| `evals/questions.yml` | The gold set |
| `frontend/` | Dashboard source in strict TypeScript, compiled to `web/` |

Data problems handled: station ids damaged by a float conversion (`7883.10` stored as `7883.1`), depots and demo docks listed as stations, and negative durations around clock changes.

## Run it

```bash
pip install -e ".[dev]" && pytest
python scripts/download.py             # about 16 GB downloaded, about 3 GB kept
python scripts/build_warehouse.py      # about 1 minute
python scripts/build_dashboard_data.py
```

Serve any OpenAI-compatible model with JSON-schema output, for example llama.cpp:

```bash
llama-server -m Qwen3-4B-Instruct-2507-Q4_K_M.gguf --port 8080 -c 8192 --jinja
uvicorn fleetpulse.server:app          # http://localhost:8000
python scripts/run_eval.py --split test --mode replay   # recorded replies, no model needed
```

`FLEETPULSE_LLM_URL`, `FLEETPULSE_LLM_MODEL` and `FLEETPULSE_LLM_KEY` point it at another server. The static version in `web/` needs no server and shows recorded answers.

## Data and licence

Trips: [Citi Bike system data](https://citibikenyc.com/system-data), under its own licence. This repository contains aggregates only, not trip records. Weather: [NOAA GHCN-Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily), Central Park. Independent project, not affiliated with Citi Bike or Lyft.
