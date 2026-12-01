import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { fakeFetch } from "../../test/fakeFetch";
import { ConsoleApi } from "./api";
import { Copilot } from "./Copilot";

const action = (status: string) => ({
  id: "a1",
  kind: "refund",
  paymentId: "p1",
  amountMinor: 2490,
  currency: "BRL",
  summary: "Refund R$ 24,90 of R$ 49,80 on card •••• 1111 payment p1. R$ 24,90 stays refundable.",
  status,
  attempts: status === "EXECUTED" ? 1 : 0,
  error: null,
  expiresAt: "2026-11-30T10:10:00Z",
});

function setup(confirm: () => [number, unknown]) {
  let confirms = 0;
  const fetchFn = fakeFetch({
    "POST /conversations": () => [201, { id: "k1" }],
    "POST /conversations/k1/messages": () => [
      200,
      { reply: "I proposed the refund; please confirm.", toolCalls: [{ name: "propose_refund", arguments: {}, isError: false }], actions: [action("PENDING")] },
    ],
    "POST /actions/a1/confirm": () => {
      confirms += 1;
      return confirm();
    },
  });
  render(<Copilot api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} handoffId="c1" />);
  return { confirms: () => confirms };
}

describe("Copilot", () => {
  it("shows a proposed refund with Confirm and Reject, and confirms once", async () => {
    const { confirms } = setup(() => [200, action("EXECUTED")]);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask the copilot" }), "refund one pack");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText("I proposed the refund; please confirm.")).toBeVisible();
    expect(screen.getByText(/Refund R\$ 24,90 of R\$ 49,80/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
    const confirm = screen.getByRole("button", { name: "Confirm refund" });
    await userEvent.dblClick(confirm);
    expect(await screen.findByText("Refunded")).toBeVisible();
    expect(confirms()).toBe(1);
    expect(screen.queryByRole("button", { name: "Confirm refund" })).toBeNull();
  });

  it("tells the operator to confirm again when Vintém is unreachable", async () => {
    setup(() => [503, { detail: "vintem unavailable" }]);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask the copilot" }), "refund one pack");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await userEvent.click(await screen.findByRole("button", { name: "Confirm refund" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Vintém is unreachable. Nothing is lost; confirm again in a moment.",
    );
    expect(screen.getByRole("button", { name: "Confirm refund" })).toBeEnabled();
  });

  it("shows the tools the copilot used, as cards between the question and the reply", async () => {
    setup(() => [200, action("EXECUTED")]);
    await userEvent.type(screen.getByRole("textbox", { name: "Ask the copilot" }), "refund one pack");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    const reply = await screen.findByText("I proposed the refund; please confirm.");
    const log = screen.getByRole("list", { name: "Copilot conversation" });
    const items = within(log).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("refund one pack"),
      expect.stringContaining("Proposed a refund"),
      expect.stringContaining("I proposed the refund"),
    ]);
    expect(within(items[1] as HTMLElement).getByText("Proposed")).toBeVisible();
    expect(reply).toBeVisible();
  });

  it("restores the copilot conversation with its tool calls, without a result it does not know", async () => {
    sessionStorage.setItem("prosa.console.copilot.c2", "k2");
    const fetchFn = fakeFetch({
      "GET /conversations/k2": () => [
        200,
        {
          messages: [
            { role: "user", content: "status of p1" },
            { role: "assistant", content: "", toolCalls: [{ name: "get_payment", arguments: { payment_id: "p1" } }] },
            { role: "tool", content: "{}", toolName: "get_payment" },
            { role: "assistant", content: "It is captured." },
          ],
          actions: [],
        },
      ],
    });
    render(<Copilot api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} handoffId="c2" />);
    expect(await screen.findByText("Looked up a payment")).toBeVisible();
    expect(screen.getByText("It is captured.")).toBeVisible();
    expect(screen.queryByText("Done")).toBeNull();
    sessionStorage.clear();
  });

  it("restores the result of each tool call when it is known", async () => {
    sessionStorage.setItem("prosa.console.copilot.c3", "k3");
    const fetchFn = fakeFetch({
      "GET /conversations/k3": () => [
        200,
        {
          messages: [
            { role: "user", content: "status of p1 and p2" },
            {
              role: "assistant",
              content: "",
              toolCalls: [
                { name: "get_payment", arguments: { payment_id: "p1" }, isError: false },
                { name: "get_payment", arguments: { payment_id: "p2" }, isError: true },
              ],
            },
            { role: "assistant", content: "p1 is captured; p2 was not found." },
          ],
          actions: [],
        },
      ],
    });
    render(<Copilot api={new ConsoleApi({ token: "t", operator: "Ana" }, fetchFn)} handoffId="c3" />);
    expect(await screen.findByText("Done")).toBeVisible();
    expect(screen.getByText("Failed")).toBeVisible();
    sessionStorage.clear();
  });
});
