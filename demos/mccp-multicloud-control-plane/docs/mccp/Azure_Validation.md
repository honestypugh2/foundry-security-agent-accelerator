# Azure validation and the five-stage gateway demo

## Supported single-operator demo

You can present and validate this demo without a second reviewer:

1. Rehearse **ALLOW -> KILL -> BLOCK -> PROVE -> RESET** locally.
2. Separately validate the deployed Azure resources and one synthetic ALLOW call.
3. Optionally run the same five stages against your isolated demo APIM, with
   explicit demo-operator authorization and guarded reset.
4. Keep evidence sets separate. Local enforcement is **SIMULATED**;
   live ALLOW alone proves connectivity and the observed response, not live stopping.

The five-stage presentation, command names and local output remain unchanged.
There is no fabricated second approver or automatic permission change.
The read-only/smoke path does not require deployment, identity changes or kill-list
changes. The optional live rehearsal adds/removes only the selected synthetic agent.
It does not waive repository pull-request approval requirements.

| Validation | Supported evidence | Not established |
|---|---|---|
| Local five stages | Simulated 200 -> stop -> 423 -> evidence -> reset/200; unchanged backend counter on BLOCK | Azure propagation, real backend isolation or enterprise approval |
| Azure preflight | Configured APIM read/tag checks, Foundry key-auth setting, baseline stop values and one allowed gateway request | Exhaustive RBAC/network isolation or direct-endpoint bypass prevention |
| Azure ALLOW | HTTP 200, gateway decision, backend-call indication, token usage when returned and correlation ID | Live KILL/BLOCK/RESET, propagation latency or end-to-end telemetry ingestion |
| Optional Azure five stages | Completed ARM writes, owned-version read-back, allowed/blocked gateway responses, receipt and verified reset | Independent approval, production readiness, or independent backend/log proof when telemetry is unavailable |
| CI/tests | Offline regression, source/configuration and build checks | Any live Azure behavior |

Both local and live five-stage commands remain available. Local `measure` refuses:
simulation cannot measure Azure propagation.

### What operator authorization means

`--authorize` and exact `--confirm-rg` express the current demo operator's intent.
The APIM tag and synthetic-agent restriction narrow the demo scope. The requester
is an operator-supplied label, not a verified identity. These controls are **not**
independent approval, separation of duties or an expiring business authorization.
One operator can present this demo honestly with those limitations.
The root accelerator's policy/approval business-action boundary is unchanged.
Do not use the demo's operator flags to authorize consequential business actions.

## Prerequisites and configuration

Use Python 3.12. From `demos/mccp-multicloud-control-plane`, restore the
locked demo environment:

```bash
uv sync --frozen --all-extras --dev
```

Copy `.env.example` to `.env` only if you do not already have private settings.
Do not overwrite an existing `.env`. Configure these rehearsal values there,
using synthetic inventory data:

```dotenv
MCCP_LIGHTNING_AGENT=contoso-claims-triage
MCCP_LIGHTNING_USER=maria.gomez@contoso-health.example
MCCP_LIGHTNING_REQUESTER=ciso-office@contoso-health.example
MCCP_LIGHTNING_PROMPT="Reply with DEMO_OK only."
MCCP_LIGHTNING_MAX_TOKENS=64
```

For Azure, additionally configure the existing deployment's `APIM_RESOURCE_ID`,
`APIM_GATEWAY_URL`, `FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_MODEL_DEPLOYMENT`,
`MCCP_IDENTITY_PROVIDER` and authentication settings from `.env.example`.
Use an existing permitted identity; do not grant roles to make a check pass.
Use `FOUNDRY_ACCOUNT_RESOURCE_ID` when the Foundry account cannot be derived
from its project endpoint or is in a different resource group.
Never paste subscription keys, tokens, private settings or raw credentials into
issues, screenshots or pull requests.

`MCCP_LIGHTNING_RG` must match the intended existing APIM resource group.
Preflight requires the existing APIM tag `mccp-demo=lightning`; a missing tag is
a failed prerequisite, not authorization to add it. It also requires Foundry
`disableLocalAuth=true`, `killed-agents=none` and `killswitch-global=false`.
Do not clear an existing stop to pass validation.

Set `MCCP_ARTIFACTS_DIR` in the ignored `.env` to a new, git-ignored run directory.
Use different directories for local and Azure evidence. Do not reuse evidence
after changing the target, gateway route, deployment, identity provider, prompt,
user or request limits. Restart ALLOW or use a fresh directory.

## 1. Present the same five stages locally

Run from the demo folder:

```bash
uv run --frozen python -m mccp lightning run --mode local --step --color
```

The existing `make lightning-local` shortcut uses a fresh temporary artifacts
directory and the same interactive presentation.

Expected stages:

