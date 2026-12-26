"""Authenticated maintenance requests. Tool results come from the local MCP server."""
import json
import logging
from uuid import UUID

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .db import connect
from .maintenance import EQUIPMENT, MaintenanceError, TicketPayload, get_draft, prepare_ticket, review_ticket
from .mcp_adapter import mcp_request
from .security import require

log = logging.getLogger(__name__)


async def maintenance_api(request):
    from starlette.concurrency import run_in_threadpool
    from .web import check_origin

    check_origin(request)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 16_384:
            raise HTTPException(413, "Request too large.")
        data.extend(chunk)
    try:
        body = json.loads(data)
        if not isinstance(body, dict):
            raise ValueError
        action = body["action"]
        if action in {"history", "tickets", "prepare"}:
            identity = require(request, roles={"technician", "approver", "admin"} if action == "prepare" else None)
            equipment = body["equipment_id"]
            if not isinstance(equipment, str) or len(equipment) > 64 or not EQUIPMENT.fullmatch(equipment):
                raise ValueError
            result = await run_in_threadpool(equipment_action, identity, equipment, action, body)
            if action != "prepare":
                tool = "get_equipment_history" if action == "history" else "get_open_tickets"
                result = await mcp_request(tool, {"equipment_id": equipment})
        elif action in {"draft", "approve", "reject", "execute"}:
            identity = require(request, roles={"approver", "admin"})
            result = await run_in_threadpool(review_action, identity, action, body)
            if action in {"approve", "execute"} and result.get("execute"):
                result = await mcp_request("create_ticket", result["execute"])
        else:
            raise ValueError
    except MaintenanceError as exc:
        log.info("maintenance action rejected", extra={"action": locals().get("action")})
        raise HTTPException(409, "Maintenance action refused or unavailable.") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, "Invalid maintenance request.") from exc
    log.info("maintenance action complete", extra={"action": action, "identity": identity.name})
    return JSONResponse(json.loads(json.dumps(result, default=str)))



async def agent_data(request, query):
    """Select only fixed, authorized tools from a user message."""
    from starlette.concurrency import run_in_threadpool
    from .maintenance_workflow import classify_request

    def classify():
        with connect() as conn:
            return classify_request(conn, query)

    action = await run_in_threadpool(classify)
    if isinstance(action, dict):
        return (action["status"], action["reason"], False)
    if action.route == "document":
        return None
    identity = require(request, roles={"technician", "approver", "admin"} if action.route == "prepare" else None)
    await run_in_threadpool(equipment_action, identity, action.equipment_id, "read", {})
    args = {"equipment_id": action.equipment_id}
    parts = []
    try:
        if action.route in {"history", "combined", "prepare"}:
            history = await mcp_request("get_equipment_history", args)
            if action.route == "prepare":
                incident = next((item for item in history["incidents"] if item["code"] == action.incident_code), None)
                if not incident:
                    return ("needs_clarification", "Provide a known incident code for this equipment.", False)
                draft = await run_in_threadpool(equipment_action, identity, action.equipment_id, "prepare", {
                    "title": f"{incident['code']} - {incident['summary']}",
                    "description": f"Review the reported incident for {action.equipment_id}.",
                    "incident_code": incident["code"],
                })
                return ("awaiting_human_approval", f"Synthetic draft {draft['id']} awaits human approval.", False)
            events = [item["summary"] for item in history["events"][:8]]
            parts.append("History: [synthetic] " + ("; ".join(events) if events else "no records"))
        if action.route in {"tickets", "combined"}:
            result = await mcp_request("get_open_tickets", args)
            titles = [item["payload"]["title"] for item in result["tickets"][:8]]
            parts.append("Open tickets: [synthetic] " + ("; ".join(titles) if titles else "none"))
    except MaintenanceError as exc:
        raise HTTPException(409, "Maintenance action refused or unavailable.") from exc
    return ("answered", "\n".join(parts), bool(action.question))


def equipment_action(identity, equipment, action, body):
    with connect() as conn:
        row = conn.execute("SELECT source_key FROM maintenance_equipment WHERE id=%s", (equipment,)).fetchone()
        if not row or not identity.allows(row["source_key"]):
            raise HTTPException(404, "Equipment not available.")
        if action == "prepare":
            payload = TicketPayload(equipment, body["title"], body["description"],
                                    body.get("priority", "normal"), body.get("incident_code"))
            return {**prepare_ticket(conn, payload), "status": "awaiting_human_approval", "synthetic": True}


def review_action(identity, action, body):
    draft_id = UUID(body["draft_id"])
    with connect() as conn:
        state = get_draft(conn, draft_id)
        draft = state["draft"]
        row = conn.execute("SELECT source_key FROM maintenance_equipment WHERE id=%s",
                           (draft["equipment_id"],)).fetchone()
        if not row or not identity.allows(row["source_key"]):
            raise HTTPException(404, "Draft not available.")
        if action == "draft":
            return state
        if action in {"approve", "reject"}:
            review_ticket(conn, draft_id, body["revision"], body["expected_hash"],
                          actor=identity.name, credential=body["operator_password"], decision=action)
            if action == "reject":
                return {"status": "rejected", "synthetic": True}
            state = get_draft(conn, draft_id)
        approval = state["approval"]
        if not approval:
            raise MaintenanceError("No human approval")
        return {"execute": {"draft_id": str(draft_id), "approval_id": str(approval["id"]),
                            "expected_hash": approval["payload_hash"],
                            "idempotency_key": f"web:{draft_id}:{approval['revision']}"}}
