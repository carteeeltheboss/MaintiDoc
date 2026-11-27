from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from psycopg import OperationalError, sql

from maintidoc.db import connect
from maintidoc.documents import ingest_pdf
from maintidoc.maintenance import (
    ApprovalRequired, DuplicateTicket, MaintenanceError, TicketPayload, bootstrap_operator, create_ticket,
    get_audit, get_draft, get_equipment_history, get_open_tickets, prepare_ticket, review_ticket,
)
from maintidoc.maintenance_workflow import MaintenanceRequest, route_request
from maintidoc.mcp_adapter import TOOL_INPUT_SCHEMAS, build_mcp_server
from maintidoc.providers import ProviderConfig
from maintidoc.retrieval import retrieve
from maintidoc.workflow import ProviderUnavailable, Workflow
from maintidoc.workflow_fixture import FixtureLanguageProvider

pytestmark = pytest.mark.integration
ACTOR = "operator-test"
PASSWORD = "fixture-only-password"
PAYLOAD = TicketPayload("POMPE-AXI", "Débit réduit", "Contrôle fictif de la pompe.", "normal", "PX-12")


@pytest.fixture
def operator(database):
    conn, schema = database
    bootstrap_operator(conn, ACTOR, PASSWORD)
    return conn, schema


def decide(conn, draft, decision, **kwargs):
    return review_ticket(
        conn, draft["id"], draft["revision"], draft["payload_hash"],
        actor=ACTOR, credential=PASSWORD, decision=decision, **kwargs,
    )


def execute(conn, draft, key="fixture-operation"):
    return create_ticket(conn, draft["id"], draft["approval_id"], draft["payload_hash"], key)


def alternate_connection(schema):
    conn = connect()
    conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
    conn.commit()
    return conn


def test_history_open_tickets_and_validation(database):
    conn, _ = database
    history = get_equipment_history(conn, "POMPE-AXI")
    assert history["synthetic"] and history["events"] and history["incidents"][0]["code"] == "PX-12"
    assert get_open_tickets(conn, "POMPE-AXI")["tickets"] == []
    with pytest.raises(MaintenanceError, match="Unknown equipment"):
        get_equipment_history(conn, "UNKNOWN-ID")
    with pytest.raises(MaintenanceError, match="Invalid equipment"):
        get_open_tickets(conn, "invalide")
    with pytest.raises(MaintenanceError, match="Unknown incident"):
        prepare_ticket(conn, replace(PAYLOAD, incident_code="LM-04"))


def test_approval_credential_and_idempotent_creation_across_connections(operator):
    conn, schema = operator
    draft = prepare_ticket(conn, PAYLOAD)
    with pytest.raises(ApprovalRequired):
        create_ticket(conn, draft["id"], uuid4(), draft["payload_hash"], "fake-approval")
    with pytest.raises(ApprovalRequired, match="authentication"):
        review_ticket(conn, draft["id"], 1, draft["payload_hash"],
                      actor=ACTOR, credential="invented-by-agent", decision="approve")
    with alternate_connection(schema) as resumed:
        assert get_draft(resumed, draft["id"])["draft"]["status"] == "pending"
        resumed.commit()
        approved = decide(resumed, draft, "approve")
    with alternate_connection(schema) as restarted:
        result = execute(restarted, approved)
        assert not result["replayed"] and result["ticket"]["payload"]["incident_code"] == "PX-12"
        assert execute(restarted, approved)["ticket"]["id"] == result["ticket"]["id"]
        assert execute(restarted, approved)["replayed"]
        assert len(get_open_tickets(restarted, "POMPE-AXI")["tickets"]) == 1
        assert [row["action"] for row in get_audit(restarted, draft["id"])] == [
            "prepared", "approved", "created",
        ]


@pytest.mark.parametrize("decision,status", [("reject", "rejected"), ("cancel", "cancelled")])
def test_rejection_or_cancellation_revokes_approval(operator, decision, status):
    conn, _ = operator
    approved = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    assert decide(conn, approved, decision)["status"] == status
    with pytest.raises(ApprovalRequired):
        execute(conn, approved)


