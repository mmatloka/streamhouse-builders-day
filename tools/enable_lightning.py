"""Enable Lightning Tables (and so the Real-Time Context Engine) on the topics the agents and the app read.

  confluent login                      # once; enabling a topic needs your user, not an API key
  uv run python -m tools.enable_lightning

hospital_state and routing_decisions must be enabled before the first patient: the agents query them.
Or click "+ Enable" in the Lightning Tables column of the Console's Topics page for the same topics.
"""

import shutil
import subprocess
import sys

from tools.card import load_card

TOPICS = {
    "hospital_state": "Live ER capacity per Warsaw hospital: beds free, occupancy, cath labs, overflow, diversion",
    "routing_decisions": "Routing agent decisions: which ER each ambulance patient goes to, why, family and ER messages",
    "surge_decisions": "Surge agent decisions per ER crossing 85 % or 100 %: overflow beds, team call-in, diversion",
    "call_surge": "112 calls per 30 s city-wide with the ML_DETECT_ANOMALIES surge flag",
    "ambulance_positions": "Live ambulance GPS every 5 s: status, destination, km left",
    "ambulance_eta": "Predicted arrival of every ambulance carrying a patient, every 20 s",
    "patients_loaded": "Patients loaded by ambulance crews: category, severity, findings, road ETAs",
    "driver_positions": "Connected cars (navigation app drivers) on the ambulances' roads, every 5 s",
    "driver_alerts": "Make-way alerts: drivers with an ambulance up to 600 m behind them, driving their way",
}


def enable(c: dict[str, str]) -> bool:
    confluent = shutil.which("confluent") or sys.exit("Install the Confluent CLI and run `confluent login` first.")
    all_ok = True
    for topic, description in TOPICS.items():
        r = subprocess.run(
            [confluent, "rtce", "rtce-topic", "create", "--cloud", "aws", "--region", c["GH_REGION"],
             "--topic-name", topic, "--description", description,
             "--cluster", c["GH_CLUSTER_ID"], "--environment", c["GH_ENVIRONMENT_ID"]],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        err = r.stderr.strip()
        ok = r.returncode == 0 or "already exists" in err.lower()
        all_ok &= ok
        print(f"{'✓' if ok else '✗'} {topic}{'' if ok else ': ' + err[:300]}")
    return all_ok


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not enable(load_card(sys.argv[1] if len(sys.argv) > 1 else None)):
        sys.exit(1)


if __name__ == "__main__":
    main()
