"""Stand up Golden Hour's own Confluent Cloud environment from zero, or finish a half-done one.

  confluent login --save
  uv run python -m tools.deploy          # ~15 minutes; safe to rerun

  1. A Cloud API key for Terraform, owned by you (needs OrganizationAdmin), saved in .deploy.env
  2. terraform/: environment, Kafka cluster, Schema Registry, Flink compute pool, service accounts, API keys
  3. card.env from the Terraform outputs
  4. The Flink → Real-Time Context Engine MCP connection `rtce-connection` the agents' tool uses
     (the Confluent CLI: the Terraform provider can't set the streamable HTTP transport RTCE needs)
  5. The Flink SQL in sql/: the model, the tool, every table, the pipeline and both agents
  6. Lightning Tables on the topics the agents and the app read

Then: `uv run python -m app.main` and `uv run python -m generator.produce`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

from tools.card import ROOT, write_card
from tools.enable_lightning import enable
from tools.run_sql import run_files

TERRAFORM = ROOT / "terraform"
DEPLOY_ENV = ROOT / ".deploy.env"
SQL_FILES = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "sql").glob("[0-9][0-9]-*.sql"))
AGENT_CONNECTION = "rtce-connection"


def exe(name: str) -> str:
    return shutil.which(name) or sys.exit(f"`{name}` is not installed or not on PATH (README → Setup → Prerequisites).")


def cli(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([exe("confluent"), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180)
    if check and r.returncode != 0:
        sys.exit(f"✗ confluent {' '.join(args[:3])}: {r.stderr.strip()[:400]}")
    return r


def step(title: str) -> None:
    print(f"\n=== {title} ===", flush=True)


def ensure_login() -> None:
    if cli("environment", "list", check=False).returncode != 0:
        sys.exit("Sign in to the Confluent CLI first: `confluent login --save` (then rerun this).")
    org = cli("organization", "list", "-o", "json", check=False)
    try:
        current = next(o for o in json.loads(org.stdout) if o.get("is_current"))
        print(f"✓ Signed in, organization {current.get('name')} ({current.get('id')})")
    except (ValueError, StopIteration):
        print("✓ Signed in")


def cloud_api_key() -> tuple[str, str]:
    """Reuse the saved Terraform key, or create one owned by the signed-in user."""
    saved = dotenv_values(DEPLOY_ENV) if DEPLOY_ENV.exists() else {}
    key, secret = saved.get("CLOUD_API_KEY"), saved.get("CLOUD_API_SECRET")
    if key and secret and cli("api-key", "describe", key, check=False).returncode == 0:
        print(f"✓ Using the saved Cloud API key {key}")
        return key, secret
    r = cli("api-key", "create", "--resource", "cloud", "--description", "Golden Hour Terraform", "-o", "json", check=False)
    if r.returncode != 0:
        if "api keys per user" in r.stderr.lower():
            sys.exit("You have the most Cloud API keys allowed (10). Delete one: "
                     "`confluent api-key list --current-user`, `confluent api-key delete <key>`.")
        sys.exit(f"✗ Could not create a Cloud API key (you need OrganizationAdmin): {r.stderr.strip()[:300]}")
    created = json.loads(r.stdout[r.stdout.index("{"):])
    key, secret = created["api_key"], created["api_secret"]
    DEPLOY_ENV.write_text(f"CLOUD_API_KEY={key}\nCLOUD_API_SECRET={secret}\n", encoding="utf-8")
    print(f"✓ Created Cloud API key {key} (saved in .deploy.env); new keys take a minute to work")
    time.sleep(60)
    return key, secret


def terraform_env(key: str, secret: str) -> dict[str, str]:
    return {**os.environ, "TF_VAR_confluent_cloud_api_key": key, "TF_VAR_confluent_cloud_api_secret": secret,
            "TF_IN_AUTOMATION": "1"}


def terraform_apply(key: str, secret: str) -> dict[str, str]:
    env = terraform_env(key, secret)
    subprocess.run([exe("terraform"), "init", "-input=false", "-upgrade"], cwd=TERRAFORM, env=env, check=True)
    for attempt in range(3):  # a just-created key can still be propagating
        if subprocess.run([exe("terraform"), "apply", "-input=false", "-auto-approve"], cwd=TERRAFORM, env=env).returncode == 0:
            break
        if attempt == 2:
            sys.exit("✗ terraform apply failed (see above). Fix it and rerun: the deploy picks up where it stopped.")
        print("terraform apply failed; retrying in 60 s")
        time.sleep(60)
    out = subprocess.run([exe("terraform"), "output", "-json"], cwd=TERRAFORM, env=env, check=True,
                         capture_output=True, text=True, encoding="utf-8")
    return {k: str(v["value"]) for k, v in json.loads(out.stdout).items()}


def card_from(o: dict[str, str]) -> dict[str, str]:
    return {
        "GH_REGION": o["region"], "GH_ORGANIZATION_ID": o["organization_id"],
        "GH_ENVIRONMENT_ID": o["environment_id"], "GH_CLUSTER_ID": o["cluster_id"],
        "GH_CATALOG": o["environment_name"], "GH_DATABASE": o["cluster_name"],
        "GH_COMPUTE_POOL_ID": o["compute_pool_id"], "GH_FLINK_REST_ENDPOINT": o["flink_rest_endpoint"],
        "GH_FLINK_API_KEY": o["flink_api_key"], "GH_FLINK_API_SECRET": o["flink_api_secret"],
        "GH_KAFKA_BOOTSTRAP": o["kafka_bootstrap"], "GH_KAFKA_API_KEY": o["kafka_api_key"],
        "GH_KAFKA_API_SECRET": o["kafka_api_secret"], "GH_SCHEMA_REGISTRY_URL": o["schema_registry_url"],
        "GH_SR_API_KEY": o["sr_api_key"], "GH_SR_API_SECRET": o["sr_api_secret"],
        "GH_RTCE_API_KEY": o["rtce_api_key"], "GH_RTCE_API_SECRET": o["rtce_api_secret"],
    }


def flink_scope(c: dict[str, str]) -> list[str]:
    return ["--cloud", "aws", "--region", c["GH_REGION"], "--environment", c["GH_ENVIRONMENT_ID"]]


def ensure_agent_connection(c: dict[str, str]) -> None:
    """The MCP connection the agents' tool (sql/00, er_live_context) calls: RTCE over streamable HTTP."""
    endpoint = (f"https://mcp.{c['GH_REGION']}.aws.confluent.cloud/mcp/v1/context-engine/organizations/"
                f"{c['GH_ORGANIZATION_ID']}/environments/{c['GH_ENVIRONMENT_ID']}/kafka-clusters/{c['GH_CLUSTER_ID']}")
    auth = ["--username", c["GH_RTCE_API_KEY"], "--password", c["GH_RTCE_API_SECRET"], "--transport-type", "STREAMABLE_HTTP"]
    if cli("flink", "connection", "describe", AGENT_CONNECTION, *flink_scope(c), check=False).returncode == 0:
        cli("flink", "connection", "update", AGENT_CONNECTION, *flink_scope(c), *auth)
        print(f"✓ Flink connection {AGENT_CONNECTION} updated")
    else:
        cli("flink", "connection", "create", AGENT_CONNECTION, *flink_scope(c), "--type", "mcp_server",
            "--endpoint", endpoint, *auth)
        print(f"✓ Flink connection {AGENT_CONNECTION} → {endpoint}")


