import time
from typing import Literal
from fastmcp import FastMCP
from pydantic import Field
from ops_mcp.audit import log_tool_execution
from ops_mcp.config import settings
from ops_mcp.db import get_connection
from ops_mcp.security import (
    enforce_permission,
    mask_bank_account,
    mask_email,
    validate_readonly_sql,
)

mcp = FastMCP(
    name="EnterpriseOpsGateway",
    instructions=(
        "Internal Operations MCP Gateway. Always inspect 'ops://schema/database' "
        "before writing custom SQL queries, and follow 'ops://runbooks/payout-triage' "
        "before retrying any failed payout."
    ),
)

UserRole = Literal["ops_analyst", "ops_lead"]


@mcp.resource("ops://schema/database")
def get_database_schema() -> str:
    """Provide table schemas so the AI agent writes accurate SQL queries."""
    return (
        "Tables:\n"
        "- merchants(merchant_id, business_name, contact_email, contact_phone, bank_account_no, ifsc_code, kyc_status)\n"
        "- payouts(payout_id, merchant_id, amount_inr, rail, status, failure_code, created_at)\n"
        "- support_tickets(ticket_id, merchant_id, subject, priority, status, created_at)\n"
        "- audit_logs(id, timestamp, user_role, tool_name, parameters, status, latency_ms)"
    )


@mcp.resource("ops://runbooks/payout-triage")
def get_payout_runbook() -> str:
    """Standard operating procedure for handling failed merchant settlements."""
    return (
        "Payout Triage SOP:\n"
        "1. BENEFICIARY_BANK_TIMEOUT: Safe to retry once if merchant KYC is VERIFIED.\n"
        "2. NACH_MANDATE_LIMIT_EXCEEDED: Do NOT retry automatically; split payout into tranches under INR 2,00,000.\n"
        "3. KYC_HOLD_COMPLIANCE: Blocked until compliance team updates kyc_status to VERIFIED."
    )


@mcp.prompt
def triage_merchant_incident(merchant_id: str) -> str:
    """Generate a structured investigation workflow for a merchant payout issue."""
    return (
        f"Investigate merchant {merchant_id}:\n"
        "1. Call investigate_failed_payouts to inspect recent failures and masked bank details.\n"
        "2. Call get_merchant_tickets to check if an open support ticket already exists.\n"
        "3. Cross-check the failure_code against 'ops://runbooks/payout-triage' and recommend next steps."
    )


@mcp.tool
def investigate_failed_payouts(
    merchant_id: str = Field(..., pattern=r"^MCH-\d+$", description="Merchant ID, e.g., MCH-101"),
    user_role: UserRole = Field(default="ops_analyst", description="Caller RBAC role"),
) -> dict:
    """Fetch failed payouts and masked merchant banking details for root-cause triage."""
    start = time.perf_counter()
    status = "SUCCESS"
    try:
        enforce_permission(user_role, "read_payouts")
        conn = get_connection(settings.db_path, readonly=True)
        try:
            merchant = conn.execute(
                "SELECT * FROM merchants WHERE merchant_id = ?", (merchant_id,)
            ).fetchone()
            if not merchant:
                raise ValueError(f"Merchant '{merchant_id}' not found.")

            rows = conn.execute(
                """
                SELECT payout_id, amount_inr, rail, status, failure_code, created_at
                FROM payouts
                WHERE merchant_id = ? AND status = 'FAILED'
                ORDER BY created_at DESC
                """,
                (merchant_id,),
            ).fetchall()

            return {
                "merchant": {
                    "merchant_id": merchant["merchant_id"],
                    "business_name": merchant["business_name"],
                    "contact_email": mask_email(merchant["contact_email"]),
                    "bank_account_no": mask_bank_account(merchant["bank_account_no"]),
                    "ifsc_code": merchant["ifsc_code"],
                    "kyc_status": merchant["kyc_status"],
                },
                "failed_payouts": [dict(r) for r in rows],
            }
        finally:
            conn.close()
    except Exception:
        status = "ERROR"
        raise
    finally:
        elapsed = (time.perf_counter() - start) * 1000
        log_tool_execution(user_role, "investigate_failed_payouts", {"merchant_id": merchant_id}, status, elapsed)


