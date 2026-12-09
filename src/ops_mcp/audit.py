import json
import logging
import sys
from datetime import datetime, timezone
from ops_mcp.db import get_connection

# Configure structured logging strictly to stderr so stdout stays clean for JSON-RPC
logger = logging.getLogger("ops_mcp.audit")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def log_tool_execution(
    user_role: str,
    tool_name: str,
    parameters: dict,
    status: str,
    latency_ms: float,
    db_path: str | None = None,
) -> None:
    """Write an immutable audit entry to both stderr and the audit_logs table."""
    timestamp = datetime.now(timezone.utc).isoformat()
    payload_json = json.dumps(parameters, default=str)

    logger.info(
        json.dumps(
            {
                "event": "mcp_tool_audit",
                "timestamp": timestamp,
                "user_role": user_role,
                "tool_name": tool_name,
                "status": status,
                "latency_ms": round(latency_ms, 2),
            }
        )
    )

    conn = get_connection(db_path=db_path, readonly=False)
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (timestamp, user_role, tool_name, parameters, status, latency_ms)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (timestamp, user_role, tool_name, payload_json, status, round(latency_ms, 2)),
        )
        conn.commit()
    finally:
        conn.close()