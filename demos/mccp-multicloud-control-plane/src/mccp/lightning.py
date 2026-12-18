"""Short, auditable gateway-only lightning rehearsal. Local mode never uses the network."""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeGuard, cast
from urllib.parse import urlparse

from mccp.config import REPO_ROOT, Settings
from mccp.gateway import GatewayClient, gateway_token
from mccp.killswitch import ApimNamedValueAdapter, Context, csv_add, csv_remove, named_value_request
from mccp.models import KillOrder
from mccp.receipts import azure_token, http_json, utc_now_iso
from mccp.registry import build_inventory, find
from mccp.report import Console

STAGES = ("allow", "kill", "block", "prove", "reset")
JSON_KEYS = (
    "stage", "mode", "simulated", "status", "decision", "enforced_at",
    "backend_called", "tokens_consumed", "backend_calls", "request_id", "receipt", "named_value",
)


class GuardError(RuntimeError):
    """A refused action, reported as exit status 2."""


def az_json(*arguments: str) -> Any:
    result = subprocess.run(
        ["az", *arguments, "--output", "json", "--only-show-errors"],
        capture_output=True, text=True, timeout=Settings.from_env(dotenv=False).cli_timeout, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Azure read failed ({' '.join(arguments[:3])}): {result.stderr.strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Azure CLI did not return JSON") from exc


def _is_json_object(value: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict)


def _is_json_object_list(value: object) -> TypeGuard[list[dict[str, Any]]]:
    return isinstance(value, list) and all(_is_json_object(item) for item in cast(list[object], value))


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read lightning evidence: {path.name}") from exc
    if not _is_json_object(value):
        raise RuntimeError(f"Invalid lightning evidence: {path.name}")
    return value


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _contains(value: str, agent: str) -> bool:
    return agent in value.replace(" ", "").split(",")


def apim_parts(resource_id: str) -> tuple[str, str, str]:
    match = re.fullmatch(
        r"/subscriptions/([^/]+)/resourceGroups/([^/]+)/providers/Microsoft\.ApiManagement/service/([^/]+)",
        resource_id, re.IGNORECASE,
    )
    if not match:
        raise GuardError("APIM_RESOURCE_ID must identify an APIM service")
    return match[1], match[2], match[3]


def foundry_id(settings: Settings) -> str:
    if settings.foundry_account_resource_id:
        if not re.fullmatch(
            r"/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft\.CognitiveServices/accounts/[^/]+",
            settings.foundry_account_resource_id, re.IGNORECASE,
        ):
            raise GuardError("FOUNDRY_ACCOUNT_RESOURCE_ID must identify a Foundry account")
        return settings.foundry_account_resource_id
    endpoint = urlparse(settings.foundry_project_endpoint)
    if endpoint.scheme != "https" or not endpoint.hostname:
        raise GuardError("FOUNDRY_PROJECT_ENDPOINT or FOUNDRY_ACCOUNT_RESOURCE_ID is required")
    match = re.fullmatch(r"([a-zA-Z0-9-]+)\.services\.ai\.azure\.com", endpoint.hostname)
    if not match:
        raise GuardError("Cannot derive Foundry account; set FOUNDRY_ACCOUNT_RESOURCE_ID")
    subscription, group, _ = apim_parts(settings.apim_resource_id)
    return (f"/subscriptions/{subscription}/resourceGroups/{group}"
            f"/providers/Microsoft.CognitiveServices/accounts/{match[1]}")


def portal_lines(settings: Settings, tenant: str = "") -> list[str]:
    if settings.is_local:
        return ["PORTAL  not used in local mode (see backup slide A6)"]
    apim_parts(settings.apim_resource_id)
    if not tenant or not re.fullmatch(r"[a-zA-Z0-9-]+", tenant):
        raise GuardError("Azure account must provide a valid tenantId")
    prefix = f"{settings.portal_url}/#@{tenant}/resource"
    # APIM portal menu routes differ from ARM child-resource names.
    blades = [
        ("T1 named-values  ", settings.apim_resource_id, "apim-policy-properties"),
        ("T2 api-policy    ", settings.apim_resource_id, "apim-apis"),
        ("T3 foundry-json  ", foundry_id(settings), "overview"),
        ("-- backends      ", settings.apim_resource_id, "apim-backend"),
        ("-- subscriptions ", settings.apim_resource_id, "apim-subscriptions"),
        ("-- activity-log  ", settings.apim_resource_id, "eventlogs"),
    ]
    return [f"PORTAL  {label} {prefix}{resource}/{blade}" for label, resource, blade in blades]


class Lightning:
    def __init__(self, settings: Settings, args: argparse.Namespace) -> None:
        self.settings = settings
        self.args = args
        self.agent = args.agent or settings.lightning_agent
        self.user = settings.lightning_user
        self.requester = settings.lightning_requester
        self.prompt = settings.lightning_prompt
        missing = [name for name, value in (
            ("MCCP_LIGHTNING_AGENT", self.agent),
            ("MCCP_LIGHTNING_USER", self.user),
            ("MCCP_LIGHTNING_REQUESTER", self.requester),
            ("MCCP_LIGHTNING_PROMPT", self.prompt),
        ) if not value.strip()]
        if missing:
            raise GuardError("Configure required lightning settings in the demo .env or process environment: "
                             + ", ".join(missing))
        self.directory = settings.artifacts_dir / "lightning"
        self.state_path = self.directory / "state.json"
        self.state = _read_json(self.state_path) if self.state_path.exists() else {}
        self.configuration = {
            "mode": settings.mode, "agent": self.agent, "user": self.user,
            "requester": self.requester, "prompt": self.prompt,
            "apim_resource_id": settings.apim_resource_id, "arm_endpoint": settings.arm_endpoint,
            "apim_api_version": settings.apim_api_version,
            "apim_gateway_url": settings.apim_gateway_url, "apim_api_path": settings.apim_api_path,
            "foundry_project_endpoint": settings.foundry_project_endpoint,
            "foundry_account_resource_id": settings.foundry_account_resource_id,
            "foundry_model_deployment": settings.foundry_model_deployment,
            "foundry_openai_api_version": settings.foundry_openai_api_version,
            "identity_provider": settings.identity_provider, "reasoning_effort": settings.reasoning_effort,
            "cognitive_scope": settings.cognitive_scope,
            "max_tokens": settings.lightning_max_tokens,
        }
        self.rt = None
        if settings.is_local:
            from mccp.cli import local_runtime

            self.rt = local_runtime(settings)
        agents, _ = build_inventory(replace(settings, mode="local"))
        self.record = find(agents, self.agent)
        self.configuration.update(cloud=self.record.cloud, cost_center=self.record.cost_center)
        if self.state and any(self.state.get(key) != value for key, value in self.configuration.items()):
            if args.stage in ("allow", "run", "capture", "preflight"):
                self.state = {}
            else:
                raise RuntimeError("Lightning state belongs to another mode/agent or configuration; "
                                   "start with ALLOW or use fresh MCCP_ARTIFACTS_DIR")
        self.details: dict[str, Any] = {}
        self.last_outcome = ""
        self.needs_reset = False
        self.recovery_value: str | None = None
        self.owned_stop = self.state.get("owned_stop")
        self.arm_accepted_at: float | None = None
        self.preflight_checks: list[str] = []

    def save(self) -> None:
        self.state.update(self.configuration)
        _write_json(self.state_path, self.state)
        if self.rt:
            from mccp.cli import save_local

            save_local(self.rt)

    def result(self, stage: str, **values: Any) -> dict[str, Any]:
        data: dict[str, Any] = dict.fromkeys(JSON_KEYS)
        data.update(stage=stage, mode=self.settings.mode, simulated=self.settings.is_local)
        data.update(values)
        return data

    def read_value(self, name: str = "killed-agents") -> str:
        if self.rt:
            return self.rt.simulator.named_values.get(name)
        status, _, body = http_json(
            "POST", f"{self.settings.arm_endpoint}{self.settings.apim_resource_id}/namedValues/{name}/listValue"
            f"?api-version={self.settings.apim_api_version}",
            {"Authorization": f"Bearer {azure_token()}"},
        )
        if status != 200:
            raise RuntimeError(f"Cannot read {name}: HTTP {status}")
        value = body.get("value") if _is_json_object(body) else None
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"Cannot verify {name}: listValue returned no non-empty value")
        return value

    def resource_group(self) -> str:
        return apim_parts(self.settings.apim_resource_id)[1]

    def scope_guard(self, confirm: bool = True) -> None:
        group = self.resource_group()
        approved = os.environ.get("MCCP_LIGHTNING_RG", self.settings.lightning_rg)
        if group != approved:
            raise GuardError("APIM resource group is not the approved lightning group")
        if confirm and self.args.confirm_rg != group:
            raise GuardError("--confirm-rg must exactly match APIM_RESOURCE_ID and the approved group")
        status, _, resource = http_json(
            "GET", f"{self.settings.arm_endpoint}{self.settings.apim_resource_id}?api-version={self.settings.apim_api_version}",
            {"Authorization": f"Bearer {azure_token()}"},
        )
        if status != 200:
            raise GuardError(f"Cannot verify APIM tag: HTTP {status}")
        tags = resource.get("tags") if _is_json_object(resource) else None
        if not _is_json_object(tags) or tags.get("mccp-demo") != "lightning":
            raise GuardError("APIM tag mccp-demo=lightning is required")

    def guard(self, name: str = "killed-agents", target: str | None = None) -> None:
        if not self.args.authorize:
            raise GuardError("--authorize is required for kill and reset")
        if name != "killed-agents" or (target is not None and target != self.agent):
            raise GuardError("Only killed-agents for the selected --agent may change")
        if not re.fullmatch(r"contoso-[a-z0-9-]+", self.agent):
            raise GuardError("Lightning targets must be synthetic Contoso agent ids")
        if not self.settings.is_local:
            if self.record.cloud != "azure":
                raise GuardError("Live lightning is restricted to synthetic Azure demo agents")
            self.scope_guard()

    def call(self, stage: str) -> dict[str, Any]:
        if stage == "allow":
            self.state.pop("calls", None)
            self.state.pop("receipt", None)
            self.save()
        if self.rt:
            response = self.rt.call(self.agent, self.user, self.prompt, max_tokens=self.settings.lightning_max_tokens)
        else:
            response = GatewayClient(self.settings).chat(
                self.record, gateway_token(self.settings), self.prompt, user_id=self.user, max_tokens=self.settings.lightning_max_tokens,
            )
        self.details = response.body
        self.last_outcome = response.outcome
        decision = response.decision
        enforced = response.enforced_at
        step = response.policy_step
        backend = response.backend_called
        tokens = response.tokens_consumed
        if tokens is None and response.status == 200:
            tokens = response.body.get("usage", {}).get("total_tokens")
        if backend is False:
            tokens = 0
        result = self.result(
            stage, status=response.status, decision=decision or None, enforced_at=enforced or None,
            backend_called=backend, tokens_consumed=tokens,
            backend_calls=self.rt.simulator.backend_calls if self.rt else None,
            request_id=response.request_id or None,
        )
        entry = {"result": result, "policy_step": step, "timestamp": utc_now_iso(),
                 "recorded_ns": time.time_ns(), "prompt": self.prompt, "user": self.user}
        if stage == "allow":
            self.check_call(result, 200)
            self.state["calls"] = [entry]
        elif stage == "block":
            calls = self.state.get("calls", [])
            self.state["calls"] = [calls[0], entry] if calls else [entry]
        self.save()
        return result

    def mutate(self, revive: bool = False) -> dict[str, Any]:
        self.guard()
        from mccp.cli import receipt_writer

        writer = receipt_writer(self.settings)
        context = Context(self.settings, writer, True, self.rt.simulator if self.rt else None, utc_now_iso(),
                          requested_by=self.requester)
        if not self.rt:
            return self.mutate_azure(context, revive)
        order = KillOrder("agent", self.agent, "lightning gateway-only rehearsal", self.requester, revive=revive)
        if not revive:
            current = self.read_value()
            if _contains(current, self.agent):
                raise GuardError("Agent is already killed; reset explicitly instead of claiming an existing kill")
            self.recovery_value = csv_add(current, self.agent)
            self.needs_reset = True
        receipt = ApimNamedValueAdapter().apply(order, self.record, context)[0]
        if receipt.status not in ("APPLIED", "SIMULATED"):
            if not revive:
                self.needs_reset = False
            raise RuntimeError(f"Named-value change failed: HTTP {receipt.detail.get('http_status')}")
        self.state["receipt"] = {"path": receipt.path, "recorded_ns": time.time_ns()}
        self.save()
        value = self.read_value()
        if value != receipt.detail["new"]:
            raise RuntimeError("Named-value read-back does not match the applied value")
        if revive:
            self.needs_reset = False
        self.details = receipt.detail
        return self.result(
            "reset" if revive else "kill", status=receipt.status, receipt=receipt.path, named_value=value,
        )

    def named_value_snapshot(self) -> tuple[str, str, dict[str, Any]]:
        url = (f"{self.settings.arm_endpoint}{self.settings.apim_resource_id}"
               f"/namedValues/killed-agents?api-version={self.settings.apim_api_version}")
        headers = {"Authorization": f"Bearer {azure_token()}"}
        status, response_headers, body = http_json("GET", url, headers)
        etag = next((v for k, v in response_headers.items() if k.lower() == "etag"), "")
        properties = body.get("properties") if _is_json_object(body) else None
        if status != 200 or not etag or not _is_json_object(properties):
            raise GuardError(f"Cannot safely read killed-agents metadata/ETag (HTTP {status})")
        if properties.get("secret") is not False or properties.get("keyVault"):
            raise GuardError("Lightning requires a non-secret, non-Key-Vault killed-agents value")
        value = self.read_value()
        status, final_headers, _ = http_json("GET", url, headers)
        final_etag = next((v for k, v in final_headers.items() if k.lower() == "etag"), "")
        if status != 200 or final_etag != etag:
            raise GuardError("killed-agents changed while reading; no write performed")
        return etag, value, properties

    def await_arm_update(self, status: int, headers: dict[str, str], body: Any) -> str:
        lower = {k.lower(): v for k, v in headers.items()}
        etag = lower.get("etag", "")
        properties = body.get("properties", {}) if _is_json_object(body) else {}
        provisioning = properties.get("provisioningState", "") if _is_json_object(properties) else ""
        if not isinstance(provisioning, str):
            raise RuntimeError("ARM update returned malformed provisioning state")
        location = lower.get("location", "")
        operation = lower.get("azure-asyncoperation", "")
        pending = (status == 202 or provisioning.lower() in ("inprogress", "updating", "accepted", "running")
                   or (not etag and bool(location or operation)))
        if status not in (200, 201, 202):
            raise RuntimeError(f"Named-value change failed: HTTP {status}; inspect Azure state before recovery")
        if not pending and provisioning.lower() in ("failed", "canceled", "cancelled"):
            raise RuntimeError(f"ARM named-value update {provisioning}")
        if pending:
            poll_url = location or operation
            parsed, arm = urlparse(poll_url), urlparse(self.settings.arm_endpoint)
            if (not poll_url or parsed.scheme != "https" or parsed.netloc != arm.netloc
                    or not parsed.path.lower().startswith(self.settings.apim_resource_id.lower() + "/")):
                raise GuardError("Pending ARM update has no trusted operation URL; no automatic reset is safe")
            deadline = time.monotonic() + self.settings.lightning_arm_timeout
            state = "InProgress"
            for _ in range(60):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                status, result_headers, result = http_json(
                    "GET", poll_url, {"Authorization": f"Bearer {azure_token()}"},
                    timeout=min(self.settings.http_timeout, remaining),
                )
                if status not in (200, 201, 202):
                    raise RuntimeError(f"ARM operation check failed: HTTP {status}; completion is unknown")
                state = result.get("status", "") if _is_json_object(result) else ""
                result_properties = result.get("properties", {}) if _is_json_object(result) else {}
                if not state and _is_json_object(result_properties):
                    state = result_properties.get("provisioningState", "")
                if not isinstance(state, str):
                    raise RuntimeError("ARM operation returned malformed completion state")
                if state.lower() in ("failed", "canceled", "cancelled"):
                    raise RuntimeError(f"ARM named-value update {state}")
                if status != 202 and (state.lower() == "succeeded" or (location and not state)):
                    etag = next((v for k, v in result_headers.items() if k.lower() == "etag"), etag)
                    break
                time.sleep(min(self.settings.lightning_arm_poll_interval, max(0, deadline - time.monotonic())))
            else:
                raise RuntimeError("ARM named-value update exceeded bounded polling; no automatic reset is safe")
            if status == 202 or (state and state.lower() != "succeeded") or time.monotonic() >= deadline:
                raise RuntimeError("ARM named-value update completion is unknown; no automatic reset is safe")
        if not etag:
            raise GuardError("ARM update returned no ownership ETag; inspect the demo stop before recovery")
        return etag

    def mutate_azure(self, context: Context, revive: bool) -> dict[str, Any]:
        etag, current, properties = self.named_value_snapshot()
        if revive:
            if (not _is_json_object(self.owned_stop) or self.owned_stop.get("etag") != etag
                    or self.owned_stop.get("value") != current
                    or self.owned_stop.get("resource_id") != self.settings.apim_resource_id):
                raise GuardError("RESET refused: current stop/version is not owned by this rehearsal; no PUT performed")
        elif _contains(current, self.agent):
            raise GuardError("Agent is already killed; no new stop is owned by this rehearsal")
        new = csv_remove(current, self.agent) if revive else csv_add(current, self.agent)
        request = named_value_request(self.settings, "killed-agents", new)
        request["headers"] = {"If-Match": etag}
        request["body"]["properties"] = {key: value for key, value in properties.items()
                                         if key in ("displayName", "secret", "tags")}
        request["body"]["properties"]["value"] = new
        authorization = {"Authorization": f"Bearer {azure_token()}", "If-Match": etag}
        if not revive:
            self.needs_reset = True
            self.owned_stop = None
        # Recovery is armed at the send boundary, never while doing preliminary reads.
        status, headers, body = http_json("PUT", request["url"], authorization, request["body"])
        self.arm_accepted_at = time.monotonic()
        if not revive and 400 <= status < 500:
            self.needs_reset = False
        owned_etag = self.await_arm_update(status, headers, body)
        self.owned_stop = None if revive else {
            "resource_id": self.settings.apim_resource_id, "etag": owned_etag, "value": new,
        }
        if revive:
            self.needs_reset = False
            self.state.pop("owned_stop", None)
        else:
            self.state["owned_stop"] = self.owned_stop
        self.save()
        actual_etag, value, _ = self.named_value_snapshot()
        if actual_etag != owned_etag or value != new:
            raise GuardError("Named-value read-back/version differs from this write; no automatic rollback is safe")
        detail = {
            "named_value": "killed-agents", "previous": current, "new": new,
            "http_status": status, "etag": owned_etag,
            "authorization_kind": "demo-operator-confirmation; not independent approval",
            "resource_id": self.settings.apim_resource_id,
        }
        receipt = context.receipt(
            action="revive" if revive else "kill", enforcement_point="apim-named-value",
            target=self.agent, status="APPLIED", request=request, detail=detail,
        )
        self.state["receipt"] = {"path": receipt.path, "recorded_ns": time.time_ns()}
        self.save()
        self.details = receipt.detail
        return self.result("reset" if revive else "kill", status="APPLIED", receipt=receipt.path, named_value=value)

    def prove(self) -> dict[str, Any]:
        calls = self.state.get("calls", [])
        if len(calls) != 2 or [c["result"]["stage"] for c in calls] != ["allow", "block"]:
            raise RuntimeError("PROVE requires a preceding ALLOW and BLOCK in the same artifacts directory")
        before, after = (c["result"] for c in calls)
        self.check_call(before, 200)
        self.check_call(after, 423)
        value = self.read_value()
        if (before["status"] != 200 or after["status"] != 423 or after["decision"] != "agent_killed"
                or after["enforced_at"] != "gateway-inbound" or str(calls[1]["policy_step"]) != "5"
                or after["backend_called"] is not False or after["tokens_consumed"] != 0
                or not _contains(value, self.agent)):
            raise RuntimeError("PROVE failed: missing or inconsistent gateway rejection evidence")
        if self.rt and (before["backend_calls"] is None or before["backend_calls"] != after["backend_calls"]):
            raise RuntimeError("PROVE failed: blocked request changed the backend counter")
        reference = self.state.get("receipt", {})
        external = (not reference or reference["recorded_ns"] <= calls[0]["recorded_ns"]
                    or not Path(reference["path"]).is_file())
        if external and self.rt:
            raise RuntimeError("PROVE requires a verified kill receipt")
        if not external:
            receipt = _read_json(Path(reference["path"]))
            if (receipt.get("target") != self.agent or receipt.get("action") != "kill"
                    or receipt.get("mode") != self.settings.mode
                    or receipt.get("status") != ("SIMULATED" if self.rt else "APPLIED")
                    or receipt.get("detail", {}).get("requested_by") != self.requester
                    or receipt.get("detail", {}).get("named_value") != "killed-agents"
                    or receipt.get("detail", {}).get("new") != value):
                raise RuntimeError("PROVE failed: receipt does not match the current kill")
        self.details = {"before": before["backend_calls"], "after": after["backend_calls"], "external": external}
        if not self.rt:
            self.details["gateway_log"] = self.gateway_log(after["request_id"])
            if external:
                self.details["gateway_log"] = self.details["gateway_log"].replace(
                    "response headers and receipt are the proof", "response headers and named-value read-back are the proof",
                )
        return self.result("prove", **{k: v for k, v in after.items() if k not in ("stage", "mode", "simulated")},
                           ) | {"status": "evidence", "named_value": value, "receipt": None if external else reference["path"]}

    def gateway_log(self, request_id: str) -> str:
        if not self.settings.log_analytics_workspace_id:
            return "gateway log: unavailable (LOG_ANALYTICS_WORKSPACE_ID missing; VALIDATE)"
        query = (REPO_ROOT / "infra/mccp/kql/lightning_prove.kql").read_text(encoding="utf-8")
        try:
            rows = az_json("monitor", "log-analytics", "query", "-w", self.settings.log_analytics_workspace_id,
                           "--analytics-query", query)
        except RuntimeError as exc:
            return f"gateway log: unavailable (query failed; VALIDATE): {exc}"
        if not _is_json_object_list(rows):
            raise RuntimeError("Unexpected gateway log query shape; VALIDATE workspace schema")
        for row in rows:
            if str(row.get("CorrelationId", "")).lower() == request_id.lower():
                required = {"ResponseCode", "BackendResponseCode", "BackendTime"}
                if not required.issubset(row):
                    raise RuntimeError("Gateway log columns missing; VALIDATE workspace schema")
                backend = row["BackendResponseCode"]
                if str(row["ResponseCode"]) != "423" or backend not in (None, "", "None", 0, "0"):
                    raise RuntimeError("Gateway log contradicts the expected pre-backend rejection")
                if row["BackendTime"] in (None, "", "None"):
                    return "gateway log: unavailable (BackendTime not recorded; VALIDATE)"
                if float(row["BackendTime"]) != 0:
                    raise RuntimeError("Gateway log contradicts the expected pre-backend rejection")
                return "gateway log: ResponseCode=423 BackendResponseCode=(none) BackendTime=0"
        return "gateway log: pending ingestion (response headers and receipt are the proof)"

    def preflight(self) -> dict[str, Any]:
        if self.rt:
            if _contains(self.read_value(), self.agent):
                raise RuntimeError("Agent already killed; use a fresh MCCP_ARTIFACTS_DIR or lightning reset")
            return self.result("preflight", status="PREFLIGHT OK")
        az_json("account", "show")
        self.scope_guard(confirm=False)
        self.portal_checks()
        group = self.resource_group()
        if not az_json("group", "exists", "--name", group):
            raise RuntimeError("Demo resource group does not exist")
        az_json("resource", "show", "--ids", self.settings.apim_resource_id)
        foundry = az_json("resource", "show", "--ids", foundry_id(self.settings))
        if foundry.get("properties", {}).get("disableLocalAuth") is not True:
            raise RuntimeError("Foundry disableLocalAuth must be true; direct-key bypass is not disabled")
        self.preflight_checks.append("bypass: key-auth disabled; VALIDATE runtime Entra grants and direct endpoints")
        if self.read_value() != "none" or self.read_value("killswitch-global") != "false":
            raise RuntimeError("Preflight requires killed-agents=none and killswitch-global=false")
        response = self.call("allow")
        self.check_call(response, 200)
        return self.result("preflight", status="PREFLIGHT OK")

    def portal_checks(self) -> None:
        status, _, _ = http_json(
            "GET", f"{self.settings.arm_endpoint}{self.settings.apim_resource_id}/namedValues/killed-agents"
            f"?api-version={self.settings.apim_api_version}", {"Authorization": f"Bearer {azure_token()}"},
        )
        readable = status == 200
        self.preflight_checks.append(f"portal-read: {'ok' if readable else 'missing'}")
        editable = False
        warning = ""
        try:
            principal = az_json("ad", "signed-in-user", "show", "--query", "id")
            if not isinstance(principal, str) or not principal:
                raise RuntimeError("Signed-in object id is unavailable")
            roles = az_json("role", "assignment", "list", "--assignee", principal,
                            "--scope", self.settings.apim_resource_id, "--include-inherited")
            if not _is_json_object_list(roles):
                raise RuntimeError("Role assignment response is not a list of objects")
            allowed = {"Owner", "Contributor", "API Management Service Contributor"}
            editable = any(
                role.get("roleDefinitionName") in allowed and not role.get("condition") and role.get("scope")
                and (role["scope"].lower() == self.settings.apim_resource_id.lower()
                     or self.settings.apim_resource_id.lower().startswith(role["scope"].lower().rstrip("/") + "/"))
                for role in roles
            )
        except RuntimeError as exc:
            warning = f"portal-edit warning: {exc}"
        self.preflight_checks.append("portal-edit: ok" if editable else "portal-edit: missing (fallback unavailable)")
        if warning:
            self.preflight_checks.append(warning)
        if not readable:
            raise RuntimeError(f"Named-value portal read failed: HTTP {status}")

    def execute(self, stage: str) -> dict[str, Any]:
        if stage == "allow":
            return self.call(stage)
        if stage == "block":
            return self.wait_for_call(stage, 423, time.monotonic())
        if stage == "kill":
            return self.mutate()
        if stage == "reset":
            started = time.monotonic()
            result = self.mutate(revive=True)
            detail = self.details
            verification = self.wait_for_call("verify", 200, started)
            self.details = detail
            self.check_call(verification, 200)
            return result | {"status": 200, "decision": verification["decision"]}
        if stage == "prove":
            return self.prove()
        if stage == "preflight":
            return self.preflight()
        raise RuntimeError(f"{stage} is not implemented yet")

    def wait_for_call(self, stage: str, status: int, started: float) -> dict[str, Any]:
        for attempt in range(5):
            result = self.call(stage)
            elapsed = time.monotonic() - started
            if result["status"] == status:
                self.check_call(result, status)
                if not self.rt:
                    _write_json(self.directory / f"{stage}-verification.json",
                                {"elapsed_seconds": elapsed, "requests": attempt + 1})
                    if elapsed >= 60:
                        raise RuntimeError(f"{stage} verification exceeded 60 seconds")
                return result
            transient = 200 if status == 423 else 423
            if self.rt or self.last_outcome == "budget_blocked" or result["status"] != transient:
                self.check_call(result, status)
            self.check_call(result, transient)
            if attempt == 4 or elapsed >= 55:
                raise RuntimeError(f"{stage} did not reach HTTP {status} within five bounded probes")
            time.sleep(5)
        raise RuntimeError(f"{stage} verification did not complete")

    @staticmethod
    def check_call(result: dict[str, Any], status: int) -> None:
        if result["status"] != status:
            raise RuntimeError(f"Expected HTTP {status}, received HTTP {result['status']}")
        if status == 200:
            if result["decision"] != "allowed" or result["backend_called"] is not True:
                raise RuntimeError("ALLOW response lacks the deployed gateway evidence headers")
        elif (result["decision"] != "agent_killed" or result["enforced_at"] != "gateway-inbound"
              or result["backend_called"] is not False or result["tokens_consumed"] != 0):
            raise RuntimeError("BLOCK response lacks verified pre-backend policy evidence")

    def measure(self) -> dict[str, Any]:
        if self.rt:
            raise GuardError("measure requires --mode azure")
        self.guard()
        with self.recovery():
            self.mutate()
            start = self.arm_accepted_at
            assert start is not None
            seconds = None
            polls = 0
            for polls in range(1, 7):
                if polls > 1:
                    time.sleep(5)
                response = self.call("poll")
                if self.last_outcome == "budget_blocked":
                    raise RuntimeError("Foundry budget blocked; no retries permitted")
                if response["status"] == 423:
                    self.check_call(response, 423)
                    seconds = round(time.monotonic() - start, 3)
                    break
                self.check_call(response, 200)
            _write_json(self.directory / "propagation.json", {"propagation_seconds": seconds, "polls": polls})
            if seconds is None:
                raise RuntimeError("Kill did not propagate within six bounded probes")
            self.execute("reset")
            return self.result("measure", status=f"propagation_seconds={seconds}")

    def cleanup(self) -> None:
        if self.needs_reset:
            if self.rt and self.read_value() != self.recovery_value:
                raise GuardError("Recovery refused: stop state changed or is not owned by this rehearsal")
            if not self.rt and not self.owned_stop:
                raise GuardError("Recovery refused: ARM completion/ownership is unknown; inspect the demo stop")
            try:
                if self.last_outcome == "budget_blocked":
                    self.mutate(revive=True)
                    print("Owned stop reset; inference verification skipped because Foundry budget is blocked. Do not retry.",
                          file=sys.stderr)
                else:
                    self.execute("reset")
            except (RuntimeError, OSError, ValueError) as exc:
                print("RECOVERY FAILED: inspect the demo stop and owned version before attempting lightning reset; "
                      f"{exc}", file=sys.stderr)
                raise

    @contextmanager
    def recovery(self, reset_on_success: bool = True):
        def interrupted(signum: int, frame: Any) -> None:
            raise KeyboardInterrupt

        previous = signal.signal(signal.SIGINT, interrupted)
        atexit.register(self.cleanup)
        completed = False
        try:
            yield
            completed = True
        except (RuntimeError, OSError, ValueError, KeyboardInterrupt) as exc:
            print(f"LIGHTNING FAILED: {exc or 'interrupted'}", file=sys.stderr)
            raise
        finally:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                if reset_on_success or not completed:
                    self.cleanup()
            finally:
                atexit.unregister(self.cleanup)
                signal.signal(signal.SIGINT, previous)

    def text(self, data: dict[str, Any]) -> str:
        stage = data["stage"]
        mark = "[SIMULATED]" if self.settings.is_local else "[LIVE]"
        count, tokens = data["backend_calls"], data["tokens_consumed"]
        status, decision = data["status"], data["decision"]
        request = data["request_id"]
        if stage == "allow":
            if self.rt:
                return (f"[ALLOW]  agent={self.agent}  user={self.user}\n"
                        f"HTTP {status} allowed · decision={decision} · enforced_at=- · backend_called=true\n"
                        f"tokens_consumed={tokens} · backend_calls={count} · {mark}")
            content = self.details.get("choices", [{}])[0].get("message", {}).get("content", "")
            return (f"[ALLOW]  agent={self.agent}  gateway={urlparse(self.settings.apim_gateway_url).netloc}\n"
                    f"HTTP {status} allowed · decision={decision} · backend_called=true · model={self.details.get('model', '-')}\n"
                    f"content={json.dumps(content)} · tokens_consumed={tokens} · request_id={request} · {mark}")
        if stage in ("kill", "reset"):
            previous, new = self.details["previous"], self.details["new"]
            verb = "SIMULATED" if self.rt else "APPLIED"
            if stage == "reset":
                return (f"[RESET]  {verb} apim-named-value  killed-agents: {previous} → {new}\n"
                        f"verify: HTTP 200 allowed · {mark}")
            line = f"[ACTIVATE] gateway kill list · scope=agent · target={self.agent}"
            if not self.rt:
                line += f" · rg={self.args.confirm_rg}"
            line += f"\n{verb:<9} apim-named-value  killed-agents: {previous} → {new}"
            if self.rt:
                line += f"\nrequested_by={self.requester} · receipt={data['receipt']}"
            else:
                line += (f"  (ARM PUT {self.details['http_status']})\n"
                         f"read-back: killed-agents={data['named_value']} · receipt={data['receipt']}")
            return line
        if stage == "block":
            line = f"[BLOCK]  agent={self.agent}  (same request as ALLOW)\nHTTP {status} {decision} · "
            if self.rt:
                return (line + f"decision={decision} · enforced_at={data['enforced_at']}/step-5\n"
                        f"backend_called={str(data['backend_called']).lower()} · tokens_consumed={tokens} · "
                        f"backend_calls={count} (unchanged) · {mark}")
            return (line + f"x-mccp-decision={decision} · x-mccp-enforced-at={data['enforced_at']}\n"
                    f"backend_called={str(data['backend_called']).lower()} · tokens_consumed={tokens} · request_id={request} · {mark}")
        if stage == "prove":
            if self.rt:
                return (f"EVIDENCE  request #2 · agent={self.agent} · status=423\n"
                        f"decision=agent_killed · rule=killed-agents (policy step 5) · named value read-back={data['named_value']}\n"
                        f"backend_calls: before={self.details['before']} after={self.details['after']} (Δ0) · receipt verified · {mark}")
            text = (f"EVIDENCE  request_id={request} · status=423 · x-mccp-decision=agent_killed\n"
                    f"named value read-back (ARM listValue): killed-agents={data['named_value']}\n"
                    f"{self.details.get('gateway_log', 'gateway log: not queried')} · {mark}")
            if self.details.get("external"):
                text += "\nreceipt: none (applied outside the CLI, e.g. Azure portal)"
            return text
        if stage == "preflight":
            return "\n".join([*self.preflight_checks, str(status)]) + (" · [SIMULATED]" if self.rt else "")
        return str(status) + (" · [SIMULATED]" if self.rt else "")

    def sequence(self, console: Console, capture: bool = False) -> list[dict[str, Any]]:
        # Local orchestration authorizes only the simulated named-value adapter.
        if self.rt:
            self.args.authorize = True
        else:
            self.guard()
        started = time.monotonic()
        results: list[dict[str, Any]] = []
        captured: list[str] = []
        for index, stage in enumerate(STAGES, 1):
            if index > 1 and self.args.step:
                input("Press Enter for the next stage...")
            result = self.execute(stage)
            expected = {"allow": 200, "kill": "SIMULATED" if self.rt else "APPLIED",
                        "block": 423, "prove": "evidence", "reset": 200}[stage]
            if result["status"] != expected:
                raise RuntimeError(f"{stage.upper()} expected {expected}, received {result['status']}")
            if stage in ("allow", "block"):
                self.check_call(result, 200 if stage == "allow" else 423)
            results.append(result)
            text = self.text(result)
            if capture:
                directory = self.directory / self.settings.mode
                directory.mkdir(parents=True, exist_ok=True)
                base = directory / f"{index:02d}-{stage}"
                base.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
                _write_json(base.with_suffix(".json"), result)
                captured.append(f"## {stage.upper()}\n\n```text\n{text}\n```\n")
            if self.args.format != "json":
                console.print(text)
        elapsed = time.monotonic() - started
        if capture:
            (self.directory / self.settings.mode / "fallback.md").write_text("\n".join(captured), encoding="utf-8")
        if self.args.format == "json":
            console.print(json.dumps(results))
        else:
            console.print(f"elapsed_seconds={elapsed:.3f}" + (" · [SIMULATED]" if self.rt else ""))
        return results


def cmd_lightning(args: argparse.Namespace, settings: Settings, console: Console) -> int:
    try:
        if args.step and args.format == "json":
            raise GuardError("--step requires text format; JSON output must not contain interactive prompts")
        if args.stage == "portal":
            tenant = "" if settings.is_local else az_json("account", "show").get("tenantId", "")
            lines = portal_lines(settings, tenant)
            data: dict[str, Any] = dict.fromkeys(JSON_KEYS)
            data.update(stage="portal", mode=settings.mode, simulated=settings.is_local, status=lines)
            console.print(json.dumps(data) if args.format == "json" else "\n".join(lines))
            return 0
        demo = Lightning(settings, args)
        if args.stage in ("run", "capture"):
            with demo.recovery():
                demo.sequence(console, capture=args.stage == "capture")
        elif args.stage == "kill":
            with demo.recovery(reset_on_success=False):
                result = demo.execute("kill")
                console.print(json.dumps(result) if args.format == "json" else demo.text(result))
        else:
            try:
                result = demo.measure() if args.stage == "measure" else demo.execute(args.stage)
            except RuntimeError:
                if args.stage == "preflight":
                    for check in demo.preflight_checks:
                        console.print(check)
                raise
            if args.stage in ("allow", "block"):
                demo.check_call(result, 200 if args.stage == "allow" else 423)
            console.print(json.dumps(result) if args.format == "json" else demo.text(result))
        return 0
    except GuardError as exc:
        console.print(f"REFUSED: {exc}")
        return 2
    except KeyboardInterrupt:
        console.print("Interrupted. Check guarded recovery output and reset verification before leaving.")
        return 130
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Lightning operation failed: {exc}") from exc
