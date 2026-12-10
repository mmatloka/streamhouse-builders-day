# Golden Hour

Live ambulance-to-ER routing for Warsaw during a mass-casualty surge, built on a Confluent Cloud **Streamhouse**
with **Streaming Agents** that read live state through the **Real-Time Context Engine** (MCP over Lightning Tables).

*Streamhouse Builders Day hackathon entry. Real Warsaw hospital names, locations and roads; ER capacity, patients,
calls and incidents are synthetic, and every page says so.*

## What it does

In a pile-up the nearest trauma center fills within minutes, while a hospital six minutes further away has free beds
and an idle cath lab. Dispatch can't see live capacity, and hospitals learn what is coming when the doors open.

1. **Spots the surge before dispatch does.** `ML_DETECT_ANOMALIES` learns the city's normal 112 call rate per
   30 seconds. A burst of calls from one crash is flagged as a surge while crews are still being sent.
2. **Routes every patient with an agent that checks capacity itself.** When a crew loads a patient, the
   `triage_routing_agent` (Claude hosted in Confluent, `AI_RUN_AGENT`) picks the ER. It is not handed the capacity:
   it queries `hospital_state` through its MCP tool, weighs capability (cath lab for STEMI, stroke unit, trauma
   center), free beds, diversion and road ETA, and explains its choice.
3. **Each decision changes what the next agent sees.** A routing decision takes a bed (and a cath lab for STEMI) in
   `hospital_state`, so the next ambulance's agent sees one bed fewer. Patients spread across the city with no
   central planner.
4. **A second agent adds capacity.** When an ER first crosses 85 % or 100 % (a `TO_CHANGELOG` trigger, once per
   level, not on every bed change), the `hospital_surge_agent` looks up who is already on the way and the rest of
   the network, then opens overflow beds, calls in the on-call team, or diverts minor cases. Those actions go back
   into `hospital_state`, and the routing agent reads them on its next decision.
5. **Tells everyone.**
   - The **dispatch board** shows the live map (click any hospital, ambulance or car), the ER beds and every agent
     decision as a comparison: the ER chosen against the nearest one it skipped, the detour in minutes and the
     deciding factor the agent names ("0 cath labs free"). *Agent's reasoning* opens the agent's run as a timeline:
     crew loaded, the exact Lightning query its MCP tool ran, the decision and how long it took.
   - The **ER view** (`/hospital/MSW`) turns the routing agent's pre-arrival alerts into tasks, grouped by the team
     that has to be ready (cath lab, trauma bay, CT, resus, blood bank…), each with the live ETA from the ambulance's
     GPS. Teams tick what is ready; a team turns red while a patient 5 minutes out is not ready yet.
   - The **family page** (`/family/P-1006`) is a thread of plain-language updates: crew with the patient, which
     hospital and, when the agent skipped the nearest one, why, then a live ETA and arrival.
