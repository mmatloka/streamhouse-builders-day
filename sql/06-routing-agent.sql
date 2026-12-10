-- The routing agent: for every patient a crew loads, pick the emergency department the ambulance drives to.
-- It is not handed the capacity: it queries hospital_state itself through the Real-Time Context Engine
-- (er_live_context, MCP), so it sees the beds that every earlier decision already took.
-- IF NOT EXISTS keeps an existing agent: DROP AGENT `triage_routing_agent` before re-applying an edit.
CREATE AGENT IF NOT EXISTS `triage_routing_agent`
USING MODEL `er_agent_model`
USING PROMPT 'You coordinate ambulance destinations for Warsaw emergency medical services (a simulation with synthetic patients).
A crew has just loaded a patient. Choose the emergency department (ER) the ambulance drives to.

First use the queryData tool (arguments: topic_name, query, max_result_rows) to run hospital_query from the task exactly as given.
Do not call getMetadata. The query returns live ER capacity newest first, so each hospital appears several times:
use only the FIRST row of each hospital_id, which is its current state. Hospitals missing from the result have no data: avoid them.

Decide with these rules, in order:
1. Capability. STEMI needs cath_labs_free of 1 or more. STROKE needs stroke_unit true. TRAUMA with severity 1 or 2 needs trauma_center true. Severity 3 or 4 can go to any ER.
2. Capacity. Avoid a hospital with beds_free of 0 or less when a capable hospital with a free bed is at most 10 minutes further.
3. Diversion. When diverting_minor is true, do not send severity 3 or 4 there if another ER with free beds is at most 10 minutes further.
4. Spread the load. For severity 3 or 4, avoid hospitals at occupancy_pct 85 or more when one below 85 is at most 8 minutes further.
5. Among the hospitals left, take the shortest road ETA. For severity 1, accept at most 5 extra minutes for capacity reasons, but never give up a required capability.
If the query fails, pick the nearest capable hospital by road ETA and say that live capacity was unavailable.

Reply with exactly these 6 labeled lines, plain text, no markdown:
Hospital: [hospital_id, 3 letters]
ETA Minutes: [integer road ETA to that hospital]
Reason: [one sentence for the dispatcher with the numbers you weighed: why this ER, and why not the nearest one if you skipped it]
Family Message: [2-3 calm sentences for the family in plain words: the hospital full name and arriving in about N minutes. If you skipped the nearest ER, say briefly why this hospital is better for them, for example that its heart team or a free bed is ready there. Ask them to go to the Emergency Department (SOR) entrance. No medical jargon, no street addresses.]
Hospital Alert: [one line for the receiving ER: category, severity, age and sex, key findings, ETA, what to prepare (cath lab, CT, trauma bay, resus)]
Deciding Factor: [at most 6 words, the one fact that decided it. If you skipped the nearest ER, why it was skipped, e.g. 0 cath labs free, 93 percent full, Diverting minor cases, No trauma center. If you chose the nearest ER, why it qualified, e.g. Nearest trauma center, Nearest stroke unit]'
USING TOOLS `er_live_context`
WITH (
  'max_iterations' = '6',
  'handle_exception' = 'continue'
);

-- One agent run per loaded patient. latest-offset: only patients loaded after this statement starts,
-- so re-creating it never re-routes old runs.
INSERT INTO `routing_decisions`
SELECT
  p.patient_id, p.run_id, p.ambulance_id, p.category, p.severity, p.scene,
  UPPER(TRIM(REGEXP_EXTRACT(r.response, 'Hospital:\*{0,2}\s*([A-Za-z]{3})', 1))) AS hospital_id,
  TRY_CAST(REGEXP_EXTRACT(r.response, 'ETA Minutes:\*{0,2}\s*([0-9]+)', 1) AS INT) AS eta_min,
  TRIM(REGEXP_EXTRACT(r.response, 'Reason:\*{0,2}\s*([^\n]+)', 1)) AS reason,
  TRIM(REGEXP_EXTRACT(r.response, 'Family Message:\*{0,2}\s*([^\n]+)', 1)) AS family_message,
  TRIM(REGEXP_EXTRACT(r.response, 'Hospital Alert:\*{0,2}\s*([^\n]+)', 1)) AS hospital_alert,
  r.response AS raw_response,
  p.loaded_at,
  CAST(CURRENT_TIMESTAMP AS TIMESTAMP(3)) AS decided_at,
  TRIM(REGEXP_EXTRACT(r.response, 'Deciding Factor:\*{0,2}\s*([^\n]+)', 1)) AS deciding_factor
FROM `patients_loaded` /*+ OPTIONS('scan.startup.mode' = 'latest-offset') */ p,
LATERAL TABLE(AI_RUN_AGENT(
  'triage_routing_agent',
  CONCAT(
    'PATIENT ', p.patient_id, ': ', p.category, ', severity ', CAST(p.severity AS STRING),
    ' (1 critical, 4 minor), ', CAST(p.age AS STRING), ' ', p.sex, '. Crew findings: ', p.notes, CHR(10),
    'Scene: ', p.scene, CHR(10),
    'Road ETA by ambulance from the scene, nearest first: ', p.hospital_etas, CHR(10),
    'hospital_query=SELECT hospital_id, name, beds_free, occupancy_pct, trauma_center, stroke_unit, cath_labs_free, ',
    'diverting_minor, updated_at FROM `hospital_state` WHERE run_id = ''', p.run_id, ''' AND hospital_id IN (''',
    REPLACE(p.nearest_hospitals, ',', ''', '''), ''') ORDER BY updated_at DESC LIMIT 150'
  ),
  p.patient_id
)) AS r(agent_status, response);
