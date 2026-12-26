"""Optional MCP stdio integration. Direct tool execution remains protocol-independent."""

from collections.abc import Callable
import json
import os
import sys
from typing import TypedDict
from uuid import UUID

from .db import connect
from .maintenance import MaintenanceError, create_ticket, get_equipment_history, get_open_tickets
from .workflow import ProviderUnavailable


class EquipmentHistoryOutput(TypedDict):
    synthetic: bool
    equipment: dict
    events: list[dict]
    incidents: list[dict]


class OpenTicketsOutput(TypedDict):
    synthetic: bool
    equipment: dict
    tickets: list[dict]


class CreateTicketOutput(TypedDict):
    synthetic: bool
    replayed: bool
    ticket: dict

TOOL_INPUT_SCHEMAS = {
    "get_equipment_history": {
        "type": "object", "required": ["equipment_id"],
        "properties": {"equipment_id": {"type": "string"}},
        "additionalProperties": False,
    },
    "get_open_tickets": {
        "type": "object", "required": ["equipment_id"],
        "properties": {"equipment_id": {"type": "string"}},
        "additionalProperties": False,
    },
    "create_ticket": {
        "type": "object", "required": ["draft_id", "approval_id", "expected_hash", "idempotency_key"],
        "properties": {
            "draft_id": {"type": "string", "format": "uuid"},
            "approval_id": {"type": "string", "format": "uuid"},
            "expected_hash": {"type": "string"},
            "idempotency_key": {"type": "string"},
        },
        "additionalProperties": False,
    },
}


def build_mcp_server(connection: Callable = connect):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise ProviderUnavailable("The official MCP SDK is not installed in the project environment") from exc

    server = FastMCP("MaintiDoc synthetic maintenance")

    @server.tool(name="get_equipment_history")
    def history(equipment_id: str) -> EquipmentHistoryOutput:
        """Read synthetic history and incidents for an equipment identifier."""
        with connection() as conn:
            return json.loads(json.dumps(get_equipment_history(conn, equipment_id), default=str))

    @server.tool(name="get_open_tickets")
    def tickets(equipment_id: str) -> OpenTicketsOutput:
        """Read open synthetic maintenance tickets."""
        with connection() as conn:
            return json.loads(json.dumps(get_open_tickets(conn, equipment_id), default=str))

    @server.tool(name="create_ticket")
    def execute(draft_id: UUID, approval_id: UUID, expected_hash: str, idempotency_key: str) -> CreateTicketOutput:
        """Create a synthetic ticket only with a matching persisted human approval."""
        with connection() as conn:
            return json.loads(json.dumps(
                create_ticket(conn, draft_id, approval_id, expected_hash, idempotency_key), default=str,
            ))

    return server


async def mcp_request(name: str | None = None, arguments: dict | None = None):
    """Discover or call a real stdio server when the SDK is present."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ProviderUnavailable("The official MCP SDK is not installed in the project environment") from exc

    if name is not None and name not in TOOL_INPUT_SCHEMAS:
        raise MaintenanceError("Unknown MCP maintenance tool")
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "maintidoc", "mcp-server"], env={key: value for key, value in os.environ.items()
             if key.startswith("POSTGRES_") or key in {"MAINTIDOC_DSN", "PYTHONPATH", "PYTHONUTF8"}},
    )
    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            if name is None:
                return [tool.model_dump(mode="json") for tool in (await session.list_tools()).tools]
            result = await session.call_tool(name, arguments or {})
            if result.isError:
                raise MaintenanceError("MCP tool returned an error")
            if result.structuredContent is None:
                raise MaintenanceError("MCP tool did not return structured content")
            return result.structuredContent
