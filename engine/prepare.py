"""Build everything once: `python -m engine.prepare` (one to two minutes, about 100 MB of downloads)."""

from __future__ import annotations

import json
import shutil

import numpy as np
import pandas as pd

from . import lab, matching, population, signals, sources, vae
from .paths import BUILD, RAW, ROOT


def main() -> None:
    print("1/5 downloading open data")
    sources.fetch_files()
    wb = sources.world_bank()
    signals.fetch_engine()

    print("2/5 training the generator on real census records")
    train, holdout = sources.adult()
    gen = vae.Generator().fit(train)
    print("3/5 testing it against people it never saw")
    # A different seed for every column: sharing one would keep those columns linked.
    shuffled = pd.DataFrame({c: train[c].sample(len(holdout), random_state=i, replace=True).values for i, c in enumerate(train)})
    made = gen.sample(len(holdout))
    scores = vae.evaluate(train, holdout, {"real records": train, "neural network": made,
                                           "columns shuffled": shuffled}, gen.levels)

    print("4/5 building a population for every country")
    targets = population.country_targets(wb, sources.countries())
    pop, checks, before = population.build(gen.sample(20000, seed=1), targets, sources.cities(), np.random.default_rng(0))
    pop.to_pickle(BUILD / "population.pkl")
    targets.to_pickle(BUILD / "countries.pkl")
    analysis = {**lab.analyse(holdout, made, shuffled, gen.levels, gen.curve), "countries": lab.by_country(pop, targets, before), "bands": population.BANDS}
    (BUILD / "lab.json").write_text(json.dumps(analysis), encoding="utf-8")
    (BUILD / "decoder.json").write_text(json.dumps(lab.export_decoder(gen)), encoding="utf-8")

    print("5/5 embedding audience segments and testing the request check")
    seg = matching.load_segments()
    _, texts = matching.person_types(pop)
    np.savez_compressed(BUILD / "vectors.npz", segments=matching.embed(seg["text"].tolist()), types=matching.embed(texts))
    seg.to_pickle(BUILD / "segments.pkl")
    report = {"generator": {"trained_on": len(train), "tested_on": len(holdout), "scores": scores}, "population": checks,
              "moderation": matching.Moderator().fit().test(), "segments": len(seg)}
    (BUILD / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    web = ROOT / "web" / "public" / "data"
    web.mkdir(parents=True, exist_ok=True)
    shutil.copy(RAW / "countries.geojson", web / "countries.geojson")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
