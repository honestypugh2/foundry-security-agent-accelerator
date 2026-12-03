# Azure LIVE demo operations

This is the reusable operator companion to the full talk track. It does not alter
the supplied HTML script. All examples use synthetic data. Provisioning is not proof
of a successful model call; inspect the actual response before presenting LIVE.

## December 2 readiness evidence

- Isolated group: `rg-contoso-mccp`, eastus2; deployment
  `mccp-demo-dec02-retry` Succeeded after correcting the quota-header expression.
- Gateway: <https://contosomccp-apim-fyi4se2rovr5o.azure-api.net>.
- Foundry project:
  <https://contosomccpaifyi4se2rovr5o.services.ai.azure.com/api/projects/contoso-agents>.
- Two real synthetic gateway calls returned HTTP 200, `simulated=false`,
  content `DEMO_OK`, model `gpt-5-mini-2025-08-07`; each used 25 total tokens.
  Latest recorded verification: 2026-12-02T18:44:22Z.
- Actual gateway identity matches the account-scoped OpenAI User assignment.
  No Logic App/runaway alert; action group has no Logic App/webhook receivers.
  Live kill flags read back off/empty. Email budget read back USD 10/month.
- Portal-authoring access is separate from gateway access. After the operator
  reported agent creation denied, read-only agent listing returned HTTP 403:
  the user's inherited subscription Owner has no Foundry data actions.
  Two separately approved Foundry User assignments were added at the isolated
  Foundry account scope: the signed-in user and the project managed identity.
  Role read-back confirmed both. After RBAC propagation, an actual read-only
  agent-list request succeeded. Agent creation/publishing and portal chat were
  not exercised by that check.
- Demo `.env` populated privately from example/actual outputs, mode 0600,
  confirmed ignored. No external credentials configured.
- Pre-publication offline suite: 79 tests and 6 subtests passed; root
  `make validate` passed. Both edited notebooks have unchanged cell contents and
  no saved outputs; their Python cells executed in order with network denied.
  Relative environment price-table paths now resolve from the demo folder,
  including when launched from the notebook directory.
- Diagnostics are configured, but the first workspace query returned **zero
  rows**. Live telemetry visibility is not yet demonstrated; do not promise it.
- These are session observations, not a future availability guarantee. Resources
  remain billable; no teardown or publication was performed.

## 1. Scope, cost and presentation boundaries

| Beat in the talk track | Where to show it | Honest claim |
|---|---|---|
| Inventory, ServiceNow, AWS, Snowflake, Okta and registration | Local demo/DRY_RUN | Synthetic fixtures and request plans, not connected external services |
| Entra authentication, gateway, Foundry model | Azure, after preflight passes | Real gateway/model invocation |
| Token limits, budgets and showback | Policy/configuration plus local story | Configured policy is not proof that every threshold was tested live |
| Alert -> action group -> Logic App kill | Local story and architecture | SIMULATED; no live workflow or execution grant deployed |
| Kill -> 423 before model -> revive | Local commands below | Simulator rejects before its synthetic backend; not evidence about live model traffic |
| Traces and metrics | Azure only if records are actually visible | Telemetry may be delayed; do not substitute a local span for a live trace |

Suggested transition at the optional live section:

> "This request is going through the real Entra-authenticated Azure gateway to the
> model. For the destructive kill/revive portion, I am returning to the same demo's
> local simulator. We have deliberately not enabled automatic production mutations."

Do not describe the local 423 as an Azure response. There is no live Logic App run
history for this deployment. The existing gateway kill-list policy remains present,
but its values are empty/off and no automated writer is provisioned.

Deployment shape: NEW resource group, AIServices account/project, gpt-5-mini
2025-08-07 GlobalStandard capacity 20, APIM BasicV2 capacity 1 with managed identity,
account-scoped Cognitive Services OpenAI User, dedicated Logs/Application Insights,
USD 10 monthly email budget and email-only action group.

`deployAutomaticKill=false` is the template default and is pinned in the parameter
file. Do not enable the legacy execution path: it lacks policy and exact, expiring,
independent approval controls. Do not run live mutation commands with `--authorize`.

Retail snapshot checked December 2, 2026: BasicV2 USD 0.20548/hour
(about USD 4.93/day, USD 150/730-hour month), plus model tokens, telemetry,
network and other usage. Paid Analytics Logs ingestion is USD 2.76/GB where
applicable. These are retail estimates, not an invoice quote. This APIM deployment
is **not** the standalone gateway free offer mentioned in the talk track.
The USD 10 first-day target and email budget are **not a hard spending cap**.
Costs continue until resources are removed.

