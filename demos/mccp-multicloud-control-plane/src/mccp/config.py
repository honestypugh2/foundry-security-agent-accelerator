"""Runtime settings; non-secret defaults live only in the shipped .env.example."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field, fields, replace
from functools import cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"Invalid dotenv entry in {path.name}")
        values[key.strip().removeprefix("export ").strip()] = value.strip().strip('"').strip("'")
    return values


@cache
def _defaults() -> dict[str, str]:
    path = REPO_ROOT / ".env.example"
    if not path.is_file():
        path = Path(__file__).with_name(".env.example")
    return _read_dotenv(path)


def default_value(name: str) -> str:
    try:
        return _defaults()[name]
    except KeyError as exc:
        raise ValueError(f"Missing {name} in .env.example") from exc


def _text(name: str) -> str:
    return field(default_factory=lambda: default_value(name), metadata={"env": name})


def _integer(name: str) -> int:
    return field(default_factory=lambda: int(default_value(name)), metadata={"env": name})


def _number(name: str) -> float:
    return field(default_factory=lambda: float(default_value(name)), metadata={"env": name})


def _resolve_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else REPO_ROOT / path


def _path(name: str) -> Path:
    return field(default_factory=lambda: _resolve_path(default_value(name)), metadata={"env": name})


def load_dotenv(path: Path | None = None) -> None:
    """Load private overrides without overwriting existing process environment."""
    path = path or REPO_ROOT / ".env"
    if path.is_file():
        for key, value in _read_dotenv(path).items():
            os.environ.setdefault(key, value)


@dataclass
class Settings:
    """Direct construction uses safe example defaults; from_env adds private overrides."""

    mode: str = "local"
    apim_gateway_url: str = _text("APIM_GATEWAY_URL")
    apim_resource_id: str = _text("APIM_RESOURCE_ID")
    apim_api_path: str = _text("APIM_API_PATH")
    apim_subscription_key: str = _text("APIM_SUBSCRIPTION_KEY")
    apim_api_version: str = _text("APIM_ARM_API_VERSION")
    arm_endpoint: str = _text("MCCP_ARM_ENDPOINT")
    arm_scope: str = _text("MCCP_ARM_SCOPE")
    cognitive_scope: str = _text("MCCP_COGNITIVE_SCOPE")
    portal_url: str = _text("MCCP_PORTAL_URL")
    foundry_project_endpoint: str = _text("FOUNDRY_PROJECT_ENDPOINT")
    foundry_account_resource_id: str = _text("FOUNDRY_ACCOUNT_RESOURCE_ID")
    foundry_model_deployment: str = _text("FOUNDRY_MODEL_DEPLOYMENT")
    foundry_openai_api_version: str = _text("FOUNDRY_OPENAI_API_VERSION")
    reasoning_effort: str = _text("MCCP_REASONING_EFFORT")
    identity_provider: str = _text("MCCP_IDENTITY_PROVIDER")
    okta_org_url: str = _text("OKTA_ORG_URL")
    okta_dry_run_url: str = _text("MCCP_OKTA_DRY_RUN_URL")
    simulated_okta_issuer: str = _text("MCCP_SIMULATED_OKTA_ISSUER")
    okta_issuer: str = _text("OKTA_ISSUER")
    okta_audience: str = _text("OKTA_AUDIENCE")
    okta_api_token: str = _text("OKTA_API_TOKEN")
    okta_client_id: str = _text("OKTA_CLIENT_ID")
    okta_private_key_path: str = _text("OKTA_PRIVATE_KEY_PATH")
    okta_key_id: str = _text("OKTA_KEY_ID")
    okta_scopes: str = _text("OKTA_SCOPES")
    servicenow_instance_url: str = _text("SERVICENOW_INSTANCE_URL")
    servicenow_dry_run_url: str = _text("SERVICENOW_DRY_RUN_URL")
    servicenow_username: str = _text("SERVICENOW_USERNAME")
    servicenow_password: str = _text("SERVICENOW_PASSWORD")
    servicenow_table: str = _text("SERVICENOW_TABLE")
    servicenow_urgency: str = _text("SERVICENOW_URGENCY")
    servicenow_impact: str = _text("SERVICENOW_IMPACT")
    servicenow_category: str = _text("SERVICENOW_CATEGORY")
    servicenow_caller_id: str = _text("SERVICENOW_CALLER_ID")
    dd_api_key: str = _text("DD_API_KEY")
    dd_site: str = _text("DD_SITE")
    otel_exporter_otlp_endpoint: str = _text("OTEL_EXPORTER_OTLP_ENDPOINT")
    applicationinsights_connection_string: str = _text("APPLICATIONINSIGHTS_CONNECTION_STRING")
    log_analytics_workspace_id: str = _text("LOG_ANALYTICS_WORKSPACE_ID")
    service_name: str = _text("MCCP_SERVICE_NAME")
    deployment_environment: str = _text("MCCP_DEPLOYMENT_ENVIRONMENT")
    organization: str = _text("MCCP_ORGANIZATION")
    aws_region: str = _text("AWS_REGION")
    aws_deny_policy_name: str = _text("MCCP_AWS_DENY_POLICY_NAME")
    price_table_path: Path = _path("MCCP_PRICE_TABLE")
    data_dir: Path = _path("MCCP_DATA_DIR")
    artifacts_dir: Path = _path("MCCP_ARTIFACTS_DIR")
    policy_xml: Path = _path("MCCP_POLICY_XML")
    spend_kql: Path = _path("MCCP_SPEND_KQL")
    demo_date: str = _text("MCCP_DEMO_DATE")
    lightning_agent: str = _text("MCCP_LIGHTNING_AGENT")
    lightning_user: str = _text("MCCP_LIGHTNING_USER")
    lightning_requester: str = _text("MCCP_LIGHTNING_REQUESTER")
    lightning_prompt: str = _text("MCCP_LIGHTNING_PROMPT")
    lightning_rg: str = _text("MCCP_LIGHTNING_RG")
    lightning_max_tokens: int = _integer("MCCP_LIGHTNING_MAX_TOKENS")
    lightning_arm_timeout: float = _number("MCCP_LIGHTNING_ARM_TIMEOUT")
    lightning_arm_poll_interval: float = _number("MCCP_LIGHTNING_ARM_POLL_INTERVAL")
    call_user: str = _text("MCCP_CALL_USER")
    call_prompt: str = _text("MCCP_CALL_PROMPT")
    max_tokens: int = _integer("MCCP_MAX_TOKENS")
    alert_agent: str = _text("MCCP_ALERT_AGENT")
    kill_reason: str = _text("MCCP_KILL_REASON")
    security_lead: str = _text("MCCP_SECURITY_LEAD")
    access_review_max_days: int = _integer("MCCP_ACCESS_REVIEW_MAX_DAYS")
    http_timeout: float = _number("MCCP_HTTP_TIMEOUT")
    chat_timeout: float = _number("MCCP_CHAT_TIMEOUT")
    cli_timeout: float = _number("MCCP_CLI_TIMEOUT")
    warn_pct: float = _number("MCCP_WARN_PCT")
    breach_pct: float = _number("MCCP_BREACH_PCT")
    spike_factor: float = _number("MCCP_SPIKE_FACTOR")
    throttle_forecast_pct: float = _number("MCCP_THROTTLE_FORECAST_PCT")
    reference_model: str = _text("MCCP_REFERENCE_MODEL")
    reference_input_share: float = _number("MCCP_REFERENCE_INPUT_SHARE")
    tpm_per_agent: int = _integer("MCCP_TPM_PER_AGENT")
    agent_monthly_tokens: int = _integer("MCCP_AGENT_MONTHLY_TOKENS")
    user_monthly_tokens: int = _integer("MCCP_USER_MONTHLY_TOKENS")
    user_tier2_monthly_tokens: int = _integer("MCCP_USER_TIER2_MONTHLY_TOKENS")

    def __post_init__(self) -> None:
        if self.mode not in ("local", "azure"):
            raise ValueError("mode must be local or azure")
        for name in (
            "http_timeout", "chat_timeout", "cli_timeout", "max_tokens", "lightning_max_tokens",
            "lightning_arm_timeout", "lightning_arm_poll_interval",
            "access_review_max_days", "warn_pct", "breach_pct", "spike_factor", "throttle_forecast_pct",
            "tpm_per_agent", "agent_monthly_tokens", "user_monthly_tokens", "user_tier2_monthly_tokens",
        ):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if self.warn_pct >= self.breach_pct:
            raise ValueError("MCCP_WARN_PCT must be below MCCP_BREACH_PCT")
        if not 0 <= self.reference_input_share <= 1:
            raise ValueError("MCCP_REFERENCE_INPUT_SHARE must be between 0 and 1")

    @property
    def receipts_dir(self) -> Path:
        return self.artifacts_dir / "receipts"

    @property
    def is_local(self) -> bool:
        return self.mode == "local"

    @classmethod
    def from_env(cls, mode: str = "local", dotenv: bool = True) -> "Settings":
        if dotenv:
            load_dotenv(REPO_ROOT / ".env")
            load_dotenv(REPO_ROOT / ".env.mccp.azure")
        defaults = cls(mode=mode)
        values: dict[str, str | int | float | Path] = {}
        for item in fields(cls):
            name = item.metadata.get("env")
            if name is None or name not in os.environ:
                continue
            raw = os.environ[name].strip()
            current = getattr(defaults, item.name)
            if isinstance(current, Path):
                if not raw:
                    raise ValueError(f"{name} must not be empty")
                values[item.name] = _resolve_path(raw)
            elif isinstance(current, int):
                values[item.name] = int(raw)
            elif isinstance(current, float):
                values[item.name] = float(raw)
            else:
                values[item.name] = raw
        if "MCCP_DATA_DIR" in os.environ and "MCCP_PRICE_TABLE" not in os.environ:
            values["price_table_path"] = Path(values["data_dir"]) / defaults.price_table_path.name
        settings = replace(defaults, **values)
        for name in (
            "apim_gateway_url", "apim_resource_id", "foundry_account_resource_id",
            "okta_org_url", "okta_issuer", "servicenow_instance_url", "arm_endpoint", "portal_url",
        ):
            setattr(settings, name, getattr(settings, name).rstrip("/"))
        settings.apim_api_path = settings.apim_api_path.strip("/")
        settings.identity_provider = settings.identity_provider.lower()
        return settings

    def missing(self, *names: str) -> list[str]:
        return [n.upper() for n in names if not getattr(self, n)]
