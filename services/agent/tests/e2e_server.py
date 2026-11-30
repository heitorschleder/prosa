"""The agent with a real Postgres, fake downstreams and a deterministic chat model, for the browser
end-to-end tests in apps/web/e2e. Serves the built widget and console from apps/web/dist.

    uv run python tests/e2e_server.py          # http://127.0.0.1:8699

The model is a keyword script, not a language model: the e2e tests check the widget, the handoff
queue and the console, not the quality of answers (the eval suite does that).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import uvicorn
from fakes import World, add_buyer_order, call, payment, say
from testcontainers.community.postgres import PostgresContainer

from prosa_agent.api import create_app
from prosa_agent.config import Settings
from prosa_agent.db import connect, migrate
from prosa_agent.llm import ChatMessage, ToolSpec

ORDER = "5bd7aa93-0000-4000-a000-000000002658"
PAYMENT = "1454e78f-0000-4000-a000-000000006133"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PORT = int(os.environ.get("E2E_PORT", "8699"))


class KeywordModel:
    name = "keyword"

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage:
        last = messages[-1]
        if last.role == "tool":
            return say(self._after_tool(last))
        text = last.content.rsplit("\n\n", 1)[-1]
        lowered = text.lower()
        names = {t.name for t in tools}
        if "slow" in lowered:
            time.sleep(3)
            return say("Here is a late answer.")
        if "propose_refund" in names:
            found = re.search(r"refund (\d+) on (" + UUID.pattern + ")", lowered)
            if found:
                return call(
                    "propose_refund", payment_id=found[2], amount_minor=int(found[1]), reason="damaged"
                )
            if UUID.search(lowered):
                return call("get_payment", payment_id=UUID.findall(lowered)[0])
        if "person" in lowered or "refund" in lowered:
            return call("handoff_to_human", reason="Customer wants a refund for a damaged item")
        ids, emails = UUID.findall(lowered), EMAIL.findall(lowered)
        if ids and emails and "track_my_order" in names:
            return call("track_my_order", order_id=ids[0], email=emails[0])
        return call("search_docs", query=text[:200])

    def _after_tool(self, result: ChatMessage) -> str:
        content = json.loads(result.content)
        if result.tool_name == "handoff_to_human":
            return "I have passed this to a person from support. They will answer here."
        if "error" in content:
            return (
                f"Sorry: {content['error']}"
                if "No order" not in content["error"]
                else ("I could not find an order with that number and email. Please check both.")
            )
        if result.tool_name == "track_my_order":
            shipment = content["shipments"][0] if content["shipments"] else None
            where = f" Your package is {shipment['status'].replace('_', ' ').lower()}." if shipment else ""
            return f"Your order is {content['status'].lower()}.{where}"
        if result.tool_name == "propose_refund":
            return "I proposed the refund. Confirm or reject it below."
        if result.tool_name == "get_payment":
            return f"The payment is {content['status'].lower()}."
        passages = content.get("passages") or []
        return f"From the documentation: {passages[0]['section']}." if passages else "The docs do not say."


def main() -> None:
    static = Path(__file__).resolve().parents[3] / "apps" / "web" / "dist"
    world = World()
    world.knowledge.hits = [
        {
            "source": "balaio",
            "path": "README.md",
            "title": "Balaio",
            "heading": "Balaio > Delivery > Tracking a package",
            "text": "Each package has a tracking code...",
            "score": 0.03,
        }
    ]
    add_buyer_order(world, ORDER)
    world.vintem.add(
        payment(payment_id=PAYMENT, amount=4_980, description=f"Balaio order {ORDER} payment 4f505fd5")
    )
    with PostgresContainer("pgvector/pgvector:pg16", driver=None) as pg:
        url = pg.get_connection_url()
        with connect(url) as conn:
            migrate(conn)
        settings = Settings(database_url=url, operator_token="sandbox-operator-token", static_dir=str(static))
        app = create_app(
            settings, model=KeywordModel(), toolbox=world.toolbox, customer_toolbox=world.customer_toolbox
        )
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
