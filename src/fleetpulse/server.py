"""Local app: the dashboard plus the live agent.  uvicorn fleetpulse.server:app"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent
from .guard import Warehouse
from .llm import LLM
from .semantic import SemanticLayer

ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="FleetPulse")
_lock = threading.Lock()  # one question at a time: the local model has a single slot
_agent: Agent | None = None


def agent() -> Agent:
    global _agent
    if _agent is None:
        wh = Warehouse(os.getenv("FLEETPULSE_DB", ROOT / "data/warehouse.duckdb"))
        _agent = Agent(LLM(), wh, SemanticLayer(station_names=wh.station_names()))
    return _agent


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=300)


@app.get("/api/health")
def health() -> dict:
    llm = LLM()
    try:
        ok = httpx.get(f"{llm.base_url}/models", headers={"Authorization": f"Bearer {llm.key}"}, timeout=3).is_success
    except httpx.HTTPError:
        ok = False
    return {"live": ok, "model": llm.model}


@app.post("/api/ask")
def ask(q: Question) -> dict:
    try:
        with _lock:
            a = agent().ask(q.question, "hybrid").to_dict()
    except httpx.HTTPError as e:
        raise HTTPException(503, "The language model is not reachable.") from e
    a["rows"] = a["rows"][:200]
    return jsonable_encoder(a)


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
