"""The numbers behind the Data lab: how the synthetic people compare with real ones, column by column,
relationship by relationship and country by country. Built once by engine.prepare."""

from __future__ import annotations

import base64

import numpy as np
import pandas as pd

from .population import BANDS, DEGREE
from .sources import EDU

LABELS = {"age": "Age", "sex": "Sex", "education": "Education", "job": "Work", "family": "Family", "hours": "Hours", "high_income": "High income"}
ORDER = {"education": EDU, "hours": ["part time", "full time", "long hours", "very long hours"], "family": ["single", "married", "formerly married"],
         "high_income": ["yes", "no"]}


def cramers_v(a: pd.Series, b: pd.Series) -> float:
    """How strongly two columns go together: 0 is not at all, 1 is completely. Corrected for chance."""
    t = pd.crosstab(a, b).to_numpy(float)
    n, (r, k) = t.sum(), t.shape
    expected = t.sum(1, keepdims=True) @ t.sum(0, keepdims=True) / n
    phi2 = max(0.0, ((t - expected) ** 2 / expected).sum() / n - (r - 1) * (k - 1) / (n - 1))
    r, k = r - (r - 1) ** 2 / (n - 1), k - (k - 1) ** 2 / (n - 1)
    return float(np.sqrt(phi2 / max(min(r, k) - 1, 1e-9)))


def relations(df: pd.DataFrame, cols: list[str]) -> list[list[float]]:
    return [[1.0 if a == b else round(cramers_v(df[a], df[b]), 3) for b in cols] for a in cols]


def analyse(real: pd.DataFrame, synthetic: pd.DataFrame, shuffled: pd.DataFrame, levels: dict, curve: list[float]) -> dict:
    """`real` is the test set, which the network never saw."""
    cols, columns = list(levels), {}
    for c in cols:
        names = ORDER.get(c) or (levels[c] if c == "age" else real[c].value_counts().index.tolist())
        rich = {}
        for tag, d in (("real", real), ("synthetic", synthetic)):
            g = d["high_income"].eq("yes").groupby(d[c]).agg(["mean", "size"])
            rich[tag] = [round(float(g["mean"].get(v, 0)), 4) if g["size"].get(v, 0) >= 30 else None for v in names]
        columns[c] = {"label": LABELS[c], "levels": [str(v) for v in names], "high_income": rich,
                      **{tag: [round(float((d[c] == v).mean()), 4) for v in names] for tag, d in (("real", real), ("synthetic", synthetic))}}
    return {"columns": columns, "relations": {"labels": [LABELS[c] for c in cols], "real": relations(real, cols),
                                              "synthetic": relations(synthetic, cols), "shuffled": relations(shuffled, cols)},
            "curve": [round(v, 3) for v in curve], "tested_on": len(real)}


def by_country(pop: pd.DataFrame, targets: pd.DataFrame, before: dict[str, float]) -> list[dict]:
    """Degrees and ages in each country: World Bank, the network alone, and after fitting."""
    out = []
    for iso, g in pop.groupby("iso"):
        t = targets.loc[iso]
        goal = np.array([t[f"woman|{b}"] + t[f"man|{b}"] for b in BANDS])
        out.append({"iso": iso, "name": t["name"], "adults": round(float(t["adults"])), "degree_known": not bool(t["degree_pct_estimated"]),
                    "degree": round(float(t["degree_pct"]), 1), "degree_before": round(before[iso], 1),
                    "degree_after": round(100 * float(g["education"].isin(DEGREE).mean()), 1),
                    "ages": (goal / goal.sum()).round(4).tolist(), "ages_after": [round(float((g["band"] == b).mean()), 4) for b in BANDS]})
    return out


def export_decoder(gen) -> dict:
    """The half of the network that makes people, small enough to run in the browser."""
    layers = [m for m in gen.net.dec if hasattr(m, "weight")]

    def pack(t):
        return base64.b64encode(t.detach().numpy().astype("<f4").tobytes()).decode()
    return {"code": gen.net.code, "columns": [{"key": c, "levels": [str(x) for x in v]} for c, v in gen.levels.items()],
            "layers": [{"in": m.in_features, "out": m.out_features, "w": pack(m.weight), "b": pack(m.bias)} for m in layers]}
