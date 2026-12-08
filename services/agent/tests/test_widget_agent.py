import uuid
from contextlib import nullcontext

import psycopg
import pytest
from fakes import ScriptedModel, World, add_buyer_order, call, say
from test_handoffs import make_widget_conversation

from prosa_agent import handoffs
from prosa_agent.agent import Agent, BotInactive, BotTurnLimit, ConversationChanged, ConversationNotFound
from prosa_agent.conversations import ConversationStore
from prosa_agent.db import ConnectionFactory, connect
from prosa_agent.llm import ChatMessage
from prosa_agent.prompts import CUSTOMER_SYSTEM, SYSTEM

ORDER = "00000000-0000-4000-a000-0000000000c1"


class RecordingModel(ScriptedModel):
    def __init__(self, *steps: ChatMessage) -> None:
        super().__init__(*steps)
        self.systems: list[str] = []

    def complete(self, system, messages, tools):  # type: ignore[no-untyped-def]
        self.systems.append(system)
        return super().complete(system, messages, tools)


def widget_agent(world: World, model: ScriptedModel, max_bot_turns: int = 20) -> Agent:
    return Agent(
        model,
        world.customer_toolbox,
        ConversationStore(),
        max_tool_rounds=6,
        system=CUSTOMER_SYSTEM,
        channel="widget",
        max_bot_turns=max_bot_turns,
    )


def db(conn: psycopg.Connection) -> ConnectionFactory:
    return lambda: nullcontext(conn)


@pytest.fixture
def cid(conn: psycopg.Connection) -> uuid.UUID:
    return make_widget_conversation(conn)


def test_widget_turn_uses_customer_prompt_and_tools(
    customer_world: World,
    conn: psycopg.Connection,
    cid: uuid.UUID,
) -> None:
    model = RecordingModel(
        call("track_my_order", order_id=ORDER, email="ana.souza@example.com"), say("It is on its way.")
    )
    turn = widget_agent(customer_world, model).respond(
        db(conn), cid, f"Where is {ORDER}? ana.souza@example.com"
    )
    assert turn.reply == "It is on its way."
    assert turn.handoff is None
    assert model.systems == [CUSTOMER_SYSTEM, CUSTOMER_SYSTEM]
    assert [t.name for t in model.tools_seen[0]] == ["search_docs", "track_my_order", "handoff_to_human"]
    row = conn.execute("SELECT bot_turns FROM agent.conversations WHERE id = %s", (cid,)).fetchone()
    assert row == (1,)


def test_model_handoff_moves_conversation_to_waiting(
    customer_world: World,
    conn: psycopg.Connection,
    cid: uuid.UUID,
) -> None:
    model = ScriptedModel(
        call("handoff_to_human", reason="wants a refund"), say("A person will answer here.")
    )
    turn = widget_agent(customer_world, model).respond(db(conn), cid, "I want my money back")
    assert turn.handoff is not None and turn.handoff.status == "waiting"
    assert turn.handoff.reason == "wants a refund"
    view = ConversationStore().customer_view(conn, cid)
    assert [m["author"] for m in view] == ["customer", "assistant", "system"]
    assert view[-1]["text"] == "The assistant handed the conversation to a person: wants a refund"


def test_handoff_during_turn_drops_bot_reply(
    pg_url: str,
    customer_world: World,
    conn: psycopg.Connection,
    cid: uuid.UUID,
) -> None:
    def customer_presses_button(_: list[ChatMessage]) -> ChatMessage:
        with connect(pg_url) as other, other.transaction():
            handoffs.request(other, cid, handoffs.DEFAULT_HANDOFF_REASON, source="customer")
        return say("Here is a late answer.")

    model = ScriptedModel(customer_presses_button)
    with pytest.raises(ConversationChanged):
        widget_agent(customer_world, model).respond(db(conn), cid, "hello")
    view = ConversationStore().customer_view(conn, cid)
    assert [(m["author"], m["text"]) for m in view] == [("system", "The customer asked for a person")]


def test_waiting_conversation_does_not_call_model(
    customer_world: World,
    conn: psycopg.Connection,
    cid: uuid.UUID,
) -> None:
    handoffs.request(conn, cid, "help", source="customer")
    conn.commit()
    model = ScriptedModel()
    with pytest.raises(BotInactive) as e:
        widget_agent(customer_world, model).respond(db(conn), cid, "hello?")
    assert e.value.status == "waiting"
    assert model.seen == []


