-- Connected cars: positions shared by a navigation app's drivers (synthetic), every 5 seconds.
CREATE TABLE IF NOT EXISTS `driver_positions` (
  `driver_id` STRING,
  `lat` DOUBLE,
  `lon` DOUBLE,
  `heading_deg` DOUBLE COMMENT 'Direction of travel, 0 = north, clockwise',
  `speed_kph` DOUBLE,
  `run_id` STRING,
  `event_time` TIMESTAMP(3),
  WATERMARK FOR `event_time` AS `event_time` - INTERVAL '5' SECOND
) DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted',
      'scan.startup.mode' = 'earliest-offset', 'value.format' = 'avro-registry');

-- Make way: an interval join of every car with every ambulance on a call, at the same 5-second tick. A driver is
-- alerted when an ambulance is up to 600 m BEHIND them and driving their way: the bearing from the ambulance to
-- the car matches the car's direction of travel (within 35°), and so does the ambulance's own heading (within 45°).
-- Oncoming and crossing traffic never match, and once the ambulance has passed, the alerts stop. Distances use an equirectangular approximation,
-- accurate to a few metres at city scale. The message is Poland's emergency corridor rule (korytarz życia).
CREATE TABLE IF NOT EXISTS `driver_alerts` DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted') AS
WITH pairs AS (
  SELECT
    d.driver_id, d.run_id, d.lat, d.lon, d.heading_deg, d.speed_kph, d.event_time AS alerted_at,
    a.ambulance_id, a.patient_id, a.status AS ambulance_status, a.hospital_id, a.heading_deg AS ambulance_heading,
    (d.lon - a.lon) * COS(RADIANS(a.lat)) * 111320 AS dx,
    (d.lat - a.lat) * 110540 AS dy
  FROM `driver_positions` d, `ambulance_positions` a
  WHERE d.run_id = a.run_id
    AND d.event_time BETWEEN a.event_time - INTERVAL '3' SECOND AND a.event_time + INTERVAL '3' SECOND
    AND a.status IN ('TO_SCENE', 'TO_HOSPITAL')
),
geometry AS (
  SELECT *,
    SQRT(dx * dx + dy * dy) AS distance_m,
    -- 180 when the car drives exactly away from the ambulance (it is ahead on the same road), 0 when towards it
    ABS(MOD(CAST(DEGREES(ATAN2(dx, dy)) - heading_deg + 720 AS INT), 360) - 180) AS alignment_deg,
    -- 180 when the ambulance drives the car's way, 0 when it drives the opposite way
    ABS(MOD(CAST(ambulance_heading - heading_deg + 720 AS INT), 360) - 180) AS same_way_deg
  FROM pairs
)
SELECT
  driver_id, run_id, ambulance_id, patient_id, ambulance_status, hospital_id,
  CAST(ROUND(distance_m) AS INT) AS distance_m,
  lat, lon, heading_deg,
  CASE
    WHEN distance_m < 150 THEN 'Ambulance right behind you. Move aside now and let it pass.'
    ELSE CONCAT('Ambulance approaching from behind, ', CAST(CAST(ROUND(distance_m / 50) * 50 AS INT) AS STRING),
                ' m. Form the emergency corridor (korytarz życia): left lane moves left, all other lanes move right.')
  END AS message,
  alerted_at
FROM geometry
WHERE distance_m <= 600 AND alignment_deg >= 145 AND same_way_deg >= 135;
