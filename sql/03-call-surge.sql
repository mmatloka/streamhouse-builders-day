-- Mass-casualty early warning: 112 calls city-wide per 30-second window, and ML_DETECT_ANOMALIES (ARIMA)
-- learning the normal call rate. A burst above the upper bound is a surge, minutes before dispatch would
-- piece together that a dozen calls are the same crash.
-- One model over the whole call stream, not one per run: the topic has a single watermark, so a run started
-- right after another one loses its backdated call history as late data. The model is then already trained on
-- the earlier runs' windows (the same city, the same baseline). The generator's 8 minutes of call history
-- train it for the very first run.
CREATE TABLE IF NOT EXISTS `call_surge` DISTRIBUTED INTO 1 BUCKETS
WITH ('changelog.mode' = 'append', 'kafka.consumer.isolation-level' = 'read-uncommitted') AS
WITH windowed AS (
  SELECT
    window_start, window_end, window_time, run_id,
    COUNT(*) AS calls,
    COUNT(*) FILTER (WHERE category = 'TRAUMA') AS trauma_calls
  FROM TABLE(TUMBLE(TABLE `emergency_calls`, DESCRIPTOR(event_time), INTERVAL '30' SECOND))
  GROUP BY window_start, window_end, window_time, run_id
),
scored AS (
  SELECT *,
    ML_DETECT_ANOMALIES(CAST(calls AS DOUBLE), window_time,
      JSON_OBJECT('minTrainingSize' VALUE 12, 'maxTrainingSize' VALUE 60, 'confidencePercentage' VALUE 99.5,
                  'enableStl' VALUE FALSE))
      OVER (ORDER BY window_time RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS anomaly
  FROM windowed
)
SELECT
  run_id, window_start, window_end, calls, trauma_calls,
  CAST(ROUND(anomaly.upper_bound, 1) AS DOUBLE) AS expected_max,
  CASE WHEN anomaly.is_anomaly AND anomaly.actual_value > anomaly.upper_bound THEN TRUE ELSE FALSE END AS is_surge
FROM scored;
