"""Publish the Golden Hour scenario to Confluent Cloud, and drive the ambulances where the agent sends them.

  uv run python -m generator.produce            # one ~25-minute run
  uv run python -m generator.produce --loop     # back-to-back runs (fresh run_id each)

Publishes `hospitals` and 8 minutes of call history once per run, then every 5 seconds: new 112 calls,
ER census changes, patients loaded by crews, every active ambulance's GPS position, and the connected cars
on the roads the ambulances drive.

Closed loop: it consumes `routing_decisions` and drives each loaded ambulance to the ER the routing agent
chose. If no decision arrives within FALLBACK_MIN, the dispatcher sends the patient to the nearest capable ER
and publishes that as a decision too, so the bed is still counted in hospital_state.
Values are Avro against the schemas Flink registered for the tables in sql/01 and sql/02.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

from confluent_kafka import Consumer, Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

from generator.city import HOSPITAL_BY_ID
from generator.scenario import FALLBACK_MIN, TRIPS, Scenario, nearest_capable
from tools.card import load_card

log = logging.getLogger("generator")
TICK_SEC = 5


def _avro_ready(row: dict) -> dict:
    """Datetimes → epoch millis (Flink TIMESTAMP(3) columns)."""
    return {k: int(v.timestamp() * 1000) if isinstance(v, datetime) else v for k, v in row.items()}


def _kafka_conf(card: dict[str, str]) -> dict:
    return {
        "bootstrap.servers": card["GH_KAFKA_BOOTSTRAP"].removeprefix("SASL_SSL://"),
        "security.protocol": "SASL_SSL",
        "sasl.mechanisms": "PLAIN",
        "sasl.username": card["GH_KAFKA_API_KEY"],
        "sasl.password": card["GH_KAFKA_API_SECRET"],
    }


def _registry(card: dict[str, str]) -> SchemaRegistryClient:
    return SchemaRegistryClient(
        {"url": card["GH_SCHEMA_REGISTRY_URL"], "basic.auth.user.info": f"{card['GH_SR_API_KEY']}:{card['GH_SR_API_SECRET']}"}
    )


class Publisher:
    def __init__(self, card: dict[str, str]):
        self.serialize = AvroSerializer(_registry(card), None, conf={"auto.register.schemas": False, "use.latest.version": True})
        self.producer = Producer(_kafka_conf(card))

    def send(self, topic: str, key: str, row: dict) -> None:
        value = self.serialize(_avro_ready(row), SerializationContext(topic, MessageField.VALUE))
        self.producer.produce(topic, key=key.encode("utf-8"), value=value)
        self.producer.poll(0)

    def flush(self) -> None:
        self.producer.flush(10)


class DecisionListener:
    """Reads the routing agent's decisions for this run: patient_id → (hospital_id, decided_at)."""

    def __init__(self, card: dict[str, str], run_id: str):
        self.run_id = run_id
        self.deserialize = AvroDeserializer(_registry(card))
        self.consumer = Consumer({**_kafka_conf(card), "group.id": f"golden-hour-generator-{uuid.uuid4().hex[:8]}",
                                  "auto.offset.reset": "latest", "enable.auto.commit": False,
                                  "isolation.level": "read_uncommitted"})
        self.consumer.subscribe(["routing_decisions"])

    def poll(self) -> list[dict]:
        rows = []
        for msg in self.consumer.consume(num_messages=100, timeout=0.5):
            if msg.error() or msg.value() is None:
                continue
            row = self.deserialize(msg.value(), SerializationContext(msg.topic(), MessageField.VALUE))
            if row and row.get("run_id") == self.run_id:
                rows.append(row)
        return rows

    def close(self) -> None:
        self.consumer.close()