def test_bot_turn_limit(customer_world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    model = ScriptedModel(say("one"), say("two"))
    a = widget_agent(customer_world, model, max_bot_turns=2)
    a.respond(db(conn), cid, "1")
    a.respond(db(conn), cid, "2")
    with pytest.raises(BotTurnLimit):
        a.respond(db(conn), cid, "3")
    assert len(model.seen) == 2


def test_operator_channel_cannot_open_widget_conversation(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    operator = Agent(ScriptedModel(), world.toolbox, ConversationStore(), max_tool_rounds=6, system=SYSTEM)
    with pytest.raises(ConversationNotFound):
        operator.respond(db(conn), cid, "hello")


def test_widget_channel_cannot_open_operator_conversation(world: World, conn: psycopg.Connection) -> None:
    operator_cid = ConversationStore().create(conn)
    conn.commit()
    with pytest.raises(ConversationNotFound):
        widget_agent(world, ScriptedModel()).respond(db(conn), operator_cid, "hello")


def test_customer_view_hides_tool_rows(
    customer_world: World,
    conn: psycopg.Connection,
    cid: uuid.UUID,
) -> None:
    model = ScriptedModel(call("search_docs", query="returns"), say("You can return within 7 days."))
    widget_agent(customer_world, model).respond(db(conn), cid, "Can I return it?")
    view = ConversationStore().customer_view(conn, cid)
    assert [(m["author"], m["text"]) for m in view] == [
        ("customer", "Can I return it?"),
        ("assistant", "You can return within 7 days."),
    ]
    first_id = view[0]["id"]
    assert [m["id"] for m in ConversationStore().customer_view(conn, cid, after=first_id)] == [view[1]["id"]]


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def customer_world() -> World:
    w = World()
    add_buyer_order(w, ORDER)
    return w


@pytest.mark.parametrize(
    "reply",
    [
        "Vou encaminhar sua solicitação para um assistente humano. Um especialista entrará em contato.",
        "Um membro da nossa equipe entrará em contato com você brevemente.",
        "I'll pass this to a person from our team; they will get back to you shortly.",
        "A support agent will contact you soon.",
        "Vou te passar para um atendente.",
        "Someone from our support team will answer you here shortly.",
    ],
)
def test_reply_promising_a_person_queues_the_conversation(
    customer_world: World, conn: psycopg.Connection, cid: uuid.UUID, reply: str
) -> None:
    turn = widget_agent(customer_world, ScriptedModel(say(reply))).respond(db(conn), cid, "my mug is broken")
    assert turn.handoff is not None and turn.handoff.status == "waiting"
    assert turn.handoff.reason == "it told the customer a person would help"


@pytest.mark.parametrize(
    "reply",
    [
        "Your order is confirmed. The courier will collect it soon.",
        "Para rastrear, preciso do número do pedido e do e-mail.",
        "You can talk to a person at any time with the button above.",
        "The seller will contact you when it ships.",
        "The courier will contact you before delivery.",
        "Would you like me to transfer you to a person?",
        "If you want, I can hand you over to a person.",
        "Posso te encaminhar para um atendente, se quiser?",
        "Quer falar com um atendente humano?",
        "I cannot pass this to a person right now.",
    ],
)
def test_ordinary_replies_do_not_queue(
    customer_world: World, conn: psycopg.Connection, cid: uuid.UUID, reply: str
) -> None:
    turn = widget_agent(customer_world, ScriptedModel(say(reply))).respond(db(conn), cid, "hi")
    assert turn.handoff is None


def test_operator_channel_has_no_promise_guard(world: World, conn: psycopg.Connection) -> None:
    operator_cid = ConversationStore().create(conn)
    conn.commit()
    model = ScriptedModel(say("A person from our team will contact you."))
    turn = Agent(model, world.toolbox, ConversationStore(), max_tool_rounds=6).respond(
        db(conn), operator_cid, "x"
    )
    assert turn.handoff is None


def test_status_change_without_event_still_drops_the_turn(
    pg_url: str, customer_world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    def operator_takes_it_quietly(_: list[ChatMessage]) -> ChatMessage:
        with connect(pg_url) as other, other.transaction():
            other.execute(
                "UPDATE agent.conversations SET status = 'assigned', assigned_to = 'Ana' WHERE id = %s",
                (cid,),
            )
        return say("late")

    with pytest.raises(ConversationChanged):
        widget_agent(customer_world, ScriptedModel(operator_takes_it_quietly)).respond(db(conn), cid, "hi")
    assert ConversationStore().customer_view(conn, cid) == []


PASS = "sp_" + "p" * 43


def forced_widget_agent(world: World, model: ScriptedModel) -> Agent:
    return Agent(
        model,
        world.customer_toolbox,
        ConversationStore(),
        max_tool_rounds=6,
        system=CUSTOMER_SYSTEM,
        channel="widget",
        forced_call=world.customer_toolbox.forced_call,
    )


def test_signed_in_order_question_answered_from_memory_gets_the_lookup_anyway(
    customer_world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    # qwen2.5:7b asked a signed-in buyer for the order number instead of calling the tool (live run, E5).
    add_buyer_order(customer_world, ORDER)
    customer_world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    conn.execute("UPDATE agent.conversations SET buyer_pass = %s WHERE id = %s", (PASS, cid))
    model = ScriptedModel(say("Please send the order number and email."), say("It is on its way."))

    turn = forced_widget_agent(customer_world, model).respond(db(conn), cid, "Where is my order?")

    assert turn.reply == "It is on its way."
    assert [(t["name"], t["arguments"]) for t in turn.tool_calls] == [("track_my_order", {})]
    assert not turn.tool_calls[0]["isError"]


def test_no_forced_lookup_without_a_pass_or_for_other_questions(
    customer_world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    customer_world.balaio.passes[PASS] = ("Ana Souza", [])
    model = ScriptedModel(say("Send the order number and email."))
    turn = forced_widget_agent(customer_world, model).respond(db(conn), cid, "Where is my order?")
    assert turn.tool_calls == []

    conn.execute("UPDATE agent.conversations SET buyer_pass = %s WHERE id = %s", (PASS, cid))
    model = ScriptedModel(say("We accept Pix and cards."))
    turn = forced_widget_agent(customer_world, model).respond(db(conn), cid, "How can I pay?")
    assert turn.tool_calls == []


def test_portuguese_order_question_is_forced_too(
    customer_world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    add_buyer_order(customer_world, ORDER)
    customer_world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    conn.execute("UPDATE agent.conversations SET buyer_pass = %s WHERE id = %s", (PASS, cid))
    model = ScriptedModel(say("Qual o número do pedido?"), say("Está a caminho."))

    turn = forced_widget_agent(customer_world, model).respond(db(conn), cid, "Cadê minha encomenda?")

    assert [t["name"] for t in turn.tool_calls] == ["track_my_order"]
