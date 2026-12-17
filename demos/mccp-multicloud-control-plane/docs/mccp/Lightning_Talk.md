# AI Kill Switch lightning talk

Run everything below from `demos/mccp-multicloud-control-plane`.
The terminal drives ALLOW -> ACTIVATE -> BLOCK -> PROVE -> RESET.
Local results are SIMULATED. The approved December 16 Azure capture completed
all five stages in 54.266 seconds, with a final verified 200 and empty kill list.
This is not full talk-track acceptance: direct operator Entra access succeeded,
and the correlated blocked log reported BackendTime=105 rather than zero.
See the local-only `Lightning_Portal_Tour.md` for portal readiness and remaining checks.

## Preparation and deployment

Use Python 3.12. Run `uv run pytest -q` and
`uv run python -m mccp policy-map` before presenting.
The parent repository uses `uv sync --frozen --all-extras --dev --python 3.12`
and `make validate`; the demo has its own environment.

For both local and Azure lightning stages, populate `MCCP_LIGHTNING_AGENT`,
`MCCP_LIGHTNING_USER`, `MCCP_LIGHTNING_REQUESTER` and `MCCP_LIGHTNING_PROMPT`
in the demo's ignored `.env` or process environment. The template leaves these
blank; there are no hardcoded runtime defaults. To replay the transcripts below,
use their synthetic agent, caller, requester and prompt values. `--agent` overrides
the configured target. Missing settings refuse before any gateway call or change.
The standalone local `portal` command needs no identity or prompt configuration.
Tests provide isolated synthetic settings and do not read your private `.env`.

For Azure, obtain separate approval for provisioning, diagnostics changes,
and bounded gateway calls. Do not deploy merely because this document exists.
Use the isolated `rg-contoso-mccp`, eastus2, never `--attach-rg` to an unrelated group.
Keep `deployAutomaticKill=false`. APIM BasicV2 remains billable; the budget
is an email alert, not a spending cap.

See the local-only `Azure_Live_Demo.md` for private parameters, costs,
deployment, permissions, recovery and teardown. **The existing deploy helper's
`--what-if-only` path registers providers and can create the group. It is not
a read-only preview.** Before approval, use a direct
`az deployment group what-if` with the reviewed template and private parameters
for an already existing group. Show its resource-level output and obtain approval
before applying changes. Review more than tag/diagnostic changes: this update also
adds response headers, and a full redeployment can reset named values/subscriptions.
Never redeploy during an active kill drill.

The template now explicitly selects GatewayLogs -> dedicated workspace ->
`ApiManagementGatewayLogs`, with API-level Azure Monitor sampling at 100%.
Application Insights diagnostics alone do not configure this sampling.
The cause of the historical zero-row query is **not proven**. Validate the
deployed category, destination, API diagnostics, ingestion and schema after approval.
No prompt bodies, credentials or subscription keys are intentionally logged.

For the December 16 update, the full-template preview showed unrelated drift
and was not applied. The approved subset changed only the API policy, API Azure
Monitor diagnostic and APIM tag. Existing Dedicated/allLogs workspace routing,
model, RBAC, subscriptions, budget and APIM service settings were retained.
The ARM tags extension failed on BasicV2 after the policy/diagnostic succeeded;
the same approved tag was applied using APIM PATCH API version 2024-05-01.
Do not treat the failed group deployment record as a wholly successful deployment:
the three final resource states were individually read back and verified.

## LOCAL · Simulated

Start a fresh rehearsal without deleting previous evidence:

```bash
export MCCP_ARTIFACTS_DIR="$(mktemp -d /tmp/mccp-lt.XXXXXX)"
```

### ALLOW

```bash
uv run python -m mccp lightning allow --mode local
```

```text
[ALLOW]  agent=contoso-claims-triage  user=maria.gomez@contoso-health.example
HTTP 200 allowed · decision=allowed · enforced_at=- · backend_called=true
tokens_consumed=<n> · backend_calls=1 · [SIMULATED]
```

### ACTIVATE

```bash
uv run python -m mccp lightning kill --mode local --authorize
```

```text
[ACTIVATE] gateway kill list · scope=agent · target=contoso-claims-triage
SIMULATED apim-named-value  killed-agents: none → contoso-claims-triage
requested_by=ciso-office@contoso-health.example · receipt=artifacts/mccp/receipts/<n>-kill-apim-named-value-contoso-claims-triage.json
```

### BLOCK

```bash
uv run python -m mccp lightning block --mode local
```

```text
[BLOCK]  agent=contoso-claims-triage  (same request as ALLOW)
HTTP 423 agent_killed · decision=agent_killed · enforced_at=gateway-inbound/step-5
backend_called=false · tokens_consumed=0 · backend_calls=1 (unchanged) · [SIMULATED]
```