def _fallback_decision(scenario: Scenario, trip, hospital_id: str, now: datetime) -> dict:
    h = HOSPITAL_BY_ID[hospital_id]
    eta = round(trip.eta_to(hospital_id))
    return {
        "patient_id": trip.patient_id, "run_id": scenario.run_id, "ambulance_id": trip.ambulance_id,
        "category": trip.category, "severity": trip.severity, "scene": scenario.patient_loaded(trip)["scene"],
        "hospital_id": hospital_id, "eta_min": eta,
        "reason": f"Dispatcher fallback: no agent decision within {FALLBACK_MIN} min, nearest capable ER.",
        "family_message": f"Your relative is on the way to {h.name}, arriving in about {eta} minutes. "
                          "Please go to the Emergency Department (SOR).",
        "hospital_alert": f"{trip.category}, severity {trip.severity}, {trip.age}{trip.sex}: {trip.notes}. ETA {eta} min.",
        "raw_response": None, "loaded_at": scenario.at(trip.loaded_min), "decided_at": now,
        "deciding_factor": "Dispatcher fallback: nearest capable ER",
    }


def run_once(pub: Publisher, card: dict[str, str], seed: int) -> None:
    scenario = Scenario(start=datetime.now(UTC), seed=seed)
    listener = DecisionListener(card, scenario.run_id)
    try:
        _run(pub, listener, scenario)
    finally:
        listener.close()


def _run(pub: Publisher, listener: DecisionListener, scenario: Scenario) -> None:
    for row in scenario.hospitals():
        pub.send("hospitals", row["hospital_id"], row)
    calls, census = scenario.calls(), scenario.census()
    sent_calls = sent_census = 0
    loaded: set[str] = set()
    decisions: dict[str, tuple[str, datetime]] = {}
    log.info("run %s: %d hospitals, %d trips, %d calls", scenario.run_id, len(scenario.hospitals()), len(TRIPS), len(calls))
    while not scenario.finished(now := datetime.now(UTC), decisions):
        while sent_calls < len(calls) and calls[sent_calls]["event_time"] <= now:
            pub.send("emergency_calls", calls[sent_calls]["call_id"], calls[sent_calls])
            sent_calls += 1
        while sent_census < len(census) and census[sent_census]["event_time"] <= now:
            pub.send("hospital_census", census[sent_census]["hospital_id"], census[sent_census])
            sent_census += 1
        for trip in TRIPS:
            if trip.patient_id not in loaded and scenario.minutes(now) >= trip.loaded_min:
                pub.send("patients_loaded", trip.patient_id, scenario.patient_loaded(trip))
                loaded.add(trip.patient_id)
                log.info("%s loaded at %s (%s, severity %d)", trip.patient_id, trip.scene, trip.category, trip.severity)
        for row in listener.poll():
            pid, hid = row["patient_id"], (row.get("hospital_id") or "").upper()
            if pid in decisions:
                continue
            if hid in HOSPITAL_BY_ID:
                decisions[pid] = (hid, now)
                log.info("%s → %s (agent): %s", pid, hid, (row.get("reason") or "")[:140])
            else:
                log.warning("%s: agent answered %r, not a hospital; waiting for the fallback", pid, row.get("hospital_id"))
        for trip in TRIPS:
            waited = now - scenario.at(trip.loaded_min)
            if trip.patient_id in loaded and trip.patient_id not in decisions and waited > timedelta(minutes=FALLBACK_MIN):
                hid = nearest_capable(trip)
                decisions[trip.patient_id] = (hid, now)
                pub.send("routing_decisions", trip.patient_id, _fallback_decision(scenario, trip, hid, now))
                log.warning("%s → %s (dispatcher fallback)", trip.patient_id, hid)
        positions = [p for trip in TRIPS if (p := scenario.position(trip, now, decisions.get(trip.patient_id)))]
        for row in positions:
            pub.send("ambulance_positions", row["ambulance_id"], row)
        drivers = scenario.drivers(now, decisions)
        for row in drivers:
            pub.send("driver_positions", row["driver_id"], row)
        pub.flush()
        log.info("t+%4.1f min: %d ambulances, %d cars | calls %d/%d | decided %d/%d", scenario.minutes(now), len(positions),
                 len(drivers), sent_calls, len(calls), len(decisions), len(TRIPS))
        time.sleep(TICK_SEC)
    log.info("run %s finished", scenario.run_id)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--creds")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--loop", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # Schema Registry client: one line per request
    card = load_card(args.creds)
    pub = Publisher(card)
    while True:
        run_once(pub, card, args.seed)
        if not args.loop:
            break
        time.sleep(30)


if __name__ == "__main__":
    main()
