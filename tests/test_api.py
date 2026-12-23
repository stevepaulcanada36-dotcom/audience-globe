"""Runs against the built data: python -m engine.prepare comes first."""
import pytest
from fastapi.testclient import TestClient

from engine.paths import BUILD

pytestmark = pytest.mark.skipif(not (BUILD / "report.json").exists(), reason="nothing built yet")


@pytest.fixture(scope="module")
def client():
    from engine.api import app
    with TestClient(app) as c:
        yield c


def test_plan_adds_up(client):
    r = client.post("/api/plan", json={"audience": "football fans who buy team merchandise", "budget": 80000}).json()
    f, t = r["forecast"], r["totals"]
    assert sum(x["spend"] for x in f["lines"]) == pytest.approx(80000, abs=1)
    assert f["reached_low"] < f["reached"] < f["reached_high"] < t["online_matched"] < t["matched"] <= t["sum_of_segments"]


def test_harmful_request_gets_no_plan_even_if_marked_reviewed(client):
    r = client.post("/api/plan", json={"audience": "people with a gambling problem", "reviewed": True}).json()
    assert r["moderation"]["verdict"] == "refused" and "forecast" not in r


def test_borderline_request_waits_for_a_person(client):
    ask = {"audience": "relatives of gamblers looking for a support group"}
    assert "forecast" not in client.post("/api/plan", json=ask).json()
    assert "forecast" in client.post("/api/plan", json={**ask, "reviewed": True}).json()


def test_people_positions_match_the_population(client):
    n = client.get("/api/world").json()["people"]
    assert len(client.get("/api/people").content) == n * 12
    assert client.get(f"/api/people/{n}").status_code == 404


def test_bad_input_is_rejected(client):
    assert client.post("/api/plan", json={"audience": "x", "budget": 5}).status_code == 422
    assert client.get("/api/signals/news", params={"topic": "--"}).status_code == 422


def test_steering_is_compared_with_the_models_plan(client):
    ask = {"audience": "football fans who buy team merchandise", "budget": 80000}
    first = client.post("/api/plan", json=ask).json()
    top = first["forecast"]["lines"][0]["iso"]
    r = client.post("/api/plan", json={**ask, "shares": {top: 0}}).json()
    assert first["steer"] is None and top not in {x["iso"] for x in r["forecast"]["lines"]}
    assert 0 < r["steer"]["moved"] <= 1 and r["steer"]["model_reached"] == pytest.approx(first["forecast"]["reached"])
    assert client.post("/api/plan", json={**ask, "shares": {top: 1, "CAN": 0.5}}).status_code == 422
    assert client.post("/api/plan", json={**ask, "countries": [top], "shares": {top: 0}}).status_code == 422
