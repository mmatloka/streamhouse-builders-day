"""Fetch real Warsaw road routes once from OSRM and store them in generator/routes.json.

  uv run python -m tools.fetch_routes

Every base → scene and scene → hospital pair from generator/city.py. The demo replays the stored routes,
so it never depends on the public OSRM server (its usage policy asks for light use: one request at a time).
Route geometry © OpenStreetMap contributors (ODbL).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import requests

from generator.city import BASES, HOSPITALS, SCENES

OSRM = "https://router.project-osrm.org/route/v1/driving/{a_lon},{a_lat};{b_lon},{b_lat}"
OUT = Path(__file__).resolve().parent.parent / "generator" / "routes.json"


def route_key(kind_a: str, a: str, kind_b: str, b: str) -> str:
    return f"{kind_a}:{a}>{kind_b}:{b}"


def fetch(a: tuple[float, float], b: tuple[float, float]) -> dict:
    url = OSRM.format(a_lat=a[0], a_lon=a[1], b_lat=b[0], b_lon=b[1])
    for attempt in range(4):
        r = requests.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=30,
                         headers={"User-Agent": "golden-hour-hackathon-demo"})
        if r.status_code == 200:
            route = r.json()["routes"][0]
            path = [[round(lat, 5), round(lon, 5)] for lon, lat in route["geometry"]["coordinates"]]
            return {"km": round(route["distance"] / 1000, 2), "min": round(route["duration"] / 60, 2), "path": path}
        time.sleep(2 * (attempt + 1))
    raise SystemExit(f"OSRM failed for {a} → {b}: {r.status_code} {r.text[:200]}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    routes = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    pairs = [(route_key("base", base, "scene", scene), BASES[base], SCENES[scene][1:])
             for base in BASES for scene in SCENES]
    pairs += [(route_key("scene", scene, "hospital", h.hospital_id), SCENES[scene][1:], (h.lat, h.lon))
              for scene in SCENES for h in HOSPITALS]
    todo = [p for p in pairs if p[0] not in routes]
    print(f"{len(pairs)} routes, {len(todo)} to fetch")
    for i, (key, a, b) in enumerate(todo, 1):
        routes[key] = fetch(a, b)
        print(f"{i:3}/{len(todo)} {key}: {routes[key]['km']} km, {routes[key]['min']} min")
        time.sleep(0.4)
    OUT.write_text(json.dumps(routes, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"✓ {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
