"""A small variational autoencoder for tables of categories, and the tests that say how good it is.

Each column is one-hot encoded. The encoder squeezes a row into a cloud in an 8-number code space, the
decoder turns a point in that space back into one probability table per column, and new people come from
decoding random points. Categories are DRAWN from those probabilities, never rounded to the likeliest,
because rounding would erase minorities.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_predict
from torch import nn


class TableVAE(nn.Module):
    def __init__(self, sizes: list[int], code: int = 8, width: int = 192):
        super().__init__()
        self.sizes, self.code = sizes, code
        n = sum(sizes)
        self.enc = nn.Sequential(nn.Linear(n, width), nn.SiLU(), nn.Linear(width, width), nn.SiLU())
        self.mu, self.logvar = nn.Linear(width, code), nn.Linear(width, code)
        self.dec = nn.Sequential(nn.Linear(code, width), nn.SiLU(), nn.Linear(width, width), nn.SiLU(), nn.Linear(width, n))

    def loss(self, x, target):
        h = self.enc(x)
        mu, logvar = self.mu(h), self.logvar(h).clamp(-8, 4)
        z = mu + torch.exp(0.5 * logvar) * torch.randn_like(mu)
        parts = self.dec(z).split(self.sizes, dim=1)
        rebuild = sum(nn.functional.cross_entropy(p, target[:, j]) for j, p in enumerate(parts))
        kl = 0.5 * (mu**2 + logvar.exp() - 1 - logvar).sum(1).mean()
        return rebuild + kl


class Generator:
    def fit(self, df: pd.DataFrame, epochs: int = 40, seed: int = 0) -> Generator:
        torch.manual_seed(seed)
        self.levels = {c: sorted(df[c].unique()) for c in df}
        codes = np.column_stack([pd.Categorical(df[c], self.levels[c]).codes for c in df]).astype("int64")
        target = torch.from_numpy(codes)
        sizes = [len(v) for v in self.levels.values()]
        x = torch.cat([nn.functional.one_hot(target[:, j], s) for j, s in enumerate(sizes)], 1).float()
        self.net = TableVAE(sizes)
        opt = torch.optim.Adam(self.net.parameters(), lr=2e-3)
        steps = epochs * (len(x) // 512)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps)
        self.curve = []
        for step in range(steps):
            i = torch.randint(len(x), (512,))
            loss = self.net.loss(x[i], target[i])
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            if step % (steps // 60) == 0:
                self.curve.append(float(loss.detach()))
        self.final_loss = float(loss.detach())
        return self

    def sample(self, n: int, seed: int = 0) -> pd.DataFrame:
        g = torch.Generator().manual_seed(seed)
        with torch.no_grad():
            parts = self.net.dec(torch.randn(n, self.net.code, generator=g)).split(self.net.sizes, dim=1)
            draws = [torch.multinomial(p.softmax(1), 1, generator=g)[:, 0].numpy() for p in parts]
        return pd.DataFrame({c: np.array(v, dtype=object)[d] for (c, v), d in zip(self.levels.items(), draws)}).infer_objects()


def _codes(df: pd.DataFrame, levels: dict) -> np.ndarray:
    return np.column_stack([pd.Categorical(df[c], levels[c]).codes for c in levels])


def evaluate(train: pd.DataFrame, holdout: pd.DataFrame, tables: dict[str, pd.DataFrame], levels: dict) -> dict:
    """Score each table against people the generator never saw."""
    n = min(len(holdout), *(len(t) for t in tables.values()))
    real, target = holdout.sample(n, random_state=0), "high_income"
    feats = {c: v for c, v in levels.items() if c != target}
    train_same = train.sample(n, random_state=1)
    seen, unseen = (set(map(tuple, _codes(t, levels))) for t in (train_same, real))
    pairs = [(a, b) for i, a in enumerate(levels) for b in list(levels)[i + 1:]]

    def tv(a, b):
        return float(a.sub(b, fill_value=0).abs().sum() / 2)

    out = {}
    for name, t in tables.items():
        t = t.sample(n, random_state=2)
        X, y = np.r_[_codes(real, levels), _codes(t, levels)], np.r_[np.zeros(n), np.ones(n)]
        judge = HistGradientBoostingClassifier(max_iter=80, random_state=0)
        told = roc_auc_score(y, cross_val_predict(judge, X, y, cv=3, method="predict_proba")[:, 1])
        use = HistGradientBoostingClassifier(max_iter=80, random_state=0).fit(_codes(t, feats), t[target] == "yes")
        rows = list(map(tuple, _codes(t, levels)))
        out[name] = {
            "column_gap": np.mean([tv(real[c].value_counts(normalize=True), t[c].value_counts(normalize=True)) for c in levels]),
            "pair_gap": np.mean([tv(real[[a, b]].value_counts(normalize=True), t[[a, b]].value_counts(normalize=True)) for a, b in pairs]),
            "tell_apart_auc": told,
            "useful_auc": roc_auc_score(real[target] == "yes", use.predict_proba(_codes(real, feats))[:, 1]),
            "copies_training": np.mean([r in seen for r in rows]),
            "copies_unseen": np.mean([r in unseen for r in rows]),
        }
        out[name] = {k: round(float(v), 4) for k, v in out[name].items()}
    return out
