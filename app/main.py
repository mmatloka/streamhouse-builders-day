"""Golden Hour: the dispatch board (live map, ER capacity, agent decisions) and the family page, read from
Lightning Tables.

  uv run python -m app.main            # http://localhost:8003

Lightning keeps every version of a row and caps a query at 200 rows, so every read is newest first, filtered to
the current generator run, and keeps the first row per key.
"""

from __future__ import annotations

import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from generator.city import HOSPITALS, SCENES
from generator.scenario import TRIP_BY_PATIENT, TRIPS, route
from tools.card import load_card

PATIENT_ID = re.compile(r"^P-\d{4}$")
DRIVER_ID = re.compile(r"^D\d{4}[SH]\d$")
HOSPITAL_IDS = {h.hospital_id for h in HOSPITALS}
# Flink commits driver_alerts with each checkpoint, so Lightning sees an alert 10-30 s after it was computed.
ALERT_FRESH_SEC = 40
RUN_ID = re.compile(r"^r\d{10}$")
STATIC = Path(__file__).parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}  # pages change between demo runs; always revalidate


class Lightning:
    def __init__(self, card: dict[str, str]):
        self.url = f"https://sql.{card['GH_REGION']}.aws.confluent.cloud/query/v1alpha1"
        self.auth = (card["GH_RTCE_API_KEY"], card["GH_RTCE_API_SECRET"])
        self.catalog, self.database = card["GH_ENVIRONMENT_ID"], card["GH_CLUSTER_ID"]

    def query(self, sql: str) -> list[dict]:
        r = requests.post(self.url, auth=self.auth, timeout=20,
                          json={"catalog_name": self.catalog, "database_name": self.database, "query": sql})
        r.raise_for_status()
        result = r.json()["result"]
        names = [str(c["name"]).lower() for c in result["schema"]["columns"]]
        return [dict(zip(names, row, strict=False)) for row in result.get("data") or []]


def first_per(rows: list[dict], key: str) -> list[dict]:
    """Rows come newest first: keep each key's first (current) row, in that order."""
    seen: dict[str, dict] = {}
    for row in rows:
        seen.setdefault(row.get(key), row)
    return list(seen.values())


def _optional(fn, default=None):
    """A table that has no Lightning yet, or no rows, must not break the rest of the board."""
    try:
        return fn()
    except requests.RequestException:
        return default