## 2. Deployment or redeployment

Obtain approval for the subscription, NEW isolated group, region, paid SKU, scoped
identity grant, spending target and bounded test calls each time. Do not reuse a
group containing unrelated resources. This guide does not authorize deployment.
Use NEW mode; do not pass `--attach-rg` for this isolated demo.

From the repository root, prepare the supported environment and validate locally:

```bash
uv sync --frozen --all-extras --dev --python 3.12
AZURE_BICEP_CHECK_VERSION=false UV_OFFLINE=1 UV_FROZEN=1 make validate
cd demos/mccp-multicloud-control-plane
UV_OFFLINE=1 ../../.venv/bin/python -m pytest -q
az account show --query '{name:name,id:id,state:state}' -o table
az group exists --name rg-contoso-mccp
```

`uv sync` may need network access if dependencies are not already cached; local
validation and the local demo do not require Azure.
For a new environment the existence check must be false; if true, inspect its
resources and obtain approval to reuse that exact scope rather than deleting it.
Check the current regional model catalog and quota before provisioning:

```bash
az cognitiveservices model list --location eastus2 \
  --query "[?model.name=='gpt-5-mini' && model.version=='2025-08-07'].model.skus[].name"
az cognitiveservices usage list --location eastus2 \
  --query "[?name.value=='OpenAI.GlobalStandard.gpt-5-mini'].{limit:limit,used:currentValue}"
```

Capacity 20 must fit unallocated quota; catalog/quota availability is not a
capacity guarantee. Do not silently change region/model/SKU on failure.
Confirm resource providers and assigned Azure policies, then compile and preview:

```bash
umask 077
export MCCP_ALERT_EMAIL='replace-with-approved-alert-email'
export MCCP_BUDGET_USD=10
export MCCP_MODEL_CAPACITY=20
export AZURE_BICEP_CHECK_VERSION=false
az bicep build --file infra/mccp/main.bicep --stdout >/dev/null
infra/mccp/deploy.sh --rg rg-contoso-mccp --location eastus2 --what-if-only
```

**Important:** this script's `--what-if-only` registers missing providers and
creates the resource group before validating/previewing. It is not read-only.
Only run it after authorization for those changes. Review actual resource-level
changes: ARM preview can show service-returned property differences and an
unsupported future managed-identity role expression. The resource-scope role
must be read back after deployment. Never approve unrelated changes or deletions.

In an assistant-guided deployment, complete `azure-prepare`, `azure-validate` and
`azure-deploy` with fresh evidence for this scope. Once approved/validated:

```bash
infra/mccp/deploy.sh --rg rg-contoso-mccp --location eastus2
```

Allow time for provisioning and managed-identity role propagation; do not promise
a fixed completion time. The script writes ignored `.env.mccp.azure`. Its terminal
completion message alone does not replace a fresh preflight before presenting.
It checks for HTTP 200, nonempty content and usage, and fails explicitly otherwise.

### Private environment configuration

Use the demo's `.env.example` structure, not the repository-root lab environment.
For the first deployment, create demo `.env` from the example without overwriting
an existing file; merge actual deployment outputs into it privately:

- `APIM_GATEWAY_URL`, `APIM_RESOURCE_ID`, `APIM_API_PATH=ai`.
- `APIM_SUBSCRIPTION_KEY`: the claims-triage agent subscription's actual key.
- `MCCP_IDENTITY_PROVIDER=entra`.
- `FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_MODEL_DEPLOYMENT=policy-model`,
  `FOUNDRY_OPENAI_API_VERSION=2025-04-01-preview`, `MCCP_REASONING_EFFORT=minimal`.
- Actual `LOG_ANALYTICS_WORKSPACE_ID`; Application Insights connection string only
  if you intend to export application telemetry.
- Leave external credentials blank. Clear placeholder Okta/ServiceNow URLs and
  private-key path to avoid accidentally contacting unconfigured services.
- Leave `OTEL_EXPORTER_OTLP_ENDPOINT` blank unless an exporter is running.
- Keep the fixed `MCCP_DEMO_DATE` for repeatable local fixtures.

Restrict both env files to owner-only permissions (`chmod 600`). Never display
keys, bearer tokens or the full environment while screen sharing.
The loader uses process environment first, then `.env`, then `.env.mccp.azure`.
An old `.env` placeholder overrides the generated file: reconcile conflicts and
start a fresh terminal to remove stale exported values. Do not commit any env file.