def test_modification_and_expiry_invalidate_old_approvals(operator):
    conn, _ = operator
    approved = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    modification = decide(conn, approved, "modify", replacement=replace(PAYLOAD, priority="high"))
    assert modification["status"] == "pending" and modification["revision"] == 2
    with pytest.raises(ApprovalRequired):
        execute(conn, approved)
    with pytest.raises(ApprovalRequired):
        decide(conn, approved, "approve")
    revised = decide(conn, modification, "approve")
    conn.execute("""
        UPDATE maintenance_approvals SET approved_at = now() - interval '2 hours',
            expires_at = now() - interval '1 hour' WHERE id = %s
    """, (revised["approval_id"],))
    conn.commit()
    with pytest.raises(ApprovalRequired, match="expired"):
        execute(conn, revised)
    refreshed = decide(conn, revised, "approve")
    with pytest.raises(ApprovalRequired):
        execute(conn, revised)
    assert execute(conn, refreshed)["ticket"]["payload"]["priority"] == "high"


def test_reverting_payload_or_changing_its_target_does_not_reuse_approval(operator):
    conn, _ = operator
    original = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    changed = decide(conn, original, "modify", replacement=replace(PAYLOAD, priority="high"))
    reverted = decide(conn, changed, "modify", replacement=PAYLOAD)
    assert reverted["payload_hash"] == original["payload_hash"] and reverted["revision"] == 3
    with pytest.raises(ApprovalRequired):
        execute(conn, original)
    approved = decide(conn, reverted, "approve")
    conn.execute("UPDATE maintenance_drafts SET equipment_id = %s WHERE id = %s",
                 ("ARMOIRE-LUMA", approved["id"]))
    conn.commit()
    with pytest.raises(ApprovalRequired):
        execute(conn, approved)
    assert get_open_tickets(conn, "ARMOIRE-LUMA")["tickets"] == []


def test_open_duplicate_payload_or_idempotency_key_cannot_create_new_ticket(operator):
    conn, _ = operator
    first = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    execute(conn, first, "operation-one")
    other = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    with pytest.raises(DuplicateTicket):
        execute(conn, other, "operation-two")
    different = decide(conn, prepare_ticket(conn, replace(PAYLOAD, title="Autre titre")), "approve")
    with pytest.raises(DuplicateTicket):
        execute(conn, different, "operation-one")
    assert len(get_open_tickets(conn, "POMPE-AXI")["tickets"]) == 1


def test_concurrent_tool_replays_create_one_ticket(operator):
    conn, schema = operator
    approved = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")

    def worker(_):
        with alternate_connection(schema) as session:
            return execute(session, approved)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(worker, range(2))
    assert first["ticket"]["id"] == second["ticket"]["id"]
    assert sorted([first["replayed"], second["replayed"]]) == [False, True]


def test_interrupted_creation_rolls_back_and_draft_can_resume(operator):
    conn, schema = operator
    approved = decide(conn, prepare_ticket(conn, PAYLOAD), "approve")
    conn.execute("""
        CREATE FUNCTION break_maintenance_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.action = 'created' THEN
                PERFORM pg_terminate_backend(pg_backend_pid());
                PERFORM pg_sleep(0.05);
                RAISE EXCEPTION 'test: connection termination did not take effect';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER break_maintenance_audit BEFORE INSERT ON maintenance_audit
        FOR EACH ROW EXECUTE FUNCTION break_maintenance_audit();
    """)
    conn.commit()
    with pytest.raises(OperationalError), alternate_connection(schema) as writer:
        execute(writer, approved)
    assert get_draft(conn, approved["id"])["draft"]["status"] == "approved"
    assert get_open_tickets(conn, "POMPE-AXI")["tickets"] == []
    conn.execute("DROP TRIGGER break_maintenance_audit ON maintenance_audit")
    conn.commit()
    assert not execute(conn, approved)["replayed"]