### PROVE

```bash
uv run python -m mccp lightning prove --mode local
```

```text
EVIDENCE  request #2 · agent=contoso-claims-triage · status=423
decision=agent_killed · rule=killed-agents (policy step 5) · named value read-back=contoso-claims-triage
backend_calls: before=1 after=1 (Δ0) · receipt verified · [SIMULATED]
```

### RESET

```bash
uv run python -m mccp lightning reset --mode local --authorize
```

```text
[RESET]  SIMULATED apim-named-value  killed-agents: contoso-claims-triage → none
verify: HTTP 200 allowed · [SIMULATED]
```

Numbers/receipt filenames vary. With an isolated artifacts directory, receipts show
the actual directory, not the illustrative default path above.
One receipt is written per mutation, with previous/new values, requester and ARM
status (null for local). No external adapter runs.
Each ALLOW/BLOCK uses the same agent, user, prompt `Reply with DEMO_OK only.`
and maximum of 64 completion tokens. Local token counts are synthetic estimates.

For the complete paused rehearsal:

```bash
make lightning-local
uv run python -m mccp lightning portal --mode local
```

For timing without pauses, run
`uv run python -m mccp lightning run --mode local`.
The command reports `elapsed_seconds`; acceptance requires less than 150 seconds.
The local sequence authorizes its simulated adapter; standalone kill/reset require
`--authorize`.

## LIVE · Azure

Private ignored environment: `APIM_GATEWAY_URL`, `APIM_RESOURCE_ID`,
`APIM_SUBSCRIPTION_KEY`, `APIM_API_PATH=ai`, `MCCP_IDENTITY_PROVIDER=entra`,
`FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_MODEL_DEPLOYMENT=policy-model`,
`FOUNDRY_OPENAI_API_VERSION=2025-04-01-preview`,
`MCCP_REASONING_EFFORT=minimal`, `LOG_ANALYTICS_WORKSPACE_ID`.
Optional `FOUNDRY_ACCOUNT_RESOURCE_ID` explicitly identifies the Foundry account.
Use owner-only `.env` files; do not display them or keys on stage.

After approved environment setup (`uv sync --extra azure`, `az login`):

```bash
uv run python -m mccp lightning preflight --mode azure
```

Preflight checks the account, group, tagged gateway, Foundry account, kill-list/global
state and one allowed call. It does not change resource settings.
Key authentication disabled is **not** proof that no Entra identity can bypass APIM:
the December 2 operator and project identity were separately granted Foundry User.
VALIDATE runtime identity permissions and direct endpoints before claiming AC1.
Do not silently remove these roles; any change needs separate approval.

### ALLOW

```bash
uv run python -m mccp lightning allow --mode azure
```

```text
[ALLOW]  agent=contoso-claims-triage  gateway=<apim>.azure-api.net
HTTP 200 allowed · decision=allowed · backend_called=true · model=gpt-5-mini-2025-08-07
content="DEMO_OK" · tokens_consumed=<n> · request_id=<id> · [LIVE]
```

### ACTIVATE

```bash
uv run python -m mccp lightning kill --mode azure --authorize --confirm-rg rg-contoso-mccp
```

```text
[ACTIVATE] gateway kill list · scope=agent · target=contoso-claims-triage · rg=rg-contoso-mccp
APPLIED   apim-named-value  killed-agents: none → contoso-claims-triage  (ARM PUT 200/202)
read-back: killed-agents=contoso-claims-triage · receipt=artifacts/mccp/receipts/<n>-kill-….json
```

The actual ARM status (200, 201 or 202) and real receipt path are printed.
Guards require `--authorize`, exact `--confirm-rg` matching the APIM resource ID,
approved group `rg-contoso-mccp` (or `MCCP_LIGHTNING_RG`), the actual APIM tag
`mccp-demo=lightning`, and only `killed-agents` for the selected fixture agent.
Refusals exit 2 before PUT. No production authorization is implied by these lab guards.
An already killed agent is refused rather than taking ownership of somebody else's kill.
Lightning also reads the named value's ETag and sends `If-Match` on PUT:
a concurrent edit fails rather than overwriting another operator's list change.
The existing general commands retain their previous behavior.

### BLOCK

```bash
uv run python -m mccp lightning block --mode azure
```

```text
[BLOCK]  agent=contoso-claims-triage  (same request as ALLOW)
HTTP 423 agent_killed · x-mccp-decision=agent_killed · x-mccp-enforced-at=gateway-inbound
backend_called=false · tokens_consumed=0 · request_id=<id> · [LIVE]
```

