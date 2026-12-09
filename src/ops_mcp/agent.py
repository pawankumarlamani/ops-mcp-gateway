import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from ops_mcp.config import settings

UserRole = Literal["ops_analyst", "ops_lead"]


class TriageReport(BaseModel):
    """Structured operational output returned after multi-step MCP triage."""

    merchant_id: str = Field(..., description="Investigated merchant ID, e.g., MCH-101")
    merchant_name: str = Field(..., description="Registered business name")
    root_cause: str = Field(..., description="Exact failure code or operational bottleneck")
    sop_rule_applied: str = Field(..., description="Matching rule from ops://runbooks/payout-triage")
    existing_ticket_id: str | None = Field(
        default=None, description="Open support ticket ID if found, else None"
    )
    recommended_action: str = Field(..., description="Next step mandated by the SOP runbook")
    retry_executed: bool = Field(
        default=False, description="True only if approve_payout_retry succeeded"
    )
    summary: str = Field(..., description="Concise executive summary for the operations team")


@dataclass
class OpsContext:
    """Runtime dependency container injected into every agent turn."""

    user_role: UserRole
    database_schema: str
    payout_runbook: str
    mcp_transport: StdioTransport


def _build_server_env() -> dict[str, str]:
    """Forward environment variables with an absolute DB path to the child MCP process."""
    env = dict(os.environ)
    env["OPS_DB_PATH"] = str(Path(settings.db_path).resolve())
    return env


def _build_stdio_transport(server_env: dict[str, str]) -> StdioTransport:
    """Create a fresh StdioTransport pointing to the FastMCP server module."""
    return StdioTransport(
        command=sys.executable,
        args=["-m", "ops_mcp.server"],
        env=server_env,
        keep_alive=False,
    )


def build_model() -> OpenAIChatModel:
    """Instantiate an OpenAI-compatible model (works for OpenAI, Groq, or local Ollama)."""
    provider = OpenAIProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
    )
    return OpenAIChatModel(model_name=settings.llm_model, provider=provider)


def create_ops_agent(
    mcp_toolset: MCPToolset,
    model_override: object | None = None,
) -> Agent[OpsContext, TriageReport]:
    """Construct the PydanticAI Operations Agent wired to the FastMCP server."""
    agent = Agent(
        model=model_override or build_model(),
        deps_type=OpsContext,
        output_type=TriageReport,
        toolsets=[mcp_toolset],
        retries=2,
    )

    @agent.instructions
    def inject_governance_context(ctx: RunContext[OpsContext]) -> str:
        return (
            "You are an Enterprise Internal Operations Triage Agent.\n"
            f"AUTHENTICATED CALLER ROLE: '{ctx.deps.user_role}'. "
            "You MUST pass this exact user_role value to every MCP tool call. Never escalate or alter it.\n\n"
            "MANDATORY WORKFLOW:\n"
            "1. Inspect failed payouts and merchant KYC status using `investigate_failed_payouts`.\n"
            "2. Check for existing support tickets using `get_merchant_tickets`.\n"
            "3. Apply the Payout Triage SOP below strictly based on the failure_code and KYC status.\n"
            "4. Only call `approve_payout_retry` if the user explicitly asks to retry AND the SOP permits it.\n\n"
            f"=== MCP RESOURCE: DATABASE SCHEMA ===\n{ctx.deps.database_schema}\n\n"
            f"=== MCP RESOURCE: PAYOUT TRIAGE SOP ===\n{ctx.deps.payout_runbook}"
        )

    @agent.tool
    async def read_ops_resource(ctx: RunContext[OpsContext], resource_uri: str) -> str:
        """Read an MCP resource URI (e.g., 'ops://schema/database') from the gateway."""
        async with Client(ctx.deps.mcp_transport) as mcp_client:
            contents = await mcp_client.read_resource(resource_uri)
            return "\n".join(getattr(item, "text", str(item)) for item in contents)

    return agent


async def hydrate_mcp_resources(transport: StdioTransport) -> tuple[str, str]:
    """Fetch schema and SOP runbook resources from FastMCP before starting triage."""
    async with Client(transport) as mcp_client:
        schema_items = await mcp_client.read_resource("ops://schema/database")
        runbook_items = await mcp_client.read_resource("ops://runbooks/payout-triage")

    schema_text = "\n".join(getattr(i, "text", str(i)) for i in schema_items)
    runbook_text = "\n".join(getattr(i, "text", str(i)) for i in runbook_items)
    return schema_text, runbook_text


async def run_triage_query(
    query: str,
    user_role: UserRole = "ops_analyst",
    model_override: object | None = None,
) -> TriageReport:
    """Execute a multi-step operations triage query end-to-end over MCP."""
    server_env = _build_server_env()
    schema_text, runbook_text = await hydrate_mcp_resources(_build_stdio_transport(server_env))

    mcp_toolset = MCPToolset(_build_stdio_transport(server_env))
    agent = create_ops_agent(mcp_toolset, model_override=model_override)
    deps = OpsContext(
        user_role=user_role,
        database_schema=schema_text,
        payout_runbook=runbook_text,
        mcp_transport=_build_stdio_transport(server_env),
    )

    async with agent:
        result = await agent.run(query, deps=deps)
        return result.output