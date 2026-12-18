"""Cloud-specific, tenant-independent settings. Azure errors never select local mode."""

import os
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Literal, Self, overload
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


@cache
def _defaults() -> dict[str, str | None]:
    path = Path(__file__).resolve().parents[2] / ".env.example"
    if not path.is_file():
        path = Path(__file__).with_name(".env.example")
    return dict(dotenv_values(path, interpolate=False))


def default_value(name: str) -> str:
    """Read a shipped non-secret default; missing entries are configuration errors."""
    value = _defaults().get(name)
    if value is None:
        raise ValueError(f"Missing {name} in .env.example")
    return value


@overload
def _default(name: str) -> Callable[[], str]: ...


@overload
def _default[T](name: str, parse: Callable[[str], T]) -> Callable[[], T]: ...


def _default[T](
    name: str, parse: Callable[[str], T] | None = None
) -> Callable[[], str] | Callable[[], T]:
    if parse is None:
        return lambda: default_value(name)
    return lambda: parse(default_value(name))


class CloudEndpoints(BaseModel):
    logs: str
    authority: str
    resource_manager: str
    search_audience: str
    cognitive_scope: str
    project_scope: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FSA_", env_file=".env", extra="forbid", allow_inf_nan=False
    )

    mode: Literal["local", "azure"] = Field(
        default_factory=_default("FSA_MODE", TypeAdapter(Literal["local", "azure"]).validate_python)
    )
    cloud: Literal["AzureCloud", "AzureUSGovernment"] = Field(
        default_factory=_default(
            "FSA_CLOUD", TypeAdapter(Literal["AzureCloud", "AzureUSGovernment"]).validate_python
        )
    )
    tenant_id: str = Field(default_factory=_default("FSA_TENANT_ID"))
    subscription_id: str = Field(default_factory=_default("FSA_SUBSCRIPTION_ID"))
    resource_group: str = Field(default_factory=_default("FSA_RESOURCE_GROUP"))
    account_name: str = Field(default_factory=_default("FSA_ACCOUNT_NAME"))
    project_endpoint: str = Field(default_factory=_default("FSA_PROJECT_ENDPOINT"))
    model_deployment: str = Field(default_factory=_default("FSA_MODEL_DEPLOYMENT"))
    agent_name: str = Field(default_factory=_default("FSA_AGENT_NAME"))
    agent_version: str = Field(default_factory=_default("FSA_AGENT_VERSION"))
    presentation_agent_name: str = Field(default_factory=_default("FSA_PRESENTATION_AGENT_NAME"))
    presentation_agent_version: str = Field(
        default_factory=_default("FSA_PRESENTATION_AGENT_VERSION")
    )
    presentation_search_index: str = Field(
        default_factory=_default("FSA_PRESENTATION_SEARCH_INDEX")
    )
    search_endpoint: str = Field(default_factory=_default("FSA_SEARCH_ENDPOINT"))
    search_index: str = Field(default_factory=_default("FSA_SEARCH_INDEX"))
    content_safety_endpoint: str = Field(default_factory=_default("FSA_CONTENT_SAFETY_ENDPOINT"))
    content_safety_threshold: int = Field(
        default_factory=_default("FSA_CONTENT_SAFETY_THRESHOLD", int), ge=0, le=6
    )
    monitor_connection_string: SecretStr = Field(
        default_factory=_default("FSA_MONITOR_CONNECTION_STRING", SecretStr)
    )
    export_monitor: bool = Field(
        default_factory=_default("FSA_EXPORT_MONITOR", TypeAdapter(bool).validate_python)
    )
    otlp_endpoint: str = Field(default_factory=_default("FSA_OTLP_ENDPOINT"))
    logs_workspace_id: str = Field(default_factory=_default("FSA_LOGS_WORKSPACE_ID"))
    evaluation_endpoint: str = Field(default_factory=_default("FSA_EVALUATION_ENDPOINT"))
    evaluation_deployment: str = Field(default_factory=_default("FSA_EVALUATION_DEPLOYMENT"))
    evaluation_api_version: str = Field(default_factory=_default("FSA_EVALUATION_API_VERSION"))
    evaluation_threshold: int = Field(
        default_factory=_default("FSA_EVALUATION_THRESHOLD", int), ge=1, le=5
    )
    endpoints_azurecloud: CloudEndpoints = Field(
        default_factory=lambda: CloudEndpoints.model_validate_json(
            default_value("FSA_ENDPOINTS_AZURECLOUD")
        ),
        exclude=True,
    )
    endpoints_azureusgovernment: CloudEndpoints = Field(
        default_factory=lambda: CloudEndpoints.model_validate_json(
            default_value("FSA_ENDPOINTS_AZUREUSGOVERNMENT")
        ),
        exclude=True,
    )
    state_dir: Path = Field(default_factory=_default("FSA_STATE_DIR", Path))
    output_dir: Path = Field(default_factory=_default("FSA_OUTPUT_DIR", Path))
    evaluation_output_dir: Path = Field(default_factory=_default("FSA_EVALUATION_OUTPUT_DIR", Path))
    workflow_dataset: Path = Field(default_factory=_default("FSA_WORKFLOW_DATASET", Path))
    workflow_thresholds: Path = Field(default_factory=_default("FSA_WORKFLOW_THRESHOLDS", Path))
    redteam_input: Path = Field(default_factory=_default("FSA_REDTEAM_INPUT", Path))
    demo_text: str = Field(default_factory=_default("FSA_DEMO_TEXT"))
    agent_text: str = Field(default_factory=_default("FSA_AGENT_TEXT"))
    connection_timeout: float = Field(
        default_factory=_default("FSA_CONNECTION_TIMEOUT", float), gt=0
    )
    read_timeout: float = Field(default_factory=_default("FSA_READ_TIMEOUT", float), gt=0)
    model_timeout: float = Field(default_factory=_default("FSA_MODEL_TIMEOUT", float), gt=0)
    cli_timeout: float = Field(default_factory=_default("FSA_CLI_TIMEOUT", float), gt=0)
    sqlite_timeout: float = Field(default_factory=_default("FSA_SQLITE_TIMEOUT", float), gt=0)
    read_retries: int = Field(default_factory=_default("FSA_READ_RETRIES", int), ge=0)
    telemetry_timeout: float = Field(default_factory=_default("FSA_TELEMETRY_TIMEOUT", float), gt=0)
    telemetry_queue_size: int = Field(
        default_factory=_default("FSA_TELEMETRY_QUEUE_SIZE", int), gt=0
    )
    telemetry_batch_size: int = Field(
        default_factory=_default("FSA_TELEMETRY_BATCH_SIZE", int), gt=0
    )
    telemetry_schedule_ms: int = Field(
        default_factory=_default("FSA_TELEMETRY_SCHEDULE_MS", int), gt=0
    )
    telemetry_export_ms: int = Field(default_factory=_default("FSA_TELEMETRY_EXPORT_MS", int), gt=0)
    telemetry_flush_ms: int = Field(default_factory=_default("FSA_TELEMETRY_FLUSH_MS", int), gt=0)
    trace_query_hours: float = Field(default_factory=_default("FSA_TRACE_QUERY_HOURS", float), gt=0)
    trace_query_limit: int = Field(default_factory=_default("FSA_TRACE_QUERY_LIMIT", int), gt=0)
    notebook_timeout: int = Field(default_factory=_default("FSA_NOTEBOOK_TIMEOUT", int), gt=0)
    gate_timeout: float = Field(default_factory=_default("FSA_GATE_TIMEOUT", float), gt=0)

    @staticmethod
    def local() -> "Settings":
        """Allow local runtime overrides, never private cloud or remote-export settings."""
        return local_settings()

    @property
    def logs_endpoint(self) -> str:
        return self.endpoints.logs

    @property
    def endpoints(self) -> CloudEndpoints:
        return (
            self.endpoints_azurecloud
            if self.cloud == "AzureCloud"
            else self.endpoints_azureusgovernment
        )

    @property
    def authority(self) -> str:
        return self.endpoints.authority

    @property
    def resource_manager(self) -> str:
        return self.endpoints.resource_manager

    @property
    def search_audience(self) -> str:
        return self.endpoints.search_audience

    @property
    def cognitive_scope(self) -> str:
        return self.endpoints.cognitive_scope

    @property
    def project_scope(self) -> str:
        return self.endpoints.project_scope

    def validate_endpoint(self, endpoint: str, suffix: str) -> None:
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or not parsed.hostname.endswith("." + suffix)
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            raise ValueError(f"Endpoint must be an HTTPS host in selected cloud: {suffix}")

    @model_validator(mode="after")
    def validate_azure(self) -> Self:
        if self.telemetry_batch_size > self.telemetry_queue_size:
            raise ValueError("Telemetry batch size cannot exceed queue size")
        if self.mode == "local":
            if self.export_monitor or self.otlp_endpoint:
                raise ValueError("Local mode cannot export telemetry over the network")
            return self
        if not all(
            (self.tenant_id, self.subscription_id, self.project_endpoint, self.model_deployment)
        ):
            raise ValueError("Azure requires explicit tenant, subscription, project and model")
        commercial = self.cloud == "AzureCloud"
        suffix = "services.ai.azure.com" if commercial else "services.ai.azure.us"
        self.validate_endpoint(self.project_endpoint, suffix)
        if "/api/projects/" not in urlsplit(self.project_endpoint).path:
            raise ValueError("Expected a Foundry project endpoint, not an account endpoint")
        if not self.search_endpoint or not self.search_index:
            raise ValueError("Azure requires a governed Search endpoint and index")
        self.validate_endpoint(
            self.search_endpoint, "search.windows.net" if commercial else "search.azure.us"
        )
        if self.content_safety_endpoint:
            self.validate_endpoint(
                self.content_safety_endpoint,
                "cognitiveservices.azure.com" if commercial else "cognitiveservices.azure.us",
            )
        if self.export_monitor and not self.monitor_connection_string.get_secret_value():
            raise ValueError("Azure Monitor export requires a connection string")
        if self.export_monitor:
            parts = dict(
                segment.split("=", 1)
                for segment in self.monitor_connection_string.get_secret_value().split(";")
                if "=" in segment
            )
            ingestion = parts.get("IngestionEndpoint", "")
            self.validate_endpoint(
                ingestion,
                "in.applicationinsights.azure.com"
                if commercial
                else "in.applicationinsights.azure.us",
            )
        if self.export_monitor and self.otlp_endpoint:
            raise ValueError("Select exactly one remote telemetry destination")
        if self.otlp_endpoint:
            parsed = urlsplit(self.otlp_endpoint)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost"))
            ):
                raise ValueError("OTLP requires HTTPS, or explicit local-loopback HTTP")
        if self.evaluation_endpoint:
            self.validate_endpoint(
                self.evaluation_endpoint, "openai.azure.com" if commercial else "openai.azure.us"
            )
        return self


