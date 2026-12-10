import requests
from fastapi.testclient import TestClient

from app.main import create_app, first_per

RUN = "r1210110138"


class FakeLightning:
    """Answers by table name, newest rows first, like Lightning."""

    def __init__(self, tables: dict[str, list[dict]]):
        self.tables, self.queries = tables, []

    def query(self, sql: str) -> list[dict]:
        self.queries.append(sql)
        table = sql.split("FROM `")[1].split("`")[0]
        rows = self.tables.get(table, [])
        if "patient_id = '" in sql:
            pid = sql.split("patient_id = '")[1].split("'")[0]
            rows = [r for r in rows if r.get("patient_id") == pid]
        return rows


def _hospital(hid, pct, updated_at, beds_free="3"):
    return {"hospital_id": hid, "name": hid, "lat": "52.2", "lon": "21.0", "er_beds": "16", "occupied": "13",
            "beds_free": beds_free, "occupancy_pct": str(pct), "trauma_center": "TRUE", "stroke_unit": "TRUE",
            "cath_labs_free": "1", "overflow_beds": "0", "diverting_minor": "FALSE", "ambulance_patients": "0",
            "updated_at": updated_at, "run_id": RUN}


TABLES = {
    "ambulance_positions": [
        {"ambulance_id": "A1006", "patient_id": "P-1006", "status": "TO_HOSPITAL", "hospital_id": "MSW", "lat": "52.15",
         "lon": "21.04", "speed_kph": "60", "km_left": "6", "event_time": "2026-12-10 11:20:00.000", "run_id": RUN},
        {"ambulance_id": "A1006", "patient_id": "P-1006", "status": "AWAITING_DESTINATION", "hospital_id": None,
         "lat": "52.14", "lon": "21.04", "speed_kph": "0", "km_left": None, "event_time": "2026-12-10 11:19:55.000",
         "run_id": RUN},
        {"ambulance_id": "A1001", "patient_id": "P-1001", "status": "ARRIVED", "hospital_id": "UCK", "lat": "52.2",
         "lon": "20.98", "speed_kph": "0", "km_left": "0", "event_time": "2026-12-10 11:15:00.000", "run_id": RUN},
    ],
    "hospital_state": [_hospital("POL", 94, "2026-12-10 11:19:00.000", "1"), _hospital("POL", 81, "2026-12-10 11:15:00.000"),
                       _hospital("MSW", 76, "2026-12-10 11:18:00.000")],
    "routing_decisions": [
        {"patient_id": "P-1006", "ambulance_id": "A1006", "category": "STEMI", "severity": "1", "scene": "Natolin",
         "hospital_id": "MSW", "eta_min": "10", "reason": "POL has 0 cath labs free", "family_message": "On the way to MSWiA",
         "hospital_alert": "STEMI", "loaded_at": "2026-12-10 11:15:00.000", "decided_at": "2026-12-10 11:15:20.000"},
    ],
}


def test_first_per_keeps_the_newest_row_of_each_key():
    rows = [{"k": "a", "v": 2}, {"k": "b", "v": 1}, {"k": "a", "v": 1}]
    assert first_per(rows, "k") == [{"k": "a", "v": 2}, {"k": "b", "v": 1}]


def test_board_shows_current_state_per_hospital_and_ambulance():
    body = TestClient(create_app(FakeLightning(TABLES))).get("/api/board").json()
    assert body["run_id"] == RUN
    pol = next(h for h in body["hospitals"] if h["hospital_id"] == "POL")
    assert pol["occupancy_pct"] == "94"
    assert [a["status"] for a in body["ambulances"]] == ["TO_HOSPITAL"]  # A1001 stopped reporting 5 minutes ago
    assert body["decisions"][0]["hospital_id"] == "MSW"


def test_family_page_follows_the_patient():
    body = TestClient(create_app(FakeLightning(TABLES))).get("/api/family/P-1006").json()
    assert body["patient_name"] == "Halina Kaczmarek"
    assert body["decision"]["hospital_id"] == "MSW"
    assert body["position"]["status"] == "TO_HOSPITAL"
    assert body["hospital"]["hospital_id"] == "MSW"


def test_rejects_malformed_patient_id_without_querying():
    fake = FakeLightning(TABLES)
    assert TestClient(create_app(fake)).get("/api/family/x' OR '1'='1").status_code == 400
    assert fake.queries == []


def test_route_for_a_known_patient_and_hospital():
    client = TestClient(create_app(FakeLightning(TABLES)))
    assert len(client.get("/api/route/P-1006/MSW").json()["path"]) > 10
    assert client.get("/api/route/P-1006/XXX").status_code == 404


class BrokenLightning:
    def query(self, sql):
        raise requests.HTTPError("404 topic not enabled")