def create_app(lightning) -> FastAPI:
    app = FastAPI(title="Golden Hour")

    @app.exception_handler(requests.RequestException)
    def lightning_down(_request, exc: requests.RequestException) -> JSONResponse:
        return JSONResponse({"detail": "Live data is unavailable: is Lightning enabled on the Golden Hour topics?",
                             "error": str(exc)[:200]}, status_code=503)

    def current_run() -> str | None:
        rows = lightning.query("SELECT run_id, event_time FROM `ambulance_positions` ORDER BY event_time DESC LIMIT 1")
        if not rows:
            rows = lightning.query("SELECT run_id, updated_at FROM `hospital_state` ORDER BY updated_at DESC LIMIT 1")
        run_id = rows[0]["run_id"] if rows else None
        return run_id if run_id and RUN_ID.fullmatch(run_id) else None

    def hospitals(run_id: str) -> list[dict]:
        rows = lightning.query(
            "SELECT hospital_id, name, lat, lon, er_beds, occupied, beds_free, occupancy_pct, trauma_center, stroke_unit, "
            "cath_labs_free, overflow_beds, diverting_minor, ambulance_patients, updated_at FROM `hospital_state` "
            f"WHERE run_id = '{run_id}' ORDER BY updated_at DESC LIMIT 200")
        return sorted(first_per(rows, "hospital_id"), key=lambda h: h["hospital_id"])

    def decisions(run_id: str, where: str = "") -> list[dict]:
        return first_per(lightning.query(
            "SELECT patient_id, ambulance_id, category, severity, scene, hospital_id, eta_min, reason, family_message, "
            f"hospital_alert, deciding_factor, loaded_at, decided_at FROM `routing_decisions` WHERE run_id = '{run_id}'{where} "
            "ORDER BY decided_at DESC LIMIT 100"), "patient_id")

    def etas(run_id: str, where: str = "") -> dict[str, dict]:
        rows = _optional(lambda: lightning.query(
            "SELECT patient_id, hospital_id, eta_min, km_left, predicted_arrival, measured_at FROM `ambulance_eta` "
            f"WHERE run_id = '{run_id}'{where} ORDER BY measured_at DESC LIMIT 200"), [])
        return {r["patient_id"]: r for r in first_per(rows, "patient_id")}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers=NO_CACHE)

    @app.get("/family/{patient_id}")
    def family_page(patient_id: str) -> FileResponse:
        return FileResponse(STATIC / "family.html", headers=NO_CACHE)

    @app.get("/hospital/{hospital_id}")
    def hospital_page(hospital_id: str) -> FileResponse:
        return FileResponse(STATIC / "hospital.html", headers=NO_CACHE)

    @app.get("/driver/{driver_id}")
    def driver_page(driver_id: str) -> FileResponse:
        return FileResponse(STATIC / "driver.html", headers=NO_CACHE)

    @app.get("/api/static")
    def static_data() -> dict:
        """Hospitals, scenes and demo patients: what the map draws before live data arrives."""
        return {
            "hospitals": [{"hospital_id": h.hospital_id, "name": h.name, "lat": h.lat, "lon": h.lon} for h in HOSPITALS],
            "scenes": {k: {"label": v[0], "lat": v[1], "lon": v[2]} for k, v in SCENES.items()},
            "patients": [{"patient_id": t.patient_id, "category": t.category, "severity": t.severity,
                          "scene": SCENES[t.scene][0], "story": t.story} for t in TRIPS if t.story != "S2 pile-up"]
                        + [{"patient_id": "P-1105", "category": "TRAUMA", "severity": 1, "scene": SCENES["s2"][0],
                            "story": "S2 pile-up: crush injury, the south of the city is filling up"}],
        }

    @app.get("/api/route/{patient_id}/{hospital_id}")
    def drive_route(patient_id: str, hospital_id: str) -> dict:
        trip = TRIP_BY_PATIENT.get(patient_id)
        if not trip or hospital_id not in {h.hospital_id for h in HOSPITALS}:
            raise HTTPException(404, "Unknown patient or hospital")
        return {"path": route("scene", trip.scene, "hospital", hospital_id)["path"]}

    @app.get("/api/board")
    def board() -> dict:
        run_id = current_run()
        if run_id is None:
            return {"run_id": None, "hospitals": [], "ambulances": [], "decisions": [], "surges": [], "calls": []}
        positions = lightning.query(
            "SELECT ambulance_id, patient_id, status, hospital_id, lat, lon, speed_kph, km_left, event_time "
            f"FROM `ambulance_positions` WHERE run_id = '{run_id}' ORDER BY event_time DESC LIMIT 200")
        newest = positions[0]["event_time"] if positions else None
        ambulances = [a for a in first_per(positions, "ambulance_id") if a["event_time"] >= _minus(newest, 20)]
        surges = _optional(lambda: first_per(lightning.query(
            "SELECT hospital_id, level, occupancy_pct, actions, beds_added, divert_minor, staff_message, reasoning, "
            f"triggered_at, decided_at FROM `surge_decisions` WHERE run_id = '{run_id}' ORDER BY decided_at DESC LIMIT 50"),
            "decided_at"), [])
        calls = _optional(lambda: lightning.query(
            "SELECT window_start, window_end, calls, trauma_calls, expected_max, is_surge FROM `call_surge` "
            f"WHERE run_id = '{run_id}' ORDER BY window_end DESC LIMIT 40"), [])
        live = etas(run_id)
        routed = decisions(run_id)
        loaded = {p["patient_id"]: p for p in _optional(lambda: lightning.query(
            "SELECT patient_id, age, sex, notes, hospital_etas, nearest_hospitals FROM `patients_loaded` "
            f"WHERE run_id = '{run_id}' LIMIT 200"), [])}
        for d in routed:
            d["live_eta"] = live.get(d["patient_id"])
            p = loaded.get(d["patient_id"]) or {}
            d.update({k: p.get(k) for k in ("age", "sex", "notes")})
            d["nearest"] = nearest_er(p.get("hospital_etas"))
            d["tool_query"] = hospital_query(run_id, p.get("nearest_hospitals")) if p.get("nearest_hospitals") else None
        drivers = _optional(lambda: [d for d in first_per(lightning.query(
            "SELECT driver_id, lat, lon, heading_deg, speed_kph, event_time FROM `driver_positions` "
            f"WHERE run_id = '{run_id}' ORDER BY event_time DESC LIMIT 200"), "driver_id")
            if d["event_time"] >= _minus(newest, 12)], [])
        cars = {d["driver_id"]: d for d in drivers}
        ambulance_at = {a["ambulance_id"]: a for a in ambulances}
        alerts = _optional(lambda: [a for a in first_per(lightning.query(
            "SELECT driver_id, ambulance_id, patient_id, distance_m, message, alerted_at FROM `driver_alerts` "
            f"WHERE run_id = '{run_id}' ORDER BY alerted_at DESC LIMIT 200"), "driver_id")
            if a["alerted_at"] >= _minus(newest, ALERT_FRESH_SEC)
            and not ambulance_passed(cars.get(a["driver_id"]), ambulance_at.get(a["ambulance_id"]))], [])
        return {"run_id": run_id, "now": newest, "hospitals": hospitals(run_id), "ambulances": ambulances,
                "decisions": routed, "surges": surges, "calls": list(reversed(first_per(calls, "window_end"))),
                "drivers": drivers, "alerts": alerts}

    @app.get("/api/hospital/{hospital_id}")
    def hospital(hospital_id: str) -> dict:
        """The receiving ER's board: who is coming, when, and what to prepare."""
        if hospital_id not in HOSPITAL_IDS:
            raise HTTPException(404, f"Unknown hospital {hospital_id}")
        run_id = current_run()
        if run_id is None:
            raise HTTPException(404, "No live run yet")
        where = f" AND hospital_id = '{hospital_id}'"
        state = next((h for h in hospitals(run_id) if h["hospital_id"] == hospital_id), None)
        incoming = decisions(run_id, where)
        live = etas(run_id, where)
        positions = lightning.query(
            "SELECT patient_id, ambulance_id, status, lat, lon, km_left, event_time FROM `ambulance_positions` "
            f"WHERE run_id = '{run_id}'{where} ORDER BY event_time DESC LIMIT 200")
        newest = max((p["event_time"] for p in positions), default=None)
        last_seen = {p["patient_id"]: p for p in first_per(positions, "patient_id")}
        ids = ", ".join(f"'{d['patient_id']}'" for d in incoming if PATIENT_ID.fullmatch(d["patient_id"] or ""))
        patients = {p["patient_id"]: p for p in _optional(lambda: lightning.query(
            "SELECT patient_id, age, sex, notes FROM `patients_loaded` "
            f"WHERE run_id = '{run_id}' AND patient_id IN ({ids}) LIMIT 100"), [])} if ids else {}
        for d in incoming:
            pos = last_seen.get(d["patient_id"])
            if pos:
                arrived = pos["status"] == "ARRIVED"
            else:  # its GPS rows scrolled out of the newest 200: arrived once the road ETA has passed
                arrived = bool(newest) and _plus(d["decided_at"], 60 * float(d["eta_min"] or 0)) < newest
            d["status"] = "ARRIVED" if arrived else "EN_ROUTE"
            d["live_eta"] = None if arrived else live.get(d["patient_id"])
            d["position"] = None if arrived else pos
            d["patient"] = patients.get(d["patient_id"])
        incoming.sort(key=lambda d: (d["status"] == "ARRIVED", float((d["live_eta"] or d)["eta_min"] or 99), d["decided_at"] or ""))
        surges = _optional(lambda: first_per(lightning.query(
            "SELECT level, occupancy_pct, actions, beds_added, divert_minor, staff_message, reasoning, decided_at "
            f"FROM `surge_decisions` WHERE run_id = '{run_id}'{where} ORDER BY decided_at DESC LIMIT 10"),
            "decided_at"), [])
        return {"run_id": run_id, "now": newest, "hospital": state, "incoming": incoming, "surges": surges}

    @app.get("/api/driver/{driver_id}")
    def driver(driver_id: str) -> dict:
        """What a connected car's navigation app shows: a make-way alert while an ambulance is behind it."""
        if not DRIVER_ID.fullmatch(driver_id):
            raise HTTPException(400, "Driver IDs look like D1105H2")
        run_id = current_run()
        if run_id is None:
            raise HTTPException(404, "No live run yet")
        where = f"WHERE run_id = '{run_id}' AND driver_id = '{driver_id}'"
        position = next(iter(lightning.query(
            f"SELECT driver_id, lat, lon, heading_deg, speed_kph, event_time FROM `driver_positions` {where} "
            "ORDER BY event_time DESC LIMIT 1")), None)
        alert = next(iter(_optional(lambda: lightning.query(
            f"SELECT ambulance_id, patient_id, distance_m, message, alerted_at FROM `driver_alerts` {where} "
            "ORDER BY alerted_at DESC LIMIT 1"), [])), None)
        recent = bool(alert and position and alert["alerted_at"] >= _minus(position["event_time"], ALERT_FRESH_SEC))
        ambulance = None
        if recent:
            ambulance = next(iter(lightning.query(
                "SELECT ambulance_id, lat, lon, status, hospital_id, event_time FROM `ambulance_positions` "
                f"WHERE run_id = '{run_id}' AND ambulance_id = '{alert['ambulance_id']}' "
                "ORDER BY event_time DESC LIMIT 1")), None)
        active = recent and not ambulance_passed(position, ambulance)
        return {"driver_id": driver_id, "position": position, "alert": alert if active else None,
                "last_alert": alert, "ambulance": ambulance}

    @app.get("/api/family/{patient_id}")
    def family(patient_id: str) -> dict:
        if not PATIENT_ID.fullmatch(patient_id):
            raise HTTPException(400, "Patient IDs look like P-1006")
        run_id = current_run()
        trip = TRIP_BY_PATIENT.get(patient_id)
        if run_id is None or trip is None:
            raise HTTPException(404, f"No live data for {patient_id}")
        where = f" AND patient_id = '{patient_id}'"
        decision = next(iter(decisions(run_id, where)), None)
        position = next(iter(lightning.query(
            "SELECT ambulance_id, status, hospital_id, lat, lon, km_left, event_time FROM `ambulance_positions` "
            f"WHERE run_id = '{run_id}'{where} ORDER BY event_time DESC LIMIT 1")), None)
        hospital = None
        if decision:
            hospital = next((h for h in hospitals(run_id) if h["hospital_id"] == decision["hospital_id"]), None)
        return {"patient_id": patient_id, "patient_name": trip.patient_name, "category": trip.category,
                "scene": SCENES[trip.scene][0], "decision": decision, "position": position, "hospital": hospital,
                "eta": etas(run_id, where).get(patient_id), "run_id": run_id}

    return app


