from datetime import UTC, datetime, timedelta

from generator.city import HOSPITAL_BY_ID, HOSPITALS
from generator.scenario import HISTORY_MIN, PILEUP_AT, TRIP_BY_PATIENT, TRIPS, Scenario, nearest_capable, route

START = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def test_every_trip_has_its_routes():
    for trip in TRIPS:
        assert route("base", trip.base, "scene", trip.scene)["path"]
        for h in HOSPITALS:
            assert route("scene", trip.scene, "hospital", h.hospital_id)["km"] > 0


def test_call_history_covers_the_anomaly_training_windows():
    calls = Scenario(START).calls()
    assert calls[0]["event_time"] < START - timedelta(minutes=HISTORY_MIN - 1)
    assert [c["event_time"] for c in calls] == sorted(c["event_time"] for c in calls)


def test_pileup_is_a_burst_of_calls():
    calls = Scenario(START).calls()

    def in_window(minute: float) -> int:
        lo, hi = START + timedelta(minutes=minute), START + timedelta(minutes=minute + 1)
        return sum(lo <= c["event_time"] < hi for c in calls)

    assert in_window(PILEUP_AT) >= 3 * in_window(PILEUP_AT - 2)


def test_patient_row_lists_every_er_nearest_first():
    row = Scenario(START).patient_loaded(TRIP_BY_PATIENT["P-1006"])
    assert row["nearest_hospitals"].split(",")[0] == "POL"
    assert len(row["nearest_hospitals"].split(",")) == 6
    assert row["hospital_etas"].count(" min ") == len(HOSPITALS)


def test_fallback_respects_capability():
    stemi = TRIP_BY_PATIENT["P-1006"]
    assert HOSPITAL_BY_ID[nearest_capable(stemi)].cath_labs > 0
    stroke = TRIP_BY_PATIENT["P-1003"]
    assert HOSPITAL_BY_ID[nearest_capable(stroke)].stroke_unit


def test_ambulance_waits_for_a_decision_then_drives_and_arrives():
    s = Scenario(START)
    trip = TRIP_BY_PATIENT["P-1002"]
    loaded = s.at(trip.loaded_min)
    assert s.position(trip, s.at(trip.dispatch_min + 0.1), None)["status"] == "TO_SCENE"
    assert s.position(trip, loaded + timedelta(seconds=30), None)["status"] == "AWAITING_DESTINATION"
    decision = ("POL", loaded + timedelta(seconds=20))
    moving = s.position(trip, loaded + timedelta(minutes=1), decision)
    assert moving["status"] == "TO_HOSPITAL" and moving["hospital_id"] == "POL" and moving["km_left"] > 0
    drive = trip.eta_to("POL")
    assert s.position(trip, loaded + timedelta(minutes=drive + 0.5), decision)["status"] == "ARRIVED"
    assert s.position(trip, loaded + timedelta(minutes=drive + 3), decision) is None


def test_run_finishes_once_every_patient_is_delivered():
    s = Scenario(START)
    decisions = {t.patient_id: (nearest_capable(t), s.at(t.loaded_min)) for t in TRIPS}
    assert not s.finished(s.at(10), decisions)
    end = max(t.loaded_min + t.eta_to(decisions[t.patient_id][0]) for t in TRIPS) + 2
    assert s.finished(s.at(end), decisions)
    assert end < 35


def test_connected_cars_drive_the_ambulance_roads():
    s = Scenario(START)
    trip = TRIP_BY_PATIENT["P-1101"]
    decisions = {"P-1101": ("POL", s.at(trip.loaded_min))}
    cars = [c for c in s.drivers(s.at(trip.loaded_min + 1), decisions) if c["driver_id"].startswith("D1101H")]
    assert len(cars) >= 3
    assert all(0 <= c["heading_deg"] < 360 for c in cars)
    moving = s.position(trip, s.at(trip.loaded_min + 1), decisions["P-1101"])
    assert moving["heading_deg"] is not None
