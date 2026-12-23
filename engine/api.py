"""The web server. `python -m engine.api`, then open http://localhost:8010"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Response, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import genai, planning, signals, voice
from .matching import WEAK_MATCH, Matcher, Moderator
from .paths import BUILD, ROOT

state: dict = {}


def load() -> None:
    if not (BUILD / "report.json").exists():
        raise SystemExit("Nothing is built yet. Run: python -m engine.prepare")
    v = np.load(BUILD / "vectors.npz")
    pop, countries = pd.read_pickle(BUILD / "population.pkl"), pd.read_pickle(BUILD / "countries.pkl")
    state.update(pop=pop, countries=countries, report=json.loads((BUILD / "report.json").read_text(encoding="utf-8")),
                 matcher=Matcher(pd.read_pickle(BUILD / "segments.pkl"), v["segments"], v["types"], pop), moderator=Moderator().fit(),
                 names={n: i for i, n in countries["name"].items()})


@asynccontextmanager
async def lifespan(_):
    load()
    yield


app = FastAPI(title="Audience Globe", lifespan=lifespan)


class Brief(BaseModel):
    audience: str = Field(min_length=3, max_length=300)
    budget: float = Field(default=50000, ge=100, le=1e9)
    goal: Literal["buying power", "most people"] = "buying power"
    segments: list[int] | None = Field(default=None, max_length=20)
    countries: list[str] | None = Field(default=None, max_length=200)
    shares: dict[str, Annotated[float, Field(ge=0, le=1)]] = Field(default={}, max_length=10)  # countries a person fixed, as a share of the budget
    reviewed: bool = False  # a person looked at a borderline request and let it through


@app.get("/api/world")
def world():
    c, count = state["countries"], state["pop"]["iso"].value_counts()
    return {"countries": [{"iso": i, "name": r["name"], "lat": r["lat"], "lon": r["lon"], "adults": round(r["adults"]),
                           "internet": round(r["internet_pct"], 1), "gdp": round(r["gdp_ppp"]), "people": int(count[i])} for i, r in c.iterrows()],
            "people": len(state["pop"]), "generative_ai": genai.backend(), "voice": voice.on()}


@app.get("/api/people")
def people():
    """Longitude, latitude and adults represented, for every synthetic person in id order."""
    p = state["pop"]
    return Response(p[["lon", "lat", "stands_for"]].to_numpy("float32").tobytes(), media_type="application/octet-stream")


@app.get("/api/people/{pid}")
def person(pid: int):
    if not 0 <= pid < len(state["pop"]):
        raise HTTPException(404, "No such person")
    return _person(state["pop"].iloc[pid])


def _person(r: pd.Series) -> dict:
    keys = ("id", "iso", "age", "sex", "education", "job", "family", "hours", "income", "online", "city", "stands_for")
    d = {k: (r[k].item() if hasattr(r[k], "item") else r[k]) for k in keys}
    return {**d, "country": state["countries"].loc[r["iso"], "name"]}


@app.get("/api/report")
def report():
    return {**state["report"], "assumptions": {"channels": planning.CHANNELS, "country_cap": planning.COUNTRY_CAP,
                                               "cpm_income_power": planning.CPM_INCOME_POWER}}


@app.get("/api/lab")
def lab():
    return FileResponse(BUILD / "lab.json", media_type="application/json")


@app.get("/api/decoder")
def decoder():
    """The generating half of the neural network, which the browser runs itself."""
    return FileResponse(BUILD / "decoder.json", media_type="application/json")


@app.websocket("/api/voice")
async def talk(ws: WebSocket, person: int | None = None, product: str = ""):
    product = signals.clean_topic(product)
    if person is not None and 0 <= person < len(state["pop"]):
        p = _person(state["pop"].iloc[person])
        first = voice.session(voice.persona(p, product), [], "erik" if p["sex"] == "man" else "becky", [w for w in (product[:50], p["city"][:50]) if w])
    else:
        first = voice.session(voice.guide(state["report"]), voice.TOOLS, "lindsey", ["Audience Globe", "synthetic data", "autoencoder", "World Bank"])
    await voice.relay(ws, first)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/plan")
def plan(b: Brief):
    verdict = state["moderator"].judge(b.audience)
    if verdict["verdict"] == "refused" or (verdict["verdict"] == "review" and not b.reviewed):
        return {"moderation": verdict}
    m: Matcher = state["matcher"]
    found = m.find(b.audience)
    best = float(found["similarity"].iloc[0])
    if b.segments:
        chosen = [s for s in b.segments if 0 <= s < len(m.segments)]
    else:
        chosen = found[found["similarity"] >= best - 0.05]["id"].head(5).tolist()
    if not chosen:
        raise HTTPException(422, "Choose at least one segment")
    sets = [m.members(int(s)) for s in chosen]
    aud = planning.audience(state["pop"], sets)
    gdp = state["countries"]["gdp_ppp"]
    if sum(b.shares.values()) > 1.0001:
        raise HTTPException(422, "Your countries add up to more than the whole budget. Lower one first.")
    fc = planning.forecast(aud, gdp, b.budget, b.goal, only=b.countries, shares=b.shares)
    if not fc["lines"]:
        raise HTTPException(422, "That leaves no country to advertise in. Bring one back.")
    steer = planning.compare(fc, planning.forecast(aud, gdp, b.budget, b.goal, only=b.countries)) if b.shares else None
    size = {int(s): float((k * state["pop"]["stands_for"]).sum()) for s, k in zip(chosen, sets)}
    segs = [{**r, "chosen": r["id"] in chosen, "people": size.get(r["id"])} for r in
            found[["id", "name", "topic", "kind", "similarity"]].to_dict("records")]
    match = np.any(sets, axis=0)
    return {"moderation": verdict, "segments": segs, "weak": best < WEAK_MATCH, "forecast": fc, "steer": steer,
            "world_share": float(aud["matched"].sum() / aud["adults"].sum()),
            "totals": {"sum_of_segments": float(aud["sum_of_segments"].sum()), "matched": float(aud["matched"].sum()),
                       "online_matched": float(aud["online_matched"].sum())},
            "countries": {i: {k: round(float(r[k]), 4) for k in ("matched", "online_matched", "share", "share_low", "share_high", "income")}
                          for i, r in aud.iterrows()},
            "matched_people": np.flatnonzero(match).tolist()}


@app.get("/api/signals/news")
def signal_news(topic: str):
    return signals.news(_topic(topic), state["names"])


@app.get("/api/signals/posts")
def signal_posts(topic: str):
    return signals.posts(_topic(topic))


def _topic(t: str) -> str:
    t = signals.clean_topic(t)
    if len(t) < 2:
        raise HTTPException(422, "Give a product or topic")
    return t


class Line(BaseModel):
    iso: str
    channel: Literal["social", "video", "search", "display"]
    spend: float = Field(gt=0)
    cpm: float = Field(gt=0)
    clicks: float = Field(ge=0)


class Campaign(BaseModel):
    lines: list[Line] = Field(min_length=1, max_length=60)
    seed: int = Field(default=0, ge=0, le=10**6)


@app.post("/api/campaign")
def campaign(c: Campaign):
    lines = [ln.model_dump() for ln in c.lines]
    days, truth = planning.simulate(lines, c.seed)
    daily = days.groupby("day")[["spend", "views", "clicks"]].sum()
    return {"findings": planning.check(lines, days), "planted": [{"line": i, "kind": k} for i, k in truth.items()],
            "daily": daily.round(2).to_dict("list"), "planned_per_day": sum(ln["spend"] for ln in lines) / planning.DAYS,
            "grade": planning.grade(lines, 25)}


class Ask(BaseModel):
    product: str = Field(min_length=2, max_length=200)
    audience: str = Field(min_length=3, max_length=300)
    iso: str
    people: list[int] = Field(default=[], max_length=24)
    headlines: list[str] = Field(default=[], max_length=5)


@app.post("/api/generate/{what}")
def generate(what: Literal["poll", "adverts"], a: Ask):
    if a.iso not in state["countries"].index:
        raise HTTPException(404, "No such country")
    if state["moderator"].judge(a.audience)["verdict"] == "refused":
        raise HTTPException(422, "This audience was refused")
    try:
        if what == "adverts":
            return {"adverts": genai.adverts(a.product, a.audience, state["countries"].loc[a.iso, "name"], a.headlines)}
        ids = [i for i in a.people if 0 <= i < len(state["pop"])]
        return genai.poll([_person(state["pop"].iloc[i]) for i in ids], a.product)
    except genai.Unavailable as e:
        raise HTTPException(503, str(e)) from None


if (ROOT / "web" / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True))

if __name__ == "__main__":
    import uvicorn
    port = os.getenv("PORT")  # set by a host such as Render
    uvicorn.run(app, host="0.0.0.0" if port else "127.0.0.1", port=int(port or 8010))
