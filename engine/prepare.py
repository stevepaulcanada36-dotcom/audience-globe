"""Build everything once: `python -m engine.prepare` (one to two minutes, about 100 MB of downloads)."""

from __future__ import annotations

import json
import shutil
import subprocess

import numpy as np

from . import matching, population, sources, vae
from .paths import BUILD, RAW, ROOT, VENDOR

L30_REPO = "https://github.com/mvanhorn/last30days-skill"
L30_COMMIT = "d95277f2d684b4004383158cd71772e82dfd5cdb"


def fetch_last30days() -> None:
    home = VENDOR / "last30days"
    if (home / "skills").exists():
        return
    home.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q"], ["fetch", "-q", "--depth", "1", L30_REPO, L30_COMMIT], ["checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", *args], cwd=home, check=True)


def main() -> None:
    print("1/5 downloading open data")
    sources.fetch_files()
    wb = sources.world_bank()
    fetch_last30days()

    print("2/5 training the generator on real census records")
    train, holdout = sources.adult()
    gen = vae.Generator().fit(train)
    print("3/5 testing it against people it never saw")
    shuffled = train.apply(lambda c: c.sample(len(holdout), random_state=len(c.name), replace=True).values)
    scores = vae.evaluate(train, holdout, {"real records": train, "neural network": gen.sample(len(holdout)),
                                           "columns shuffled": shuffled}, gen.levels)

    print("4/5 building a population for every country")
    targets = population.country_targets(wb, sources.countries())
    pop, checks = population.build(gen.sample(20000, seed=1), targets, sources.cities(), np.random.default_rng(0))
    pop.to_pickle(BUILD / "population.pkl")
    targets.to_pickle(BUILD / "countries.pkl")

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
