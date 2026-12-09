import re

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "ops_analyst": {"read_payouts", "read_tickets", "run_analytics"},
    "ops_lead": {"read_payouts", "read_tickets", "run_analytics", "retry_payout"},
}

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM)\b",
    re.IGNORECASE,
)


def enforce_permission(user_role: str, required_permission: str) -> None:
    """Verify that the caller's role permits the requested operation."""
    allowed = ROLE_PERMISSIONS.get(user_role, set())
    if required_permission not in allowed:
        raise PermissionError(
            f"Access denied: role '{user_role}' lacks '{required_permission}' permission."
        )


def validate_readonly_sql(query: str) -> str:
    """Ensure an LLM-generated SQL query is a single read-only SELECT/WITH statement."""
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty.")
    if ";" in cleaned.rstrip(";"):
        raise ValueError("Multiple SQL statements are blocked.")
    cleaned = cleaned.rstrip(";")

    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise ValueError("Only SELECT or WITH queries are permitted.")
    if FORBIDDEN_SQL_PATTERN.search(cleaned):
        raise ValueError("Destructive or DDL SQL keywords are strictly prohibited.")
    return cleaned


def mask_bank_account(account_no: str) -> str:
    """Expose only the last 4 digits of a bank account number."""
    if len(account_no) <= 4:
        return "XXXX"
    return f"{'X' * (len(account_no) - 4)}{account_no[-4:]}"


def mask_email(email: str) -> str:
    """Mask local part of an email address while preserving domain for triage."""
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    prefix = local[:2] if len(local) > 2 else local[0]
    return f"{prefix}***@{domain}"