"""Dry-run registration plans for non-Foundry agents; no cloud writes.

The proposed SDK request uses ExternalAgentDefinition and create_version.
Validate SDK compatibility, App Insights connectivity, invoke_agent spans and
project permissions before implementing a live executor. Metadata registration
does not host, proxy, invoke or block the external agent.
"""

from __future__ import annotations

from typing import Any

from mccp.config import Settings
from mccp.models import AgentRecord, Receipt
from mccp.receipts import ReceiptWriter

EXTERNAL_PLATFORMS = {"bedrock", "agentcore", "snowflake_cortex"}
MIN_SDK = "azure-ai-projects>=2.11.0"


def external_agent_request(agent: AgentRecord) -> dict[str, Any]:
    """Describe the registration request without importing SDKs or making calls."""
    return {
        "sdk": MIN_SDK,
        "call": "project.agents.create_version",
        "agent_name": agent.agent_id,
        "definition": {"type": "ExternalAgentDefinition", "otel_agent_id": agent.agent_id},
        "span_requirement": "top-level invoke_agent span with gen_ai.agent.id = " + agent.agent_id,
    }


def candidates(agents: list[AgentRecord]) -> list[AgentRecord]:
    return [agent for agent in agents if agent.platform in EXTERNAL_PLATFORMS]


def register_external(settings: Settings, writer: ReceiptWriter, agent: AgentRecord,
                      authorize: bool = False) -> Receipt:
    if not settings.is_local and authorize:
        raise RuntimeError(
            "Live external-agent registration is disabled: policy and exact, expiring, "
            "independent approval are not connected. Omit --authorize for a DRY_RUN plan."
        )
    if agent.platform not in EXTERNAL_PLATFORMS:
        raise RuntimeError(f"Agent {agent.agent_id!r} is not a supported external-agent candidate")
    return writer.write(Receipt(
        action="register-external", enforcement_point="foundry", target=agent.agent_id,
        status="DRY_RUN", mode=settings.mode,
        detail={
            "platform": agent.platform, "cloud": agent.cloud, "inventory_source": "fixture",
            "note": "metadata only: Foundry does not host, proxy, invoke or block external agents",
            "live_execution": "disabled; policy and independent approval integration required",
        },
        request=external_agent_request(agent),
    ))