def wait_for_pool(c: dict[str, str]) -> None:
    for _ in range(90):
        r = cli("flink", "compute-pool", "describe", c["GH_COMPUTE_POOL_ID"], "--environment", c["GH_ENVIRONMENT_ID"],
                "-o", "json", check=False)
        status = json.loads(r.stdout).get("status", "") if r.returncode == 0 else ""
        if status == "PROVISIONED":
            print("✓ Flink compute pool is ready")
            return
        time.sleep(10)
    sys.exit("✗ The Flink compute pool is not ready after 15 minutes; rerun the deploy later.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    exe("terraform")
    step("Confluent Cloud sign-in")
    ensure_login()
    key, secret = cloud_api_key()
    step("Infrastructure (terraform/)")
    card = card_from(terraform_apply(key, secret))
    print(f"✓ Wrote {write_card(card).relative_to(ROOT)}: environment {card['GH_ENVIRONMENT_ID']}, "
          f"cluster {card['GH_CLUSTER_ID']}, catalog {card['GH_CATALOG']}, database {card['GH_DATABASE']}")
    step("Agents' MCP connection to the Real-Time Context Engine")
    ensure_agent_connection(card)
    step("Flink SQL: model, tool, tables, pipeline, agents")
    wait_for_pool(card)
    run_files(card, SQL_FILES)
    step("Lightning Tables")
    if not enable(card):
        sys.exit("✗ Some topics have no Lightning Table yet; rerun `uv run python -m tools.enable_lightning`.")
    print("\n✓ Golden Hour is deployed. Next:\n"
          "  uv run python -m app.main            # http://localhost:8003\n"
          "  uv run python -m generator.produce   # one ~25-minute run")


if __name__ == "__main__":
    main()
