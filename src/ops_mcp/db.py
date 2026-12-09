import sqlite3
from pathlib import Path
from ops_mcp.config import settings


def get_connection(db_path: str | None = None, readonly: bool = True) -> sqlite3.Connection:
    """Open a SQLite connection. Enforces engine-level read-only mode by default."""
    target = Path(db_path or settings.db_path).resolve()
    if readonly:
        uri = f"file:{target.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    else:
        conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    return conn


def seed_database(db_path: str | None = None) -> None:
    """Create enterprise tables and populate realistic merchant/payout test data."""
    conn = get_connection(db_path=db_path, readonly=False)
    try:
        conn.executescript(
            """
            DROP TABLE IF EXISTS audit_logs;
            DROP TABLE IF EXISTS support_tickets;
            DROP TABLE IF EXISTS payouts;
            DROP TABLE IF EXISTS merchants;

            CREATE TABLE merchants (
                merchant_id TEXT PRIMARY KEY,
                business_name TEXT NOT NULL,
                contact_email TEXT NOT NULL,
                contact_phone TEXT NOT NULL,
                bank_account_no TEXT NOT NULL,
                ifsc_code TEXT NOT NULL,
                kyc_status TEXT NOT NULL
            );

            CREATE TABLE payouts (
                payout_id TEXT PRIMARY KEY,
                merchant_id TEXT NOT NULL,
                amount_inr REAL NOT NULL,
                rail TEXT NOT NULL,
                status TEXT NOT NULL,
                failure_code TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (merchant_id) REFERENCES merchants(merchant_id)
            );

            CREATE TABLE support_tickets (
                ticket_id TEXT PRIMARY KEY,
                merchant_id TEXT NOT NULL,
                subject TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (merchant_id) REFERENCES merchants(merchant_id)
            );

            CREATE TABLE audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_role TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                parameters TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms REAL NOT NULL
            );
            """
        )

        conn.executemany(
            "INSERT INTO merchants VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("MCH-101", "Jaipur Handloom Exports", "finance@jaipurhandloom.in", "+919829011223", "91802004567812", "UTIB0000104", "VERIFIED"),
                ("MCH-102", "Vanguard Cloud Retail", "ops@vanguardretail.co.in", "+919811122334", "50200033445566", "HDFC0000240", "VERIFIED"),
                ("MCH-103", "Deccan Spice Traders", "accounts@deccanspice.in", "+919448099887", "30987654321098", "SBIN0001920", "PENDING_REKYC"),
            ],
        )

        conn.executemany(
            "INSERT INTO payouts VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("PAY-9001", "MCH-101", 145000.00, "NEFT", "FAILED", "BENEFICIARY_BANK_TIMEOUT", "2026-12-07 14:20:00"),
                ("PAY-9002", "MCH-101", 32500.00, "IMPS", "SETTLED", None, "2026-12-08 09:15:00"),
                ("PAY-9003", "MCH-102", 480000.00, "RTGS", "FAILED", "NACH_MANDATE_LIMIT_EXCEEDED", "2026-12-08 11:05:00"),
                ("PAY-9004", "MCH-103", 19800.00, "IMPS", "FAILED", "KYC_HOLD_COMPLIANCE", "2026-12-08 12:40:00"),
            ],
        )

        conn.executemany(
            "INSERT INTO support_tickets VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("TKT-401", "MCH-101", "NEFT payout PAY-9001 stuck since yesterday afternoon", "HIGH", "OPEN", "2026-12-07 16:00:00"),
                ("TKT-402", "MCH-102", "Urgent RTGS settlement failure for vendor batch", "CRITICAL", "OPEN", "2026-12-08 11:30:00"),
            ],
        )
        conn.commit()
    finally:
        conn.close()