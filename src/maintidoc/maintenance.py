"""Synthetic maintenance services. Ticket creation requires a persisted human decision."""

from dataclasses import asdict, dataclass
from hashlib import pbkdf2_hmac
from hmac import compare_digest
import re
from secrets import token_bytes
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .embeddings import fingerprint

EQUIPMENT = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")
OPERATOR = re.compile(r"[a-z][a-z0-9_-]{1,39}")
BUSINESS_LOCK = 1689493503


class MaintenanceError(ValueError):
    """A safe, actionable business validation error."""


class ApprovalRequired(MaintenanceError):
    pass


class DuplicateTicket(MaintenanceError):
    pass


@dataclass(frozen=True)
class TicketPayload:
    equipment_id: str
    title: str
    description: str
    priority: str = "normal"
    incident_code: str | None = None

    def __post_init__(self):
        if not all(isinstance(item, str) for item in (self.equipment_id, self.title, self.description, self.priority)):
            raise MaintenanceError("Ticket fields must be text")
        if any("\x00" in item for item in (self.equipment_id, self.title, self.description, self.priority)):
            raise MaintenanceError("Ticket fields must not contain NUL characters")
        if not EQUIPMENT.fullmatch(self.equipment_id) or len(self.equipment_id) > 64:
            raise MaintenanceError("Invalid equipment identifier")
        if not (3 <= len(self.title.strip()) <= 140 and 5 <= len(self.description.strip()) <= 4000):
            raise MaintenanceError("Invalid title or description length")
        if self.priority not in {"low", "normal", "high"}:
            raise MaintenanceError("Invalid priority")
        if self.incident_code is not None and (not isinstance(self.incident_code, str)
                                                or not EQUIPMENT.fullmatch(self.incident_code)
                                                or len(self.incident_code) > 64):
            raise MaintenanceError("Invalid incident code")

    @property
    def checksum(self) -> str:
        return fingerprint(asdict(self))


def _equipment(conn, equipment_id):
    if not isinstance(equipment_id, str) or len(equipment_id) > 64 or not EQUIPMENT.fullmatch(equipment_id):
        raise MaintenanceError("Invalid equipment identifier")
    row = conn.execute("SELECT * FROM maintenance_equipment WHERE id = %s", (equipment_id,)).fetchone()
    if row is None:
        raise MaintenanceError("Unknown equipment identifier")
    return row


def get_equipment_history(conn, equipment_id: str) -> dict:
    equipment = _equipment(conn, equipment_id)
    events = conn.execute("""
        SELECT id, occurred_at, summary FROM maintenance_history
        WHERE equipment_id = %s ORDER BY occurred_at DESC, id LIMIT 100
    """, (equipment_id,)).fetchall()
    incidents = conn.execute("""
        SELECT code, summary FROM maintenance_incidents WHERE equipment_id = %s ORDER BY code LIMIT 100
    """, (equipment_id,)).fetchall()
    return {"synthetic": True, "equipment": equipment, "events": events, "incidents": incidents}


def get_open_tickets(conn, equipment_id: str) -> dict:
    equipment = _equipment(conn, equipment_id)
    tickets = conn.execute("""
        SELECT id, payload, status, created_at FROM maintenance_tickets
        WHERE equipment_id = %s AND status = 'open' ORDER BY created_at DESC, id LIMIT 100
    """, (equipment_id,)).fetchall()
    return {"synthetic": True, "equipment": equipment, "tickets": tickets}


def _check_payload(conn, payload):
    _equipment(conn, payload.equipment_id)
    if payload.incident_code and conn.execute("""
        SELECT 1 FROM maintenance_incidents WHERE equipment_id = %s AND code = %s
    """, (payload.equipment_id, payload.incident_code)).fetchone() is None:
        raise MaintenanceError("Unknown incident for this equipment")


def _audit(conn, draft, action, actor):
    conn.execute("""
        INSERT INTO maintenance_audit (draft_id, action, actor, revision, payload_hash)
        VALUES (%s, %s, %s, %s, %s)
    """, (draft["id"], action, actor, draft["revision"], draft["payload_hash"]))


