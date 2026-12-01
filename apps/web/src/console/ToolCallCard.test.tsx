import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ToolCallCard } from "./ToolCallCard";

const PAYMENT = "1454e78f-0000-4000-a000-000000006133";

describe("ToolCallCard", () => {
  it.each([
    ["search_docs", { query: "webhook retries" }, "Searched the docs", "webhook retries"],
    ["get_payment", { payment_id: PAYMENT }, "Looked up a payment", PAYMENT],
    ["track_order", { order_id: "o1" }, "Tracked an order", "o1"],
    ["track_my_order", { order_id: "o2", email: "a@example.com" }, "Looked up the customer's order", "o2"],
    ["propose_refund", { payment_id: PAYMENT, amount_minor: 2490 }, "Proposed a refund", `R$ 24,90 on ${PAYMENT}`],
    ["handoff_to_human", { reason: "broken mug" }, "Handed over to a person", "broken mug"],
  ])("names %s in words with its icon and what it was given", (name, args, label, detail) => {
    const { container } = render(<ToolCallCard call={{ name, arguments: args, isError: false }} />);
    expect(screen.getByText(label)).toBeVisible();
    expect(screen.getByText(detail)).toBeVisible();
    expect(container.querySelector(".pc-tool__icon svg")).not.toBeNull();
  });

  it("shows an unknown tool by its raw name", () => {
    render(<ToolCallCard call={{ name: "cancel_order", arguments: { order_id: "o1" }, isError: false }} />);
    expect(screen.getByText("cancel_order")).toBeVisible();
  });

  it("shows the result: done, failed, or nothing when it is not known", () => {
    const call = { name: "get_payment", arguments: { payment_id: PAYMENT } };
    const { rerender } = render(<ToolCallCard call={{ ...call, isError: false }} />);
    expect(screen.getByText("Done")).toBeVisible();
    rerender(<ToolCallCard call={{ ...call, isError: true }} />);
    expect(screen.getByText("Failed")).toBeVisible();
    rerender(<ToolCallCard call={call} />);
    expect(screen.queryByText("Done")).toBeNull();
    expect(screen.queryByText("Failed")).toBeNull();
  });

  it("does not call a proposed refund done: it waits for the operator", () => {
    render(<ToolCallCard call={{ name: "propose_refund", arguments: { payment_id: PAYMENT, amount_minor: 2490 }, isError: false }} />);
    expect(screen.queryByText("Done")).toBeNull();
    expect(screen.getByText("Proposed").closest(".tr-badge")).toHaveClass("tr-badge--neutral");
  });
});
