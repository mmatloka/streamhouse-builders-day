"""Golden Hour scenario: one ~26-minute real-time run of Warsaw's ambulance traffic with a mass-casualty pile-up.

Timeline (minutes from the run start):
  -8..0  call history, so ML_DETECT_ANOMALIES has its training windows before the run starts
   0.3   P-1001 fall in Ochota (minor)
   0.8   P-1002 chest pain in Kabaty: STEMI, needs a cath lab (Szpital Południowy has one, it gets taken)
   1.5   P-1003 stroke in Wola
   2.0   P-1004 cyclist hit by a car on pl. Wilsona (trauma)
   3.0   PILE-UP on the S2 at the Puławska junction: a burst of calls, 12 patients, ambulances from 4 bases.
         Szpital Południowy, 8 minutes away, fills up; the routing agent spreads the rest, and the surge agent
         opens overflow beds when a hospital crosses 85 %.
   5.0   P-1005 fall in Praga (minor)
   9.0   P-1006 STEMI in Natolin, 4 min from Szpital Południowy, but its only cath lab is busy with P-1002
  11.0   P-1007 stroke in Bemowo
  13.0   P-1008 minor injury in Służew

Each ambulance drives a real OSRM road route (generator/routes.json). Where a patient goes is NOT scripted:
the generator waits for the routing agent's decision on `routing_decisions` and then drives there.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from generator.city import BASES, HOSPITAL_BY_ID, HOSPITALS, SCENES

SIREN = 0.65  # an ambulance with lights and sirens takes 65 % of OSRM's normal driving time
DISPATCH_MIN = 0.5  # call → ambulance rolling
FALLBACK_MIN = 2.5  # no agent decision this long after loading → dispatcher sends the patient to the nearest capable ER
ARRIVED_SHOWN_MIN = 1.5  # keep reporting an arrived ambulance this long, then it leaves the map
HISTORY_MIN = 8
RUN_MIN = 30.0
MAX_RUN_MIN = 40.0
BASELINE_CALLS_PER_MIN = 6.0
PILEUP_AT = 3.0
PILEUP_EXTRA_CALLS = 18
ROUTES_FILE = Path(__file__).parent / "routes.json"


@cache
def routes() -> dict:
    return json.loads(ROUTES_FILE.read_text(encoding="utf-8"))


def route(kind_a: str, a: str, kind_b: str, b: str) -> dict:
    return routes()[f"{kind_a}:{a}>{kind_b}:{b}"]


@dataclass(frozen=True)
class Trip:
    patient_id: str
    patient_name: str
    age: int
    sex: str
    category: str  # TRAUMA | STEMI | STROKE | MINOR
    severity: int  # 1 critical … 4 minor
    notes: str
    scene: str
    base: str
    call_min: float
    dwell_min: float  # treatment at the scene before the patient is loaded
    story: str = ""

    @property
    def ambulance_id(self) -> str:
        return "A" + self.patient_id[2:]

    @property
    def dispatch_min(self) -> float:
        return self.call_min + DISPATCH_MIN

    @property
    def to_scene_min(self) -> float:
        return route("base", self.base, "scene", self.scene)["min"] * SIREN

    @property
    def at_scene_min(self) -> float:
        return self.dispatch_min + self.to_scene_min

    @property
    def loaded_min(self) -> float:
        return self.at_scene_min + self.dwell_min

    def eta_to(self, hospital_id: str) -> float:
        return route("scene", self.scene, "hospital", hospital_id)["min"] * SIREN


def _pileup() -> list[Trip]:
    people = [
        ("Tomasz Wójcik", 34, "M", 1, "unconscious after a head-on collision, GCS 7"),
        ("Anna Kamińska", 28, "F", 2, "open femur fracture, bleeding controlled"),
        ("Piotr Lewandowski", 51, "M", 3, "chest wall contusion, stable"),
        ("Zofia Mazur", 67, "F", 2, "pelvic pain, suspected pelvic fracture"),
        ("Jakub Krawczyk", 19, "M", 1, "trapped 20 min, crush injury to both legs"),
        ("Natalia Szymańska", 42, "F", 3, "whiplash and forearm fracture"),
        ("Marcin Dąbrowski", 38, "M", 4, "scalp laceration, walking"),
        ("Ewa Zielińska", 56, "F", 2, "abdominal pain after seatbelt injury, BP falling"),
        ("Kamil Grabowski", 25, "M", 3, "ankle fracture, stable"),
        ("Julia Piotrowska", 31, "F", 4, "minor cuts, anxious"),
        ("Wojciech Kozłowski", 72, "M", 1, "rib fractures, SpO2 86 %"),
        ("Aleksandra Nowak", 47, "F", 3, "shoulder dislocation"),
    ]
    bases = ["Ursynów"] * 4 + ["Wilanów"] * 3 + ["Mokotów"] * 3 + ["Ochota"] * 2
    dwell = [2.0, 2.6, 3.2, 3.8, 2.2, 2.8, 3.4, 2.0, 2.5, 3.0, 2.0, 2.6]
    return [
        Trip(f"P-{1101 + i}", name, age, sex, "TRAUMA" if sev <= 3 else "MINOR", sev, notes, "s2", bases[i],
             PILEUP_AT + 0.1 * i, dwell[i], story="S2 pile-up")
        for i, (name, age, sex, sev, notes) in enumerate(people)
    ]


TRIPS: tuple[Trip, ...] = (
    Trip("P-1001", "Krystyna Wiśniewska", 81, "F", "MINOR", 4, "fall at home, wrist pain, alert", "ochota", "Ochota",
         0.3, 2.5, "Fall in Ochota: a routine run, nearest ER"),
    Trip("P-1002", "Andrzej Kowalski", 63, "M", "STEMI", 1, "crushing chest pain 40 min, ST elevation V1-V4",
         "kabaty", "Ursynów", 0.8, 2.0, "STEMI in Kabaty: takes Szpital Południowy's only cath lab"),
    Trip("P-1003", "Barbara Jankowska", 74, "F", "STROKE", 1, "right-sided weakness and aphasia, onset 35 min ago",
         "wola", "Wola", 1.5, 2.0, "Stroke in Wola: needs a stroke unit and CT"),
    Trip("P-1004", "Michał Woźniak", 23, "M", "TRAUMA", 2, "cyclist hit by a car, suspected tibia fracture, head injury",
         "zoliborz", "Żoliborz", 2.0, 2.5, "Cyclist on pl. Wilsona: trauma center"),
    Trip("P-1005", "Stanisław Mazur", 58, "M", "MINOR", 4, "slipped on ice, hand laceration", "praga", "Praga",
         5.0, 2.0, "Fall in Praga: minor"),
    *_pileup(),
    Trip("P-1006", "Halina Kaczmarek", 69, "F", "STEMI", 1, "chest pain radiating to the jaw, ST elevation II, III, aVF",
         "natolin", "Ursynów", 9.0, 2.0,
         "STEMI in Natolin: the nearest ER's cath lab is busy, does the agent drive further?"),
    Trip("P-1007", "Jerzy Pawlak", 77, "M", "STROKE", 2, "sudden slurred speech, facial droop, onset 20 min ago",
         "bemowo", "Bemowo", 11.0, 2.0, "Stroke in Bemowo"),
    Trip("P-1008", "Agnieszka Michalska", 35, "F", "MINOR", 4, "sprained ankle after a fall on stairs", "sluzew", "Mokotów",
         13.0, 2.0, "Minor injury in Służew while the south of the city is overloaded"),
)
TRIP_BY_PATIENT = {t.patient_id: t for t in TRIPS}


def nearest_capable(trip: Trip) -> str:
    """The dispatcher's fallback when no agent decision arrives: the nearest ER that treats the category."""
    def capable(h) -> bool:
        return {"STEMI": h.cath_labs > 0, "STROKE": h.stroke_unit, "TRAUMA": h.trauma_center or trip.severity >= 3}.get(
            trip.category, True)
    return min((h for h in HOSPITALS if capable(h)), key=lambda h: trip.eta_to(h.hospital_id)).hospital_id