@mcp.tool
def get_merchant_tickets(
    merchant_id: str = Field(..., pattern=r"^MCH-\d+$", description="Merchant ID, e.g., MCH-101"),
    user_role: UserRole = Field(default="ops_analyst", description="Caller RBAC role"),
) -> list[dict]:
    """Retrieve open and historical support tickets for a specific merchant."""
    start = time.perf_counter()
    status = "SUCCESS"
    try:
        enforce_permission(user_role, "read_tickets")
        conn = get_connection(settings.db_path, readonly=True)
        try:
            rows = conn.execute(
                "SELECT * FROM support_tickets WHERE merchant_id = ? ORDER BY created_at DESC",
                (merchant_id,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        status = "ERROR"
        raise
    finally:
        elapsed = (time.perf_counter() - start) * 1000
        log_tool_execution(user_role, "get_merchant_tickets", {"merchant_id": merchant_id}, status, elapsed)


@mcp.tool
def run_readonly_analytics(
    sql_query: str = Field(..., description="A single read-only SELECT query"),
    user_role: UserRole = Field(default="ops_analyst", description="Caller RBAC role"),
) -> list[dict]:
    """Run a validated read-only SQL query (capped at 50 rows) for operational reporting."""
    start = time.perf_counter()
    status = "SUCCESS"
    try:
        enforce_permission(user_role, "run_analytics")
        safe_sql = validate_readonly_sql(sql_query)
        conn = get_connection(settings.db_path, readonly=True)
        try:
            rows = conn.execute(safe_sql).fetchmany(50)
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        status = "ERROR"
        raise
    finally:
        elapsed = (time.perf_counter() - start) * 1000
        log_tool_execution(user_role, "run_readonly_analytics", {"sql_query": sql_query}, status, elapsed)


@mcp.tool
def approve_payout_retry(
    payout_id: str = Field(..., pattern=r"^PAY-\d+$", description="Payout ID to retry, e.g., PAY-9001"),
    reason: str = Field(..., min_length=10, description="Audit justification for retrying payout"),
    user_role: UserRole = Field(default="ops_analyst", description="Caller RBAC role (requires ops_lead)"),
) -> dict:
    """Queue a failed payout for retry. Restricted strictly to 'ops_lead' role."""
    start = time.perf_counter()
    status = "SUCCESS"
    try:
        enforce_permission(user_role, "retry_payout")
        conn = get_connection(settings.db_path, readonly=False)
        try:
            row = conn.execute(
                """
                SELECT p.payout_id, p.status, p.failure_code, m.kyc_status
                FROM payouts p
                JOIN merchants m ON p.merchant_id = m.merchant_id
                WHERE p.payout_id = ?
                """,
                (payout_id,),
            ).fetchone()

            if not row:
                raise ValueError(f"Payout '{payout_id}' not found.")
            if row["status"] != "FAILED":
                raise ValueError(f"Payout '{payout_id}' is '{row['status']}', not FAILED.")
            if row["kyc_status"] != "VERIFIED":
                raise ValueError(f"Cannot retry payout while merchant KYC is '{row['kyc_status']}'.")

            conn.execute(
                "UPDATE payouts SET status = 'RETRY_QUEUED', failure_code = NULL WHERE payout_id = ?",
                (payout_id,),
            )
            conn.commit()
            return {
                "payout_id": payout_id,
                "new_status": "RETRY_QUEUED",
                "approved_by_role": user_role,
                "reason": reason,
            }
        finally:
            conn.close()
    except Exception:
        status = "ERROR"
        raise
    finally:
        elapsed = (time.perf_counter() - start) * 1000
        log_tool_execution(
            user_role, "approve_payout_retry", {"payout_id": payout_id, "reason": reason}, status, elapsed
        )


if __name__ == "__main__":
    mcp.run()