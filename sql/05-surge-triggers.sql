-- When does the surge agent run? Once per hospital per level, the first time the hospital crosses it:
-- HIGH at 85 % occupancy, FULL at 100 %. Not on every bed change, which would run the model dozens of times.
--
-- Step 1: AI_RUN_AGENT can't read an upsert table, so TO_CHANGELOG turns every insert or update of
-- hospital_state into an append-only row, tagged with the capacity level it is at.
CREATE OR ALTER MATERIALIZED TABLE `hospital_level_changes` (
  `key` STRING NOT NULL,
  hospital_id STRING,
  run_id STRING,
  occupancy_pct INT,
  beds_free INT,
  level STRING,
  trigger_key STRING
) DISTRIBUTED BY (`key`) INTO 1 BUCKETS
WITH (
  'changelog.mode' = 'append',
  'key.format' = 'raw',
  'value.format' = 'avro-registry'
)
START_MODE = FROM_BEGINNING
AS SELECT
  `key`, hospital_id, run_id, occupancy_pct, beds_free,
  CASE WHEN occupancy_pct >= 100 THEN 'FULL' WHEN occupancy_pct >= 85 THEN 'HIGH' ELSE 'OK' END AS level,
  CONCAT(`key`, '-', CASE WHEN occupancy_pct >= 100 THEN 'FULL' WHEN occupancy_pct >= 85 THEN 'HIGH' ELSE 'OK' END)
    AS trigger_key
FROM TO_CHANGELOG(
  input      => TABLE `hospital_state` PARTITION BY `key`,
  op_mapping => MAP['INSERT, UPDATE_AFTER', 'UPSERT']
);

-- Step 2: group the changes by hospital and level; TO_CHANGELOG forwards only each group's first row
-- (its INSERT), so a hospital staying above 85 % adds no more rows. triggered_at is when that first change
-- landed. A Flink statement can hold only one TO_CHANGELOG, hence two tables.
CREATE OR ALTER MATERIALIZED TABLE `surge_triggers` (
  `key` STRING NOT NULL,
  hospital_id STRING,
  run_id STRING,
  level STRING,
  occupancy_pct INT,
  beds_free INT,
  triggered_at TIMESTAMP(3)
) DISTRIBUTED BY (`key`) INTO 1 BUCKETS
WITH (
  'changelog.mode' = 'append',
  'key.format' = 'raw',
  'value.format' = 'avro-registry'
)
START_MODE = FROM_BEGINNING
AS WITH first_crossing AS (
  SELECT
    trigger_key, hospital_id, run_id, level,
    MIN(occupancy_pct) AS occupancy_pct,
    MAX(beds_free) AS beds_free,
    CAST(MIN($rowtime) AS TIMESTAMP(3)) AS triggered_at
  FROM `hospital_level_changes`
  WHERE level <> 'OK' AND trigger_key IS NOT NULL
  GROUP BY trigger_key, hospital_id, run_id, level
)
SELECT COALESCE(trigger_key, '?') AS `key`, hospital_id, run_id, level, occupancy_pct, beds_free, triggered_at
FROM TO_CHANGELOG(
  input      => TABLE first_crossing PARTITION BY trigger_key,
  op_mapping => MAP['INSERT', 'FIRST_CROSSING']
);