### Portal authoring permissions (separately approved)

A successful APIM call verifies the **gateway identity**, not the human user's
Foundry agent-authoring access. Subscription **Owner** permits infrastructure
management and role assignment but does not itself grant Foundry data actions.
Projects created through Bicep/CLI do not get the portal's automatic Foundry User
assignments. This can lock both **Save as agent** and the portal chat preview.

For authoring in this isolated demo account, obtain approval for **Foundry User**
on that account for:

1. The actual user signed into the Foundry portal.
2. The `contoso-agents` project's managed identity.

Keep the gateway's Cognitive Services OpenAI User assignment unchanged: it is
for direct model invocation through the gateway, not portal authoring.
Do not grant Foundry Owner, subscription-wide data access or additional tool
permissions to bypass an error. Do not enable API-key authentication; the
deployment deliberately sets `disableLocalAuth=true`.

After confirming the CLI and portal use the same user/tenant and approving both
grants, an operator can run the following. Substitute the newly deployed account
name; never copy an old project managed-identity ID into a redeployment:

```bash
FOUNDRY_ACCOUNT='<approved-account-name>'
ACCOUNT_SCOPE=$(az cognitiveservices account show --resource-group rg-contoso-mccp \
  --name "$FOUNDRY_ACCOUNT" --query id -o tsv)
USER_OBJECT_ID=$(az ad signed-in-user show --query id -o tsv)
PROJECT_PRINCIPAL_ID=$(az resource show --ids "$ACCOUNT_SCOPE/projects/contoso-agents" \
  --api-version 2025-06-01 --query identity.principalId -o tsv)
az role assignment create --role 'Foundry User' --scope "$ACCOUNT_SCOPE" \
  --assignee-object-id "$USER_OBJECT_ID" --assignee-principal-type User
az role assignment create --role 'Foundry User' --scope "$ACCOUNT_SCOPE" \
  --assignee-object-id "$PROJECT_PRINCIPAL_ID" --assignee-principal-type ServicePrincipal
az role assignment list --scope "$ACCOUNT_SCOPE" \
  --query '[].{role:roleDefinitionName,scope:scope,principalType:principalType}' -o table
```

