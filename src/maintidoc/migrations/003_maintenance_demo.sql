CREATE TABLE maintenance_equipment (
    id text PRIMARY KEY,
    label text NOT NULL,
    source_key text NOT NULL,
    synthetic boolean NOT NULL DEFAULT true CHECK (synthetic)
);

CREATE TABLE maintenance_history (
    id text PRIMARY KEY,
    equipment_id text NOT NULL REFERENCES maintenance_equipment(id),
    occurred_at timestamptz NOT NULL,
    summary text NOT NULL
);

CREATE TABLE maintenance_incidents (
    equipment_id text NOT NULL REFERENCES maintenance_equipment(id),
    code text NOT NULL,
    summary text NOT NULL,
    PRIMARY KEY (equipment_id, code)
);

CREATE TABLE maintenance_operators (
    actor text PRIMARY KEY,
    salt bytea NOT NULL,
    verifier bytea NOT NULL
);

CREATE TABLE maintenance_drafts (
    id uuid PRIMARY KEY,
    equipment_id text NOT NULL REFERENCES maintenance_equipment(id),
    revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
    status text NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled', 'created')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    approval_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status IN ('approved', 'created')) = (approval_id IS NOT NULL))
);

CREATE TABLE maintenance_approvals (
    id uuid PRIMARY KEY,
    draft_id uuid NOT NULL REFERENCES maintenance_drafts(id),
    revision integer NOT NULL CHECK (revision >= 1),
    payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    actor text NOT NULL REFERENCES maintenance_operators(actor),
    approved_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > approved_at),
    UNIQUE (draft_id, revision, payload_hash, id)
);

ALTER TABLE maintenance_drafts ADD CONSTRAINT maintenance_draft_matching_approval
    FOREIGN KEY (id, revision, payload_hash, approval_id)
    REFERENCES maintenance_approvals(draft_id, revision, payload_hash, id);

CREATE TABLE maintenance_tickets (
    id uuid PRIMARY KEY,
    draft_id uuid NOT NULL UNIQUE REFERENCES maintenance_drafts(id),
    revision integer NOT NULL,
    approval_id uuid NOT NULL UNIQUE,
    equipment_id text NOT NULL REFERENCES maintenance_equipment(id),
    payload jsonb NOT NULL,
    payload_hash text NOT NULL,
    idempotency_key text NOT NULL UNIQUE CHECK (length(idempotency_key) BETWEEN 1 AND 128),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (draft_id, revision, payload_hash, approval_id)
        REFERENCES maintenance_approvals(draft_id, revision, payload_hash, id)
);

CREATE UNIQUE INDEX maintenance_open_payload_key
    ON maintenance_tickets(payload_hash) WHERE status = 'open';

CREATE TABLE maintenance_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    draft_id uuid NOT NULL REFERENCES maintenance_drafts(id),
    action text NOT NULL CHECK (action IN ('prepared', 'modified', 'approved', 'rejected', 'cancelled', 'created')),
    actor text NOT NULL,
    revision integer NOT NULL,
    payload_hash text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO maintenance_equipment (id, label, source_key) VALUES
    ('POMPE-AXI', 'Pompe AXI fictive', 'pompe'),
    ('ARMOIRE-LUMA', 'Armoire LUMA fictive', 'armoire');

INSERT INTO maintenance_history (id, equipment_id, occurred_at, summary) VALUES
    ('DEMO-AXI-01', 'POMPE-AXI', '2025-01-07 08:00:00Z', 'Exercice fictif sur un debit reduit.'),
    ('DEMO-LUMA-01', 'ARMOIRE-LUMA', '2025-01-08 08:00:00Z', 'Verification fictive du voyant orange.');

INSERT INTO maintenance_incidents (equipment_id, code, summary) VALUES
    ('POMPE-AXI', 'PX-12', 'Anomalie synthetique de debit'),
    ('ARMOIRE-LUMA', 'LM-04', 'Signalisation synthetique');
