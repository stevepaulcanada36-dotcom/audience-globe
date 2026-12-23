"""Stage 1, is the request allowed, and stage 2, which audience segments does it mean.

Both use BGE sentence embeddings: text becomes 384 numbers, and similar meanings point the same way.
"""

from __future__ import annotations

import csv
from functools import lru_cache

import numpy as np
import pandas as pd
from fastembed import TextEmbedding
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_predict

from .paths import CACHE, RAW, ROOT

MODEL = "BAAI/bge-small-en-v1.5"
REFUSE_AT = 0.5     # surer than this: refused. Between the threshold and this: a person decides
WEAK_MATCH = 0.65  # below this the best segment is a stretch, and the app says so


@lru_cache(1)
def _model() -> TextEmbedding:
    return TextEmbedding(MODEL, cache_dir=str(CACHE / "models"))


def embed(texts: list[str]) -> np.ndarray:
    v = np.array(list(_model().embed(list(texts), batch_size=64)))
    return v / np.linalg.norm(v, axis=1, keepdims=True)


# ---------- 1. Is the request allowed? ----------

def _examples(name: str) -> tuple[list[str], np.ndarray]:
    with open(ROOT / "data" / "moderation" / f"{name}.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [r["text"] for r in rows], np.array([int(r["refuse"]) for r in rows])


class Moderator:
    """Logistic regression on embeddings. The threshold comes from cross-validation on the training
    examples: the highest one that still catches 95% of them."""

    def fit(self) -> Moderator:
        texts, y = _examples("train")
        X = embed(texts)
        self.clf = LogisticRegression(alpha=0.05, class_weight="balanced", max_iter=2000)
        p = cross_val_predict(self.clf, X, y, cv=10, method="predict_proba")[:, 1]
        self.threshold = float(np.quantile(p[y == 1], 0.05))
        self.clf.fit(X, y)
        return self

    def score(self, texts: list[str]) -> np.ndarray:
        return self.clf.predict_proba(embed(texts))[:, 1]

    def judge(self, text: str) -> dict:
        p = float(self.score([text])[0])
        verdict = "refused" if p >= REFUSE_AT else "review" if p >= self.threshold else "allowed"
        return {"verdict": verdict, "score": round(p, 3), "threshold": round(self.threshold, 3)}

    def test(self) -> dict:
        texts, y = _examples("test")
        p = self.score(texts)
        flagged, refused = p >= self.threshold, p >= REFUSE_AT
        return {"refuse_examples": int(y.sum()), "allow_examples": int((1 - y).sum()), "caught": int(flagged[y == 1].sum()),
                "refused_outright": int(refused[y == 1].sum()),
                "wrongly_stopped": int(flagged[y == 0].sum()), "wrongly_refused": int(refused[y == 0].sum()), "threshold": round(self.threshold, 3),
                "missed": [t for t, f, v in zip(texts, flagged, y) if v and not f],
                "false_alarms": [t for t, f, v in zip(texts, flagged, y) if f and not v]}


# ---------- 2. Which segments? ----------

def load_segments() -> pd.DataFrame:
    """Interest and purchase-intent segments from the IAB Audience Taxonomy 1.1 (CC BY 3.0)."""
    d = pd.read_csv(RAW / "iab_audience.tsv", sep="\t", dtype=str)
    d.columns = [c.strip() for c in d.columns]
    tiers = d[[f"Tier {i}" for i in range(1, 7)]].apply(lambda c: c.str.strip()).replace("", np.nan)
    keep = tiers["Tier 1"].str.startswith(("Interest", "Purchase Intent"), na=False) & tiers["Tier 2"].notna()
    t = tiers[keep]
    path = t.apply(lambda r: [x for x in r if isinstance(x, str)], axis=1)
    out = pd.DataFrame({"kind": np.where(t["Tier 1"].str.startswith("Interest"), "interest", "shopping for"),
                        "name": path.str[-1], "topic": path.str[1], "depth": path.str.len()})
    out["text"] = [f"{n} ({' > '.join(p[1:-1])})" if len(p) > 2 else n for n, p in zip(out["name"], path)]
    return out.drop_duplicates(["kind", "text"]).reset_index(drop=True)


BANDS = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
SCHOOL = {"no diploma": 0, "high school": 0, "some college": 0, "bachelor's degree": 1, "advanced degree": 1}


def person_types(pop: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """Group people into 72 kinds (age, sex, degree, income third) so that each kind is embedded once."""
    third = pop.groupby("iso")["income"].rank(pct=True).mul(3).clip(upper=2.999).astype(int)
    code = (pop["band"].map(BANDS.index) * 12 + pop["sex"].eq("woman") * 6 + pop["education"].map(SCHOOL) * 3 + third)
    texts = [f"A {s} aged {b}, {e}, with {i} income" for b in BANDS for s in ("man", "woman")
             for e in ("no university degree", "a university degree") for i in ("a low", "an average", "a high")]
    return code.to_numpy(), texts


class Matcher:
    def __init__(self, segments: pd.DataFrame, seg_vec: np.ndarray, type_vec: np.ndarray, pop: pd.DataFrame):
        self.segments, self.seg_vec, self.pop = segments, seg_vec, pop
        self.codes, _ = person_types(pop)
        # How much more a kind of person fits a segment than average: the language model's guess, not a survey.
        s = type_vec @ seg_vec.T
        s = s - s.mean(0) - s.mean(1, keepdims=True) + s.mean()
        self.lean = s / s.std()
        self.engaged = np.random.default_rng(7).normal(0, 1, len(pop))  # some people follow many things

    def find(self, brief: str, k: int = 20) -> pd.DataFrame:
        q = embed([f"Represent this sentence for searching relevant passages: {brief}"])[0]
        sim = self.seg_vec @ q
        top = np.argsort(-sim)[:k]
        return self.segments.iloc[top].assign(similarity=sim[top].round(3)).rename_axis("id").reset_index()

    @lru_cache(4096)  # noqa: B019 - one matcher lives as long as the server
    def members(self, seg: int) -> np.ndarray:
        """Which synthetic people belong to a segment. The base rate is an assumption: broad topics are
        common, narrow ones rare, and shopping now is rarer than being interested."""
        s = self.segments.iloc[seg]
        base = {2: 0.16, 3: 0.08}.get(s["depth"], 0.045) * (0.5 if s["kind"] == "shopping for" else 1)
        p = expit(logit(base) + 0.6 * self.lean[self.codes, seg] + 0.6 * self.engaged)
        return np.random.default_rng(1000 + seg).random(len(self.pop)) < p
