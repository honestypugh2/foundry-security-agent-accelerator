#!/usr/bin/env bash
# mccp deploy: preflight checks -> bicep build -> validate -> what-if -> deploy -> .env.mccp.azure -> smoke test.
#
# Run from the demo folder: cd <repo>/demos/mccp-multicloud-control-plane
# NEW mode (own Foundry account + gpt-5-mini):
#   infra/mccp/deploy.sh --rg rg-contoso-mccp --location eastus2
# ATTACH mode (reuse the Foundry account the repo root's infra/live.bicep created; nothing in it is changed except one role
# assignment for the gateway's managed identity):
#   infra/mccp/deploy.sh --rg rg-contoso-mccp --attach-rg <your-fsa-lab-resource-group>
#
# Options: --email you@company.com (default: your az login user)   --okta (use Okta instead of Entra)
#          --what-if-only   --yes (skip the confirmation)   --sku BasicV2|StandardV2|Developer
set -euo pipefail
umask 077

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
ok()   { printf '\033[32m  ✔ %s\033[0m\n' "$*"; }
warn() { printf '\033[33m  ! %s\033[0m\n' "$*"; }
die()  { printf '\033[31m  ✘ %s\033[0m\n' "$*"; exit 1; }
step() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }

# Load dotenv values as data, never as executable shell input.
load_env_file() {
  [[ -f "$1" ]] || return 0
  local line key value
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
    [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] \
      || die "Invalid dotenv entry in $1"
    key="${BASH_REMATCH[2]}"; value="${BASH_REMATCH[3]}"
    value="${value%$'\r'}"
    if [[ "$value" == \"*\" || "$value" == \'*\' ]]; then
      value="${value:1:${#value}-2}"
    fi
    if [[ ! -v "$key" ]]; then export "$key=$value"; fi
  done < "$1"
}
load_env_file "$ROOT/.env"
load_env_file "$ROOT/.env.mccp.azure"
[[ -f "$ROOT/.env.example" ]] || die "Missing .env.example"
load_env_file "$ROOT/.env.example"

# Parse command-line overrides after configuration has been loaded.
RG="$MCCP_RESOURCE_GROUP"; LOCATION="$MCCP_LOCATION"; ATTACH_RG="$MCCP_ATTACH_RG"
EMAIL="$MCCP_ALERT_EMAIL"; IDP="$MCCP_IDENTITY_PROVIDER"; SKU="$MCCP_APIM_SKU"
WHATIF_ONLY=0; ASSUME_YES=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --rg) RG="$2"; shift 2;;
    --location) LOCATION="$2"; shift 2;;
    --attach-rg) ATTACH_RG="$2"; shift 2;;
    --email) EMAIL="$2"; shift 2;;
    --okta) IDP="okta"; shift;;
    --sku) SKU="$2"; shift 2;;
    --what-if-only) WHATIF_ONLY=1; shift;;
    --yes|-y) ASSUME_YES=1; shift;;
    -h|--help) sed -n 2,14p "$0"; exit 0;;
    *) echo "Unknown option: $1"; exit 2;;
  esac
done

