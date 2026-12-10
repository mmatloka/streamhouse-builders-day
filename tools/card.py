"""Credential card: the GH_* keys `uv run python -m tools.deploy` writes to ./card.env (gitignored).

Set GOLDEN_HOUR_CARD to use a card from another path.
"""

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CARD = ROOT / "card.env"


def load_card(path: str | None = None) -> dict[str, str]:
    card = Path(path or os.environ.get("GOLDEN_HOUR_CARD") or DEFAULT_CARD)
    if not card.exists():
        raise SystemExit(f"No credential card at {card}. Run `uv run python -m tools.deploy` first (README → Setup).")
    return {k: v or "" for k, v in dotenv_values(card, encoding="utf-8").items()}


def write_card(values: dict[str, str], path: Path = DEFAULT_CARD) -> Path:
    lines = ["# Golden Hour credentials, written by tools/deploy.py. Secrets: never commit this file."]
    lines += [f"{k}={v}" for k, v in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