def _along(path: list[list[float]], fraction: float) -> tuple[float, float]:
    """The point `fraction` of the way along a polyline, by distance."""
    if fraction <= 0:
        return tuple(path[0])
    if fraction >= 1:
        return tuple(path[-1])
    seg = [math.dist(a, b) for a, b in zip(path, path[1:], strict=False)]
    target, done = sum(seg) * fraction, 0.0
    for (a, b), length in zip(zip(path, path[1:], strict=False), seg, strict=False):
        if done + length >= target and length > 0:
            t = (target - done) / length
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        done += length
    return tuple(path[-1])


def bearing(a, b) -> float:
    """Compass bearing from point a to point b ((lat, lon) pairs), 0 = north, clockwise."""
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0])) * 111_320
    dy = (b[0] - a[0]) * 110_540
    return (math.degrees(math.atan2(dx, dy)) + 360) % 360


def _heading(path: list[list[float]], fraction: float, forward: bool = True) -> float:
    h = bearing(_along(path, max(0.0, fraction - 0.003)), _along(path, min(1.0, fraction + 0.003)))
    return h if forward else (h + 180) % 360


# Connected cars (a navigation app's users) on every ambulance leg: (start fraction of the route, direction, km/h).
# Three drive the ambulance's way, slower, so it catches up with them; one is oncoming traffic and must get no alert.
DRIVERS_PER_LEG = ((0.22, 1, 32), (0.48, 1, 38), (0.74, 1, 28), (0.62, -1, 40))
DRIVER_SHOWN_AFTER_LEG_MIN = 1.0


