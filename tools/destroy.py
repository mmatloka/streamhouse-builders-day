"""Tear down everything tools/deploy.py created: the whole Golden Hour environment and the Terraform Cloud API key.

  uv run python -m tools.destroy

Deleting the environment removes its topics, Flink statements, model, agents, tool, MCP connection and Lightning
Tables with it. card.env and .deploy.env are removed at the end.
"""

from __future__ import annotations

import subprocess
import sys

from dotenv import dotenv_values

from tools.card import DEFAULT_CARD
from tools.deploy import DEPLOY_ENV, TERRAFORM, cli, exe, terraform_env


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    saved = dotenv_values(DEPLOY_ENV) if DEPLOY_ENV.exists() else {}
    key, secret = saved.get("CLOUD_API_KEY"), saved.get("CLOUD_API_SECRET")
    if not (key and secret):
        sys.exit("No .deploy.env: nothing deployed from this folder (or it was already destroyed).")
    env = terraform_env(key, secret)
    subprocess.run([exe("terraform"), "init", "-input=false"], cwd=TERRAFORM, env=env, check=True)
    if subprocess.run([exe("terraform"), "destroy", "-input=false", "-auto-approve"], cwd=TERRAFORM, env=env).returncode:
        sys.exit("✗ terraform destroy failed (see above); rerun to retry.")
    if cli("api-key", "delete", key, "--force", check=False).returncode == 0:
        print(f"✓ Deleted Cloud API key {key}")
    else:
        print(f"⚠ Could not delete Cloud API key {key}; remove it with `confluent api-key delete {key}`.")
    for path in (DEFAULT_CARD, DEPLOY_ENV):
        path.unlink(missing_ok=True)
    print("✓ Golden Hour is torn down.")


if __name__ == "__main__":
    main()
