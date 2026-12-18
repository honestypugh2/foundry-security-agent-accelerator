"""Client for the APIM AI gateway (OpenAI-compatible chat completions).

Local mode routes requests to PolicySimulator; azure mode POSTs to APIM_GATEWAY_URL.
Every call carries x-agent-id, x-cloud, x-cost-center and an Okta (or Entra) bearer token.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from mccp.config import Settings
from mccp.models import AgentRecord
from mccp.policy_sim import SUBSCRIPTION_HEADER, GatewayRequest, PolicySimulator
from mccp.receipts import http_json

OUTCOMES: dict[int, str] = {
    200: "allowed",
    401: "unauthenticated",
    403: "forbidden_or_quota",
    423: "killed",
    429: "throttled",
    503: "global_kill",
}


@dataclass
class CallResult:
    status: int
    outcome: str
    agent_id: str
    user_id: str
    remaining_tokens: int | None = None
    agent_remaining_quota: int | None = None
    user_remaining_quota: int | None = None
    tokens_consumed: int | None = None
    retry_after: int | None = None
    budget_cause: str = ""
    error: str = ""
    decided_by: str = ""
    body: dict[str, Any] = field(default_factory=dict[str, Any])
    simulated: bool = True
    decision: str = ""
    enforced_at: str = ""
    policy_step: str = ""
    request_id: str = ""
    backend_called: bool | None = None


def _int(headers: dict[str, str], name: str) -> int | None:
    lower = {k.lower(): v for k, v in headers.items()}
    value = lower.get(name.lower())
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def parse_response(status: int, headers: dict[str, str], body: Any, agent_id: str, user_id: str, simulated: bool, decided_by: str = "") -> CallResult:
    body = cast(dict[str, Any], body) if isinstance(body, dict) else {"raw": body}
    err = body.get("error", "")
    if isinstance(err, dict):  # OpenAI-style {"error": {"code": ...}}
        error = cast(dict[str, Any], err)
        err = error.get("code") or error.get("message", "")
    # Budget decisions are not transient throttles, even when Retry-After is present.
    budget_cause = {k.lower(): v for k, v in headers.items()}.get("x-ms-budget-cause", "")
    outcome = "budget_blocked" if status == 429 and budget_cause else OUTCOMES.get(status, "error")
    evidence = {k.lower(): v for k, v in headers.items()}
    decision = evidence.get("x-mccp-decision", "")
    enforced_at = evidence.get("x-mccp-enforced-at", "")
    policy_step = evidence.get("x-mccp-policy-step", "")
    request_id = evidence.get("x-mccp-request-id", "")
    expected = {
        "agent_identity_mismatch": (403, "3"),
        "global_kill_switch": (503, "4"),
        "agent_killed": (423, "5"),
        "user_killed": (423, "5b"),
    }.get(decision)
    verified_rejection = bool(
        expected == (status, policy_step) and enforced_at == "gateway-inbound" and request_id and err == decision
    )
    backend_called = False if verified_rejection else (
        True if status == 200 and decision == "allowed" else None
    )
    if simulated and decided_by and decided_by != "on-error":
        backend_called = decided_by == "backend:foundry-openai"
    return CallResult(
        status=status,
        outcome=outcome,
        agent_id=agent_id,
        user_id=user_id,
        remaining_tokens=_int(headers, "x-remaining-tokens"),
        agent_remaining_quota=_int(headers, "x-agent-remaining-quota-tokens"),
        user_remaining_quota=_int(headers, "x-user-remaining-quota-tokens"),
        tokens_consumed=0 if backend_called is False else _int(headers, "x-tokens-consumed"),
        retry_after=None if outcome == "budget_blocked" else _int(headers, "Retry-After"),
        budget_cause=budget_cause,
        error=str(err),
        decided_by=decided_by,
        body=body,
        simulated=simulated,
        decision=decision,
        enforced_at=enforced_at,
        policy_step=policy_step,
        request_id=request_id,
        backend_called=backend_called,
    )


def azure_chat_body(prompt: str, max_tokens: int, reasoning_effort: str | None = None) -> dict[str, Any]:
    """Request body for the live gateway. gpt-5 family (reasoning) models reject max_tokens and take
    max_completion_tokens; reasoning tokens count against it, so keep reasoning_effort low for short answers."""
    if reasoning_effort is None:
        reasoning_effort = Settings.from_env(dotenv=False).reasoning_effort
    body: dict[str, Any] = {"messages": [{"role": "user", "content": prompt}], "max_completion_tokens": max_tokens}
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    return body


def gateway_token(settings: Settings, explicit: str = "") -> str:
    """Bearer token for the live gateway: --token wins; else Entra (az login / managed identity) or Okta,
    matching the identityProvider the gateway was deployed with."""
    if explicit:
        return explicit
    if settings.identity_provider == "okta":
        from mccp.okta import OktaClient
        return OktaClient(settings).client_credentials_token()["access_token"]
    from mccp.receipts import azure_token
    return azure_token(settings.cognitive_scope)


class GatewayClient:
    def __init__(self, settings: Settings, simulator: PolicySimulator | None = None) -> None:
        self.settings = settings
        self.simulator = simulator

    def headers_for(self, agent: AgentRecord, token: str) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {token}",
            "x-agent-id": agent.agent_id,
            "x-cloud": agent.cloud,
            "x-cost-center": agent.cost_center,
        }
        if self.settings.apim_subscription_key:
            h["Ocp-Apim-Subscription-Key"] = self.settings.apim_subscription_key
        return h

    def chat(self, agent: AgentRecord, token: str, prompt: str, user_id: str = "", max_tokens: int | None = None,
             header_overrides: dict[str, str] | None = None) -> CallResult:
        if max_tokens is None:
            max_tokens = self.settings.max_tokens
        deployment = self.settings.foundry_model_deployment
        body = {"model": deployment, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens}
        if not self.settings.is_local:
            body = azure_chat_body(prompt, max_tokens, self.settings.reasoning_effort)
        headers = {**self.headers_for(agent, token), **(header_overrides or {})}
        if self.settings.is_local:
            if self.simulator is None:
                raise RuntimeError("local mode needs a PolicySimulator")
            if agent.apim_subscription_id:
                headers.setdefault(SUBSCRIPTION_HEADER, agent.apim_subscription_id)
            resp = self.simulator.handle(GatewayRequest(headers=headers, body=body))
            return parse_response(resp.status, resp.headers, resp.body, resp.agent_id or agent.agent_id, resp.user_id or user_id, True, resp.decided_by)
        if not self.settings.apim_gateway_url:
            raise RuntimeError("APIM_GATEWAY_URL is not set")
        # Path matches infra/mccp/modules/apim.bicep: API path "ai/openai" + operation /deployments/{id}/chat/completions.
        url = (f"{self.settings.apim_gateway_url}/{self.settings.apim_api_path}/openai/deployments/{deployment}"
               f"/chat/completions?api-version={self.settings.foundry_openai_api_version}")
        status, resp_headers, resp_body = http_json("POST", url, headers, body, timeout=self.settings.chat_timeout)
        return parse_response(status, resp_headers, resp_body, agent.agent_id, user_id, False, "apim")
