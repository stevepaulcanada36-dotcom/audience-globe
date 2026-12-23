"""What people said in the last 30 days.

Posts come from the last30days engine by Matt Van Horn (MIT), run as a separate program. World news volume by
country comes from the GDELT Project. Both are free and need no key. Results are kept for a day.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time

import httpx

from .paths import CACHE, VENDOR

L30_REPO = "https://github.com/mvanhorn/last30days-skill"
L30_COMMIT = "d95277f2d684b4004383158cd71772e82dfd5cdb"
ENGINE = VENDOR / "last30days" / "skills" / "last30days" / "scripts" / "last30days.py"
SOURCES = "reddit,hackernews,polymarket,github"
_one_search = threading.Lock()  # each search is a separate program, and a small server has room for one
_gdelt_lock, _gdelt_last = threading.Lock(), [0.0]


def fetch_engine() -> None:
    home = VENDOR / "last30days"
    if (home / "skills").exists():
        return
    home.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q"], ["fetch", "-q", "--depth", "1", L30_REPO, L30_COMMIT], ["checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", *args], cwd=home, check=True)


def _cached(kind: str, topic: str, make):
    key = hashlib.sha256(f"{kind}|{topic.lower()}|{dt.date.today()}".encode()).hexdigest()[:24]
    path = CACHE / f"{kind}_{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    value = make()
    if value.get("status") == "ok":  # failures are tried again next time
        path.write_text(json.dumps(value), encoding="utf-8")
    return value


def clean_topic(topic: str) -> str:
    return re.sub(r"[^\w\s&'+.-]", " ", topic).strip(" -")[:80]


def posts(topic: str) -> dict:
    def make():
        if not ENGINE.exists():
            return {"status": "missing", "note": "Run `python -m engine.prepare` to fetch the last30days engine.", "posts": []}
        out = CACHE / f"l30_{os.getpid()}_{threading.get_ident()}.json"
        cmd = [sys.executable, str(ENGINE), "--research-only", "--emit", "json", "--quick", "--no-browser-cookies",
               "--search", SOURCES, "--web-backend", "none", "--output", str(out), "--", topic]
        env = {**os.environ, "LAST30DAYS_ALLOW_ENGINE_PLAN": "1", "PYTHONIOENCODING": "utf-8"}
        try:
            with _one_search:
                subprocess.run(cmd, cwd=ENGINE.parent, env=env, capture_output=True, timeout=120, check=False)
            d = json.loads(out.read_text(encoding="utf-8"))
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return {"status": "failed", "note": "The last30days engine did not finish.", "posts": []}
        finally:
            out.unlink(missing_ok=True)
        items = [{"title": r["title"], "url": r["url"] if str(r["url"]).startswith("https://") else None, "source": r["source"],
                  "date": r.get("published_at"), "engagement": sum(v for v in (r.get("engagement") or {}).values() if isinstance(v, (int, float))),
                  "relevance": round(r.get("relevance_score") or 0, 2)} for r in d.get("results", [])]
        return {"status": "ok", "posts": items, "sources": d.get("source_status", {})}
    return _cached("posts", topic, make)


def gdelt_query(topic: str) -> str:
    """Look for the singular and the plural, since GDELT matches exact words."""
    other = topic[:-1] if topic.endswith("s") else topic + "s"
    words = " OR ".join(f'"{t}"' if " " in t else t for t in (topic, other))
    return f"({words})"


def news(topic: str, names: dict[str, str]) -> dict:
    """Share of each country's news that mentions the topic, by day, and whether it is rising."""
    def make():
        with _gdelt_lock:
            for attempt in range(3):
                # GDELT asks for one request per 5 seconds, and longer pauses once it is annoyed.
                time.sleep(max(0, 6 + 6 * attempt - (time.time() - _gdelt_last[0])))
                try:
                    r = httpx.get("https://api.gdeltproject.org/api/v2/doc/doc", timeout=40, params={
                        "query": gdelt_query(topic), "mode": "timelinesourcecountry", "timespan": "30d", "format": "json"})
                    series = r.json().get("timeline", [])
                    break
                except (httpx.HTTPError, ValueError):
                    pass
                finally:
                    _gdelt_last[0] = time.time()
            else:
                return {"status": "failed", "note": "GDELT did not answer. It may be busy: try again in a minute.", "countries": {}}
        return {"status": "ok", "countries": summarise(series, names)}
    return _cached("news", topic, make)


ALIASES = {"South Korea": "KOR", "North Korea": "PRK", "Russia": "RUS", "Czech Republic": "CZE", "Macedonia": "MKD", "Laos": "LAO",
           "Ivory Coast": "CIV", "Swaziland": "SWZ", "Slovak Republic": "SVK", "Gambia": "GMB", "Congo": "COG", "Brunei": "BRN"}


def summarise(series: list[dict], names: dict[str, str]) -> dict:
    out = {}
    for s in series:
        name = s["series"].replace(" Volume Intensity", "")
        iso, vals = names.get(name) or ALIASES.get(name), [float(p["value"]) for p in s["data"]]
        if not iso or sum(vals) == 0:
            continue
        week, before = sum(vals[-7:]) / 7, sum(vals[:-7]) / max(len(vals) - 7, 1)
        out[iso] = {"days": [round(v, 4) for v in vals], "average": round(sum(vals) / len(vals), 4),
                    "active_days": sum(v > 0 for v in vals),
                    # A trend needs coverage on several days, otherwise one article looks like a boom.
                    "change": round(week / before - 1, 2) if before > 0 and sum(v > 0 for v in vals) >= 8 else None}
    return out
