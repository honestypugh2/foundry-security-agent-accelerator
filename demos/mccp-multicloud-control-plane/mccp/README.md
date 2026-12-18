# mccp — Multi-cloud AI Control Plane (add-on)

One inventory, agent identities, monthly dollar limits with approval, and a kill switch that actually stops agents.
The add-on works with agents in **Azure (Microsoft Foundry)**, **AWS (Bedrock / AgentCore)** and **SaaS (Copilot Studio, Snowflake Cortex, ServiceNow)**.

| Concern | Component | mccp module |
|---|---|---|
| Single source of truth | ServiceNow AI Control Tower (registry), Foundry Control Plane | `registry.py`, `servicenow.py` |
| Agent identity | Okta (one service app per agent), Entra Agent ID for Microsoft agents | `okta.py` |
| Runtime enforcement | Azure API Management AI gateway | `infra/mccp/policies/ai-gateway.xml`, `policy_sim.py`, `gateway.py` |
| Observability | OpenTelemetry GenAI → Azure Monitor + Datadog | `telemetry.py`, `otel/`, `datadog/` |
| Cost limits | Per-agent / per-user / per-cost-center budgets | `finops.py` |
| Kill switch | APIM named values + subscription, Okta, ServiceNow, AWS IAM, platform steps | `killswitch.py` |

All data is synthetic ("Contoso Health", prefix `contoso`). Local mode is offline, deterministic and labelled **SIMULATED**.

## Quick start

```bash
# offline demo: stdlib only
cd <repo>/demos/mccp-multicloud-control-plane
uv run python -m mccp demo --mode local                  # without uv: PYTHONPATH=src python3 -m mccp demo --mode local
uv run python -m mccp demo --format json                 # same story as JSON
uv run pytest -q                                         # or: python3 -m unittest discover -s tests/mccp
```

## Commands

| Command | What it shows |
|---|---|
| `demo` | The 12-scene story: inventory → ServiceNow sync → identity → allowed calls → runaway (429, then 403) → spend & forecast → alert + approval → kill (423) → global drill (503) → revive (200) → summary |
| `inventory [--format json]` | The unified inventory (fixture in local mode; Foundry/Bedrock/AgentCore adapters + fixture in azure mode, with warnings instead of made-up rows) |
| `sync-servicenow [--authorize]` | Table API upsert payloads; DRY_RUN receipts unless authorized in azure mode |
| `call --agent A --user U [--prompt P]` | One call through the gateway (simulator locally; Entra by default in azure mode, or Okta when configured) |
| `spend --scope agent\|user\|cost_center` | MTD spend, linear + burn-rate forecast, status, recommended action |
| `alert-payload --agent A` | The Azure Monitor common-alert-schema payload the kill-switch Logic App receives |
| `kill --agent A \| --user U \| --global [--hard] [--authorize]` | Kill switch across every enforcement point (receipts in `artifacts/mccp/receipts/`) |
| `revive ...` | Reverses the kill |
| `approve --user U --approver X [--authorize]` | Approval for more: adds the user to the `quota-tier2-users` named value |
| `register-external [--agent A] [--authorize]` | Fixture-based DRY_RUN plans for AWS / Snowflake external-agent registration; no cloud calls. Azure-mode `--authorize` is rejected |
| `policy-map` | Checks that every APIM XML element has a simulator function |
| `lightning {preflight,allow,kill,block,prove,reset,run,measure,capture,portal}` | Five-stage gateway-only talk in local or Azure mode. Live writes require demo-operator authorization, exact demo-group confirmation and the APIM lightning tag |

Common flags: `--mode local|azure`, `--format text|json`, `--no-color`, `--color`.
Without `--authorize`, existing mutation commands write **DRY_RUN** receipts and change nothing.
Lightning standalone local kill/reset instead require `--authorize`; local run/capture
authorizes only the simulated named-value adapter. The same ALLOW/KILL/BLOCK/PROVE/RESET
stages and presentation output are retained. Local standalone KILL preserves a
successful stop; failures attempt recovery only while the stop state is still owned
by that rehearsal. Changed stop state is left untouched for explicit local recovery.
Azure writes use conditional updates, wait for ARM completion and persist the
written version. RESET refuses if the current version/value is not owned by that
rehearsal. Unknown write completion or ownership requires operator inspection,
not blind rollback. Use the same artifacts directory to resume a standalone RESET.
`--authorize`, `--confirm-rg` and the requester label are demo-operator confirmation,
not independent approval or authenticated approver identity.
Azure preflight performs resource reads and one synthetic inference request; allow
performs one inference request. Both can incur model charges, but neither changes
Azure resource settings. Full Azure run/capture/measure additionally modifies only
the selected synthetic agent in the demo gateway's `killed-agents` value.
Independent, expiring, resource-bound approval remains required before extending
this demo to consequential business actions or production; it is not implemented here.
In local mode, `--authorize` changes only the simulated gateway (`artifacts/mccp/local_state.json`); Okta, ServiceNow and AWS stay DRY_RUN.
`register-external` always remains DRY_RUN in local mode, including with `--authorize`.
Live registration requires policy and exact, expiring, independent approval integration and is not implemented.
An HTTP 429 with `x-ms-budget-cause` is reported as `budget_blocked` with no retry hint;
ordinary 429 responses retain their throttle retry hint.

## Docs

* [Deployment](../infra/mccp/README.md): infrastructure prerequisites and deployment
* [Architecture](../docs/mccp/Architecture.md): planes, flows, diagrams
* [Azure validation](../docs/mccp/Azure_Validation.md): supported single-operator workflow and evidence checklist

The minute-by-minute `Demo_Runbook.md`, `Azure_Live_Demo.md` operations guide and
`Lightning_Portal_Tour.md` are local-only operator references, not published files.
* [infra/mccp/README.md](../infra/mccp/README.md): deploy, what-if, cleanup
* [README.md](../README.md): run the integrated demo from the existing branch; no update archive required

## Honesty notes

* Prices in `data/mccp/prices.json` are **ILLUSTRATIVE**.
* Items marked **VALIDATE** in code and docs are product facts to confirm before a live deployment: the ServiceNow AI Control Tower table/API, Foundry Control Plane stop/block blade names, Entra Agent ID availability, APIM quota status codes and counting windows, named-value propagation time, and Datadog metric naming for OTel histograms.
* Some steps have no programmatic API that mccp uses (Foundry Control Plane stop/block, Entra Agent ID disable, Copilot Studio quarantine). For these, mccp prints the admin steps and does not call an API.