OUTDIR="$MCCP_ARTIFACTS_DIR"
[[ "$OUTDIR" == /* ]] || OUTDIR="$ROOT/$OUTDIR"
SMOKE="$OUTDIR/smoke-response.json"
MAIN="$HERE/main.bicep"; PARAMS="$HERE/main.bicepparam"

step "1/8 Tools and sign-in"
command -v az >/dev/null || die "Azure CLI not found. WSL/Ubuntu: curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash"
az bicep version >/dev/null 2>&1 || { warn "Installing Bicep for the Azure CLI"; az bicep install; }
ok "$(az bicep version 2>/dev/null | head -1)"
az account show >/dev/null 2>&1 || die "Not signed in. Run: az login --use-device-code   (then az account set -s <subscription>)"
SUB_NAME=$(az account show --query name -o tsv); SUB_ID=$(az account show --query id -o tsv)
ok "Subscription: $SUB_NAME ($SUB_ID)"
[[ -n "$EMAIL" ]] || EMAIL=$(az account show --query user.name -o tsv)
[[ "$EMAIL" == *@* ]] || die "Pass --email you@company.com (alerts and the APIM publisher email need a real address)"
ok "Alert email: $EMAIL"

step "2/8 Resource providers"
for ns in Microsoft.ApiManagement Microsoft.CognitiveServices Microsoft.Insights Microsoft.OperationalInsights Microsoft.Logic Microsoft.Consumption Microsoft.AlertsManagement; do
  state=$(az provider show -n "$ns" --query registrationState -o tsv 2>/dev/null || echo NotRegistered)
  if [[ "$state" != "Registered" ]]; then warn "Registering $ns ($state)"; az provider register -n "$ns" >/dev/null; else ok "$ns"; fi
done

step "3/8 Model behind the gateway"
export MCCP_EXISTING_FOUNDRY_ACCOUNT="" MCCP_EXISTING_FOUNDRY_RG=""
DEPLOYMENT_NAME="$MCCP_MODEL_DEPLOYMENT"
if [[ -n "$ATTACH_RG" ]]; then
  az group show -n "$ATTACH_RG" >/dev/null 2>&1 || die "Resource group $ATTACH_RG not found (the lab from infra/live.bicep may have been deleted). Re-create it from the repo root (cd ../.. && make live) or deploy without --attach-rg."
  ACCOUNT=$(az cognitiveservices account list -g "$ATTACH_RG" --query "[?kind=='AIServices'] | [0].name" -o tsv)
  [[ -n "$ACCOUNT" ]] || die "No AIServices (Foundry) account in $ATTACH_RG"
  az cognitiveservices account deployment show -g "$ATTACH_RG" -n "$ACCOUNT" --deployment-name "$DEPLOYMENT_NAME" >/dev/null 2>&1 \
    || die "Deployment '$DEPLOYMENT_NAME' not found on $ACCOUNT. Set MCCP_MODEL_DEPLOYMENT to an existing deployment name."
  MODEL=$(az cognitiveservices account deployment show -g "$ATTACH_RG" -n "$ACCOUNT" --deployment-name "$DEPLOYMENT_NAME" --query "properties.model.[name,version]" -o tsv | tr '\t' ' ')
  PROJECT="${MCCP_PROJECT_NAME:-$MCCP_ATTACH_PROJECT_NAME}"
  az resource show -g "$ATTACH_RG" --resource-type Microsoft.CognitiveServices/accounts/projects -n "$ACCOUNT/$PROJECT" >/dev/null 2>&1 \
    || die "Project '$PROJECT' not found on $ACCOUNT. Set MCCP_PROJECT_NAME."
  export MCCP_EXISTING_FOUNDRY_ACCOUNT="$ACCOUNT" MCCP_EXISTING_FOUNDRY_RG="$ATTACH_RG" MCCP_PROJECT_NAME="$PROJECT"
  [[ -n "$LOCATION" ]] || LOCATION=$(az group show -n "$ATTACH_RG" --query location -o tsv)
  ok "ATTACH: $ACCOUNT / project $PROJECT / deployment $DEPLOYMENT_NAME ($MODEL) in $ATTACH_RG — no changes to it except one role assignment"
else
  [[ -n "$LOCATION" ]] || LOCATION="$MCCP_NEW_LOCATION"
  export MCCP_PROJECT_NAME="${MCCP_PROJECT_NAME:-$MCCP_NEW_PROJECT_NAME}"
  M="$MCCP_MODEL_NAME"; V="$MCCP_MODEL_VERSION"; CAP="$MCCP_MODEL_CAPACITY"
  n=$(az cognitiveservices model list -l "$LOCATION" --query "length([?model.name=='$M' && model.version=='$V' && contains(model.skus[].name, 'GlobalStandard')])" -o tsv 2>/dev/null || echo "?")
  if [[ "$n" == "0" ]]; then die "$M $V is not offered as GlobalStandard in $LOCATION. Try --location eastus2/swedencentral or set MCCP_MODEL_NAME/MCCP_MODEL_VERSION."; fi
  [[ "$n" == "?" ]] && warn "Could not list models in $LOCATION; the deployment will tell you if $M $V is unavailable" || ok "$M $V GlobalStandard available in $LOCATION"
  free=$(az cognitiveservices usage list -l "$LOCATION" --query "[?name.value=='OpenAI.GlobalStandard.$M'] | [0].[limit,currentValue]" -o tsv 2>/dev/null | awk '{print $1-$2}')
  if [[ -n "${free:-}" ]]; then (( ${free%.*} >= CAP )) && ok "Quota: ${free%.*}K TPM free, need ${CAP}K" || die "Quota: only ${free%.*}K TPM free for $M; set MCCP_MODEL_CAPACITY lower or request quota"; else warn "Could not read quota for $M"; fi
fi
ok "Gateway region: $LOCATION · identity provider: $IDP · APIM SKU: $SKU"

step "4/8 Compile and lint the Bicep"
az bicep build --file "$MAIN" --stdout >/dev/null && ok "main.bicep compiles"
export MCCP_ALERT_EMAIL="$EMAIL" MCCP_IDENTITY_PROVIDER="$IDP" MCCP_APIM_SKU="$SKU"
az bicep build-params --file "$PARAMS" --stdout >/dev/null && ok "main.bicepparam resolves"
if [[ "$IDP" == "okta" && "${OKTA_ISSUER:-}" == "" ]]; then die "--okta needs OKTA_ISSUER (and OKTA_AUDIENCE) exported"; fi

step "5/8 Resource group"
az group create -n "$RG" -l "$LOCATION" --tags purpose=mccp-demo owner="$EMAIL" -o none && ok "$RG ($LOCATION)"

step "6/8 Validate + what-if"
az deployment group validate -g "$RG" -f "$MAIN" -p "$PARAMS" -o none && ok "ARM validation passed"
az deployment group what-if -g "$RG" -f "$MAIN" -p "$PARAMS" --result-format ResourceIdOnly
[[ $WHATIF_ONLY -eq 1 ]] && { ok "Preview complete: providers/resource group prepared; template resources were not deployed"; exit 0; }
if [[ $ASSUME_YES -ne 1 ]]; then read -r -p "Deploy now? API Management v2 usually takes 5-15 minutes. [y/N] " a; [[ "$a" =~ ^[Yy]$ ]] || exit 0; fi

step "7/8 Deploy"
NAME="mccp-$(date +%Y%m%d%H%M)"
az deployment group create -g "$RG" -n "$NAME" -f "$MAIN" -p "$PARAMS" -o none && ok "Deployment $NAME succeeded"
OUT=$(az deployment group show -g "$RG" -n "$NAME" --query properties.outputs -o json)
val() { python3 -c "import json,sys; print({k.upper():v for k,v in json.load(sys.stdin).items()}['$1']['value'])" <<<"$OUT"; }
APIM_ID=$(val APIM_RESOURCE_ID)
KEY=$(az rest --method post --url "${MCCP_ARM_ENDPOINT}${APIM_ID}/subscriptions/${MCCP_SMOKE_SUBSCRIPTION}/listSecrets?api-version=${APIM_ARM_API_VERSION}" --query primaryKey -o tsv)
ENVF="$ROOT/.env.mccp.azure"
cat > "$ENVF" <<ENV
# Written by demos/mccp-multicloud-control-plane/infra/mccp/deploy.sh on $(date -u +%Y-%m-%dT%H:%MZ). Git-ignored. Loaded automatically by python -m mccp.
MCCP_IDENTITY_PROVIDER=$(val MCCP_IDENTITY_PROVIDER)
APIM_GATEWAY_URL=$(val APIM_GATEWAY_URL)
APIM_RESOURCE_ID=$APIM_ID
APIM_API_PATH=$APIM_API_PATH
APIM_SUBSCRIPTION_KEY=$KEY
FOUNDRY_PROJECT_ENDPOINT=$(val FOUNDRY_PROJECT_ENDPOINT)
FOUNDRY_MODEL_DEPLOYMENT=$(val FOUNDRY_MODEL_DEPLOYMENT)
LOG_ANALYTICS_WORKSPACE_ID=$(val LOG_ANALYTICS_WORKSPACE_ID)
ENV
chmod 600 "$ENVF"
grep -qx ".env.mccp.azure" "$ROOT/.gitignore" 2>/dev/null || echo ".env.mccp.azure" >> "$ROOT/.gitignore"
ok "Wrote $ENVF (subscription key for $MCCP_SMOKE_SUBSCRIPTION included; file is git-ignored)"

step "8/8 Smoke test through the gateway"
TOKEN=$(az account get-access-token --resource "${MCCP_COGNITIVE_SCOPE%/.default}" --query accessToken -o tsv)
GW=$(val APIM_GATEWAY_URL); DEP=$(val FOUNDRY_MODEL_DEPLOYMENT)
mkdir -p "$OUTDIR"; code=000
[[ "$MCCP_SMOKE_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || die "MCCP_SMOKE_ATTEMPTS must be a positive integer"
BODY=$(python3 -c 'import json,os; d={"messages":[{"role":"user","content":os.environ["MCCP_SMOKE_PROMPT"]}],"max_completion_tokens":int(os.environ["MCCP_SMOKE_MAX_TOKENS"])}; r=os.environ["MCCP_REASONING_EFFORT"]; d.update({"reasoning_effort":r} if r else {}); print(json.dumps(d))')
for ((i=1; i<=MCCP_SMOKE_ATTEMPTS; i++)); do
  code=$(curl -sS --connect-timeout "$MCCP_CONNECT_TIMEOUT" --max-time "$MCCP_CHAT_TIMEOUT" -o "$SMOKE" -w '%{http_code}' -X POST "$GW/$APIM_API_PATH/openai/deployments/$DEP/chat/completions?api-version=$FOUNDRY_OPENAI_API_VERSION" \
    -H "Authorization: Bearer $TOKEN" -H "Ocp-Apim-Subscription-Key: $KEY" -H "Content-Type: application/json" \
    -H "x-agent-id: $MCCP_SMOKE_AGENT" -H "x-cloud: azure" -H "x-cost-center: $MCCP_SMOKE_COST_CENTER" \
    -d "$BODY" || echo 000)
  [[ "$code" == "200" ]] && break
  # Only an explicit backend permission-propagation failure is eligible for retry.
  [[ "$code" == "403" ]] && python3 -c 'import json,sys; e=json.load(open(sys.argv[1])).get("error", {}); sys.exit(0 if isinstance(e, dict) and e.get("code") == "PermissionDenied" else 1)' "$SMOKE" \
    || die "Smoke failed with HTTP $code. Inspect $SMOKE privately; do not retry budget/quota failures."
  [[ "$i" == "$MCCP_SMOKE_ATTEMPTS" ]] && break
  warn "Backend permission denied (attempt $i/$MCCP_SMOKE_ATTEMPTS; role propagation may take a few minutes) — retrying in ${MCCP_SMOKE_RETRY_SECONDS}s"; sleep "$MCCP_SMOKE_RETRY_SECONDS"
done
[[ "$code" == "200" ]] || die "Smoke failed after bounded role-propagation retries. Inspect $SMOKE privately."
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["choices"][0]["message"]["content"].strip(), "Empty model response"; assert d["usage"]["total_tokens"] > 0, "Missing model usage"' "$SMOKE" \
  || die "HTTP 200 did not contain a nonempty model response and usage."
ok "HTTP 200 through the gateway; nonempty model content and usage verified."

cat <<NEXT

Next:
  1. Portal → Application Insights $(val APPLICATIONINSIGHTS_NAME): inspect actual gateway telemetry.
  2. PYTHONPATH=src python3 -m mccp call --mode azure --agent $MCCP_SMOKE_AGENT
  3. Automatic kill execution was not deployed. Demonstrate kill/423/revive in local mode only.
  4. Follow docs/mccp/Azure_Live_Demo.md for preflight, presentation, recovery and teardown.
  Cleanup is destructive and requires separate explicit approval of the exact group inventory.
  Paid resources continue billing until removed; there is no automatic cleanup or hard spending cap.
NEXT
