import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { fakeFetch } from "../../test/fakeFetch";
import { ConsoleApi } from "./api";
import { Queue } from "./Queue";

const session = { token: "t", operator: "Ana" };
const item = {
  id: "c1",
  status: "waiting",
  reason: "Customer asked for a person",
  handoffAt: "2026-11-30T10:00:00Z",
  assignedTo: null,
  createdAt: "2026-11-30T09:58:00Z",
  lastCustomerMessage: "my package is late",
  waitingMessages: 2,
};

describe("Queue", () => {
  it("lists waiting conversations with a link to each", async () => {
    const api = new ConsoleApi(session, fakeFetch({ "GET /handoffs": () => [200, { data: [item] }] }));
    render(<Queue api={api} pollMs={0} />);
    const table = await screen.findByRole("table");
    const row = within(table).getAllByRole("row")[1];
    if (!row) throw new Error("no row");
    expect(within(row).getByText("Customer asked for a person")).toBeVisible();
    expect(within(row).getByText("my package is late")).toBeVisible();
    expect(within(row).getByText("2")).toHaveClass("tr-num");
    expect(within(row).getByRole("link", { name: "Open" })).toHaveAttribute("href", "#/c/c1");
  });

  it("says what the empty queue means", async () => {
    const api = new ConsoleApi(session, fakeFetch({ "GET /handoffs": () => [200, { data: [] }] }));
    render(<Queue api={api} pollMs={0} />);
    expect(await screen.findByText("No one is waiting")).toBeVisible();
    expect(screen.getByText(/Conversations appear here when a customer asks for a person/)).toBeVisible();
  });

  it("switches tabs to the assigned conversations", async () => {
    const fetchFn = fakeFetch({
      "GET /handoffs": (_, url) => [200, { data: url.includes("assigned") ? [{ ...item, status: "assigned", assignedTo: "Bruno" }] : [] }],
    });
    render(<Queue api={new ConsoleApi(session, fetchFn)} pollMs={0} />);
    await userEvent.click(screen.getByRole("tab", { name: "In progress" }));
    expect(await screen.findByText("Bruno")).toBeVisible();
    expect(screen.getByRole("tab", { name: "In progress" })).toHaveAttribute("aria-selected", "true");
  });

  it("shows a load error with a retry", async () => {
    let calls = 0;
    const fetchFn = fakeFetch({
      "GET /handoffs": () => (++calls === 1 ? [503, { detail: "database unavailable" }] : [200, { data: [item] }]),
    });
    render(<Queue api={new ConsoleApi(session, fetchFn)} pollMs={0} />);
    expect(await screen.findByText("database unavailable")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("my package is late")).toBeVisible();
  });

  it("shows how long each customer has waited as a badge, and who has each conversation", async () => {
    const now = Date.parse("2026-11-30T10:20:00Z");
    vi.spyOn(Date, "now").mockReturnValue(now);
    const fetchFn = fakeFetch({
      "GET /handoffs": (_, url) => [
        200,
        { data: url.includes("assigned") ? [{ ...item, status: "assigned", assignedTo: "Bruno Lima" }] : [item] },
      ],
    });
    render(<Queue api={new ConsoleApi(session, fetchFn)} pollMs={0} />);
    const badge = (await screen.findByText("20 min")).closest(".tr-badge");
    expect(badge).toHaveClass("tr-badge--danger");
    await userEvent.click(screen.getByRole("tab", { name: "In progress" }));
    const row = within(await screen.findByRole("table")).getAllByRole("row")[1] as HTMLElement;
    const assigned = within(row).getByText("Bruno Lima");
    expect(assigned).toBeVisible();
    expect(assigned.querySelector(".tr-avatar")).toHaveTextContent("BL");
    vi.restoreAllMocks();
  });

  it("lists closed conversations without an urgency badge", async () => {
    const fetchFn = fakeFetch({ "GET /handoffs": () => [200, { data: [{ ...item, status: "closed" }] }] });
    render(<Queue api={new ConsoleApi(session, fetchFn)} pollMs={0} />);
    await userEvent.click(screen.getByRole("tab", { name: "Closed" }));
    const row = within(await screen.findByRole("table")).getAllByRole("row")[1] as HTMLElement;
    expect(row.querySelector(".tr-badge")).toBeNull();
  });

  it("puts an icon on every tab", () => {
    const api = new ConsoleApi(session, fakeFetch({ "GET /handoffs": () => [200, { data: [] }] }));
    render(<Queue api={api} pollMs={0} />);
    for (const tab of screen.getAllByRole("tab")) expect(tab.querySelector("svg[aria-hidden='true']")).not.toBeNull();
  });
});
