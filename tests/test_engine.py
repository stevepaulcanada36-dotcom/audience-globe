import numpy as np
import pandas as pd
import pytest

from engine import genai, planning, population, signals, vae


def lines_frame(n=4):
    return pd.DataFrame({"iso": ["AAA", "AAA", "BBB", "CCC"][:n], "channel": ["social", "video", "social", "social"][:n],
                         "people": [1e6, 5e5, 2e6, 3e5][:n], "cpm": [8.0, 12.0, 4.0, 6.0][:n],
                         "views_needed": [3.0, 2.0, 3.0, 3.0][:n], "value": [30000.0, 30000.0, 9000.0, 20000.0][:n]})


def test_ipf_matches_every_total():
    rng = np.random.default_rng(0)
    seed = pd.DataFrame({"sex": rng.choice(["man", "woman"], 3000), "band": rng.choice(population.BANDS, 3000),
                         "education": rng.choice(["high school", "bachelor's degree"], 3000)})
    row = pd.Series({f"{s}|{b}": 100.0 + 40 * i for s in ("man", "woman") for i, b in enumerate(population.BANDS)})
    row["adults"], row["degree_pct"] = row.sum(), 22.0
    w = population.ipf(seed, row)
    cell = seed["sex"] + "|" + seed["band"]
    for c in cell.unique():
        assert w[(cell == c).values].sum() == pytest.approx(row[c], rel=1e-3)
    assert w[(seed["education"] == "bachelor's degree").values].sum() / w.sum() == pytest.approx(0.22, abs=1e-3)


def test_generator_learns_a_link_between_columns():
    rng = np.random.default_rng(0)
    a = rng.choice(["x", "y"], 6000)
    df = pd.DataFrame({"a": a, "b": np.where(rng.random(6000) < 0.9, a, "z")})
    s = vae.Generator().fit(df, epochs=30).sample(4000)
    assert set(s["b"]) <= {"x", "y", "z"}
    assert 0.8 < (s["b"] == s["a"]).mean() < 0.97
    assert ((s["a"] == "x") & (s["b"] == "y")).mean() < 0.03


def test_split_spends_the_budget_and_beats_every_small_change():
    c, budget = lines_frame(), 40000.0
    best = planning.split(c, budget)
    assert best.sum() == pytest.approx(budget)
    worth = lambda s: (planning.reach(c, s) * c["value"]).sum()
    for i in range(4):
        for j in range(4):
            if i != j and best[i] > 100:
                moved = best.copy()
                moved[i] -= 100
                moved[j] += 100
                assert worth(moved) <= worth(best) + 1e-6


def test_no_country_goes_over_the_cap():
    c = lines_frame()
    s = pd.Series(planning.split_capped(c, 40000.0, cap=0.4)).groupby(c["iso"]).sum()
    assert s.sum() == pytest.approx(40000)
    assert s.max() <= 16000 * 1.001


def test_plan_does_not_chase_sampling_noise():
    rng = np.random.default_rng(0)
    gdp = pd.Series({f"C{i}": 20000.0 + 8000 * i for i in range(9)})
    pop = pd.DataFrame({"iso": np.repeat(gdp.index, 300), "stands_for": 1e5, "online": True, "band": "25-34"})
    tops = []
    for _ in range(6):
        pop["income"] = np.repeat(gdp.values, 300) * rng.lognormal(0, 1, len(pop))
        f = planning.forecast(planning.audience(pop, [rng.random(len(pop)) < 0.15]), gdp, 50000, max_countries=4)
        tops.append({x["iso"] for x in f["lines"]})
    assert all(t == tops[0] for t in tops)


def test_people_in_two_segments_are_counted_once():
    pop = pd.DataFrame({"iso": ["AAA"] * 4, "stands_for": 10.0, "online": [True, True, False, True], "income": 100.0, "band": "25-34"})
    a, b = np.array([True, True, True, False]), np.array([True, False, True, False])
    r = planning.audience(pop, [a, b]).loc["AAA"]
    assert (r["sum_of_segments"], r["matched"], r["online_matched"]) == (50, 30, 20)


def test_campaign_checks_find_faults_without_crying_wolf():
    lines = [{"iso": f"C{i}", "channel": ch, "spend": 5000.0, "cpm": 6.0, "clicks": 9000 * planning.CHANNELS[ch]["ctr"] * 90}
             for i in range(4) for ch in planning.CHANNELS]
    g = planning.grade(lines, 40)
    assert g["caught"] / g["faults"] > 0.85
    assert g["false_alarms"] / g["healthy_lines"] < 0.02


def test_news_trend_needs_several_days():
    one = {"series": "Canada Volume Intensity", "data": [{"value": 0}] * 29 + [{"value": 1}]}
    many = {"series": "France Volume Intensity", "data": [{"value": 1}] * 23 + [{"value": 2}] * 7}
    r = signals.summarise([one, many, {"series": "Atlantis Volume Intensity", "data": [{"value": 1}]}], {"Canada": "CAN", "France": "FRA"})
    assert r["CAN"]["change"] is None and r["FRA"]["change"] == 1 and set(r) == {"CAN", "FRA"}


def test_topic_cannot_carry_options_or_quotes():
    assert signals.clean_topic('--publish "x" | rm') == "publish  x    rm"


def test_answers_are_read_strictly():
    assert [genai.read_letter(r) for r in ("B", " (a). ", "**C**")] == [1, 0, 2]
    assert all(genai.read_letter(r) is None for r in ("A tough one, but C", "D", "", "I would say B"))


def test_ai_is_off_without_a_key(monkeypatch):
    for k in ("GEMINI_API_KEY", "OLLAMA_MODEL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(genai.Unavailable):
        genai.ask("hello")


def test_a_person_can_steer_the_split():
    gdp = pd.Series({f"C{i:02}": 60000.0 - 3000 * i for i in range(14)})
    pop = pd.DataFrame({"iso": np.repeat(gdp.index, 100), "stands_for": 1e5, "online": True, "band": "25-34", "income": 1.0})
    aud = planning.audience(pop, [np.ones(len(pop), bool)])
    model = planning.forecast(aud, gdp, 50000)
    base = planning.by_country(model)
    assert planning.by_country(planning.forecast(aud, gdp, 50000, shares={})) == base
    out = planning.forecast(aud, gdp, 50000, shares={"C00": 0, "C13": 0.2})
    got, change = planning.by_country(out), planning.compare(out, model)
    assert "C13" not in base and got["C13"] == pytest.approx(10000, rel=0.02) and "C00" not in got
    assert sum(got.values()) == pytest.approx(50000, abs=1) and change["worth_change"] < 0
    assert change["moved"] == pytest.approx(sum(abs(got.get(i, 0) - base.get(i, 0)) for i in gdp.index) / 2 / 50000, abs=1e-3)