Missing/inconsistent response evidence is not treated as proof of no backend call.
A 429 budget block is not retried.
Live BLOCK waits for verified propagation using at most five requests, five
seconds apart; only a verified allowed response is treated as propagation delay.
The successful request, not an earlier probe, is retained as BLOCK evidence.

### PROVE

```bash
uv run python -m mccp lightning prove --mode azure
```

```text
EVIDENCE  request_id=<id> · status=423 · x-mccp-decision=agent_killed
named value read-back (ARM listValue): killed-agents=contoso-claims-triage
gateway log: ResponseCode=423 BackendResponseCode=(none) BackendTime=0  ·  or 'pending ingestion' · [LIVE]
```

The actual log line is either the correlated row, or
`gateway log: pending ingestion (response headers and receipt are the proof)`.
Query/configuration errors are explicitly reported as unavailable/VALIDATE, never
as successful log validation. PROVE queries once; it does not wait for ingestion.
When the kill was made outside the CLI, no receipt is fabricated.
Azure CLI may encode null columns as the string `None`. Missing backend timing
is explicitly unavailable, not silently converted to zero. A nonzero timing or
actual backend response code fails validation. The December 16 captured request
later ingested with ResponseCode=423, BackendResponseCode=null and BackendTime=105;
therefore its literal zero-backend-timing acceptance remains failed. The saved
capture correctly says pending ingestion as observed at capture time; do not
replace it with a fabricated successful log line.

### RESET

```bash
uv run python -m mccp lightning reset --mode azure --authorize --confirm-rg rg-contoso-mccp
```

```text
[RESET]  APPLIED apim-named-value  killed-agents: contoso-claims-triage → none
verify: HTTP 200 allowed · [LIVE]
```

Reset removes only this agent and preserves any other killed agents. The empty-list
sentinel is the literal `none`. Live reset uses at most five verification requests,
five seconds apart, and requires a verified 200 within 60 seconds including the
mutation. Only a verified agent-killed 423 is retried during reset propagation.
Probe counts and elapsed time are saved in `verify-verification.json`.
Run/measure attempt reset on failure or Ctrl+C after activation; process termination,
lost connectivity or failed permissions can still prevent recovery. A reset
failure is explicitly reported: use the guarded reset or approved portal fallback.
After a Foundry budget block, recovery clears the named value without another
model call; verification remains unperformed.

## Timing, fallback and reuse

Only after explicit approval:

```bash
uv run python -m mccp lightning measure --mode azure --authorize --confirm-rg rg-contoso-mccp
make lightning-azure
make lightning-reset MODE=azure
```

Measure performs at most six kill probes, five seconds apart, plus up to five reset
verification requests (at most eleven gateway requests). `propagation.json` records
`propagation_seconds` and polls.
It fails if no verified 423 arrives within the bound. Never quote an unmeasured value.
Preflight uses one gateway request; a complete live run/capture uses at most eleven:
one ALLOW, five BLOCK probes and five reset probes. Some probes can reach the
model while configuration propagates; include them in the approved usage bound.
Without propagation delay, the sequence still uses three requests.
Measure must meet 25 seconds, reset 60 seconds, and a no-pause run 150 seconds.
Control-plane read-back is not proof of data-plane propagation.

Local-only capture (safe before approval):

```bash
uv run python -m mccp lightning capture --mode local
```

Both modes (Azure half requires approval and all guards):

```bash
make lightning-capture
```

Files: `artifacts/mccp/lightning/<mode>/{01-allow,02-kill,03-block,04-prove,05-reset}.txt`
and `.json`, plus `fallback.md`. Plain text contains no ANSI escapes.
Captures are historical fallback evidence, not proof of a currently working service.
Use a fresh artifacts directory to retain earlier captures. Azure captures remain
VALIDATE until an actual authorized run.

JSON emits the fixed stage schema; run/capture emit an array of stage objects.
`--step` prompts are for text rehearsals, not JSON automation.

## Live VALIDATE checklist

Use the local-only `Lightning_Portal_Tour.md` for the verbatim portal tour and fallback.
`uv run python -m mccp lightning portal --mode azure` prints six links derived
from the configured resource IDs and the signed-in tenant; it never opens them.
Current portal menu routes are `apim-policy-properties`, `apim-apis`, Foundry
`overview`, `apim-backend`, `apim-subscriptions` and `eventlogs`.
They are portal routes, not ARM child-resource names. See the portal tour for the
current authenticated checks and remaining manual steps.
Preflight reports `portal-read: ok|missing` and
`portal-edit: ok|missing (fallback unavailable)`; missing edit is a warning.
Owner, Contributor or API Management Service Contributor must be active at the
APIM or inherited scope; group-based/custom roles may need a separate check.

