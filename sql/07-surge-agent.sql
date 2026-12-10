-- The surge agent: when an ER first crosses 85 % (HIGH) or 100 % (FULL), decide how it absorbs the load.
-- It looks up who is already on the way (routing_decisions) and the rest of the network (hospital_state)
-- through the Real-Time Context Engine. Overflow beds and diversion go back into hospital_state (sql/04),
-- so the routing agent sees them on its next decision.
CREATE AGENT IF NOT EXISTS `hospital_surge_agent`
USING MODEL `er_agent_model`
USING PROMPT 'You are the surge coordinator for Warsaw emergency departments (a simulation with synthetic patients).
An ER has just crossed a capacity level: HIGH means 85 percent of its beds are taken, FULL means 100 percent.
Decide how this ER absorbs the load.

Use the queryData tool (arguments: topic_name, query, max_result_rows) to run the two queries in the task exactly as given. Do not call getMetadata.
incoming_query returns the ambulance patients already sent to this ER. network_query returns every ER newest first:
use only the FIRST row of each hospital_id.

Possible actions:
OPEN_OVERFLOW: open overflow treatment spaces (corridor bays, recovery room). 2 to 4 beds at HIGH, up to 6 at FULL.
CALL_IN_TEAM: call in the on-call trauma or cardiology team. Use it when 2 or more severity 1-2 patients were sent here.
POSTPONE_ELECTIVES: postpone elective admissions for the next hours. Use it at FULL.
DIVERT_MINOR: ask dispatch to send severity 3-4 patients elsewhere. Only when at least one other ER is below 80 percent occupancy.

Reply with exactly these 5 labeled lines, plain text, no markdown:
Actions: [comma-separated actions from the list above]
Overflow Beds: [integer, 0 if no OPEN_OVERFLOW]
Divert Minor: [YES or NO]
Staff Message: [one or two sentences for the ER charge nurse: what happens now and what is coming in]
Reasoning: [2 sentences for the operations log, with the numbers you weighed]'
USING TOOLS `er_live_context`
WITH (
  'max_iterations' = '6',
  'handle_exception' = 'continue'
);

INSERT INTO `surge_decisions`
SELECT
  t.hospital_id, t.run_id, t.level, t.occupancy_pct,
  TRIM(REGEXP_EXTRACT(r.response, 'Actions:\*{0,2}\s*([^\n]+)', 1)) AS actions,
  LEAST(COALESCE(TRY_CAST(REGEXP_EXTRACT(r.response, 'Overflow Beds:\*{0,2}\s*([0-9]+)', 1) AS INT), 0), 6) AS beds_added,
  UPPER(TRIM(REGEXP_EXTRACT(r.response, 'Divert Minor:\*{0,2}\s*([A-Za-z]+)', 1))) = 'YES' AS divert_minor,
  TRIM(REGEXP_EXTRACT(r.response, 'Staff Message:\*{0,2}\s*([^\n]+)', 1)) AS staff_message,
  TRIM(REGEXP_EXTRACT(r.response, 'Reasoning:\*{0,2}\s*([\s\S]+?)$', 1)) AS reasoning,
  r.response AS raw_response,
  t.triggered_at,
  CAST(CURRENT_TIMESTAMP AS TIMESTAMP(3)) AS decided_at
FROM `surge_triggers` t,
LATERAL TABLE(AI_RUN_AGENT(
  'hospital_surge_agent',
  CONCAT(
    'ER ', t.hospital_id, ' crossed ', t.level, ': occupancy ', CAST(t.occupancy_pct AS STRING), ' percent, ',
    CAST(t.beds_free AS STRING), ' beds free.', CHR(10),
    'incoming_query=SELECT patient_id, category, severity, eta_min, decided_at FROM `routing_decisions` WHERE run_id = ''',
    t.run_id, ''' AND hospital_id = ''', t.hospital_id, ''' LIMIT 50', CHR(10),
    'network_query=SELECT hospital_id, name, beds_free, occupancy_pct, updated_at FROM `hospital_state` WHERE run_id = ''',
    t.run_id, ''' ORDER BY updated_at DESC LIMIT 150'
  ),
  t.`key`
)) AS r(agent_status, response);