def test_combined_route_collects_real_evidence_and_creates_only_pending_draft(database):
    conn, _ = database
    file = Path(__file__).resolve().parents[1] / "corpus" / "synthetic" / "pompe-axi-r2.pdf"
    provider = ProviderConfig("fixture").load()
    ingest_pdf(conn, file, "pompe", provider.text, provider.image, structured=True)
    def workflow(source):
        return Workflow(
            lambda query, strategy: retrieve(conn, query, mode=strategy, synthetic=True, source_key=source),
            FixtureLanguageProvider(),
        )
    combined = route_request(conn, MaintenanceRequest("combined", "POMPE-AXI", "PX-12"), workflow)
    assert combined["document"]["status"] == "answered" and combined["history"]["events"]
    unrelated = route_request(conn, MaintenanceRequest("combined", "ARMOIRE-LUMA", "PX-12"), workflow)
    assert unrelated["document"]["status"] == "insufficient_evidence" and unrelated["document"]["citations"] == []
    planned = route_request(conn, MaintenanceRequest("prepare", "POMPE-AXI", "PX-12", PAYLOAD), workflow)
    assert planned["document"]["citations"] and planned["draft"]["status"] == "pending"
    assert planned["open_tickets"]["tickets"] == []


def test_mcp_contract_excludes_operator_authority():
    assert set(TOOL_INPUT_SCHEMAS) == {"get_equipment_history", "get_open_tickets", "create_ticket"}
    assert "approval_id" in TOOL_INPUT_SCHEMAS["create_ticket"]["required"]
    if find_spec("mcp") is None:
        with pytest.raises(ProviderUnavailable, match="MCP SDK"):
            build_mcp_server()


def test_offline_cli_flow_persists_across_processes(operator):
    conn, _ = operator
    name = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
    conn.commit()
    env = dict(os.environ, PGOPTIONS=f"-c search_path={name},public")

    def run(*args, check=True):
        return subprocess.run(
            [sys.executable, "-m", "maintidoc", *args], env=env, check=check,
            capture_output=True, text=True, timeout=20,
        )

    def invoke(*args):
        return json.loads(run(*args).stdout)

    assert invoke("index-retrieval", "corpus/synthetic/pompe-axi-r2.pdf", "--source", "pompe",
                  "--fixture-vectors")["status"] == "created"
    assert invoke("workflow", "PX-12", "--fixture-ai")["status"] == "answered"
    assert invoke("maintenance", "ask", "historique POMPE-AXI")["history"]["events"]
    assert invoke("maintenance", "tickets", "POMPE-AXI")["open_tickets"]["tickets"] == []
    request = invoke("maintenance", "ask", "Prépare un ticket POMPE-AXI PX-12 et consulte le document",
                     "--fixture-ai")
    draft_id = request["draft"]["id"]
    assert request["document"]["citations"] and request["status"] == "awaiting_human_approval"
    assert invoke("maintenance", "resume", draft_id)["draft"]["status"] == "pending"
    blocked = run("maintenance", "review", draft_id, "approve", "--actor", ACTOR, check=False)
    assert blocked.returncode != 0 and "interactive terminal" in blocked.stderr
    # Trusted test fixture simulates an operator credential, never an LLM decision.
    persisted = get_draft(conn, UUID(draft_id))["draft"]
    conn.commit()
    approved = decide(conn, persisted, "approve")
    args = ("maintenance", "execute", draft_id, "--approval", str(approved["approval_id"]),
            "--hash", approved["payload_hash"], "--key", "cli-fixture-idempotency")
    created = invoke(*args)
    assert invoke(*args)["replayed"]
    assert invoke("maintenance", "resume", draft_id)["ticket"]["id"] == created["ticket"]["id"]
    assert [item["action"] for item in invoke("maintenance", "audit", draft_id)["actions"]] == [
        "prepared", "approved", "created",
    ]
