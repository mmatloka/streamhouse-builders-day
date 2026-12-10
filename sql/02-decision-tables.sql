-- The agents' decisions. Declared up front because hospital_state (sql/04) counts them before the agents
-- (sql/06, sql/07) start writing: every routing decision takes a bed, every surge decision can add beds.
-- That loop is the point: each decision changes the capacity the next agent run reads.

CREATE TABLE IF NOT EXISTS `routing_decisions` (
  `patient_id` STRING,
  `run_id` STRING,
  `ambulance_id` STRING,
  `category` STRING,
  `severity` INT,
  `scene` STRING,
  `hospital_id` STRING COMMENT 'Where the ambulance drives',
  `eta_min` INT,
  `reason` STRING COMMENT 'For the dispatcher',
  `family_message` STRING,
  `hospital_alert` STRING COMMENT 'Pre-arrival alert for the receiving ER',
  `raw_response` STRING,
  `loaded_at` TIMESTAMP(3),
  `decided_at` TIMESTAMP(3),
  `deciding_factor` STRING COMMENT 'The one fact that decided it, e.g. 0 cath labs free'
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'value.format' = 'avro-registry');

CREATE TABLE IF NOT EXISTS `surge_decisions` (
  `hospital_id` STRING,
  `run_id` STRING,
  `level` STRING COMMENT 'HIGH (85 %+) or FULL (100 %+)',
  `occupancy_pct` INT,
  `actions` STRING,
  `beds_added` INT COMMENT 'Overflow beds opened',
  `divert_minor` BOOLEAN COMMENT 'Ask routing to send minor cases elsewhere',
  `staff_message` STRING,
  `reasoning` STRING,
  `raw_response` STRING,
  `triggered_at` TIMESTAMP(3),
  `decided_at` TIMESTAMP(3)
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'value.format' = 'avro-registry');