1. **ALLOW:** HTTP 200, `decision=allowed`, `backend_called=true`.
2. **KILL:** the simulated gateway's `killed-agents` gains the selected agent.
3. **BLOCK:** HTTP 423, `decision=agent_killed`, `enforced_at=gateway-inbound`,
   `backend_called=false`, `tokens_consumed=0`.
4. **PROVE:** simulated backend count unchanged across the blocked call;
   current stop value and matching kill receipt verified.
5. **RESET:** selected agent removed from the simulated list; HTTP 200 restored.

For non-interactive presentation backup evidence:

```bash
uv run --frozen python -m mccp lightning capture --mode local --no-color
```

This writes five text/JSON stage pairs and `fallback.md` below
`MCCP_ARTIFACTS_DIR/lightning/local/`. Keep the **SIMULATED** labels visible.
Standalone local `kill` and `reset` require `--authorize`; a successful standalone
KILL intentionally stays stopped until RESET. If recovery reports changed stop
state, inspect local evidence rather than automatically clearing another stop.

## 2. Validate Azure without changing resource settings

This is an opt-in network operation, not part of offline testing.
Inference can incur charges. Use only a synthetic prompt and an approved demo
deployment with a small configured output-token limit.

First inspect the active Azure account:

```bash
az account show --query '{subscription:id,tenant:tenantId,state:state}' --output json
```

Verify that the subscription and tenant are the intended ones and that the
subscription matches `APIM_RESOURCE_ID`. Stop if they do not match.
If login is needed, use your organization's approved login process.
Do not modify identities, consent, roles, resource settings or deployments.

```bash
uv run --frozen python -m mccp lightning preflight --mode azure --no-color
```

Preflight reads resources and named values, checks the baseline and makes
**one** synthetic ALLOW request. It does not activate or reset a kill switch.
`portal-edit: ok` only describes an observed role assignment; it is not independent
approval or a guarantee of effective permissions.
`PREFLIGHT OK` is not proof of live stopping or complete bypass prevention.

Optionally make one separate ALLOW request for machine-readable response evidence:

```bash
uv run --frozen python -m mccp lightning allow --mode azure --format json --no-color
```

This is an additional billable request. Expect `mode=azure`, `simulated=false`,
`status=200`, `decision=allowed`, `backend_called=true` and a request ID.
Record returned token usage; if unavailable, record it as unknown, not zero.
An HTTP 200 without the gateway evidence is a failed validation.

To display portal links without changing resources:

```bash
uv run --frozen python -m mccp lightning portal --mode azure --no-color
```

Open the links for inspection. Use the guarded commands below for the live
rehearsal; a portal edit does not create CLI-owned recovery evidence.

### Failure handling

- **401/403:** stop and report authentication/authorization failure; do not grant access.
- **Budget-blocked 429:** stop; do not retry or raise budgets.
- **Other 429/5xx/timeouts:** record the failure; do not repeatedly probe to obtain a green result.
- **Missing tags, baseline stops or disabled-key-auth check failure:** record the unmet prerequisite.
  Do not change settings to make preflight pass.
- **Missing/malformed evidence:** report unknown or failed, never infer success from response text.
- **Private-network restrictions:** use an approved network path; do not enable public access.

## 3. Optional live five-stage rehearsal

Only run this on a disposable, isolated demo deployment you are authorized to
temporarily stop. Never run against production or shared business traffic.
Complete preflight first, inspect the exact `APIM_RESOURCE_ID` and gateway URL,
and verify the active subscription. Do not rely on the tag alone.

From the demo folder, pass your configured demo resource group's exact name:

```bash
uv run --frozen python -m mccp lightning run --mode azure --authorize --confirm-rg <your-demo-rg> --step --color
```

For the same five-stage presentation without interaction and with backup output:

```bash
uv run --frozen python -m mccp lightning capture --mode azure --authorize --confirm-rg <your-demo-rg> --no-color
```

Both use **ALLOW -> KILL -> BLOCK -> PROVE -> RESET**:

- ALLOW must return HTTP 200 with the gateway evidence.
- KILL conditionally updates only `killed-agents`, preserving other stopped agents
  and existing named-value metadata.
- ARM completion is awaited before read-back. HTTP 202, or a 200/201 response
  still provisioning, is not treated as a completed update. Polling is bounded by
  `MCCP_LIGHTNING_ARM_TIMEOUT` and a safety ceiling; interval is
  `MCCP_LIGHTNING_ARM_POLL_INTERVAL`. Both defaults are in `.env.example`.
  A 200 response with no ownership ETag but a completion URL is also polled;
  HTTP 200 alone does not establish completion or ownership.
- BLOCK uses bounded probes and must return HTTP 423, `agent_killed`,
  gateway-inbound step 5 and the no-backend indication.
- PROVE checks the saved ALLOW/BLOCK, configuration, current named value and receipt.
  Gateway telemetry may still be pending; report that limitation explicitly.
