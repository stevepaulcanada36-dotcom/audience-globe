import base64
import json

import numpy as np
import pandas as pd
import pytest

from engine import lab
from engine.paths import BUILD

built = pytest.mark.skipif(not (BUILD / "lab.json").exists(), reason="nothing built yet")


def test_link_strength():
    r = np.random.default_rng(0)
    a = pd.Series(r.integers(0, 4, 5000))
    assert lab.cramers_v(a, a) == pytest.approx(1, abs=0.01)
    assert lab.cramers_v(a, pd.Series(r.integers(0, 4, 5000))) < 0.04


@built
def test_shuffled_columns_really_are_unlinked():
    m = np.array(json.loads((BUILD / "lab.json").read_text())["relations"]["shuffled"])
    assert m[~np.eye(len(m), dtype=bool)].max() < 0.05


@built
def test_exported_network_makes_the_same_kind_of_people():
    """Runs the exported numbers the way the browser does, and compares with the stored synthetic shares."""
    d = json.loads((BUILD / "decoder.json").read_text())
    shares = json.loads((BUILD / "lab.json").read_text())["columns"]
    x = np.random.default_rng(0).normal(size=(20000, d["code"]))
    for k, layer in enumerate(d["layers"]):
        w, b = (np.frombuffer(base64.b64decode(layer[n]), "<f4") for n in "wb")
        x = x @ w.reshape(layer["out"], layer["in"]).T + b
        x = x / (1 + np.exp(-x)) if k < len(d["layers"]) - 1 else x
    at = 0
    for c in d["columns"]:
        part = x[:, at:at + len(c["levels"])]
        at += len(c["levels"])
        p = np.exp(part - part.max(1, keepdims=True))
        p = (p / p.sum(1, keepdims=True)).mean(0)
        stored = shares[c["key"]]
        assert dict(zip(c["levels"], p)) == pytest.approx(dict(zip(stored["levels"], stored["synthetic"])), abs=0.02)