_LOCAL_MODEL_CONFIG = Settings.model_config


class _LocalSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def local_settings() -> Settings:
    """Load only non-network runtime overrides for deterministic offline execution."""
    local_fields = (
        "state_dir",
        "output_dir",
        "evaluation_output_dir",
        "workflow_dataset",
        "workflow_thresholds",
        "redteam_input",
        "demo_text",
        "agent_text",
        "connection_timeout",
        "read_timeout",
        "model_timeout",
        "cli_timeout",
        "sqlite_timeout",
        "read_retries",
        "telemetry_timeout",
        "telemetry_queue_size",
        "telemetry_batch_size",
        "telemetry_schedule_ms",
        "telemetry_export_ms",
        "telemetry_flush_ms",
        "trace_query_hours",
        "trace_query_limit",
        "notebook_timeout",
        "gate_timeout",
    )
    env_file = _LOCAL_MODEL_CONFIG.get("env_file")
    paths = (env_file,) if isinstance(env_file, str | os.PathLike) else env_file or ()
    private: dict[str, str | None] = {}
    for name in paths:
        path = Path(name)
        if path.is_file():
            private.update(dotenv_values(path, interpolate=False))
    values: dict[str, object] = {"mode": "local", "export_monitor": False, "otlp_endpoint": ""}
    for name in local_fields:
        key = f"FSA_{name.upper()}"
        value = os.environ.get(key, private.get(key))
        if value is not None:
            values[name] = value
    return _LocalSettings.model_validate(values)
