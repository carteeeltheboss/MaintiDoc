"""Route document and synthetic business requests without granting approval authority."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
import re
from typing import Literal

from .maintenance import (
    MaintenanceError, TicketPayload, get_equipment_history, get_open_tickets, prepare_ticket,
)
from .retrieval import identifiers
from .workflow import Workflow

Route = Literal["document", "history", "tickets", "prepare", "combined"]
DocumentWorkflow = Callable[[str | None], Workflow]


@dataclass(frozen=True)
class MaintenanceRequest:
    route: Route
    equipment_id: str | None = None
    question: str | None = None
    draft: TicketPayload | None = None
    incident_code: str | None = None


def classify_request(conn, query: str) -> MaintenanceRequest | dict:
    """Classify language without running a tool or drafting a ticket."""
    if not query.strip() or len(query) > 2000:
        raise MaintenanceError("Provide a question of 1 to 2000 characters")
    words = set(re.findall(r"\w+", query.casefold()))
    drafting = bool(words & {"ticket", "incident"}) and any(
        word.startswith(("prépar", "prepar", "créer", "create", "draft")) for word in words
    )
    history = bool(words & {"historique", "history"})
    tickets = bool(words & {"ticket", "tickets"}) and bool(words & {"ouvert", "ouverts", "open"})
    document = bool(words & {"manuel", "document", "manual", "figure", "schéma", "diagram"})
    if not (drafting or history or tickets):
        return MaintenanceRequest("document", question=query)
    codes = identifiers(query)
    with conn.transaction():
        equipment = conn.execute(
            "SELECT id FROM maintenance_equipment WHERE id = ANY(%s::text[])", (sorted(codes),),
        ).fetchall()
    if len(equipment) != 1:
        return {"synthetic": True, "router": "deterministic_rules", "status": "needs_clarification",
                "reason": "Provide one known equipment identifier"}
    equipment_id = equipment[0]["id"]
    incident_codes = [code for code in sorted(codes - {equipment_id}) if any(c.isdigit() for c in code)]
    if drafting and len(incident_codes) > 1:
        return {"synthetic": True, "router": "deterministic_rules", "status": "needs_clarification",
                "reason": "Provide one incident code"}
    route = "prepare" if drafting else "combined" if document or (history and tickets) else "history" if history else "tickets"
    return MaintenanceRequest(
        route, equipment_id, query if document else None,
        incident_code=incident_codes[0] if incident_codes else None,
    )


def route_question(conn, query: str, workflow: DocumentWorkflow | None) -> dict:
    """Deterministic demonstration routing; only a draft can be prepared from language."""
    request = classify_request(conn, query)
    if isinstance(request, dict):
        return request
    return {**route_request(conn, request, workflow), "router": "deterministic_rules"}


def route_request(conn, request: MaintenanceRequest, workflow: DocumentWorkflow | None = None) -> dict:
    if request.route not in {"document", "history", "tickets", "prepare", "combined"}:
        raise MaintenanceError("Unsupported maintenance route")
    if request.route != "document" and not request.equipment_id:
        raise MaintenanceError("Provide the equipment identifier")
    if request.route == "document" and not request.question:
        raise MaintenanceError("Provide the document question")
    if request.route == "prepare" and request.draft and request.draft.equipment_id != request.equipment_id:
        raise MaintenanceError("Provide a draft payload for the selected equipment")
    result = {"synthetic": True, "route": request.route}
    scope = None
    with conn.transaction():
        if request.route in {"history", "combined", "prepare"}:
            result["history"] = get_equipment_history(conn, request.equipment_id)
            scope = result["history"]["equipment"]["source_key"]
        if request.route in {"tickets", "combined", "prepare"}:
            result["open_tickets"] = get_open_tickets(conn, request.equipment_id)
            scope = result["open_tickets"]["equipment"]["source_key"]
    if request.question:
        if workflow is None:
            result["document"] = {"status": "unavailable", "error": "provider_unavailable"}
        else:
            state = workflow(scope).run(request.question)
            result["document"] = {
                "status": state.status, "error": state.error, "answer": state.response,
                "citations": [asdict(citation) for citation in state.citations],
                "trace": state.trace, "provider_mode": state.provider_mode,
            }
    if request.route == "prepare":
        payload = request.draft
        if payload is None:
            incidents = result["history"]["incidents"]
            selected = next((item for item in incidents if item["code"] == request.incident_code), None)
            if selected is None:
                result.update(status="needs_clarification", reason="Provide a known incident for this equipment")
                return result
            payload = TicketPayload(
                request.equipment_id, f"{selected['code']} · {selected['summary']}",
                f"Démonstration synthétique. Vérification à préparer pour {request.equipment_id}.",
                incident_code=selected["code"],
            )
        result["draft"] = prepare_ticket(conn, payload)
        result["status"] = "awaiting_human_approval"
    return result
