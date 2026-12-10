"""Register Golden Hour's Real-Time Context Engine (MCP over the Lightning Tables) with Claude Code.

  uv run python -m tools.register_mcp

Then ask Claude Code, for example: "Which Warsaw ER can take a stroke patient in the next 15 minutes, and which
ones are diverting?" The server is read-only: the Global key's service account has DeveloperRead only.
"""

import base64
import shutil
import subprocess
import sys

from tools.card import load_card
from tools.deploy import ROOT

SERVER = "golden-hour-rtce"


def mcp_url(c: dict[str, str]) -> str:
    return (f"https://mcp.{c['GH_REGION']}.aws.confluent.cloud/mcp/v1/context-engine/organizations/"
            f"{c['GH_ORGANIZATION_ID']}/environments/{c['GH_ENVIRONMENT_ID']}/kafka-clusters/{c['GH_CLUSTER_ID']}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    c = load_card()
    claude = shutil.which("claude") or sys.exit("Claude Code (`claude`) is not on PATH.")
    token = base64.b64encode(f"{c['GH_RTCE_API_KEY']}:{c['GH_RTCE_API_SECRET']}".encode()).decode()
    subprocess.run([claude, "mcp", "remove", SERVER, "-s", "local"], cwd=ROOT, capture_output=True)
    r = subprocess.run([claude, "mcp", "add", "--transport", "http", SERVER, mcp_url(c),
                        "--header", f"Authorization: Basic {token}"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"✗ claude mcp add failed: {r.stderr.strip()[:300]}")
    print(f"✓ Registered MCP server {SERVER} for Claude Code in {ROOT} (tools: listTopics, getMetadata, queryData)")


if __name__ == "__main__":
    main()