For the portal fallback rehearsal: ALLOW, manually activate the agent kill,
BLOCK, **PROVE while still blocked**, then reset and verify ALLOW.
PROVE prints `receipt: none (applied outside the CLI, e.g. Azure portal)` when no
newer CLI receipt exists. Do not reset and start a new ALLOW before capturing
the preceding blocked evidence.

- AC1: current resources, key-auth disabled, runtime Entra grants and direct endpoint
  bypass test. Portal-authoring access is not exclusive gateway access.
- AC2: live ALLOW/BLOCK identical agent, user context, prompt and token bound.
- AC3: actual ARM acceptance -> verified 423 propagation <=25 seconds.
- AC4: new policy deployed, all four rejection headers, 423 before backend,
  zero token usage, correlated resource-specific log with no backend response.
- AC5: read-back, receipt/external-portal path, terminal evidence and portal witness.
- AC6: reset <60 seconds; sentinel `none`, verification 200, other agents preserved.
- AC7: full no-pause Azure sequence <150 seconds; recovery behavior under failure.
- AC8: actual Azure fallback files, no simulated output relabeled LIVE.
- Diagnostics: deployed category/destination/API sampling, zero-row investigation,
  actual KQL column names and CorrelationId mapping, ingestion and query permissions.
- Portal: open each of the six generated blade links once, verify read/edit
  permissions, rehearse manual activation/read-back/BLOCK/PROVE/RESET.

### Current checklist disposition (December 16)

- AC1 is not satisfied for the operator: direct Entra invocation returned 200.
  The project identity bypass test and any separately approved permission design
  remain live work. Do not remove portal-authoring roles merely to make a claim.
- AC2 passed identical fixture agent, prompt and token bound in the capture.
  The Azure caller is the signed-in operator's Entra subject, not a proven OBO
  token for the synthetic Maria user. Actual runtime identity/OBO remains VALIDATE.
- AC3 passed at 12.119 seconds.
- AC4 response-header rejection evidence passed, but the exact correlated log
  failed BackendTime=0 (actual 105). Resolve the telemetry discrepancy; do not
  coerce it to zero. Missing timing remains unavailable, not proof.
- AC5 CLI read-back/receipts passed; manual portal kill/prove/reset and on-stage
  witness remain VALIDATE.
- AC6 passed at 20.506 seconds, final none and verification 200. Preservation of
  unrelated agents is covered offline; no unrelated live kill entries were added.
- AC7 capture's same five-stage sequence passed at 54.266 seconds. Actual live
  interruption/transport-failure recovery remains VALIDATE; offline tests are not
  that live proof.
- AC8 passed: actual five-stage Azure capture retained, including the honest
  pending-ingestion observation. Do not replace it with a fabricated zero-time log.
- Diagnostics routing, sampling, ingestion, required columns and request
  correlation were observed live. Historical zero-row root cause remains unknown.
- All six parent portal blades rendered using the corrected generated routes.
  Remaining inner-blade/manual checks are listed in the portal tour, including
  Foundry JSON View's observed React-frame loading failure and the exact Activity
  log named-value-write detail.

### Existing integration VALIDATE markers (outside the lightning lab)

These remain unverified; none are required to run the offline lightning story.
Do not enable additional services or mutations just to clear these markers.

- APIM: exact TPM counting window and quota threshold/status behavior; multiple
  `llm-token-limit` instances including inside `choose`; suspended-subscription
  status/body; JWT `sub` for human delegation versus client credentials/OBO.
- Monitoring: App Insights custom metrics with dimensions and dimension limits;
  original killed-call KQL columns; optional LLM message diagnostic support and
  privacy approval before enabling body logging; OTel semantic-convention version,
  user-ID hashing/drop policy, Collector export, Datadog histogram metric names
  and webhook alert-scope format.
- Okta: authorization-server token lifetime, delegated human claims and dedicated
  AI-agent identity feature availability. No lifecycle calls were made.
- ServiceNow: AI Control Tower table/API, `u_*` registry/incident columns,
  incident `u_agent_id`, integration-user `caller_id`, and manual deactivate path.
- Platform controls: actual Entra Agent ID availability/disable path, Foundry
  stop/block and cost-control blades, Copilot Studio quarantine/unpublish paths.
- Discovery: installed Foundry SDK `agents.list` versus `list_agents` behavior;
  Bedrock AgentCore control-plane service, `list_agent_runtimes` and response keys.
- Legacy automation: Logic App expressions, alert evaluation and Datadog payload
  shape remain untested. `deployAutomaticKill=false`; do not enable this writer.

## Teardown

Reset is not teardown. Billing continues. With separate destructive-action approval,
review the complete inventory of `rg-contoso-mccp`, then delete only that isolated
group and verify it no longer exists, as detailed in
local-only `Azure_Live_Demo.md`. Never auto-delete from the CLI rehearsal.