def _draft(conn, draft_id: UUID, *, lock: bool = False):
    if not isinstance(draft_id, UUID):
        raise MaintenanceError("Invalid draft identifier")
    query = "SELECT * FROM maintenance_drafts WHERE id = %s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (draft_id,)).fetchone()
    if row is None:
        raise MaintenanceError("Unknown draft")
    return row


def prepare_ticket(conn, payload: TicketPayload) -> dict:
    with conn.transaction():
        _check_payload(conn, payload)
        draft = conn.execute("""
            INSERT INTO maintenance_drafts (id, equipment_id, status, payload, payload_hash)
            VALUES (%s, %s, 'pending', %s, %s) RETURNING *
        """, (uuid4(), payload.equipment_id, Jsonb(asdict(payload)), payload.checksum)).fetchone()
        _audit(conn, draft, "prepared", "workflow")
    return draft


def get_draft(conn, draft_id: UUID) -> dict:
    if not isinstance(draft_id, UUID):
        raise MaintenanceError("Invalid draft identifier")
    draft = conn.execute("""
        SELECT d.*, a.actor AS decision_actor, a.approved_at AS decision_approved_at,
               a.expires_at AS decision_expires_at, a.expires_at > clock_timestamp() AS decision_valid,
               t.id AS ticket_id, t.status AS ticket_status
        FROM maintenance_drafts d
        LEFT JOIN maintenance_approvals a ON a.id = d.approval_id
        LEFT JOIN maintenance_tickets t ON t.draft_id = d.id
        WHERE d.id = %s
    """, (draft_id,)).fetchone()
    if draft is None:
        raise MaintenanceError("Unknown draft")
    decision = {name: draft.pop(f"decision_{name}") for name in ("actor", "approved_at", "expires_at", "valid")}
    approval = {
        "id": draft["approval_id"], "revision": draft["revision"], "payload_hash": draft["payload_hash"], **decision,
    } if draft["approval_id"] else None
    ticket_id, ticket_status = draft.pop("ticket_id"), draft.pop("ticket_status")
    ticket = {"id": ticket_id, "status": ticket_status} if ticket_id else None
    return {"synthetic": True, "draft": draft, "approval": approval, "ticket": ticket}


def get_audit(conn, draft_id: UUID) -> list[dict]:
    _draft(conn, draft_id)
    return conn.execute("""
        SELECT action, actor, revision, payload_hash, occurred_at
        FROM maintenance_audit WHERE draft_id = %s ORDER BY id
    """, (draft_id,)).fetchall()


def _verifier(password: str, salt: bytes) -> bytes:
    return pbkdf2_hmac("sha256", password.encode(), salt, 600_000)


def bootstrap_operator(conn, actor: str, password: str) -> None:
    if (not isinstance(actor, str) or not OPERATOR.fullmatch(actor)
            or not isinstance(password, str) or not 12 <= len(password) <= 200):
        raise MaintenanceError("Expected a valid operator ID and a password of 12 to 200 characters")
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (BUSINESS_LOCK,))
        if conn.execute("SELECT 1 FROM maintenance_operators LIMIT 1").fetchone() is not None:
            raise MaintenanceError("An operator has already been configured")
        salt = token_bytes(16)
        conn.execute(
            "INSERT INTO maintenance_operators (actor, salt, verifier) VALUES (%s, %s, %s)",
            (actor, salt, _verifier(password, salt)),
        )


def _authenticate(conn, actor, credential):
    if not isinstance(actor, str) or not isinstance(credential, str) or not 12 <= len(credential) <= 200:
        raise ApprovalRequired("Operator authentication required")
    row = conn.execute("SELECT salt, verifier FROM maintenance_operators WHERE actor = %s", (actor,)).fetchone()
    if row is None or not compare_digest(row["verifier"], _verifier(credential, row["salt"])):
        raise ApprovalRequired("Operator authentication required")


def _matches_payload(draft, expected_hash: str) -> bool:
    return (
        draft["payload_hash"] == expected_hash
        and fingerprint(draft["payload"]) == expected_hash
        and draft["equipment_id"] == draft["payload"].get("equipment_id")
    )


