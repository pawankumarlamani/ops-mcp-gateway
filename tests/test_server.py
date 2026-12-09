import pytest
from fastmcp import Client
from ops_mcp.config import settings
from ops_mcp.db import get_connection, seed_database
from ops_mcp.server import mcp


@pytest.fixture(autouse=True)
def fresh_test_db(tmp_path):
    """Provision a clean, seeded SQLite database for every test case."""
    test_db = str(tmp_path / "test_ops.db")
    settings.db_path = test_db
    seed_database(test_db)
    yield test_db


async def test_mcp_capabilities_discovery():
    async with Client(mcp) as client:
        tools = await client.list_tools()
        resources = await client.list_resources()
        tool_names = {t.name for t in tools}

        assert tool_names == {
            "investigate_failed_payouts",
            "get_merchant_tickets",
            "run_readonly_analytics",
            "approve_payout_retry",
        }
        assert len(resources) == 2


async def test_investigate_payouts_masks_sensitive_pii():
    async with Client(mcp) as client:
        result = await client.call_tool(
            "investigate_failed_payouts",
            {"merchant_id": "MCH-101", "user_role": "ops_analyst"},
        )
        data = result.data
        assert data["merchant"]["bank_account_no"] == "XXXXXXXXXX7812"
        assert data["merchant"]["contact_email"] == "fi***@jaipurhandloom.in"
        assert data["failed_payouts"][0]["payout_id"] == "PAY-9001"


async def test_sql_guardrail_blocks_destructive_queries():
    async with Client(mcp) as client:
        with pytest.raises(Exception, match="Only SELECT or WITH"):
            await client.call_tool(
                "run_readonly_analytics",
                {"sql_query": "DROP TABLE payouts;", "user_role": "ops_analyst"},
            )


async def test_rbac_blocks_analyst_and_allows_lead_with_audit():
    async with Client(mcp) as client:
        # 1. Analyst must be rejected
        with pytest.raises(Exception, match="Access denied"):
            await client.call_tool(
                "approve_payout_retry",
                {
                    "payout_id": "PAY-9001",
                    "reason": "Bank confirmed gateway recovered",
                    "user_role": "ops_analyst",
                },
            )

        # 2. Ops Lead succeeds
        res = await client.call_tool(
            "approve_payout_retry",
            {
                "payout_id": "PAY-9001",
                "reason": "Bank confirmed gateway recovered",
                "user_role": "ops_lead",
            },
        )
        assert res.data["new_status"] == "RETRY_QUEUED"

    # 3. Verify both attempts were recorded in audit_logs
    conn = get_connection(readonly=True)
    logs = conn.execute("SELECT user_role, tool_name, status FROM audit_logs").fetchall()
    conn.close()
    assert [(r["user_role"], r["tool_name"], r["status"]) for r in logs] == [
        ("ops_analyst", "approve_payout_retry", "ERROR"),
        ("ops_lead", "approve_payout_retry", "SUCCESS"),
    ]