Allow RBAC propagation, refresh the portal and, if needed, sign out/in with the
same tenant/account. Recheck a read-only agent-list request; a successful ARM
role assignment alone is not data-plane proof. Do not create a test agent or
invoke a model unless that additional action is authorized.
The deployment helper does not automatically add these operator/runtime grants;
repeat this explicitly approved step after recreating the account/project.
See [Microsoft's Foundry RBAC guidance](https://learn.microsoft.com/azure/foundry/concepts/rbac-foundry).

## 3. Preflight (15-30 minutes before presenting)

From the demo folder, use the repository Python environment:

```bash
az account show --query '{id:id,state:state}' -o table
az resource list --resource-group rg-contoso-mccp \
  --query '[].{name:name,type:type}' -o table
PYTHONPATH=src ../../.venv/bin/python -m mccp call --mode azure \
  --agent contoso-claims-triage --prompt 'Reply with DEMO_OK only.' \
  --max-tokens 64 --format json
```

Verify actual `status=200`, `simulated=false`, nonempty model response content and
usage. Do not count an empty 200 body as a successful model demonstration.
The call uses fixture agent routing metadata; it does not discover AWS or SaaS
inventory just to send a synthetic gateway request.
CLI JSON is the source of truth; do not rely solely on exit status. Use at most
the authorized number of small test calls (initial session allowance: 10).
Do not loop to exhaust quotas or retry a `budget_blocked` response.

In Azure Portal, verify:

- Foundry model and APIM provisioning succeeded.
- The gateway's managed identity has only the required new-account model role;
  no kill execution identity/APIM Contributor grant.
- No MCCP Logic App or runaway alert; action group's Logic App/webhook receivers
  are empty. Budget emails are not an automatic kill path.
- `killswitch-global=false`, `killed-agents=none`, `killed-users=none`.
- Diagnostics point to the dedicated workspace. Show actual logs only if present.

Rehearse the local fallback in a separate terminal:

```bash
PYTHONPATH=src ../../.venv/bin/python -m mccp demo --mode local --color
```

## 4. Demonstration

Keep the full talk track's order and use the transition above at the live/local
boundary. The main 12-scene local story remains the reliable presentation.
Use the single Azure call from preflight when the script reaches the optional
live request. Explain Entra is active; Okta remains an optional integration.

For an interactive **local** kill/423/revive, use fresh, separate simulator state:

```bash
export MCCP_ARTIFACTS_DIR="$(mktemp -d /tmp/mccp-demo-local.XXXXXX)"
PYTHONPATH=src ../../.venv/bin/python -m mccp call --mode local --agent contoso-claims-triage
PYTHONPATH=src ../../.venv/bin/python -m mccp kill --mode local --agent contoso-claims-triage --authorize
PYTHONPATH=src ../../.venv/bin/python -m mccp call --mode local --agent contoso-claims-triage
PYTHONPATH=src ../../.venv/bin/python -m mccp revive --mode local --agent contoso-claims-triage --authorize
PYTHONPATH=src ../../.venv/bin/python -m mccp call --mode local --agent contoso-claims-triage
unset MCCP_ARTIFACTS_DIR
```

Expected sequence: SIMULATED 200, simulated gateway kill/DRY_RUN external receipts,
SIMULATED 423, simulated revive, SIMULATED 200. Here `--authorize` persists
**local simulator state only** because `--mode local` is explicit. Without it
the commands only plan a DRY_RUN, and subsequent requests are not blocked.
Receipts and simulator state stay in the printed temporary directory, not Azure.
Keep that exact directory only as long as needed for evidence; remove its named
files manually after inspection, never recursively delete an unresolved path.

External registration remains a request plan:

```bash
PYTHONPATH=src ../../.venv/bin/python -m mccp register-external --format json
```

Do not invoke Azure kill/revive/approve, external registration `--authorize`,
Okta deactivation, IAM changes, ServiceNow writes or webhook activation.

## 5. Recovery and fallback

| Symptom | Safe response |
|---|---|
| Deployment failed/partial | Inspect `az deployment group show` and failed deployment operations. Partial resources can bill. Correct the specific failure, validate/preview again, then retry incrementally in the same approved scope. |
| 401 | Check current login, Entra tenant/audience and APIM subscription key privately. Never weaken JWT validation to make the demo work. |
| 403 | Distinguish model RBAC propagation, policy denial, monthly quota and model access errors. Check the actual error; do not broadly elevate roles. |
| 423/503 in Azure | Unexpected for this safe scope. Stop live calls, inspect named values/changes, use local fallback; do not automatically revive a possibly intentional stop. |
| 429 with `x-ms-budget-cause` | Stop; no automatic retry. Review budget configuration with the owner. |
| Ordinary 429 | Respect `Retry-After` within the approved test-call allowance; otherwise fall back locally. |
| No content/timeout/5xx | Record failure truthfully. Do not repeatedly generate usage or claim a live success from configuration. |
| No telemetry | Allow ingestion delay, check diagnostics, then present architecture/local spans as illustrations only. |
| Local state already killed | Use a fresh `MCCP_ARTIFACTS_DIR` as above, not a destructive repository reset. |

On screen: "The live dependency is unavailable, so I am switching to the
deterministic local version." Do not change cloud identity, consent, policies,
regions, quotas or external systems during the meeting.

## 6. Teardown (after explicit approval)

Stopping the local terminal does **not** stop APIM billing. Inspect the exact
group and obtain explicit confirmation to delete all of its resources.
Never delete the existing base lab or any other group.

```bash
az group show --name rg-contoso-mccp --query '{id:id,location:location,tags:tags}'
az resource list --resource-group rg-contoso-mccp \
  --query '[].{name:name,type:type}' -o table
# DESTRUCTIVE: run only after separate, explicit approval of the inventory above.
az group delete --name rg-contoso-mccp --yes
az group exists --name rg-contoso-mccp
```

Pin `--subscription` to the approved subscription on each command if the active
context might have changed. The final check must return `false`; an accepted
deletion request is not proof of completed removal. Check for retained/
soft-deleted service resources, resource locks and delayed cost reporting;
purging retained resources requires separate approval. Inspect any retained
Foundry account before recreating the same globally unique name.

Remove or reconcile only this demo's obsolete private keys/endpoints from `.env`
and `.env.mccp.azure`; do not delete unrelated configuration or publish receipts
containing credentials. Preserve secret-free deployment/test evidence.
For the next demo, repeat approval, price/quota checks, validation, deployment
and live preflight. Old successful evidence is not proof of a new live environment.