def test_lightning_unavailable_is_503_with_hint():
    r = TestClient(create_app(BrokenLightning())).get("/api/board")
    assert r.status_code == 503
    assert "Lightning" in r.json()["detail"]


def test_hospital_board_lists_who_is_coming_and_when():
    tables = {**TABLES, "ambulance_eta": [
        {"patient_id": "P-1006", "hospital_id": "MSW", "eta_min": "4", "km_left": "3.1",
         "predicted_arrival": "2026-12-10 11:24:00.000", "measured_at": "2026-12-10 11:20:00.000", "run_id": RUN}],
        "patients_loaded": [{"patient_id": "P-1006", "age": "69", "sex": "F", "notes": "ST elevation", "run_id": RUN}]}
    body = TestClient(create_app(FakeLightning(tables))).get("/api/hospital/MSW").json()
    assert body["hospital"]["hospital_id"] == "MSW"
    [arriving] = body["incoming"]
    assert arriving["status"] == "EN_ROUTE" and arriving["live_eta"]["eta_min"] == "4"
    assert arriving["patient"]["age"] == "69"


def test_unknown_hospital_is_404_without_querying():
    fake = FakeLightning(TABLES)
    assert TestClient(create_app(fake)).get("/api/hospital/XXX").status_code == 404
    assert fake.queries == []


def test_driver_sees_an_alert_only_while_the_ambulance_is_behind():
    position = {"driver_id": "D1105H2", "lat": "52.14", "lon": "21.01", "heading_deg": "270", "speed_kph": "38",
                "event_time": "2026-12-10 11:20:00.000", "run_id": RUN}
    alert = {"driver_id": "D1105H2", "ambulance_id": "A1006", "patient_id": "P-1006", "distance_m": "320",
             "message": "Ambulance approaching from behind", "alerted_at": "2026-12-10 11:19:55.000", "run_id": RUN}
    live = TestClient(create_app(FakeLightning({**TABLES, "driver_positions": [position], "driver_alerts": [alert]})))
    body = live.get("/api/driver/D1105H2").json()
    assert body["alert"]["distance_m"] == "320" and body["ambulance"]["ambulance_id"] == "A1006"
    old = {**alert, "alerted_at": "2026-12-10 11:18:00.000"}
    passed = TestClient(create_app(FakeLightning({**TABLES, "driver_positions": [position], "driver_alerts": [old]})))
    body = passed.get("/api/driver/D1105H2").json()
    assert body["alert"] is None and body["last_alert"]["alerted_at"] == old["alerted_at"]


def test_rejects_malformed_driver_id():
    assert TestClient(create_app(FakeLightning(TABLES))).get("/api/driver/x'--").status_code == 400


def test_ambulance_passed_when_it_is_ahead_of_the_car():
    from app.main import ambulance_passed

    car = {"lat": "52.2000", "lon": "21.0000", "heading_deg": "0"}  # driving north
    behind = {"lat": "52.1980", "lon": "21.0000", "status": "TO_HOSPITAL"}
    ahead = {"lat": "52.2020", "lon": "21.0000", "status": "TO_HOSPITAL"}
    assert not ambulance_passed(car, behind)
    assert ambulance_passed(car, ahead)
    assert ambulance_passed(car, {**behind, "status": "ARRIVED"})


def test_nearest_er_and_tool_query_for_the_decision_card():
    from app.main import hospital_query, nearest_er

    etas = "POL Szpital Południowy: 2 min (1.9 km); CZE Szpital Czerniakowski: 9 min (8.8 km)"
    assert nearest_er(etas) == {"hospital_id": "POL", "name": "Szpital Południowy", "eta_min": 2}
    assert nearest_er(None) is None
    q = hospital_query("r1210121547", "POL,CZE,MSW")
    assert "FROM `hospital_state`" in q and "hospital_id IN ('POL', 'CZE', 'MSW')" in q and "ORDER BY updated_at DESC" in q


def test_board_decisions_carry_the_nearest_er_and_deciding_factor():
    tables = {**TABLES, "routing_decisions": [{**TABLES["routing_decisions"][0], "deciding_factor": "0 cath labs free"}],
              "patients_loaded": [{"patient_id": "P-1006", "age": "69", "sex": "F", "notes": "ST elevation", "run_id": RUN,
                                   "hospital_etas": "POL Szpital Południowy: 2 min (1.9 km); MSW X: 10 min (13 km)",
                                   "nearest_hospitals": "POL,MSW"}]}
    [d] = TestClient(create_app(FakeLightning(tables))).get("/api/board").json()["decisions"]
    assert d["nearest"]["hospital_id"] == "POL" and d["deciding_factor"] == "0 cath labs free"
    assert "'POL', 'MSW'" in d["tool_query"] and d["age"] == "69"
