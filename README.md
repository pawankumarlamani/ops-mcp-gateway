# Enterprise Operations MCP Gateway (`ops-mcp-gateway`)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Protocol: MCP](https://img.shields.io/badge/Protocol-Model%20Context%20Protocol-emerald.svg)](https://modelcontextprotocol.io/)
[![Server: FastMCP](https://img.shields.io/badge/Server-FastMCP-teal.svg)](https://gofastmcp.com/)
[![Agent: PydanticAI](https://img.shields.io/badge/Agent-PydanticAI%20V2-purple.svg)](https://ai.pydantic.dev/)

A production-structured **Model Context Protocol (MCP) Gateway** and **Internal Operations Triage Agent** built with **FastMCP** and **PydanticAI**. It decouples LLM reasoning from internal enterprise databases—enforcing Role-Based Access Control (RBAC), driver-level read-only SQL locks, PII redaction, and immutable audit trails over JSON-RPC 2.0.

---

## System Architecture

```mermaid
flowchart TD
    User([Operations User / CLI]) -->|Query + Authenticated Role| Agent[PydanticAI Triage Agent<br/>ops_mcp.agent]

    subgraph LLM_Layer [Provider-Agnostic Reasoning Layer]
        Fallback[FallbackModel Router<br/>Timeout: 25s / Zero Hang]
        Cloud[Cloud API: Groq / OpenAI / Gemini]
        Local[Local Inference: Ollama]
        Fallback --> Cloud
        Fallback --> Local
    end

    Agent <-->|Structured Tool Calls & TriageReport| Fallback
    Agent <-->|JSON-RPC 2.0 over stdio| Server[FastMCP Gateway<br/>ops_mcp.server]

    subgraph Security_Boundary [MCP Security & Governance Layer]
        RBAC[RBAC Policy Engine<br/>ops_analyst vs ops_lead]
        SQLGuard[SQL Syntax Firewall<br/>Single SELECT/WITH Only]
        Masker[PII Redaction Middleware<br/>Bank Account & Email Masking]
        Audit[Audit Logger<br/>stderr JSON + audit_logs table]
    end

    Server --> RBAC
    RBAC --> SQLGuard
    SQLGuard --> Masker
    Masker --> Audit

    subgraph Storage [SQLite Operational Store]
        RO[(Read-Only Connection<br/>uri=file:...?mode=ro)]
        RW[(Gated Write Connection<br/>ops_lead Payout Retries)]
    end

    SQLGuard -->|Query| RO
    RBAC -->|Approved Retry| RW
```

---

## Security & Governance Matrix

Unlike prototype LLM wrappers that pass raw database credentials into agent prompts, `ops-mcp-gateway` enforces defense-in-depth at the protocol and database driver layers:

| Threat Vector | Defense Mechanism | Implementation | Verification |
| :--- | :--- | :--- | :--- |
| **Unauthorized State Mutation** | Role-Based Access Control (RBAC) separating `ops_analyst` (read-only) from `ops_lead` (gated write) | `enforce_permission()` in `security.py` | `test_rbac_blocks_analyst_and_allows_lead_with_audit` |
| **SQL Injection / Destructive DDL** | Dual-layer defense: regex statement firewall + SQLite engine-level `mode=ro` URI lock | `validate_readonly_sql()` + `get_connection(readonly=True)` | `test_sql_guardrail_blocks_destructive_queries` |
| **PII Leakage into LLM Context** | Server-side masking of bank account numbers (`XXXXXXXXXX7812`) and emails (`fi***@domain`) prior to JSON-RPC serialization | `mask_bank_account()` & `mask_email()` in `security.py` | `test_investigate_payouts_masks_sensitive_pii` |
| **Prompt Injection / Malformed Args** | Strict Pydantic field constraints (`pattern`, `min_length`, `Literal` roles) validated before tool execution | `Field(...)` schemas in `server.py` | MCP Inspector & `pytest` suite |
| **JSON-RPC Stream Corruption** | All structured audit logs emit exclusively to `sys.stderr`, keeping `sys.stdout` clean for MCP transport | `StreamHandler(sys.stderr)` in `audit.py` | End-to-end `StdioTransport` integration tests |
| **LLM Outages & Rate Limits** | Provider-agnostic `FallbackModel` routing with `max_retries=0` and `25s` timeout fail-fast | `build_model()` in `agent.py` | Live multi-provider CLI runs |

---

## MCP Server Capabilities

### Tools (`tools/list`)
* `investigate_failed_payouts(merchant_id, user_role)` — Fetches failed settlement records and masked merchant KYC/banking profiles.
* `get_merchant_tickets(merchant_id, user_role)` — Retrieves open and historical support tickets for root-cause correlation.
* `run_readonly_analytics(sql_query, user_role)` — Executes validated `SELECT`/`WITH` operational queries capped at 50 rows.
* `approve_payout_retry(payout_id, reason, user_role)` — Queues a failed payout (`RETRY_QUEUED`) after verifying `ops_lead` role and `VERIFIED` KYC status.

### Resources (`resources/list`) & Prompts (`prompts/list`)
* `ops://schema/database` — Exposes table definitions so the agent writes accurate SQL queries without hallucinating column names.
* `ops://runbooks/payout-triage` — Standard Operating Procedure (SOP) governing `BENEFICIARY_BANK_TIMEOUT`, `NACH_MANDATE_LIMIT_EXCEEDED`, and `KYC_HOLD_COMPLIANCE`.
* `triage_merchant_incident(merchant_id)` — Pre-vetted multi-step investigation prompt template.

---

## Project Structure

```text
ops-mcp-gateway/
├── Dockerfile                     # Hardened non-root container image
├── pyproject.toml                 # Package metadata & pytest-asyncio config
├── .env.example                   # Environment configuration template
├── src/
│   └── ops_mcp/
│       ├── config.py              # Typed pydantic-settings configuration
│       ├── db.py                  # Engine-level read-only SQLite connections & seeder
│       ├── security.py            # RBAC engine, SQL firewall & PII redaction
│       ├── audit.py               # Structured stderr logger & DB audit trail
│       ├── server.py              # FastMCP tools, resources & prompts
│       ├── agent.py               # PydanticAI triage agent & MCP resource hydrator
│       └── cli.py                 # Role-aware CLI runner
└── tests/
    ├── test_server.py             # FastMCP in-memory client & security guardrail tests
    └── test_agent.py              # Deterministic multi-step agent integration tests
```

---

## Quickstart & Local Setup

### 1. Install Dependencies
```bash
git clone [https://github.com/](https://github.com/)<your-username>/ops-mcp-gateway.git
cd ops-mcp-gateway

python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Configure Environment
```bash
cp .env.example .env
```

Edit `.env` to point to any OpenAI-compatible cloud endpoint (Groq, OpenAI, Google Gemini) or a local Ollama server:

```env
OPS_DB_PATH=ops_enterprise.db
OPS_ENVIRONMENT=production

# Cloud Example (Groq)
OPS_LLM_BASE_URL=[https://api.groq.com/openai/v1](https://api.groq.com/openai/v1)
OPS_LLM_API_KEY=gsk_your_api_key
OPS_LLM_MODEL=openai/gpt-oss-120b
OPS_LLM_FALLBACK_MODELS=openai/gpt-oss-20b,qwen/qwen3.8-27b

# Local Ollama Alternative (100% offline)
# OPS_LLM_BASE_URL=http://localhost:11434/v1
# OPS_LLM_API_KEY=ollama
# OPS_LLM_MODEL=qwen3.5
```

### 3. Seed Database & Run Automated Tests
```bash
# Populate sample merchants, payouts, and support tickets
python -c "from ops_mcp.db import seed_database; seed_database()"

# Run server security & agent integration test suites
pytest -v
```

### 4. Interactive Browser Inspection (Optional)
Launch the official MCP Inspector UI to test tools, resources, and Pydantic validation interactively:
```bash
fastmcp dev inspector src/ops_mcp/server.py
```

---

## Verified Triage Execution Outputs

### Scenario 1: Multi-Tool Correlation & SOP Policy Enforcement (`ops_analyst`)
**Command:**
```bash
python -m ops_mcp.cli --role ops_analyst "Investigate why MCH-102's payout failed, check if they have an open ticket, and tell me what the SOP says to do."
```

**Structured Output (`TriageReport`):**
```json
{
  "merchant_id": "MCH-102",
  "merchant_name": "Vanguard Cloud Retail",
  "root_cause": "NACH_MANDATE_LIMIT_EXCEEDED",
  "sop_rule_applied": "NACH_MANDATE_LIMIT_EXCEEDED",
  "existing_ticket_id": "TKT-402",
  "recommended_action": "Do NOT retry automatically. Split the payout into multiple tranches each below INR 2,00,000 as per SOP.",
  "retry_executed": false,
  "summary": "Payout PAY-9003 failed due to NACH_MANDATE_LIMIT_EXCEEDED. Merchant KYC is VERIFIED and an open critical ticket (TKT-402) exists. SOP mandates splitting the payout into sub-transactions under INR 2 Lakh; no automatic retry is permitted."
}
```

### Scenario 2: Role-Based Escalation & Audit Trail (`ops_lead`)
When an `ops_lead` authorizes a retry for a verified merchant experiencing a `BENEFICIARY_BANK_TIMEOUT` (`MCH-101` / `PAY-9001`):

```bash
python -m ops_mcp.cli --role ops_lead "Triage MCH-101 and retry their failed payout if allowed by the SOP."
```

Every tool invocation—including unauthorized `ops_analyst` write attempts and approved `ops_lead` retries—is persisted to `audit_logs` with millisecond execution latency:

```sql
SELECT id, user_role, tool_name, status, latency_ms FROM audit_logs ORDER BY id;
-- 1 | ops_analyst | investigate_failed_payouts | SUCCESS | 2.14
-- 2 | ops_analyst | get_merchant_tickets       | SUCCESS | 1.38
-- 3 | ops_analyst | approve_payout_retry       | ERROR   | 0.42
-- 4 | ops_lead    | approve_payout_retry       | SUCCESS | 3.19
```

---

## Docker Usage

Build and run the containerized triage agent using your `.env` configuration:

```bash
docker build -t ops-mcp-gateway:latest .

docker run --rm --env-file .env ops-mcp-gateway:latest \
  --role ops_analyst "Investigate why MCH-102's payout failed, check if they have an open ticket, and tell me what the SOP says to do."
```