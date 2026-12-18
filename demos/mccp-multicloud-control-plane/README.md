# mccp: multi-cloud AI control plane demo

A self-contained demo that lives in **`demos/mccp-multicloud-control-plane/`** of
[`foundry-security-agent-accelerator`](https://github.com/honestypugh2/foundry-security-agent-accelerator).
Normal demo commands do not change files outside this folder: it has its own `pyproject.toml`, `.venv`, `.env`, `.gitignore` and `artifacts/`.

What it shows: one inventory of agents across Azure, AWS and SaaS; agent identity (Entra or Okta); token and dollar limits at the
Azure API Management AI gateway; FinOps forecasts; and a kill switch with receipts. All data is synthetic ("Contoso Health").

## Set up (WSL2 / Linux / macOS)

The Dec 2 additions are integrated in this checkout. No update ZIP or installer is needed.
Do not extract archives over your clone. Preserve existing edits before switching branches.

```bash
# 1. Use the existing demo branch (switch only with your edits safely preserved)
cd ~/foundry-security-agent-accelerator
git status
git checkout feature/multicloud-control-plane

# 2. Run the integrated demo offline (no Azure, no credentials, no cost)
cd demos/mccp-multicloud-control-plane
uv run python -m mccp demo --mode local --color        # 12-scene story
uv run pytest -q                                       # unit and static tests
uv run python -m mccp register-external --format json   # DRY_RUN request plans only
#    without uv:
#    PYTHONPATH=src python3 -m mccp demo --mode local --color
#    python3 -m unittest discover -s tests/mccp -q

# 3. Check base-repo CI locally
cd ../..
make lint format-check secret-scan
```

The root Ruff configuration excludes only this standalone demo; the public-source scanner still checks it.
The optional `python3.12 tools/patch_base_repo_ci.py` helper previews repairs for older checkouts, and
writes only with `--apply`. The two root-repository fixes are already applied here; do not rerun an updater.

`uv run` creates `demos/mccp-multicloud-control-plane/.venv` the first time (git-ignored). Run it from this folder, not the repo root,
so it uses this folder's `pyproject.toml` and leaves the base repo's environment alone.

All configurable script/application defaults come from [.env.example](.env.example),
including endpoints, resource names, local paths, request limits, timeouts and
FinOps thresholds. Copy it to this folder's ignored `.env` for overrides. Runtime
precedence is explicit CLI input, process environment, `.env`, `.env.mccp.azure`,
then `.env.example`. `Settings()` uses example defaults only; `Settings.from_env()`
adds private overrides. Relative data/artifact paths resolve from this demo folder.
Azure credentials/endpoints and remote exporters are empty by default; local mode
remains offline. Protocol constants, bounded safety checks and synthetic scenario
fixtures are not runtime configuration.

The deployment script uses the same precedence and parses dotenv files as data,
never as shell code. Use plain `KEY=VALUE` lines with optional surrounding quotes;
shell substitutions and variable interpolation are not supported. NEW deployments
use `MCCP_NEW_LOCATION`/`MCCP_NEW_PROJECT_NAME`; ATTACH uses
`MCCP_ATTACH_PROJECT_NAME` unless `MCCP_LOCATION`/`MCCP_PROJECT_NAME` are explicit.

When opening notebooks from the repository root, the shared Pyright configuration
also resolves this demo's `src/` directory. Select this demo's `.venv` kernel for
execution; no diagnostic suppression or root-environment package installation is needed.

## Deploy to Azure (optional, from this folder)

### Gateway product boundary

This demo uses **Azure API Management as an AI gateway**, with the template
defaulting to BasicV2 and resource type `Microsoft.ApiManagement/service`.
It does **not** deploy the standalone **Azure AI Gateway** announced generally
available at [Ignite 2026](https://techcommunity.microsoft.com/blog/IntegrationsonAzureBlog/azure-ai-gateway-is-now-generally-available-ship-faster-stay-in-control/4572644).
That product uses `Microsoft.ApiManagement/aigateways`, as documented in its
[CLI guide](https://github.com/Azure/aigateway/blob/main/cli/README.md).

The MCCP route, named-value kill switch, subscription checks and XML policies are
APIM-specific. Do not claim the standalone product's model aliases, roles, pricing
or integrations are demonstrated here. Moving to it is a separate, approved
migration requiring policy parity checks and a new live rehearsal, not a rename.

```bash
az login --use-device-code && az account set -s <subscription>
infra/mccp/deploy.sh --rg rg-contoso-mccp --attach-rg <your-lab-rg> --what-if-only   # preview, deploys nothing
infra/mccp/deploy.sh --rg rg-contoso-mccp --attach-rg <your-lab-rg>                  # ATTACH to the existing lab
infra/mccp/deploy.sh --rg rg-contoso-mccp --location eastus2                          # or NEW (own Foundry account)
uv sync --extra azure                                                                 # Azure SDKs for --mode azure
uv run python -m mccp call --mode azure --agent contoso-claims-triage                 # expect HTTP 200
```

`deploy.sh` writes `.env.mccp.azure` and `artifacts/mccp/smoke-response.json` **in this folder** (both git-ignored).
See [infra/mccp/README.md](infra/mccp/README.md) for what ATTACH and NEW change.

## Shortcuts

Before using the lightning rehearsal in either local or Azure mode, set
`MCCP_LIGHTNING_AGENT`, `MCCP_LIGHTNING_USER`, `MCCP_LIGHTNING_REQUESTER` and
`MCCP_LIGHTNING_PROMPT` in this folder's ignored `.env` (or process environment).
There are no runtime defaults: missing or blank settings refuse the rehearsal
before any gateway call or mutation. `--agent` can override the configured target.
Use values matching the synthetic inventory and talk-track examples to preserve
the presentation output. The standard `demo`, tests and local `lightning portal`
do not require these settings. Never commit your `.env`.
After changing rehearsal settings, start again with ALLOW or use a fresh
`MCCP_ARTIFACTS_DIR`; earlier evidence cannot be resumed with a different configuration.

The presentation remains the same five-stage gateway rehearsal:
**ALLOW -> KILL -> BLOCK -> PROVE -> RESET**, in both local and Azure modes.
Local enforcement and receipts are explicitly **SIMULATED**, with no Azure writes.
Live writes require `--authorize`, exact `--confirm-rg`, a synthetic Azure agent
and the APIM lightning tag. These are **demo-operator authorization**, not independent
approval or enterprise policy enforcement. A single operator can run this isolated
demo. Independent, expiring, resource-bound approval remains work for anyone taking
it further into consequential business actions or production.
Azure preflight includes one billable synthetic inference request; it is
non-mutating, not network-free.

See the published [Azure validation guide](docs/mccp/Azure_Validation.md) for the
presentation steps, prerequisites, evidence checklist, failure handling and the
version-owned recovery and the additional controls needed beyond this demo.

| Command | Does |
|---|---|
| `make demo` | Offline 12-scene demo |
| `make test` | Unit and static tests |
| `make whatif ATTACH_RG=<lab-rg>` | Compile, validate and what-if (deploys nothing) |
| `make deploy ATTACH_RG=<lab-rg>` | Deploy (asks before it changes anything) |
| `make clean` | Delete `artifacts/mccp` |
| `uv run python -m mccp register-external` | Plan Foundry external-agent registrations for AWS and Snowflake agents from the fixture; DRY_RUN only, no cloud calls |

## Folder map

| Path | What |
|---|---|
| `src/mccp/` | Python package (`python -m mccp`) |
| `tests/mccp/` | Tests |
| `infra/mccp/` | Bicep (`main.bicep`, `main.bicepparam`, 6 modules), gateway policy, KQL, `deploy.sh` |
| `notebooks/mccp/` | Six walkthrough notebooks; pick this folder's `.venv` as the kernel |
| `docs/mccp/` | Published architecture and Azure validation; local-only presentation notes |
| `data/mccp/` | Synthetic agents, budgets, ILLUSTRATIVE prices, usage fixture |
| `otel/`, `datadog/` | OpenTelemetry Collector config, Datadog monitor and webhook payload |
| `mccp/README.md` | Command reference |
| `.env.example` | Settings template: copy to `.env` in this folder for live mode |
| `tools/patch_base_repo_ci.py` | Optional Python 3.12 helper for older checkouts; previews root CI fixes by default |

## Documentation and repository hygiene

* [Architecture](docs/mccp/Architecture.md): control planes, flows and diagrams.
* [Azure validation](docs/mccp/Azure_Validation.md): single-operator validation and evidence boundaries.

The operator's `Azure_Live_Demo.md`, `Demo_Runbook.md` and
`Lightning_Portal_Tour.md` guides under `docs/mccp/` are local-only and ignored;
they are not included in a fresh clone. Published deployment instructions are in
[the infrastructure README](infra/mccp/README.md).

Published documents use `Title_Case.md` filenames; conventional `README.md` entry
points retain their standard name. Implementation briefs, planning notes and build
status reports stay local and ignored, rather than forming part of the published
project. Runtime evidence and generated appendices belong in ignored `artifacts/`.
Source, tests, infrastructure, notebooks, lockfiles and `.env.example` remain
versioned; private `.env` values must never be committed.

## Dec 2 additions and boundaries

* `register-external [--agent A]` records proposed `ExternalAgentDefinition` requests and the required
  `invoke_agent` / `gen_ai.agent.id` correlation. Registration is metadata, not hosting or enforcement.
  The new command uses only fixture inventory, even with `--mode azure`; live registration is disabled
  until policy and exact, expiring, independent approval are connected. `--mode azure --authorize` fails explicitly.
* Gateway responses with HTTP 429 and `x-ms-budget-cause` are reported as `budget_blocked`, not transient
  throttling. Retry-After is suppressed for those responses; resolve the budget block before retrying.
* Entra fixture IDs are explicitly synthetic, non-UUID placeholders; deployment role IDs remain public
  built-in identifiers. No GUID scan category or credential scan is disabled.
* Product release status, live SDK compatibility and cloud behavior remain **VALIDATE**, not local test results.

## PR checklist
- [ ] `uv run pytest -q` passes and `uv run python -m mccp demo --mode local` runs offline
- [ ] `infra/mccp/deploy.sh --what-if-only` succeeds and the what-if has been reviewed
- [ ] No secrets in the diff (`git status` shows no `.env`, `.env.mccp.azure` or `artifacts/`)
- [ ] Only synthetic names (Contoso Health / `contoso-*`)
- [ ] Every `VALIDATE` item is confirmed or listed in the PR description
- [ ] The ServiceNow AI Control Tower table/API is confirmed with the ServiceNow team
