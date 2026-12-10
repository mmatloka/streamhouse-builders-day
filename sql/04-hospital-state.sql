-- Live capacity of every ER, one row per hospital and run. It moves with three event streams:
--   hospital_census     walk-ins and discharges
--   routing_decisions   every ambulance patient the routing agent sends here takes a bed (and a cath lab for STEMI)
--   surge_decisions     overflow beds the surge agent opens, and minor-case diversion
-- The routing agent reads this table through the Real-Time Context Engine before every decision, so the
-- next ambulance always sees the beds the previous decision took. Lightning keeps every version of an
-- upsert row: readers order by updated_at DESC and keep each hospital's first row.
CREATE OR ALTER MATERIALIZED TABLE `hospital_state` (
  `key` STRING NOT NULL,
  hospital_id STRING,
  run_id STRING,
  name STRING,
  lat DOUBLE,
  lon DOUBLE,
  er_beds INT,
  occupied INT,
  beds_free INT,
  occupancy_pct INT,
  trauma_center BOOLEAN,
  stroke_unit BOOLEAN,
  cath_labs_free INT,
  overflow_beds INT,
  diverting_minor BOOLEAN,
  ambulance_patients INT,
  updated_at TIMESTAMP(3),
  PRIMARY KEY (`key`) NOT ENFORCED
) DISTRIBUTED BY (`key`) INTO 1 BUCKETS
WITH (
  'changelog.mode' = 'upsert',
  'key.format' = 'raw',
  'kafka.cleanup-policy' = 'compact',
  'value.format' = 'avro-registry'
)
START_MODE = FROM_BEGINNING
AS WITH events AS (
  SELECT hospital_id, run_id, delta AS d_occupied, 0 AS d_overflow, 0 AS d_cath, 0 AS d_ambulance, 0 AS divert,
         CAST(event_time AS TIMESTAMP(3)) AS event_at
  FROM `hospital_census`
  UNION ALL
  SELECT hospital_id, run_id, 1, 0, CASE WHEN category = 'STEMI' THEN 1 ELSE 0 END, 1, 0, decided_at
  FROM `routing_decisions`
  WHERE hospital_id IS NOT NULL
  UNION ALL
  SELECT hospital_id, run_id, 0, COALESCE(beds_added, 0), 0, 0, CASE WHEN divert_minor THEN 1 ELSE 0 END, decided_at
  FROM `surge_decisions`
),
totals AS (
  SELECT hospital_id, run_id,
    SUM(d_occupied) AS occupied, SUM(d_overflow) AS overflow, SUM(d_cath) AS cath_used,
    SUM(d_ambulance) AS ambulance_patients, MAX(divert) AS divert, MAX(event_at) AS last_at
  FROM events
  GROUP BY hospital_id, run_id
),
merged AS (
  SELECT h.hospital_id, h.run_id, h.name, h.lat, h.lon, h.trauma_center, h.stroke_unit, h.as_of,
    h.er_beds + COALESCE(t.overflow, 0) AS er_beds,
    h.occupied + COALESCE(t.occupied, 0) AS occupied,
    h.cath_labs - COALESCE(t.cath_used, 0) AS cath_labs_free,
    COALESCE(t.overflow, 0) AS overflow_beds,
    COALESCE(t.divert, 0) = 1 AS diverting_minor,
    COALESCE(t.ambulance_patients, 0) AS ambulance_patients,
    t.last_at
  FROM `hospitals` h
  LEFT JOIN totals t ON h.hospital_id = t.hospital_id AND h.run_id = t.run_id
)
SELECT
  COALESCE(CONCAT(run_id, '-', hospital_id), '?') AS `key`,
  hospital_id, run_id, name, lat, lon, er_beds, occupied,
  er_beds - occupied AS beds_free,
  CAST(100 * occupied / er_beds AS INT) AS occupancy_pct,
  trauma_center, stroke_unit,
  GREATEST(cath_labs_free, 0) AS cath_labs_free,
  overflow_beds, diverting_minor, ambulance_patients,
  CASE WHEN last_at IS NULL OR last_at < as_of THEN as_of ELSE last_at END AS updated_at
FROM merged;
