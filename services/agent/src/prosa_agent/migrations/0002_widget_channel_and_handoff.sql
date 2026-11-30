-- Conversations now come from two channels. `operator`: a support operator talking to the copilot
-- (operator token). `widget`: a buyer in the chat widget (visitor token, customer tools only).
-- Widget conversations can be handed to a person: bot → waiting → assigned → closed.
ALTER TABLE agent.conversations
    ADD COLUMN channel            text NOT NULL DEFAULT 'operator' CHECK (channel IN ('operator', 'widget')),
    ADD COLUMN status             text NOT NULL DEFAULT 'bot'
                                  CHECK (status IN ('bot', 'waiting', 'assigned', 'closed')),
    -- sha256 of the visitor token; the token itself is only ever in the buyer's browser.
    ADD COLUMN visitor_token_hash bytea,
    ADD COLUMN bot_turns          int NOT NULL DEFAULT 0,
    ADD COLUMN failed_lookups     int NOT NULL DEFAULT 0,
    ADD COLUMN handoff_reason     text,
    ADD COLUMN handoff_at         timestamptz,
    ADD COLUMN assigned_to        text,
    ADD COLUMN assigned_at        timestamptz,
    ADD COLUMN closed_at          timestamptz,
    ADD CONSTRAINT widget_has_token CHECK (channel = 'operator' OR visitor_token_hash IS NOT NULL),
    ADD CONSTRAINT assigned_has_operator CHECK (status <> 'assigned' OR assigned_to IS NOT NULL);

CREATE INDEX conversations_queue ON agent.conversations (status, handoff_at) WHERE channel = 'widget';

-- `operator`: a person's reply to the buyer, with the operator's name in `author`.
ALTER TABLE agent.messages DROP CONSTRAINT messages_role_check;
ALTER TABLE agent.messages
    ADD CONSTRAINT messages_role_check CHECK (role IN ('user', 'assistant', 'tool', 'event', 'operator')),
    ADD COLUMN author text;
