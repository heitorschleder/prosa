import { EmptyState, LoadError, Table } from "@heitorschleder/trama";
import { useState } from "react";
import { ApiError, type ConsoleApi, type QueueItem } from "./api";
import { fullDate, since } from "./format";
import { usePoll } from "./usePoll";

type Tab = "waiting" | "assigned" | "closed";
const TABS: { id: Tab; label: string }[] = [
  { id: "waiting", label: "Waiting" },
  { id: "assigned", label: "In progress" },
  { id: "closed", label: "Closed" },
];
const EMPTY: Record<Tab, [string, string]> = {
  waiting: ["No one is waiting", "Conversations appear here when a customer asks for a person, or the assistant hands one over."],
  assigned: ["No conversation in progress", "Claim one from Waiting to answer the customer."],
  closed: ["No closed conversations", "Conversations you close are listed here."],
};

export function Queue({ api, pollMs = 5000 }: { api: ConsoleApi; pollMs?: number }) {
  const [tab, setTab] = useState<Tab>("waiting");
  const [items, setItems] = useState<QueueItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  usePoll(
    async () => {
      try {
        setItems(await api.queue(tab));
        setError(null);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "The queue could not load.");
      }
    },
    pollMs,
    `${tab}:${attempt}`,
  );

  const select = (next: Tab) => {
    setItems(null);
    setTab(next);
  };

  return (
    <section className="tr-stack" aria-labelledby="queue-title">
      <h1 id="queue-title">Handoff queue</h1>
      <div role="tablist" aria-label="Conversations" className="pc-tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className="pc-tab"
            onClick={() => select(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={TABS.find((t) => t.id === tab)?.label}>
        {error && items === null ? (
          <LoadError title="The queue could not load" retry={() => setAttempt((n) => n + 1)}>
            <p>{error}</p>
          </LoadError>
        ) : items === null ? (
          <p className="tr-muted" role="status">
            Loading…
          </p>
        ) : items.length === 0 ? (
          <EmptyState title={EMPTY[tab][0]}>{EMPTY[tab][1]}</EmptyState>
        ) : (
          <Table label="Conversations">
            <thead>
              <tr>
                <th scope="col">
                  <span className="tr-visually-hidden">Open</span>
                </th>
                <th scope="col">{tab === "closed" ? "Asked for a person" : "Waiting"}</th>
                <th scope="col">Reason</th>
                <th scope="col">Last customer message</th>
                <th scope="col" className="tr-num">
                  Unanswered
                </th>
                <th scope="col">Assigned to</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <a href={`#/c/${item.id}`}>Open</a>
                  </td>
                  <td title={fullDate(item.handoffAt)}>{since(item.handoffAt)}</td>
                  <td className="pc-reason-cell">{item.reason ?? "—"}</td>
                  <td className="pc-preview">{item.lastCustomerMessage || "—"}</td>
                  <td className="tr-num">{item.waitingMessages}</td>
                  <td>{item.assignedTo ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {error && items !== null && <p className="tr-muted">Could not refresh: {error}</p>}
      </div>
    </section>
  );
}
