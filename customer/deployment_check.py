"""Fail the image build if the bundled MCP server cannot start or serve tools.

Run with ``python -m customer.deployment_check``. Uses a temporary synthetic
database and real stdio transport; no model, API key, or network is needed.
"""

from __future__ import annotations

import asyncio
from importlib.metadata import version
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory


EXPECTED_MCP_VERSION = "1.30.0"
EXPECTED_TOOLS = {
    "get_order",
    "get_product",
    "create_delay_ticket",
    "submit_approved_request",
}


async def check_mcp() -> dict:
    installed = version("mcp")
    if installed != EXPECTED_MCP_VERSION:
        raise RuntimeError(
            f"MCP dependency mismatch: installed {installed}; "
            f"this build requires mcp=={EXPECTED_MCP_VERSION}. "
            "Rebuild the image with the current pyproject.toml and app bundle."
        )

    # Import after checking the version so v2 produces a useful build error.
    from .mcp_client import call_tool, tools_session

    previous_db = os.environ.get("RIZHI_DB_PATH")
    with TemporaryDirectory(prefix="rizhi-mcp-check-") as tmp:
        os.environ["RIZHI_DB_PATH"] = str(Path(tmp) / "business.sqlite")
        try:
            async with tools_session("customer.mcp_server") as session:
                listing = await asyncio.wait_for(session.list_tools(), timeout=15)
                names = {tool.name for tool in listing.tools}
                missing = EXPECTED_TOOLS - names
                if missing:
                    raise RuntimeError(f"MCP tools missing: {sorted(missing)}")
                product = await call_tool(session, "get_product", {"sku": "SKU-001"})
                if product.get("sku") != "SKU-001" or product.get("price") != 99:
                    raise RuntimeError("MCP product lookup returned unexpected data")
        finally:
            if previous_db is None:
                os.environ.pop("RIZHI_DB_PATH", None)
            else:
                os.environ["RIZHI_DB_PATH"] = previous_db

    return {
        "status": "passed",
        "mcp_version": installed,
        "transport": "stdio",
        "tools": sorted(names),
        "tool_call": "get_product",
        "sku": product["sku"],
    }


def main() -> None:
    print(json.dumps(asyncio.run(check_mcp()), ensure_ascii=False))


if __name__ == "__main__":
    main()
