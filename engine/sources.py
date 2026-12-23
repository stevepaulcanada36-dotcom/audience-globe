"""Download the open data the app is built from. Every file is cached in data/raw."""

from __future__ import annotations

import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import pandas as pd

from .paths import RAW

NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
FILES = {
    "countries.geojson": NE + "ne_110m_admin_0_countries.geojson",
    "cities.geojson": NE + "ne_50m_populated_places_simple.geojson",
    "iab_audience.tsv": "https://raw.githubusercontent.com/InteractiveAdvertisingBureau/Taxonomies/HEAD/"
                        "Audience%20Taxonomies/Audience%20Taxonomy%201.1.tsv",
    "adult.zip": "https://archive.ics.uci.edu/static/public/2/adult.zip",
}
AGE5 = ["1519", "2024", "2529", "3034", "3539", "4044", "4549", "5054", "5559", "6064", "6569", "7074", "7579", "80UP"]
INDICATORS = {
    "population": "SP.POP.TOTL", "female_pct": "SP.POP.TOTL.FE.ZS", "internet_pct": "IT.NET.USER.ZS",
    "gdp_ppp": "NY.GDP.PCAP.PP.CD", "gini": "SI.POV.GINI", "degree_pct": "SE.TER.CUAT.BA.ZS",
    **{f"{s}_{a}": f"SP.POP.{a}.{s}.5Y" for s in ("FE", "MA") for a in AGE5},
}


def _get(url: str) -> bytes:
    r = httpx.get(url, timeout=90, follow_redirects=True)
    r.raise_for_status()
    return r.content


def fetch_files() -> None:
    def one(item):
        name, url = item
        if not (RAW / name).exists():
            (RAW / name).write_bytes(_get(url))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, FILES.items()))


def world_bank() -> pd.DataFrame:
    """Latest value of each indicator per country (index: ISO3)."""
    path = RAW / "world_bank.csv"
    if not path.exists():
        def one(item):
            name, code = item
            url = f"https://api.worldbank.org/v2/country/all/indicator/{code}?format=json&per_page=400&mrnev=1"
            rows = json.loads(_get(url))[1]
            return pd.Series({r["countryiso3code"]: r["value"] for r in rows if r["countryiso3code"]}, name=name)
        with ThreadPoolExecutor(4) as pool:
            pd.concat(list(pool.map(one, INDICATORS.items())), axis=1).rename_axis("iso").to_csv(path)
    return pd.read_csv(path, index_col="iso", keep_default_na=False, na_values=[""])


def countries() -> pd.DataFrame:
    feats = json.loads((RAW / "countries.geojson").read_text(encoding="utf-8"))["features"]
    rows = [{"iso": f["properties"]["ADM0_A3"], "name": f["properties"]["NAME_LONG"], "region": f["properties"]["SUBREGION"],
             "lat": f["properties"]["LABEL_Y"], "lon": f["properties"]["LABEL_X"]} for f in feats]
    return pd.DataFrame(rows).set_index("iso")


def cities() -> pd.DataFrame:
    feats = json.loads((RAW / "cities.geojson").read_text(encoding="utf-8"))["features"]
    rows = [{"iso": f["properties"]["adm0_a3"], "city": f["properties"]["name"], "lat": f["geometry"]["coordinates"][1],
             "lon": f["geometry"]["coordinates"][0], "pop": max(f["properties"]["pop_max"], 1000)} for f in feats]
    return pd.DataFrame(rows)


ADULT_COLS = ["age", "workclass", "fnlwgt", "education", "education_num", "marital", "occupation", "relationship",
              "race", "sex", "gain", "loss", "hours", "country", "income"]


def adult() -> tuple[pd.DataFrame, pd.DataFrame]:
    """UCI Adult: real, anonymised 1994 US census records, as (training, holdout), recoded to our columns."""
    z = zipfile.ZipFile(RAW / "adult.zip")
    out = []
    for name, skip in (("adult.data", 0), ("adult.test", 1)):
        d = pd.read_csv(io.BytesIO(z.read(name)), names=ADULT_COLS, skiprows=skip, skipinitialspace=True, na_values="?")
        out.append(recode(d[(d["age"] >= 18)].dropna(subset=["occupation"])))
    return out[0], out[1]


EDU = ["no diploma", "high school", "some college", "bachelor's degree", "advanced degree"]
AGE_EDGES = list(range(20, 80, 5))
JOB = {"Exec-managerial": "manager", "Prof-specialty": "professional", "Tech-support": "technical support",
       "Sales": "sales", "Adm-clerical": "office support", "Craft-repair": "skilled trades",
       "Machine-op-inspct": "factory work", "Transport-moving": "transport", "Handlers-cleaners": "manual work",
       "Farming-fishing": "farming or fishing", "Protective-serv": "protective services",
       "Other-service": "service work", "Priv-house-serv": "service work", "Armed-Forces": "protective services"}


def recode(d: pd.DataFrame) -> pd.DataFrame:
    n = d["education_num"]
    married = d["marital"].str.startswith("Married")
    return pd.DataFrame({
        "age": pd.cut(d["age"], [0, *[e - 1 for e in AGE_EDGES], 200], labels=[18, *AGE_EDGES]).astype(int),
        "sex": d["sex"].map({"Male": "man", "Female": "woman"}),
        "education": pd.cut(n, [0, 8, 9, 12, 13, 20], labels=EDU).astype(str),
        "job": d["occupation"].map(JOB),
        "family": married.map({True: "married", False: None}).fillna(
            d["marital"].map({"Never-married": "single"}).fillna("formerly married")),
        "hours": pd.cut(d["hours"], [0, 34, 40, 49, 200], labels=["part time", "full time", "long hours", "very long hours"]).astype(str),
        "high_income": d["income"].str.contains(">50K").map({True: "yes", False: "no"}),
    }).reset_index(drop=True)