def review_ticket(
    conn, draft_id: UUID, revision: int, expected_hash: str, *,
    actor: str, credential: str, decision: str, replacement: TicketPayload | None = None,
) -> dict:
    if decision not in {"approve", "reject", "cancel", "modify"} or (decision == "modify") != (replacement is not None):
        raise MaintenanceError("Invalid operator decision")
    with conn.transaction():
        _authenticate(conn, actor, credential)
        draft = _draft(conn, draft_id, lock=True)
        if draft["revision"] != revision or draft["payload_hash"] != expected_hash:
            raise ApprovalRequired("Draft changed: present its current revision and hash")
        if draft["status"] not in {"pending", "approved"}:
            raise ApprovalRequired("Draft is already terminal")
        approval_id = None
        if decision == "modify":
            _check_payload(conn, replacement)
            updated = conn.execute("""
                UPDATE maintenance_drafts SET equipment_id = %s, payload = %s, payload_hash = %s,
                    revision = revision + 1, status = 'pending', approval_id = NULL
                WHERE id = %s RETURNING *
            """, (replacement.equipment_id, Jsonb(asdict(replacement)), replacement.checksum, draft_id)).fetchone()
            _audit(conn, updated, "modified", actor)
            return updated
        if decision == "approve":
            if not _matches_payload(draft, expected_hash):
                raise ApprovalRequired("Stored payload no longer matches its fingerprint")
            approval_id = uuid4()
            conn.execute("""
                INSERT INTO maintenance_approvals (id, draft_id, revision, payload_hash, actor, expires_at)
                VALUES (%s, %s, %s, %s, %s, now() + interval '30 minutes')
            """, (approval_id, draft_id, revision, expected_hash, actor))
        status = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[decision]
        updated = conn.execute("""
            UPDATE maintenance_drafts SET status = %s, approval_id = %s WHERE id = %s RETURNING *
        """, (status, approval_id, draft_id)).fetchone()
        _audit(conn, updated, status, actor)
    return updated


def create_ticket(conn, draft_id: UUID, approval_id: UUID, expected_hash: str, idempotency_key: str) -> dict:
    if not isinstance(approval_id, UUID) or not isinstance(expected_hash, str):
        raise ApprovalRequired("A recorded human approval is required")
    if not isinstance(idempotency_key, str) or not re.fullmatch(r"[a-zA-Z0-9:_-]{1,128}", idempotency_key):
        raise MaintenanceError("Invalid idempotency key")
    with conn.transaction():
        draft = _draft(conn, draft_id, lock=True)
        if draft["approval_id"] != approval_id or not _matches_payload(draft, expected_hash):
            raise ApprovalRequired("Approval does not match the current draft and payload")
        if draft["status"] == "created":
            previous = conn.execute("SELECT * FROM maintenance_tickets WHERE draft_id = %s", (draft_id,)).fetchone()
            if previous and previous["idempotency_key"] == idempotency_key:
                return {"synthetic": True, "replayed": True, "ticket": previous}
            raise DuplicateTicket("This draft already created a ticket")
        if draft["status"] != "approved":
            raise ApprovalRequired("Explicit human approval required")
        approval = conn.execute("""
            SELECT actor FROM maintenance_approvals WHERE id = %s AND draft_id = %s AND revision = %s
                AND payload_hash = %s AND expires_at > clock_timestamp()
        """, (approval_id, draft_id, draft["revision"], expected_hash)).fetchone()
        if approval is None:
            raise ApprovalRequired("Approval expired or is invalid")
        ticket = conn.execute("""
            INSERT INTO maintenance_tickets
                (id, draft_id, revision, approval_id, equipment_id, payload, payload_hash, idempotency_key)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING RETURNING *
        """, (uuid4(), draft_id, draft["revision"], approval_id, draft["equipment_id"],
              Jsonb(draft["payload"]), expected_hash, idempotency_key)).fetchone()
        if ticket is None:
            raise DuplicateTicket("An open ticket already has this payload or this idempotency key")
        conn.execute("UPDATE maintenance_drafts SET status = 'created' WHERE id = %s", (draft_id,))
        _audit(conn, draft, "created", approval["actor"])
    return {"synthetic": True, "replayed": False, "ticket": ticket}
