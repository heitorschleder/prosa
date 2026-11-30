import { render, screen } from "@testing-library/react";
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
});