6. **Clears the road ahead.** Connected cars (a navigation app's users) share their GPS. A Flink interval join of
   car and ambulance positions alerts every driver whose road an ambulance is coming up behind, within 600 m and
   driving their way. The driver's navigation (`/driver/D1105H2`) stays on the map; a banner slides in: *keep right,
   leave the corridor open (korytarz życia)*, then *move right now* under 150 m, and *ambulance passed* once it has.
   Oncoming and crossing traffic get nothing.
7. **Closed loop.** The generator does not script destinations: it reads `routing_decisions` and drives each
   ambulance along the real road route to the ER the agent chose.

## A tour

All screenshots are from live runs on Confluent Cloud. The agents' text is their real output, not written for the page.

### 1. A call surge, before dispatch connects the dots

Minute 3: a dozen 112 calls about the same crash on the S2. `ML_DETECT_ANOMALIES` has learned the city's normal call rate per 30 seconds; the burst goes over its expected maximum and the header turns red (*12 calls in 30 s, normal is up to 10*). Ambulances from four bases head for the pile-up, and cars ahead of them are already asked to make way.

<table>
  <tr><th>Desktop</th><th>Mobile</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/call-surge-desktop.png" alt="Dispatch board with the call surge alert" width="620"></td>
    <td valign="top"><img src="docs/images/call-surge-mobile.png" alt="Dispatch board on a phone with the call surge alert" width="240"></td>
  </tr>
</table>

### 2. The dispatch board and the routing agent's decisions

Every decision compares the ER chosen with the nearest one the agent skipped: the detour in minutes and the deciding factor it names (*POL diverting minor cases*). *Agent's reasoning* opens its run as a timeline: crew loaded, the exact Lightning query its MCP tool ran, the decision, 17 s in total. Surge plans from the second agent appear in the same feed. Each ER is a row of beds: taken, free, and hatched overflow beds the surge agent opened.

<table>
  <tr><th>Desktop</th><th>Mobile</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/board-desktop.png" alt="Dispatch board with an expanded agent decision" width="620"></td>
    <td valign="top"><img src="docs/images/decision-mobile.png" alt="An agent decision with its timeline on a phone" width="240"></td>
  </tr>
</table>

### 3. Click anything on the map

Hospitals show capacity, diversion and the ambulances on their way; ambulances show the patient, the destination, the
live ETA and the agent's reason; cars show the alert their driver got.

<table>
  <tr><th>Ambulance</th><th>Car asked to make way</th><th>Hospital (mobile)</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/popup-ambulance-desktop.png" alt="Ambulance popup" width="400"></td>
    <td valign="top"><img src="docs/images/popup-car-desktop.png" alt="Car popup with a make-way alert" width="400"></td>
    <td valign="top"><img src="docs/images/popup-hospital-mobile.png" alt="Hospital popup on a phone" width="200"></td>
  </tr>
</table>

<details><summary>Hospital popup on desktop, and the full board on a phone</summary>

<img src="docs/images/popup-hospital-desktop.png" alt="Hospital popup on desktop" width="620"> <img src="docs/images/board-mobile.png" alt="Dispatch board on a phone" width="240">

</details>

### 4. The ER: get ready, by team

`/hospital/POL`: the routing agent's pre-arrival alerts turned into tasks for the teams that have to be ready (CT, trauma bay, blood bank, ortho, cath lab…), each with the live ETA from the ambulance's GPS. Teams tick what is ready; a team turns red while a patient 5 minutes out is not. Beside it: the full alerts and the surge agent's plan.

<table>
  <tr><th>Desktop</th><th>Mobile</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/er-desktop.png" alt="ER view grouped by team" width="620"></td>
    <td valign="top"><img src="docs/images/er-mobile.png" alt="ER view on a phone" width="240"></td>
  </tr>
</table>

### 5. The family: plain-language updates

`/family/P-1006`: a thread of messages from real events: the crew with the patient, the hospital chosen, the routing agent's own message to the family (it explains why when it skipped the nearest ER), then a live ETA and arrival.

<table>
  <tr><th>Desktop</th><th>Mobile</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/family-desktop.png" alt="Family updates on desktop" width="620"></td>
    <td valign="top"><img src="docs/images/family-mobile.png" alt="Family updates on a phone" width="240"></td>
  </tr>
</table>

### 6. Drivers: make way

`/driver/D1008S1`: a connected car's navigation stays on the map. Flink joins car and ambulance GPS streams; when an ambulance on a call is up to 600 m behind and driving the same way, a banner slides in: *keep right, leave the corridor open (korytarz życia)*, then *move right now* under 150 m, and *ambulance passed* once it has.

<table>
  <tr><th>Desktop</th><th>Mobile</th></tr>
  <tr>
    <td valign="top"><img src="docs/images/driver-desktop.png" alt="Driver navigation with a make-way alert" width="620"></td>
    <td valign="top"><img src="docs/images/driver-mobile.png" alt="Driver navigation on a phone" width="240"></td>
  </tr>
</table>

## The run (about 25 minutes, real time)

| Minute | What happens |
|---|---|
| −8…0 | Call history, so the anomaly model is trained on the very first run (later runs share the model) |
| 0–2 | Everyday calls: a fall in Ochota, a STEMI in Kabaty (takes Południowy's cath lab), a stroke in Wola, a cyclist on pl. Wilsona |
| 3 | **Pile-up on the S2 at the Puławska junction**: a burst of 112 calls, 12 patients, ambulances from four bases |
| 9–19 | Pile-up patients loaded one by one; Południowy fills, the surge agent opens overflow, the routing agent spreads the rest |
| 9 | STEMI in Natolin, 4 min from Południowy, whose cath lab is busy |
| 11, 13 | Stroke in Bemowo, minor injury in Służew while the south is overloaded |

Demo patients for the family page: `P-1006` (STEMI, the cath lab decision), `P-1105` (pile-up, critical),
`P-1002`, `P-1003`, `P-1004`, `P-1007`, `P-1008`.

## Architecture

```
generator (Python, Avro)                    Flink SQL (Confluent Cloud)
 ├─ emergency_calls   ────────────────► call_surge             TUMBLE 30 s + ML_DETECT_ANOMALIES → is_surge
 ├─ hospitals, hospital_census ─┐
 │                              ├────► hospital_state          materialized: beds, cath labs, overflow, diversion
 │      routing_decisions ──────┤          │   ▲
 │      surge_decisions ────────┘          │   └── each decision takes or adds beds
 │                                         ▼
 │                                  hospital_level_changes   TO_CHANGELOG (upsert → append)
 │                                  surge_triggers           first crossing of 85 % / 100 % per ER (TO_CHANGELOG)
 │                                         │
 │                                  surge_decisions          AI_RUN_AGENT(hospital_surge_agent) + MCP tool
 ├─ patients_loaded ─────────────► routing_decisions        AI_RUN_AGENT(triage_routing_agent) + MCP tool
 │        ▲                                │                 (queries hospital_state live via RTCE)
 │        └── generator drives the ambulance to the chosen ER (closed loop)
 ├─ ambulance_positions (5 s) ───► ambulance_eta            TUMBLE 20 s: km left / speed → live ETA
 │                    └──────┐
 └─ driver_positions (5 s) ──┴───► driver_alerts            interval join: ambulance ≤ 600 m behind, same way
                                          │
                 Lightning Tables (hospital_state, routing_decisions, surge_decisions, call_surge,
                                   ambulance_positions, ambulance_eta, patients_loaded,
                                   driver_positions, driver_alerts)
                   ├─ RTCE MCP → the agents' tool (er_live_context), Claude Code, any assistant
                   └─ dispatch board, ER arrivals, family page, driver's phone (FastAPI, Lightning Query API)
```

| File | What |
|---|---|
| `generator/city.py` | 9 Warsaw ERs (OpenStreetMap names and locations, simulated capacity), ambulance bases, scenes |
| `generator/routes.json` | 171 real road routes from OSRM, fetched once by `tools/fetch_routes.py` |
| `generator/scenario.py` | The seeded run: calls, census, 20 patients, ambulances and connected cars moving along the routes |
| `generator/produce.py` | Publishes the run, listens to `routing_decisions`, drives ambulances there; dispatcher fallback after 2.5 min |
| `sql/00-model-and-tool.sql` | `er_agent_model` (Claude hosted in Confluent) and the `er_live_context` MCP tool |
| `sql/01-source-tables.sql` | `hospitals`, `emergency_calls`, `patients_loaded`, `ambulance_positions`, `hospital_census` |
| `sql/02-decision-tables.sql` | `routing_decisions`, `surge_decisions` (declared first: `hospital_state` counts them) |
| `sql/03-call-surge.sql` | Call volume and `ML_DETECT_ANOMALIES` |
| `sql/04-hospital-state.sql` | Materialized live ER capacity |
| `sql/05-surge-triggers.sql` | Two `TO_CHANGELOG` steps: first crossing of 85 % / 100 % per ER |
| `sql/06-routing-agent.sql` | `triage_routing_agent` and its `AI_RUN_AGENT` INSERT |
| `sql/07-surge-agent.sql` | `hospital_surge_agent` and its `AI_RUN_AGENT` INSERT |
| `sql/08-ambulance-eta.sql` | Live ETA per ambulance |
| `sql/09-driver-alerts.sql` | `driver_positions` and the make-way interval join `driver_alerts` |
| `app/` | Dispatch board (`/`), ER view (`/hospital/MSW`), family updates (`/family/P-1006`), driver navigation (`/driver/D1105H2`) |
| `terraform/` | Golden Hour's own environment, cluster, Schema Registry, Flink pool, service accounts and keys |
| `tools/` | `deploy`/`destroy`, Flink SQL runner, Lightning enabler, MCP registration, route fetcher, card loader |

## Setup

Everything is created by this repo: its own Confluent Cloud environment, the pipeline, the model, both agents and
their MCP connection. Nothing from Confluent's quickstart labs is needed or created.

### Prerequisites

- A [Confluent Cloud](https://confluent.cloud) account with a payment method, where you are OrganizationAdmin.
- [`uv`](https://docs.astral.sh/uv/), [`terraform`](https://developer.hashicorp.com/terraform/install) and the
  [Confluent CLI](https://docs.confluent.io/confluent-cli/current/install.html).

### 1. Deploy (~15 minutes, safe to rerun)

```bash
git clone https://github.com/mmatloka/streamhouse-builders-day.git
cd streamhouse-builders-day
uv sync
confluent login --save
uv run python -m tools.deploy
```

`tools/deploy.py` does, in order:

1. creates a Cloud API key for Terraform, owned by you, saved in `.deploy.env` (gitignored);
2. applies `terraform/`: environment (Stream Governance Advanced), Standard Kafka cluster in AWS us-east-1,
   Schema Registry, Flink compute pool, an `app-manager` service account with Kafka, Schema Registry and Flink keys,
   and a read-only `rtce-reader` service account with the Global key for Lightning and MCP;
3. writes `card.env` (gitignored) from the Terraform outputs;
4. creates the Flink connection `rtce-connection` to the Real-Time Context Engine MCP server, which the agents'
   tool uses;
5. submits `sql/00` … `sql/09`: model, tool, tables, pipeline, both agents, driver alerts;
6. enables Lightning Tables on the topics the agents and the app read.

### 2. Run it

```bash
uv run python -m app.main                          # http://localhost:8003
uv run python -m generator.produce                 # one ~25-minute run; --loop for back-to-back runs
```

The first routing decision arrives about 4.5 minutes in, the pile-up at minute 3, the first surge decision at
about minute 11.

### Ask Claude Code over MCP

```bash
uv run python -m tools.register_mcp
```

Then ask: *"Which Warsaw ER can take a stroke patient in the next 15 minutes, and which ones are diverting?"*

### Change an agent or a statement

```bash
uv run python -m tools.run_sql --replace sql/08-ambulance-eta.sql       # stop and re-create a file's statements
uv run python -m tools.run_sql --replace --only 2 sql/07-surge-agent.sql # just one statement
```

An agent is created with `IF NOT EXISTS`: stop its INSERT, `DROP AGENT`, then re-run both statements of its file.

### Tear down

```bash
uv run python -m tools.destroy                     # deletes the environment, the Cloud API key, card.env
```

The Flink statements run until you tear down, and Confluent Cloud bills for them.

## Notes from building it

- `AI_RUN_AGENT` needs append-only input. The surge trigger therefore follows the workshop pattern: `TO_CHANGELOG`
  turns the upsert `hospital_state` into an append stream, then a grouped first-crossing table and a second
  `TO_CHANGELOG` forward only each ER's first crossing per level. One `TO_CHANGELOG` per statement, hence two tables.
- Lightning keeps every version of an upsert row and returns at most 200 rows without `GROUP BY`: every read is
  newest first by `updated_at` for the current `run_id`, keeping each key's first row. The agents are told the same.
- Re-submitting `CREATE OR ALTER MATERIALIZED TABLE` for an existing table fails ("Changing distribution …"):
  `tools.run_sql --only N` re-submits just the statements that changed.
- `CONDITION` and `AT` are reserved words in Flink SQL; a raw-format key column must be called `key`.
- Physical columns can't be added with `ALTER TABLE`; a table's columns follow its Schema Registry subject, so a new
  optional field is added by registering a new, backward-compatible schema version.
- One `emergency_calls` topic has one watermark: a run started right after another loses its backdated call history as
  late data. The anomaly model therefore runs over the whole call stream rather than per run, so it is trained before
  any run starts.
- Flink commits agent output with each checkpoint. Readers that need it at once (the generator, downstream Flink
  tables) read uncommitted; Lightning sees it after the commit.

Road routes © OpenStreetMap contributors (ODbL), via OSRM. Map tiles © OpenStreetMap contributors.