- RESET requires the ETag and value written by this rehearsal. It removes only
  the selected agent and verifies an allowed HTTP 200 again.

Existing command names and local/live stage output are retained.
An optional `lightning measure --mode azure --authorize --confirm-rg <your-demo-rg>`
measures the observed interval from accepted ARM write to the first matching blocked
probe and then resets. This is a sampled observation, not a propagation guarantee.
Inference retries are bounded, but each allowed probe may incur charges.

### Recovery and interruption

Full run/capture/measure attempt guarded recovery on failure or interruption.
Standalone `lightning kill` preserves a successful stop for the next presentation
stage, but attempts guarded recovery if that KILL fails after writing.
Keep the same artifacts directory for BLOCK, PROVE and RESET:

```bash
uv run --frozen python -m mccp lightning reset --mode azure --authorize --confirm-rg <your-demo-rg>
```

RESET refuses when ownership cannot be verified or another operator changed the
value/version, even if the agent name is unchanged. Read failures before PUT do
not arm recovery. Unknown ARM completion, missing ownership ETag or conflicting
state is left untouched for inspection; **an automatic reset is not promised**.
Do not repeatedly issue KILL/RESET or clear the whole list. Inspect the resource
state, operation result and receipts with the demo owner before any further action.
If budget blocks inference, recovery can restore an owned stop without making
another inference request; restoration verification then remains incomplete.

## 4. Record what actually happened

Keep detailed runtime evidence in the ignored artifacts directory. Record:

- UTC timestamp, Git commit, command, mode and exact target (privately where appropriate).
- Exit status, HTTP status, decision, backend-call indication and request/correlation ID.
- Returned token usage, or explicitly unknown.
- Which stages were local/simulated versus live.
- Any missing telemetry, policy assumptions, unmet prerequisites or untested behavior.
- Whether Azure configuration was changed and whether the owned stop and HTTP 200
  were restored, or whether recovery remains unresolved.

Do not publish `.env`, keys, tokens, full prompts containing private data or
unredacted resource identifiers. Retain the local capture as a presentation
fallback, not as evidence that Azure KILL/BLOCK/RESET passed.

A defensible smoke-only result is: "The five-stage local simulation passed, and the Azure
preflight/ALLOW smoke test passed. Live kill/reset, propagation, independent
approval and end-to-end gateway-log proof were not validated."
Only report live five-stage success when that exact run completed all five stages
and reset verification; include observed timing and any telemetry gaps.

### Observed validation for PR #9

The preserved presentation was exercised locally and against the existing isolated
Azure demo with explicit operator authorization:

- Offline demo suite: 165 tests and 26 subtests passed.
- Root `make validate`: lint, type checks, 231 tests, 92 security-selected tests
  and six local notebook executions passed; Azure notebooks were excluded.
- Live preflight passed. The completed live capture returned ALLOW HTTP 200
  (25 tokens), applied the agent stop, observed BLOCK HTTP 423 with
  `agent_killed`, `gateway-inbound`, `backend_called=false` and zero tokens,
  verified receipt/read-back evidence, and completed owned RESET with HTTP 200.
- The complete five-stage capture took 49.908 seconds. This is total run time,
  **not** a propagation-latency measurement or guarantee.
- Subsequent read-only checks confirmed `killed-agents=none` and
  `killswitch-global=false`; no persisted owned stop remained.
- Gateway logs were pending ingestion. The observed response headers and ARM
  read-back/receipts are not independent backend-log proof.

An earlier, separately authorized attempt stopped after ALLOW because ARM returned
HTTP 200 and a completion URL without an ETag or provisioning body. Automatic
recovery refused unknown ownership. A separately confirmed, exact-version
conditional recovery restored the baseline and ALLOW; the response-handling fix
and regression test preceded the newly authorized successful capture.
Neither that recovery nor the completed rehearsal established independent approval.
These observations describe this run, not certification of another deployment.

## If someone takes this demo further

The single-operator live rehearsal is an isolated demo, not a production approval
system. Before connecting consequential business actions or production resources,
add a separately reviewed implementation that verifies:

- Policy authorization and an authenticated approver independent from the requester.
- Exact resource, agent, commit, permitted actions and expiry, including reset/recovery.
- A minimal Azure identity; no automatic role or consent grants.
- Durable, trusted operation ownership and replay protection across processes and crashes,
  beyond the local artifacts used in this demo.
- Receipts and correlated gateway/backend telemetry for both stop and restoration.

An unprotected environment, a local approval file, `--authorize`, an APIM tag,
or an automated code review does not satisfy independent approval requirements.
Do not relabel single-operator confirmation as independent approval.
Retain business-action policy gates; this demo does not grant an exception to them.

ARM asynchronous-response behavior is documented in
[Named Value - Create Or Update](https://learn.microsoft.com/rest/api/apimanagement/named-value/create-or-update?view=rest-apimanagement-2024-05-01).