@dataclass
class Scenario:
    start: datetime
    seed: int = 7
    run_id: str = ""
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.run_id = self.run_id or self.start.strftime("r%m%d%H%M%S")
        self._rng = random.Random(self.seed)

    def at(self, minutes: float) -> datetime:
        return self.start + timedelta(minutes=minutes)

    def minutes(self, when: datetime) -> float:
        return (when - self.start).total_seconds() / 60

    def duration_min(self) -> float:
        """Calls and census events cover this long; the run itself ends when the last ambulance has arrived."""
        return RUN_MIN

    def finished(self, now: datetime, decisions: dict) -> bool:
        """Every ambulance has delivered its patient (or the hard cap is reached)."""
        m = self.minutes(now)
        return m > MAX_RUN_MIN or all(
            m > t.dispatch_min and self.position(t, now, decisions.get(t.patient_id)) is None for t in TRIPS)

    # --- reference data ---------------------------------------------------------------------------------------

    def hospitals(self) -> list[dict]:
        return [
            {"hospital_id": h.hospital_id, "name": h.name, "lat": h.lat, "lon": h.lon, "er_beds": h.er_beds,
             "occupied": h.occupied, "trauma_center": h.trauma_center, "stroke_unit": h.stroke_unit,
             "cath_labs": h.cath_labs, "run_id": self.run_id, "as_of": self.start}
            for h in HOSPITALS
        ]

    # --- emergency calls: history, baseline, the pile-up burst ----------------------------------------------

    def calls(self) -> list[dict]:
        """Every 112 call of the run, in time order, including HISTORY_MIN minutes before the start."""
        rng = random.Random(self.seed + 1)
        districts = list(BASES)
        categories = ["MINOR"] * 6 + ["TRAUMA"] * 2 + ["STEMI", "STROKE"]
        rows, t, n = [], -HISTORY_MIN, 0
        while True:
            t += rng.expovariate(BASELINE_CALLS_PER_MIN)
            if t >= self.duration_min():
                break
            n += 1
            rows.append(self._call(f"C-{n:04d}", t, rng.choice(districts), rng.choice(categories)))
        for i in range(PILEUP_EXTRA_CALLS):
            rows.append(self._call(f"C-S2-{i:02d}", PILEUP_AT + rng.uniform(0, 1.0), "Ursynów", "TRAUMA"))
        for trip in TRIPS:
            rows.append(self._call(f"C-{trip.patient_id}", trip.call_min, trip.base, trip.category))
        return sorted(rows, key=lambda r: r["event_time"])

    def _call(self, call_id: str, minute: float, district: str, category: str) -> dict:
        return {"call_id": call_id, "district": district, "category": category, "run_id": self.run_id,
                "event_time": self.at(minute)}

    # --- ER census: walk-ins and discharges that keep capacity moving ----------------------------------------

    def census(self) -> list[dict]:
        rng = random.Random(self.seed + 2)
        rows = []
        for h in HOSPITALS:
            t = rng.uniform(0.5, 2.5)
            delta = 1
            while t < self.duration_min():
                rows.append({"hospital_id": h.hospital_id, "delta": delta,
                             "reason": "WALK_IN" if delta > 0 else "DISCHARGE", "run_id": self.run_id,
                             "event_time": self.at(t)})
                delta = -delta
                t += rng.uniform(2.0, 4.0)
        return sorted(rows, key=lambda r: r["event_time"])

    # --- patients -----------------------------------------------------------------------------------------------

    def patient_loaded(self, trip: Trip) -> dict:
        scene_label, lat, lon = SCENES[trip.scene]
        by_eta = sorted(HOSPITALS, key=lambda h: trip.eta_to(h.hospital_id))
        etas = "; ".join(
            f"{h.hospital_id} {h.name}: {trip.eta_to(h.hospital_id):.0f} min "
            f"({route('scene', trip.scene, 'hospital', h.hospital_id)['km']:.1f} km)"
            for h in by_eta
        )
        return {
            "patient_id": trip.patient_id, "ambulance_id": trip.ambulance_id, "patient_name": trip.patient_name,
            "age": trip.age, "sex": trip.sex, "category": trip.category, "severity": trip.severity,
            "notes": trip.notes, "scene": scene_label, "lat": lat, "lon": lon, "hospital_etas": etas,
            "nearest_hospitals": ",".join(h.hospital_id for h in by_eta[:6]), "run_id": self.run_id,
            "loaded_at": self.at(trip.loaded_min),
        }

    # --- ambulance positions ----------------------------------------------------------------------------------

    def position(self, trip: Trip, now: datetime, decision: tuple[str, datetime] | None) -> dict | None:
        """Where the trip's ambulance is at `now`. `decision` is (hospital_id, decided_at) once known."""
        m = self.minutes(now)
        if m < trip.dispatch_min:
            return None
        row = {"ambulance_id": trip.ambulance_id, "patient_id": trip.patient_id, "base": trip.base,
               "hospital_id": None, "km_left": None, "heading_deg": None, "run_id": self.run_id, "event_time": now}
        _, scene_lat, scene_lon = SCENES[trip.scene]
        if m < trip.at_scene_min:
            r = route("base", trip.base, "scene", trip.scene)
            fraction = (m - trip.dispatch_min) / trip.to_scene_min
            lat, lon = _along(r["path"], fraction)
            return {**row, "status": "TO_SCENE", "lat": lat, "lon": lon, "heading_deg": round(_heading(r["path"], fraction), 1),
                    "speed_kph": self._speed(r["km"], trip.to_scene_min), "km_left": round(r["km"] * (1 - fraction), 2)}
        if m < trip.loaded_min:
            return {**row, "status": "AT_SCENE", "lat": scene_lat, "lon": scene_lon, "speed_kph": 0.0}
        if decision is None:
            return {**row, "status": "AWAITING_DESTINATION", "lat": scene_lat, "lon": scene_lon, "speed_kph": 0.0}
        hospital_id, decided_at = decision
        depart = max(trip.loaded_min, self.minutes(decided_at))
        drive = trip.eta_to(hospital_id)
        r = route("scene", trip.scene, "hospital", hospital_id)
        if m < depart + drive:
            fraction = max(0.0, (m - depart) / drive)
            lat, lon = _along(r["path"], fraction)
            return {**row, "status": "TO_HOSPITAL", "hospital_id": hospital_id, "lat": lat, "lon": lon,
                    "heading_deg": round(_heading(r["path"], fraction), 1),
                    "speed_kph": self._speed(r["km"], drive), "km_left": round(r["km"] * (1 - fraction), 2)}
        if m < depart + drive + ARRIVED_SHOWN_MIN:
            h = HOSPITAL_BY_ID[hospital_id]
            return {**row, "status": "ARRIVED", "hospital_id": hospital_id, "lat": h.lat, "lon": h.lon,
                    "speed_kph": 0.0, "km_left": 0.0}
        return None

    def _speed(self, km: float, minutes: float) -> float:
        return round(km / (minutes / 60) * self._rng.uniform(0.92, 1.08), 1)

    # --- connected cars on the ambulances' roads ---------------------------------------------------------------

    def legs(self, trip: Trip, decision: tuple[str, datetime] | None) -> list[tuple[str, dict, float, float]]:
        """(leg code, route, start minute, driving minutes) of the trip's drives so far."""
        legs = [("S", route("base", trip.base, "scene", trip.scene), trip.dispatch_min, trip.to_scene_min)]
        if decision:
            hospital_id, decided_at = decision
            depart = max(trip.loaded_min, self.minutes(decided_at))
            legs.append(("H", route("scene", trip.scene, "hospital", hospital_id), depart, trip.eta_to(hospital_id)))
        return legs

    def drivers(self, now: datetime, decisions: dict) -> list[dict]:
        """Positions of the connected cars on the roads ambulances are driving right now."""
        m, rows = self.minutes(now), []
        for trip in TRIPS:
            for leg, r, start, drive in self.legs(trip, decisions.get(trip.patient_id)):
                elapsed = m - start
                if elapsed < 0 or elapsed > drive + DRIVER_SHOWN_AFTER_LEG_MIN:
                    continue
                for i, (f0, direction, kph) in enumerate(DRIVERS_PER_LEG, 1):
                    f = f0 + direction * (kph / 60) * elapsed / r["km"]
                    if not 0 <= f <= 1:
                        continue
                    lat, lon = _along(r["path"], f)
                    rows.append({"driver_id": f"D{trip.patient_id[2:]}{leg}{i}", "lat": lat, "lon": lon,
                                 "heading_deg": round(_heading(r["path"], f, direction > 0), 1),
                                 "speed_kph": float(kph), "run_id": self.run_id, "event_time": now})
        return rows
