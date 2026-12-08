"""Actual MCP tools. Write tools require a valid one-time approved record."""

from mcp.server.fastmcp import FastMCP
from . import store

mcp = FastMCP("rizhi-retail")


@mcp.tool()
def get_order(order_id: str, principal: str) -> dict:
    """Read one order owned by the trusted principal supplied by the gateway."""
    return store.order(order_id, principal)


@mcp.tool()
def get_product(sku: str) -> dict:
    """Read public SKU data."""
    return store.product(sku)


@mcp.tool()
def create_delay_ticket(order_id: str, principal: str, idempotency_key: str) -> dict:
    """Create a shipping-delay ticket only when business conditions hold."""
    return store.ticket(order_id, principal, "delivery_delay", idempotency_key)


@mcp.tool()
def submit_approved_request(approval_id: str, principal: str) -> dict:
    """Consume gateway-approved refund/address request; no direct financial settlement."""
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM approval WHERE id=? AND user_id=? AND status='approved'",
            (approval_id, principal),
        ).fetchone()
        if not row:
            return {"error": "approval_required"}
        db.execute("UPDATE approval SET status='consumed' WHERE id=?", (approval_id,))
        db.execute(
            "INSERT OR IGNORE INTO tickets(order_id,user_id,kind,state,idempotency) VALUES(?,?,?,'pending',?)",
            (row["order_id"], principal, row["kind"], approval_id),
        )
        result = db.execute(
            "SELECT * FROM tickets WHERE idempotency=?", (approval_id,)
        ).fetchone()
        return dict(result)


if __name__ == "__main__":
    store.init()
    mcp.run()
