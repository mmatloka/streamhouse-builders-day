-- Live arrival estimate for every ambulance carrying a patient: every 20 seconds, road distance left over
-- the average speed in that window. The family page and the receiving ER's board follow it.
CREATE TABLE IF NOT EXISTS `ambulance_eta` DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted') AS
SELECT
  ambulance_id, patient_id, run_id, hospital_id,
  window_end AS measured_at,
  km_left, avg_speed_kph,
  TIMESTAMPADD(SECOND, CAST(km_left / avg_speed_kph * 3600 AS INT), window_end) AS predicted_arrival,
  CAST(CEIL(km_left / avg_speed_kph * 60) AS INT) AS eta_min
FROM (
  SELECT
    window_start, window_end, ambulance_id, patient_id, run_id, hospital_id,
    LAST_VALUE(km_left) AS km_left,
    GREATEST(AVG(speed_kph), 10.0) AS avg_speed_kph
  FROM TABLE(TUMBLE(TABLE `ambulance_positions`, DESCRIPTOR(event_time), INTERVAL '20' SECOND))
  WHERE status = 'TO_HOSPITAL'
  GROUP BY window_start, window_end, ambulance_id, patient_id, run_id, hospital_id
);
