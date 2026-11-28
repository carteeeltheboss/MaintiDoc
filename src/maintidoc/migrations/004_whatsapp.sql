CREATE TABLE whatsapp_inbox (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id text NOT NULL UNIQUE,
    phone_number_id text NOT NULL,
    sender text NOT NULL,
    document text NOT NULL,
    question text NOT NULL,
    media_id text,
    state text NOT NULL DEFAULT 'pending' CHECK (
        state IN ('pending', 'processing', 'sending', 'sent', 'failed', 'delivery_uncertain')
    ),
    outgoing_id text,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX whatsapp_pending ON whatsapp_inbox (phone_number_id, sequence) WHERE state = 'pending';
CREATE INDEX whatsapp_context ON whatsapp_inbox (phone_number_id, sender, document, sequence DESC)
    WHERE state = 'sent';
