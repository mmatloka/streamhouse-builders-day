-- Source feeds published by the generator (generator/produce.py). Avro via Schema Registry, append-only.

-- Warsaw emergency departments, once per run: real names and locations, SIMULATED capacity.
CREATE TABLE IF NOT EXISTS `hospitals` (
  `hospital_id` STRING,
  `name` STRING,
  `lat` DOUBLE,
  `lon` DOUBLE,
  `er_beds` INT COMMENT 'ER treatment spaces (simulated)',
  `occupied` INT COMMENT 'Occupied at the start of the run (simulated)',
  `trauma_center` BOOLEAN,
  `stroke_unit` BOOLEAN,
  `cath_labs` INT COMMENT 'Cardiac catheterisation labs for STEMI',
  `run_id` STRING,
  `as_of` TIMESTAMP(3)
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');

-- Every 112 call city-wide: the signal the surge detector watches.
CREATE TABLE IF NOT EXISTS `emergency_calls` (
  `call_id` STRING,
  `district` STRING,
  `category` STRING COMMENT 'TRAUMA | STEMI | STROKE | MINOR',
  `run_id` STRING,
  `event_time` TIMESTAMP(3),
  WATERMARK FOR `event_time` AS `event_time` - INTERVAL '5' SECOND
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');

-- A crew has loaded a patient and needs a destination. Road ETAs come from the routing engine (OSRM).
CREATE TABLE IF NOT EXISTS `patients_loaded` (
  `patient_id` STRING,
  `ambulance_id` STRING,
  `patient_name` STRING COMMENT 'Synthetic name',
  `age` INT,
  `sex` STRING,
  `category` STRING COMMENT 'TRAUMA | STEMI | STROKE | MINOR',
  `severity` INT COMMENT '1 critical … 4 minor',
  `notes` STRING COMMENT 'Crew findings',
  `scene` STRING,
  `lat` DOUBLE,
  `lon` DOUBLE,
  `hospital_etas` STRING COMMENT 'Road ETA by ambulance to every ER, nearest first',
  `nearest_hospitals` STRING COMMENT 'IDs of the 6 nearest ERs, comma-separated',
  `run_id` STRING,
  `loaded_at` TIMESTAMP(3),
  WATERMARK FOR `loaded_at` AS `loaded_at` - INTERVAL '5' SECOND
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');

-- Live ambulance GPS every 5 seconds.
CREATE TABLE IF NOT EXISTS `ambulance_positions` (
  `ambulance_id` STRING,
  `patient_id` STRING,
  `base` STRING,
  `status` STRING COMMENT 'TO_SCENE | AT_SCENE | AWAITING_DESTINATION | TO_HOSPITAL | ARRIVED',
  `hospital_id` STRING,
  `lat` DOUBLE,
  `lon` DOUBLE,
  `speed_kph` DOUBLE,
  `km_left` DOUBLE COMMENT 'Road distance left to the current destination',
  `run_id` STRING,
  `heading_deg` DOUBLE COMMENT 'Direction of travel while driving, 0 = north, clockwise',
  `event_time` TIMESTAMP(3),
  WATERMARK FOR `event_time` AS `event_time` - INTERVAL '5' SECOND
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');

-- ER census from the hospitals' systems: walk-ins (+1) and discharges (-1).
CREATE TABLE IF NOT EXISTS `hospital_census` (
  `hospital_id` STRING,
  `delta` INT,
  `reason` STRING,
  `run_id` STRING,
  `event_time` TIMESTAMP(3)
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');
