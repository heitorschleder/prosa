import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { bodyOf, fakeFetch } from "../../test/fakeFetch";
import { ConsoleApi } from "./api";
import { Conversation } from "./Conversation";

const handoff = (status: string, assignedTo: string | null) => ({
  id: "c1",
  status,
  reason: "item broken",
  handoffAt: "2026-11-30T10:00:00Z",
  assignedTo,
  assignedAt: null,
  closedAt: null,
  createdAt: "2026-11-30T09:58:00Z",
});
const messages = [
  { id: 1, author: "customer", text: "my mug arrived broken", at: "2026-11-30T10:00:00Z" },
  { id: 2, author: "system", text: "The customer asked for a person: item broken", at: "2026-11-30T10:00:01Z" },
];
const toolCalls = [{ name: "search_docs", arguments: { query: "returns" }, isError: false, at: "2026-11-30T10:00:00Z" }];

describe("Conversation", () => {
  it("keeps the reply box disabled until the operator claims, then sends as them", async () => {
    let state = handoff("waiting", null);
    const sent: Record<string, unknown>[] = [];
    const fetchFn = fakeFetch({
      "GET /handoffs/c1": () => [200, { handoff: state, messages, toolCalls }],
      "POST /handoffs/c1/claim": (init) => {
        state = handoff("assigned", String(bodyOf(init).operator));
        return [200, state];
      },
      "POST /handoffs/c1/messages": (init) => {
        sent.push(bodyOf(init));
        return [200, { messageId: 9 }];
      },
    });
    render(<Conversation api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} id="c1" pollMs={0} />);
    expect(await screen.findByText("my mug arrived broken")).toBeVisible();
    expect(screen.getByText("Searched the docs")).toBeInTheDocument();
    const box = screen.getByRole("textbox", { name: "Reply to the customer" });
    expect(box).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Claim" }));
    expect(await screen.findByRole("button", { name: "Return to queue" })).toBeVisible();
    await userEvent.type(box, "Sorry about that, I will sort it out.");
    await userEvent.click(screen.getByRole("button", { name: "Send reply" }));
    expect(sent).toEqual([{ operator: "Ana", text: "Sorry about that, I will sort it out." }]);
    expect(box).toHaveValue("");
  });

  it("shows who holds the conversation when the claim loses", async () => {
    const fetchFn = fakeFetch({
      "GET /handoffs/c1": () => [200, { handoff: handoff("waiting", null), messages, toolCalls: [] }],
      "POST /handoffs/c1/claim": () => [
        409,
        { detail: "Bruno has this conversation", handoff: handoff("assigned", "Bruno") },
      ],
    });
    render(<Conversation api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} id="c1" pollMs={0} />);
    await userEvent.click(await screen.findByRole("button", { name: "Claim" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Bruno has this conversation");
    expect(screen.getByRole("textbox", { name: "Reply to the customer" })).toBeDisabled();
  });

  it("a failed reply keeps the text", async () => {
    const fetchFn = fakeFetch({
      "GET /handoffs/c1": () => [200, { handoff: handoff("assigned", "Ana"), messages, toolCalls: [] }],
      "POST /handoffs/c1/messages": () => [503, { detail: "database unavailable" }],
    });
    render(<Conversation api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} id="c1" pollMs={0} />);
    const box = await screen.findByRole("textbox", { name: "Reply to the customer" });
    await userEvent.type(box, "hello");
    await userEvent.click(screen.getByRole("button", { name: "Send reply" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    expect(box).toHaveValue("hello");
  });

  it("puts avatars beside the transcript: the customer, the assistant, and the operator's initials", async () => {
    const lines = [
      ...messages,
      { id: 3, author: "assistant", text: "Passing you to a person.", at: "2026-11-30T10:00:02Z" },
      { id: 4, author: "operator", text: "Bruno here", at: "2026-11-30T10:01:00Z", operatorName: "Bruno Lima" },
    ];
    const fetchFn = fakeFetch({
      "GET /handoffs/c1": () => [200, { handoff: handoff("assigned", "Bruno Lima"), messages: lines, toolCalls: [] }],
    });
    render(<Conversation api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} id="c1" pollMs={0} />);
    const transcript = await screen.findByRole("list", { name: "Conversation with the customer" });
    const items = transcript.querySelectorAll("li");
    expect(items[0]?.querySelector(".pc-avatar--customer")).not.toBeNull();
    expect(items[2]?.querySelector(".pc-avatar--assistant")).not.toBeNull();
    expect(items[3]?.querySelector(".tr-avatar")).toHaveTextContent("BL");
  });
});
