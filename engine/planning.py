"""Stage 3, forecast and split the budget, and stage 4, watch the campaign and suggest fixes.

There is no advertising history here, so prices and habits are ASSUMPTIONS, listed below in one place.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# use: share of online people in each age band on a channel. cpm: US price per 1,000 views. ctr: clicks per view.
# views: how many views before a person has really noticed (a banner glance is worth far less than a video).
CHANNELS = {
    "social": {"use": [.92, .88, .80, .70, .58, .42], "cpm": 9.0, "views": 3.0, "ctr": .011},
    "video": {"use": [.95, .92, .86, .78, .68, .52], "cpm": 13.0, "views": 2.2, "ctr": .006},
    "search": {"use": [.80, .85, .85, .80, .72, .58], "cpm": 24.0, "views": 1.2, "ctr": .035},
    "display": {"use": [.70, .72, .72, .70, .64, .52], "cpm": 3.5, "views": 9.0, "ctr": .002},
}
CPM_INCOME_POWER = 0.75  # how strongly prices follow a country's income
COUNTRY_CAP = 0.35       # no single country takes more than this share of the budget
US_GDP = 90000.0
BANDS = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]


def audience(pop: pd.DataFrame, member_sets: list[np.ndarray]) -> pd.DataFrame:
    """Per country: people in any chosen segment (each counted once), and the overlap a simple sum would hide."""
    hits = np.sum(member_sets, axis=0)
    p = pop.assign(hits=hits, match=hits > 0)
    p["w"] = p["stands_for"]
    g = p.groupby("iso")
    out = pd.DataFrame({
        "adults": g["w"].sum(),
        "sum_of_segments": (p["hits"] * p["w"]).groupby(p["iso"]).sum(),
        "matched": (p["match"] * p["w"]).groupby(p["iso"]).sum(),
        "online_matched": (p["match"] * p["online"] * p["w"]).groupby(p["iso"]).sum(),
        "income": (p["income"] * p["match"]).groupby(p["iso"]).sum() / g["match"].sum().clip(lower=1),
    })
    share, n = out["matched"] / out["adults"], g.size()
    # Agresti-Coull interval for the share, since a country has only 120 to 1,500 synthetic people.
    adj = (share * n + 2) / (n + 4)
    err = 1.96 * np.sqrt(adj * (1 - adj) / (n + 4))
    out["share"], out["share_low"], out["share_high"] = share, (adj - err).clip(lower=0), adj + err
    for name, c in CHANNELS.items():
        use = p["band"].map(dict(zip(BANDS, c["use"])))
        out[f"on_{name}"] = (p["match"] * p["online"] * use * p["w"]).groupby(p["iso"]).sum()
    return out


def cells(aud: pd.DataFrame, gdp: pd.Series, goal: str) -> pd.DataFrame:
    rows = []
    for iso, r in aud.iterrows():
        for name, c in CHANNELS.items():
            if r[f"on_{name}"] > 0:
                rows.append({"iso": iso, "channel": name, "people": r[f"on_{name}"],
                             "cpm": c["cpm"] * (gdp[iso] / US_GDP) ** CPM_INCOME_POWER,
                             "views_needed": c["views"], # The country's own income figure, not the sampled people's: with a few hundred people
                             # each, sampled incomes are noisy, and a best split chases the luckiest country.
                             "value": gdp[iso] if goal == "buying power" else 1.0})
    return pd.DataFrame(rows)


def reach(c: pd.DataFrame, spend: np.ndarray, price: float = 1.0) -> np.ndarray:
    """People reached: each extra dollar finds fewer new people."""
    cost = c["cpm"].values * price / 1000 * c["views_needed"].values
    return c["people"].values * (1 - np.exp(-spend / (c["people"].values * cost)))


def split(c: pd.DataFrame, budget: float) -> np.ndarray:
    """The best split makes the last dollar worth the same everywhere. For this curve that has a formula
    once the 'worth of the last dollar' is known, so search for the one that spends the whole budget."""
    cost = c["cpm"].values / 1000 * c["views_needed"].values
    n, first = c["people"].values, c["value"].values / cost
    lo, hi = np.log(first.min()) - 60, np.log(first.max())
    for _ in range(200):
        mid = (lo + hi) / 2
        spend = n * cost * np.clip(np.log(first) - mid, 0, None)
        lo, hi = (mid, hi) if spend.sum() > budget else (lo, mid)
    return spend * budget / spend.sum()


def split_capped(c: pd.DataFrame, budget: float, cap: float = COUNTRY_CAP) -> np.ndarray:
    """The best split, except that a country over the cap is held at it and the rest is split again."""
    iso, spend, held = c["iso"].values, np.zeros(len(c)), np.zeros(len(c), bool)
    cap = max(cap, 1 / c["iso"].nunique())
    while not held.all():
        spend[~held] = split(c[~held], budget - spend[held].sum())
        total = pd.Series(spend).groupby(iso).sum()
        over = np.isin(iso, total.index[total > cap * budget * 1.0001]) & ~held
        if not over.any():
            break
        for k in np.unique(iso[over]):
            spend[iso == k] = split(c[iso == k], cap * budget)
        held |= over
    return spend


def people_once(c: pd.DataFrame, r: np.ndarray, online: pd.Series) -> float:
    """Reach across channels, counting a person once (assumes channels overlap by chance)."""
    miss = pd.Series(1 - r / c["iso"].map(online).values).groupby(c["iso"].values).prod()
    return float(((1 - miss) * online.reindex(miss.index)).sum())


def by_country(fc: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for x in fc["lines"]:
        out[x["iso"]] = out.get(x["iso"], 0) + x["spend"]
    return out


def compare(steered: dict, model: dict) -> dict:
    """What a person's changes did, measured with the model's own numbers."""
    a, b = by_country(steered), by_country(model)
    moved = sum(max(0.0, a.get(i, 0) - b.get(i, 0)) for i in {*a, *b})
    return {"moved": moved / sum(b.values()), "model_reached": model["reached"], "model_spend": b,
            "worth_change": steered["worth"] / model["worth"] - 1}


def forecast(aud: pd.DataFrame, gdp: pd.Series, budget: float, goal: str = "buying power", max_countries: int = 10,
             only: list[str] | None = None, shares: dict[str, float] | None = None) -> dict:
    """shares: countries a person has fixed, as a share of the budget (0 leaves one out). The model splits the rest."""
    aud = aud[aud["online_matched"] > 0]
    if only:
        aud = aud[aud.index.isin(only)]
    shares = {i: x for i, x in (shares or {}).items() if i in aud.index}
    c = cells(aud[[shares.get(i, 1) > 0 for i in aud.index]], gdp, goal)
    if c.empty:
        return {"lines": [], "reached": 0}
    fixed, left = c["iso"].isin(shares), budget * (1 - sum(shares.values()))
    parts = [c[c["iso"] == i].assign(spend=lambda d, x=x: split(d, x * budget)) for i, x in shares.items() if x > 0]
    room, free = max_countries - len(parts), c[~fixed]
    if left > 0.001 * budget and room > 0 and len(free):
        cap = COUNTRY_CAP * budget / left
        first = pd.Series(split_capped(free, left, cap)).groupby(free["iso"].values).sum().nlargest(room)
        free = free[free["iso"].isin(first.index)].reset_index(drop=True)
        parts.append(free.assign(spend=split_capped(free, left, cap)))
    c = pd.concat(parts, ignore_index=True)
    c = c[c["spend"] >= max(1.0, budget * 0.002)].reset_index(drop=True)
    c["spend"] *= budget / c["spend"].sum()
    s, online = c["spend"].values, aud["online_matched"]
    c["reached"] = reach(c, s)
    c["views"] = s / c["cpm"] * 1000
    c["clicks"] = c["views"] * c["channel"].map(lambda n: CHANNELS[n]["ctr"])
    equal = np.full(len(c), budget / len(c))
    worth = c["value"].values
    return {
        "worth": float((c["reached"] * worth).sum()),
        "lines": c.sort_values("spend", ascending=False).round(2).to_dict("records"),
        "reached": people_once(c, c["reached"].values, online),
        "reached_low": people_once(c, reach(c, s, 1.3), online),
        "reached_high": people_once(c, reach(c, s, 0.7), online),
        "views": float(c["views"].sum()), "clicks": float(c["clicks"].sum()),
        "better_than_equal_split": float((worth * c["reached"]).sum() / (worth * reach(c, equal)).sum() - 1),
    }


# ---------- 4. Watch it run ----------

FAULTS = ["overspend", "underspend", "price", "weak_ad", "tired_ad"]
DAYS = 14


def simulate(lines: list[dict], seed: int, n_faults: int = 3) -> tuple[pd.DataFrame, dict]:
    """A made-up two weeks of results. Some lines get a hidden fault, so the checks can be marked."""
    rng = np.random.default_rng(seed)
    big = [i for i, ln in enumerate(lines) if ln["clicks"] / DAYS >= 8]  # smaller lines can't be judged in two weeks
    chosen = rng.permutation(big)[: min(n_faults, len(big))]
    truth = {int(i): str(rng.choice(FAULTS)) for i in chosen}
    rows = []
    for i, ln in enumerate(lines):
        fault, daily, ctr = truth.get(i), ln["spend"] / DAYS, CHANNELS[ln["channel"]]["ctr"]
        for d in range(DAYS):
            spend = daily * rng.lognormal(0, 0.08) * {"overspend": 1.5, "underspend": 0.5}.get(fault, 1)
            cpm = ln["cpm"] * rng.lognormal(0, 0.07) * (1.6 if fault == "price" and d >= 5 else 1)
            views = int(spend / cpm * 1000)
            rate = ctr * {"weak_ad": 0.5}.get(fault, 1) * (0.93**d if fault == "tired_ad" else 1)
            rows.append({"line": i, "day": d, "spend": spend, "views": views, "clicks": int(rng.binomial(views, rate))})
    return pd.DataFrame(rows), truth


def _z(c1, n1, c2, n2) -> float:
    p = (c1 + c2) / max(n1 + n2, 1)
    return (c1 / max(n1, 1) - c2 / max(n2, 1)) / max(np.sqrt(p * (1 - p) * (1 / max(n1, 1) + 1 / max(n2, 1))), 1e-12)


def check(lines: list[dict], days: pd.DataFrame) -> list[dict]:
    """Five questions per line. A finding needs to be both large and unlikely to be luck."""
    found = []
    whole = days.groupby("line")[["views", "clicks"]].sum()
    for i, ln in enumerate(lines):
        d = days[days["line"] == i].sort_values("day")
        late, early, tot = d.tail(4), d.head(4), d.sum()

        def add(kind, fact, fix, i=i, ln=ln):
            found.append({"line": i, "iso": ln["iso"], "channel": ln["channel"], "kind": kind, "fact": fact, "fix": fix})

        pace = tot["spend"] / ln["spend"]
        if pace > 1.15:
            add("overspend", f"Spent {pace - 1:.0%} more than planned", "Lower the daily cap")
        elif pace < 0.85:
            add("underspend", f"Spent {1 - pace:.0%} less than planned", "Raise the bid or widen the audience")
        price = late["spend"].sum() / max(late["views"].sum(), 1) * 1000 / ln["cpm"]
        if price > 1.25:
            add("price", f"Views now cost {price - 1:.0%} more than forecast", "Cap the bid, or move budget to a cheaper channel")
        fade = (late["clicks"].sum() / max(late["views"].sum(), 1)) / max(early["clicks"].sum() / max(early["views"].sum(), 1), 1e-9)
        if fade < 0.75 and _z(late["clicks"].sum(), late["views"].sum(), early["clicks"].sum(), early["views"].sum()) < -3.5:
            add("tired_ad", f"Click rate fell {1 - fade:.0%} since the first days", "Replace the advert")
            continue
        peers = [j for j, o in enumerate(lines) if o["channel"] == ln["channel"] and j != i]
        if peers:
            # The middle peer, so that one bad neighbour doesn't move the yardstick.
            rates = (whole.loc[peers, "clicks"] / whole.loc[peers, "views"].clip(lower=1))
            mid = rates.median()
            rel = (tot["clicks"] / max(tot["views"], 1)) / max(mid, 1e-9)
            expected = mid * tot["views"]
            if rel < 0.75 and (tot["clicks"] - expected) / max(np.sqrt(expected), 1) < -3.5:
                add("weak_ad", f"Click rate is {1 - rel:.0%} below the same channel elsewhere", "Try a different advert for this country")
    return found


def grade(lines: list[dict], runs: int = 60) -> dict:
    """How often the checks are right when we know the hidden faults."""
    caught = total = false = clean = 0
    for seed in range(runs):
        days, truth = simulate(lines, seed)
        said = {(f["line"], f["kind"]) for f in check(lines, days)}
        total += len(truth)
        caught += sum((i, k) in said for i, k in truth.items())
        clean += len(lines) - len(truth)
        false += len({i for i, _ in said} - set(truth))
    return {"faults": total, "caught": caught, "healthy_lines": clean, "false_alarms": false}
