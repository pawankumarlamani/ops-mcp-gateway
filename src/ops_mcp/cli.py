import argparse
import asyncio
from ops_mcp.agent import run_triage_query


async def _async_main() -> None:
    parser = argparse.ArgumentParser(description="Internal Operations AI Triage Agent")
    parser.add_argument("query", help="Operational question or triage instruction")
    parser.add_argument(
        "--role",
        choices=["ops_analyst", "ops_lead"],
        default="ops_analyst",
        help="Caller RBAC role (default: ops_analyst)",
    )
    args = parser.parse_args()

    report = await run_triage_query(query=args.query, user_role=args.role)
    print("\n=== STRUCTURED TRIAGE REPORT ===")
    print(report.model_dump_json(indent=2))


def main() -> None:
    asyncio.run(_async_main())


if __name__ == "__main__":
    main()