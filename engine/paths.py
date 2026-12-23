from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
BUILD = ROOT / "data" / "build"
CACHE = ROOT / "data" / "cache"
VENDOR = ROOT / "vendor"
for _p in (RAW, BUILD, CACHE):
    _p.mkdir(parents=True, exist_ok=True)
