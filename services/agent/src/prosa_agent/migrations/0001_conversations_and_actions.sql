CREATE TABLE agent.conversations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- One row per turn element. `event` rows record what happened outside the model (an operator
-- confirmed or rejected an action) and are shown to the model on the next turn.
CREATE TABLE agent.messages (
    id              bigserial PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES agent.conversations (id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant', 'tool', 'event')),
    content         text NOT NULL,
    tool_calls      jsonb,
    tool_call_id    text,
    tool_name       text,
    is_error        boolean NOT NULL DEFAULT false,
    -- The provider's own representation of an assistant turn (Claude content blocks, thinking
    -- included), replayed unchanged on the next request.
    native          jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_conversation ON agent.messages (conversation_id, id);

-- A write the model proposed. Only POST /actions/{id}/confirm executes it.
CREATE TABLE agent.actions (
    id              uuid PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES agent.conversations (id) ON DELETE CASCADE,
    kind            text NOT NULL CHECK (kind = 'refund'),
    payment_id      uuid NOT NULL,
    amount_minor    bigint NOT NULL CHECK (amount_minor > 0),
    currency        text NOT NULL,
    summary         text NOT NULL,
    status          text NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'EXECUTED', 'FAILED', 'REJECTED', 'EXPIRED')),
    -- Execution attempts so far. An attempt whose answer was lost may have refunded, so an
    -- action with attempts > 0 never expires; retrying reuses the same idempotency key.
    attempts        int NOT NULL DEFAULT 0,
    result          jsonb,
    error           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    decided_at      timestamptz
);
CREATE UNIQUE INDEX actions_one_pending_per_payment ON agent.actions (payment_id) WHERE status = 'PENDING';
CREATE INDEX actions_conversation ON agent.actions (conversation_id, created_at);
