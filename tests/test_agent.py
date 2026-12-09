import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from ops_mcp.agent import TriageReport, run_triage_query
from ops_mcp.config import settings
from ops_mcp.db import seed_database


@pytest.fixture(autouse=True)
def seeded_db(tmp_path):
    db_file = str(tmp_path / "agent_test.db")
    settings.db_path = db_file
    seed_database(db_file)
    yield db_file


async def test_agent_hydrates_resources_and_chains_mcp_tools():
    """Verify the agent reads MCP resources, calls multiple tools, and returns a TriageReport."""
    observed_instructions: list[str] = []

    def scripted_triage_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        # Capture injected instructions on first turn to prove MCP resources were hydrated
        if info.instructions:
            observed_instructions.append(info.instructions)

        tool_returns = [
            part
            for msg in messages
            for part in getattr(msg, "parts", [])
            if part.part_kind == "tool-return"
        ]

        # Step 1: Call investigate_failed_payouts and get_merchant_tickets in parallel
        if len(tool_returns) == 0:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="investigate_failed_payouts",
                        args={"merchant_id": "MCH-101", "user_role": "ops_analyst"},
                        tool_call_id="call_1",
                    ),
                    ToolCallPart(
                        tool_name="get_merchant_tickets",
                        args={"merchant_id": "MCH-101", "user_role": "ops_analyst"},
                        tool_call_id="call_2",
                    ),
                ]
            )

        # Step 2: Produce final structured TriageReport via PydanticAI's output tool
        output_tool_name = info.output_tools[0].name
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=output_tool_name,
                    args={
                        "merchant_id": "MCH-101",
                        "merchant_name": "Jaipur Handloom Exports",
                        "root_cause": "BENEFICIARY_BANK_TIMEOUT",
                        "sop_rule_applied": "Rule 1: Safe to retry once if merchant KYC is VERIFIED",
                        "existing_ticket_id": "TKT-401",
                        "recommended_action": "Escalate to ops_lead to queue single NEFT retry for PAY-9001",
                        "retry_executed": False,
                        "summary": "PAY-9001 failed due to beneficiary bank timeout; KYC is VERIFIED and TKT-401 is open.",
                    },
                    tool_call_id="call_final",
                )
            ]
        )

    report = await run_triage_query(
        query="Triage failed payouts for MCH-101 and check open tickets.",
        user_role="ops_analyst",
        model_override=FunctionModel(scripted_triage_model),
    )

    assert isinstance(report, TriageReport)
    assert report.merchant_id == "MCH-101"
    assert report.existing_ticket_id == "TKT-401"
    assert report.retry_executed is False
    # Confirm both MCP resources were loaded into the agent's instructions
    assert "BENEFICIARY_BANK_TIMEOUT" in observed_instructions[0]
    assert "support_tickets" in observed_instructions[0]