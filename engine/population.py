"""Turn the generator's people into a population for every country.

Real, per country (World Bank): adults by age and sex, share of adults with a degree, internet use, average
income (GDP per person, PPP) and inequality (Gini). Relationships between attributes come from the generator,
which learned them from US census records. So totals are local, and relationships are American: a stated limit.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.special import expit, logit
from scipy.stats import norm

from .sources import AGE5

FEWEST, MOST, TOTAL = 120, 1500, 40000  # synthetic people per country, and roughly overall
BANDS = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
BAND_PARTS = {"18-24": ["1519", "2024"], "25-34": ["2529", "3034"], "35-44": ["3539", "4044"],
              "45-54": ["4549", "5054"], "55-64": ["5559", "6064"], "65+": AGE5[10:]}
DEGREE = ["bachelor's degree", "advanced degree"]


def band(age: pd.Series) -> pd.Series:
    return pd.cut(age, [0, 24, 34, 44, 54, 64, 200], labels=BANDS).astype(str)


def country_targets(wb: pd.DataFrame, names: pd.DataFrame) -> pd.DataFrame:
    """One row per country: adults in each sex and age cell, plus the other totals. Gaps are filled and flagged."""
    d = names.join(wb, how="inner").dropna(subset=["population", "FE_2024", "gdp_ppp"]).copy()
    for sex, code in (("woman", "FE"), ("man", "MA")):
        half = d["population"] * (d["female_pct"] if code == "FE" else 100 - d["female_pct"]) / 100
        for b, parts in BAND_PARTS.items():
            share = sum(d[f"{code}_{p}"] * (0.4 if p == "1519" else 1) for p in parts)  # 18 and 19 of 15-19
            d[f"{sex}|{b}"] = half * share / 100
    d["adults"] = d[[f"{s}|{b}" for s in ("woman", "man") for b in BANDS]].sum(axis=1)
    x = np.log(d["gdp_ppp"])
    for col in ("degree_pct", "internet_pct", "gini"):
        known = d[col].notna()
        d[col + "_estimated"] = ~known
        y = logit(d.loc[known, col].clip(0.5, 99.5) / 100)
        slope, start = np.polyfit(x[known], y, 1)
        d.loc[~known, col] = 100 * expit(start + slope * x[~known])
    return d


def ipf(seed: pd.DataFrame, row: pd.Series, fit_degree: bool = True, rounds: int = 60) -> np.ndarray:
    """Scale each seed person's weight until age, sex and (optionally) degree totals all match."""
    cell = (seed["sex"] + "|" + seed["band"]).values
    has_degree = seed["education"].isin(DEGREE).values
    w = np.ones(len(seed))
    groups = [(cell == c, row[c]) for c in np.unique(cell)]
    if fit_degree:
        share = float(np.clip(row["degree_pct"], 0.5, 95)) / 100
        groups += [(has_degree, share * row["adults"]), (~has_degree, (1 - share) * row["adults"])]
    for _ in range(rounds):
        before = w.copy()
        for mask, goal in groups:
            w[mask] *= goal / w[mask].sum()
        if np.abs(w / before - 1).max() < 1e-6:
            break
    return w


def how_many(adults: pd.Series) -> pd.Series:
    """More people for bigger countries, by square root, so that small ones still have enough to measure."""
    root = np.sqrt(adults)
    return (root / root.sum() * TOTAL).clip(FEWEST, MOST).round().astype(int)


def build(seed: pd.DataFrame, targets: pd.DataFrame, cities: pd.DataFrame, rng: np.random.Generator) -> tuple[pd.DataFrame, dict, dict]:
    seed = seed.assign(band=band(seed["age"]))
    # Who earns more within a country: American pattern for the order, local figures for the amounts.
    level = seed["high_income"].eq("yes") * 1.2 + seed["education"].map(
        {"no diploma": 0, "high school": 0.3, "some college": 0.45, "bachelor's degree": 0.9, "advanced degree": 1.2})
    out, held_out, fitted, before, counts = [], [], [], {}, how_many(targets["adults"])
    for iso, row in targets.iterrows():
        w = ipf(seed, row)
        pick = rng.choice(len(seed), counts[iso], p=w / w.sum())
        p = seed.iloc[pick].reset_index(drop=True)
        p.insert(0, "iso", iso)
        p["stands_for"] = row["adults"] / counts[iso]
        # Income: rank people, then read the rank off a log-normal curve with the country's mean and Gini.
        score = level.values[pick] + rng.normal(0, 0.8, len(p))
        rank = (pd.Series(score).rank().values - 0.5) / len(p)
        sigma = np.sqrt(2) * norm.ppf((row["gini"] / 100 + 1) / 2)
        p["income"] = (row["gdp_ppp"] * np.exp(sigma * norm.ppf(rank) - sigma**2 / 2)).round(-2)
        # Internet use: matches the national rate; younger, richer and educated people first (assumed tilt).
        tilt = 1.2 * (rank - 0.5) - 0.035 * (p["age"] - 40) + 0.8 * p["education"].isin(DEGREE)
        lo, hi = -15.0, 15.0
        rate = float(np.clip(row["internet_pct"], 1, 99.5)) / 100
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if expit(tilt + mid).mean() < rate else (lo, mid)
        chance = expit(tilt + mid).values
        p["online"] = rng.random(len(p)) < chance
        place = cities[cities["iso"] == iso]
        if len(place):
            c = place.iloc[rng.choice(len(place), len(p), p=(place["pop"] / place["pop"].sum()).values)]
            p["city"], lat, lon = c["city"].values, c["lat"].values, c["lon"].values
            spread = 0.35
        else:
            p["city"], lat, lon, spread = row["name"], row["lat"], row["lon"], 0.8
        p["lat"] = (lat + rng.normal(0, spread, len(p))).round(3)
        p["lon"] = (lon + rng.normal(0, spread, len(p)) / max(np.cos(np.radians(row["lat"])), 0.3)).round(3)
        out.append(p)
        fitted.append(abs(p["education"].isin(DEGREE).mean() * 100 - row["degree_pct"]))
        free = ipf(seed, row, fit_degree=False)
        before[iso] = float(100 * free[seed["education"].isin(DEGREE).values].sum() / free.sum())
        if not row["degree_pct_estimated"]:
            held_out.append(abs(before[iso] - row["degree_pct"]))
    pop = pd.concat(out, ignore_index=True)
    pop.insert(0, "id", np.arange(len(pop)))
    checks = {"countries": len(targets), "people": len(pop), "adults": int(targets["adults"].sum()),
              "degree_gap_fitted": round(float(np.mean(fitted)), 1), "degree_gap_held_out": round(float(np.mean(held_out)), 1),
              "degree_countries": len(held_out),
              "estimated": {c: int(targets[c + "_estimated"].sum()) for c in ("degree_pct", "internet_pct", "gini")}}
    return pop, checks, before
