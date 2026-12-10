import re
from pathlib import Path

from tools.deploy import SQL_FILES, card_from
from tools.run_sql import is_continuous, split_statements, statement_name

ROOT = Path(__file__).resolve().parent.parent


def test_every_sql_file_is_deployed_in_order():
    assert SQL_FILES == sorted(SQL_FILES)
    assert [Path(f).name[:2] for f in SQL_FILES] == [f"{i:02d}" for i in range(len(SQL_FILES))]


def test_agent_prompts_survive_statement_splitting():
    # A ';' at the end of a prompt line would cut CREATE AGENT in two.
    for f in SQL_FILES:
        for sql in split_statements((ROOT / f).read_text(encoding="utf-8")):
            assert sql.count("'") % 2 == 0, f"unbalanced quotes in a statement of {f}"


def test_continuous_jobs_are_recognised():
    assert is_continuous("INSERT INTO t SELECT 1")
    assert is_continuous("CREATE TABLE t AS SELECT 1")
    assert is_continuous("CREATE OR ALTER MATERIALIZED TABLE t (a INT) AS WITH x AS (SELECT 1) SELECT * FROM x")
    assert not is_continuous("CREATE TABLE IF NOT EXISTS t (a INT)")
    assert not is_continuous("CREATE AGENT a USING MODEL m USING PROMPT 'x'")


def test_statement_names_are_stable_and_valid():
    name = statement_name("sql/06-routing-agent.sql", 2)
    assert name == "gh-06-routing-agent-2"
    assert re.fullmatch(r"[a-z0-9-]{1,72}", name)


def test_no_quickstart_lab_objects_in_the_pipeline():
    sql = " ".join((ROOT / f).read_text(encoding="utf-8") for f in SQL_FILES)
    for leftover in ("car_telemetry", "race_standings", "driver_race_history", "llm_textgen_model", "pit_"):
        assert leftover not in sql


def test_card_has_every_key_the_code_reads():
    outputs = {k: f"<{k}>" for k in (
        "region", "organization_id", "environment_id", "cluster_id", "environment_name", "cluster_name",
        "compute_pool_id", "flink_rest_endpoint", "flink_api_key", "flink_api_secret", "kafka_bootstrap",
        "kafka_api_key", "kafka_api_secret", "schema_registry_url", "sr_api_key", "sr_api_secret",
        "rtce_api_key", "rtce_api_secret")}
    card = card_from(outputs)
    used = set()
    for path in [*ROOT.glob("app/*.py"), *ROOT.glob("generator/*.py"), *ROOT.glob("tools/*.py")]:
        used |= set(re.findall(r"GH_[A-Z_]+", path.read_text(encoding="utf-8")))
    assert used - {"GH_"} <= set(card)
    assert card["GH_CATALOG"] == "<environment_name>" and card["GH_DATABASE"] == "<cluster_name>"
