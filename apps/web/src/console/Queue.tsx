import { Avatar, EmptyState, Icon, LoadError, StatusBadge, Table, type IconComponent } from "@heitorschleder/trama";
import { Archive, ArrowRight, CircleCheck, Clock, Inbox, MessagesSquare } from "lucide-react";
import { useState } from "react";
import { ApiError, type ConsoleApi, type QueueItem } from "./api";
import { CustomerAvatar } from "./avatars";
import { fullDate, since, waitTone } from "./format";
import { usePoll } from "./usePoll";

type Tab = "waiting" | "assigned" | "closed";
const TABS: { id: Tab; label: string; icon: IconComponent }[] = [
  { id: "waiting", label: "Waiting", icon: Clock },
  { id: "assigned", label: "In progress", icon: MessagesSquare },
  { id: "closed", label: "Closed", icon: CircleCheck },
];
const EMPTY: Record<Tab, [string, string, IconComponent]> = {
  waiting: [
    "No one is waiting",
    "Conversations appear here when a customer asks for a person, or the assistant hands one over.",
    Inbox,
  ],
  assigned: ["No conversation in progress", "Claim one from Waiting to answer the customer.", MessagesSquare],
  closed: ["No closed conversations", "Conversations you close are listed here.", Archive],
};

/**
 * How long ago the customer asked for a person. Only unclaimed conversations get an urgency badge
 * (amber from 5 minutes, red from 15); claimed and closed ones have someone on them, so plain text.
 */
function Waited({ item, tab }: { item: QueueItem; tab: Tab }) {
  const tone = tab === "waiting" ? waitTone(item.handoffAt) : null;
  return (
    <span title={fullDate(item.handoffAt)}>
      {tone ? <StatusBadge label={since(item.handoffAt)} tone={tone} icon={Clock} /> : since(item.handoffAt)}
    </span>
  );
}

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
            <Icon icon={t.icon} />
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
          <EmptyState title={EMPTY[tab][0]} icon={EMPTY[tab][2]}>
            {EMPTY[tab][1]}
          </EmptyState>
        ) : (
          <Table label="Conversations">
            <thead>
              <tr>
                <th scope="col">{tab === "closed" ? "Asked for a person" : "Waiting"}</th>
                <th scope="col">Last customer message</th>
                <th scope="col">Reason</th>
                <th scope="col" className="tr-num">
                  Unanswered
                </th>
                <th scope="col">Assigned to</th>
                <th scope="col" className="pc-open">
                  <span className="tr-visually-hidden">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Waited item={item} tab={tab} />
                  </td>
                  <td>
                    <span className="pc-person">
                      <CustomerAvatar size="sm" />
                      <span className="pc-preview" title={item.lastCustomerMessage}>
                        {item.lastCustomerMessage || "—"}
                      </span>
                    </span>
                  </td>
                  <td className="pc-reason-cell">{item.reason ?? "—"}</td>
                  <td className="tr-num">{item.waitingMessages}</td>
                  <td>
                    {item.assignedTo ? (
                      <span className="pc-person">
                        <Avatar name={item.assignedTo} size="sm" decorative />
                        {item.assignedTo}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="pc-open">
                    <a href={`#/c/${item.id}`} className="tr-button tr-button--secondary">
                      Open
                      <Icon icon={ArrowRight} />
                    </a>
                  </td>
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
