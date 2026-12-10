"""Submit Flink SQL files to Confluent Cloud, statement by statement, in order.

  uv run python -m tools.run_sql sql/01-source-tables.sql [more.sql ...]
  uv run python -m tools.run_sql --replace sql/06-routing-agent.sql     # stop and re-create those statements
  uv run python -m tools.run_sql --replace --only 2 sql/05-surge-triggers.sql   # just the second statement

Re-running CREATE OR ALTER MATERIALIZED TABLE on an existing table fails ("Changing distribution ... not
supported"): re-submit only the statements that changed, or DROP MATERIALIZED TABLE first.

Statements are split on ';' at line end. Each gets a stable name derived from the file, so a rerun reports
"already exists" instead of duplicating a running job. Sessions run in UTC, like the generator's timestamps.
"""

import argparse
import re
import sys
import time
from pathlib import Path

import requests

from tools.card import load_card

PREFIX = "gh"
RETRIES = 4
# Failures that go away on a retry: e.g. a statement reading a materialized table created seconds earlier.
TRANSIENT = ("Internal error occurred", "technical difficulties")


def split_statements(text: str) -> list[str]:
    body = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in re.split(r";\s*(?:\n|$)", body) if s.strip()]


def is_continuous(sql: str) -> bool:
    """A job that keeps running (CTAS, materialized table, INSERT) is ready when RUNNING; DDL when COMPLETED."""
    return bool(re.search(r"\bAS\s+(SELECT|WITH)\b", sql, re.IGNORECASE) or re.match(r"\s*INSERT\b", sql, re.IGNORECASE))


def statement_name(file: str, index: int) -> str:
    stem = re.sub(r"[^a-z0-9-]", "-", Path(file).stem.lower())
    return f"{PREFIX}-{stem}-{index}"[:72].strip("-")


def _call(method, url: str, **kwargs) -> requests.Response:
    """One Flink REST call, retried: the endpoint sometimes times out under load."""
    for attempt in range(4):
        try:
            return method(url, timeout=90, **kwargs)
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError


def run_files(c: dict[str, str], files: list[str], replace: bool = False, only: list[int] | None = None) -> None:
    """Submit every statement of `files`, in order; exits on the first failure."""
    base = (f"{c['GH_FLINK_REST_ENDPOINT'].rstrip('/')}/sql/v1/organizations/{c['GH_ORGANIZATION_ID']}"
            f"/environments/{c['GH_ENVIRONMENT_ID']}/statements")
    auth = (c["GH_FLINK_API_KEY"], c["GH_FLINK_API_SECRET"])
    for file in files:
        for i, sql in enumerate(split_statements(Path(file).read_text(encoding="utf-8")), 1):
            if only and i not in only:
                continue
            name = statement_name(file, i)
            body = {"name": name, "spec": {"statement": sql, "compute_pool_id": c["GH_COMPUTE_POOL_ID"],
                    "properties": {"sql.current-catalog": c["GH_CATALOG"], "sql.current-database": c["GH_DATABASE"],
                                   "sql.local-time-zone": "UTC"}}}
            for attempt in range(1, RETRIES + 1):
                st = _submit(base, auth, name, body, sql, replace or attempt > 1)
                if st is None:
                    break
                transient = st["phase"] == "FAILED" and any(m in st.get("detail", "") for m in TRANSIENT)
                if transient and attempt < RETRIES:
                    print(f"… {name}: {st.get('detail', '')[:80]}; retrying in 30 s ({attempt}/{RETRIES - 1})")
                    time.sleep(30)
                    continue
                print(f"{'✓' if st['phase'] != 'FAILED' else '✗'} {name}: {st['phase']} {st.get('detail', '')[:400]}")
                if st["phase"] == "FAILED":
                    sys.exit(1)
                break


def _submit(base: str, auth: tuple[str, str], name: str, body: dict, sql: str, replace: bool) -> dict | None:
    """Submit one statement and wait until it is ready; None when it already exists and runs."""
    if replace:
        _call(requests.delete, f"{base}/{name}", auth=auth)
        for _ in range(30):
            if _call(requests.get, f"{base}/{name}", auth=auth).status_code == 404:
                break
            time.sleep(2)
    r = _call(requests.post, base, json=body, auth=auth)
    if r.status_code == 409:
        phase = _call(requests.get, f"{base}/{name}", auth=auth).json()["status"]["phase"]
        if phase in ("FAILED", "STOPPED"):
            print(f"… {name}: an earlier run is {phase}; re-creating it")
            return _submit(base, auth, name, body, sql, replace=True)
        print(f"= {name}: already exists ({phase})")
        return None
    if r.status_code >= 400:
        sys.exit(f"✗ {name}: {r.status_code} {r.text[:500]}")
    ready = {"COMPLETED", "FAILED", "STOPPED"} | ({"RUNNING"} if is_continuous(sql) else set())
    for _ in range(150):
        st = _call(requests.get, f"{base}/{name}", auth=auth).json()["status"]
        if st["phase"] in ready:
            return st
        time.sleep(2)
    return st


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--creds")
    ap.add_argument("--replace", action="store_true", help="delete an existing statement of the same name first")
    ap.add_argument("--only", type=int, action="append", help="submit only these statements (1-based) of each file")
    args = ap.parse_args()
    run_files(load_card(args.creds), args.files, args.replace, args.only)


if __name__ == "__main__":
    main()