def nearest_er(hospital_etas: str | None) -> dict | None:
    """The first ER of the crew's road-ETA list ("POL Szpital Południowy: 2 min (1.9 km); ..."), nearest first."""
    m = re.match(r"\s*([A-Z]{3}) ([^:]+): (\d+) min", hospital_etas or "")
    return {"hospital_id": m.group(1), "name": m.group(2), "eta_min": int(m.group(3))} if m else None


def hospital_query(run_id: str, nearest_hospitals: str) -> str:
    """The Lightning query the routing agent's MCP tool runs, exactly as sql/06-routing-agent.sql builds it."""
    ids = "', '".join(nearest_hospitals.split(","))
    return ("SELECT hospital_id, name, beds_free, occupancy_pct, trauma_center, stroke_unit, cath_labs_free, "
            f"diverting_minor, updated_at FROM `hospital_state` WHERE run_id = '{run_id}' AND hospital_id IN ('{ids}') "
            "ORDER BY updated_at DESC LIMIT 150")


def ambulance_passed(car: dict | None, ambulance: dict | None) -> bool:
    """True when the ambulance is now ahead of the car (it has overtaken) or has stopped driving."""
    if not car or not ambulance:
        return False
    if ambulance.get("status") not in ("TO_SCENE", "TO_HOSPITAL"):
        return True
    lat, lon = float(car["lat"]), float(car["lon"])
    dx = (float(ambulance["lon"]) - lon) * math.cos(math.radians(lat)) * 111_320
    dy = (float(ambulance["lat"]) - lat) * 110_540
    if math.hypot(dx, dy) < 25:
        return False
    to_ambulance = math.degrees(math.atan2(dx, dy))
    off = abs((to_ambulance - float(car["heading_deg"]) + 540) % 360 - 180)
    return off < 90


def _minus(timestamp: str | None, seconds: float) -> str:
    """Lightning timestamps are 'YYYY-MM-DD HH:MM:SS[.fff]' strings in UTC: compare them as strings."""
    return _plus(timestamp, -seconds)


def _plus(timestamp: str | None, seconds: float) -> str:
    if not timestamp:
        return ""
    t = datetime.fromisoformat(str(timestamp).replace(" ", "T")) + timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%d %H:%M:%S")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    card = load_card(sys.argv[1] if len(sys.argv) > 1 else None)
    print("Golden Hour dispatch board: http://localhost:8003")
    uvicorn.run(create_app(Lightning(card)), host="127.0.0.1", port=8003, log_level="warning")


if __name__ == "__main__":
    main()
