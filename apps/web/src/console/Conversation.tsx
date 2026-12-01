import { Avatar, Button, Field, Icon, LoadError, Notice, StatusBadge, Textarea, type Tone } from "@heitorschleder/trama";
import { ArrowLeft, CircleCheck, Hand, SendHorizontal, Undo2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ApiError, type ConsoleApi, type HandoffDetail } from "./api";
import { Copilot } from "./Copilot";
import { ToolCallCard } from "./ToolCallCard";
import { Transcript } from "./Transcript";
import { usePoll } from "./usePoll";

const BADGE: Record<string, [string, Tone]> = {
  bot: ["With the assistant", "neutral"],
  waiting: ["Waiting", "warning"],
  assigned: ["In progress", "info"],
  closed: ["Closed", "neutral"],
};

export function Conversation({ api, id, pollMs = 2000 }: { api: ConsoleApi; id: string; pollMs?: number }) {
  const [detail, setDetail] = useState<HandoffDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [attempt, setAttempt] = useState(0);

  const load = async () => {
    try {
      setDetail(await api.handoff(id));
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "The conversation could not load.");
    }
  };
  usePoll(load, pollMs, `${id}:${attempt}`);

  const run = async (action: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    setNotice(null);
    try {
      await action();
      after?.();
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
      await load();
    }
  };

  if (!detail) {
    return loadError ? (
      <LoadError title="This conversation could not load" retry={() => setAttempt((n) => n + 1)}>
        <p>{loadError}</p>
      </LoadError>
    ) : (
      <p className="tr-muted" role="status">
        Loading…
      </p>
    );
  }

  const { handoff, messages, toolCalls } = detail;
  const mine = handoff.status === "assigned" && handoff.assignedTo === api.operator;
  const [badge, tone] = BADGE[handoff.status] ?? ["Unknown", "neutral"];
  const send = (e: FormEvent) => {
    e.preventDefault();
    const value = text.trim();
    if (value) void run(() => api.reply(id, value), () => setText(""));
  };

  return (
    <div className="pc-conversation">
      <section className="tr-stack pc-main" aria-labelledby="conv-title">
        <a href="#/" className="pc-back">
          <Icon icon={ArrowLeft} />
          Queue
        </a>
        <div className="pc-title-row">
          <h1 id="conv-title">Customer conversation</h1>
          <StatusBadge label={badge} tone={tone} />
        </div>
        <p className="tr-muted pc-reason">
          {handoff.reason ? `Reason: ${handoff.reason}` : "The customer has not asked for a person."}
          {handoff.assignedTo && handoff.status === "assigned" && (
            <span className="pc-person">
              <span aria-hidden="true">·</span>
              <Avatar name={handoff.assignedTo} size="sm" decorative />
              With {handoff.assignedTo}
            </span>
          )}
        </p>
        <div className="pc-actions">
          {handoff.status === "waiting" && (
            <Button variant="primary" disabled={busy} onClick={() => void run(() => api.claim(id))}>
              <Icon icon={Hand} />
              Claim
            </Button>
          )}
          {mine && (
            <Button disabled={busy} onClick={() => void run(() => api.release(id))}>
              <Icon icon={Undo2} />
              Return to queue
            </Button>
          )}
          {(mine || handoff.status === "waiting") && (
            <Button disabled={busy} onClick={() => void run(() => api.close(id))}>
              <Icon icon={CircleCheck} />
              Close conversation
            </Button>
          )}
        </div>
        {notice && <Notice tone="error">{notice}</Notice>}
        {loadError && <p className="tr-muted">Could not refresh: {loadError}</p>}
        <Transcript messages={messages} />
        {toolCalls.length > 0 && (
          <details className="pc-tools">
            <summary>What the assistant looked up ({toolCalls.length})</summary>
            <ul className="pc-tool-list">
              {toolCalls.map((call, i) => (
                <li key={i}>
                  <ToolCallCard call={call} />
                </li>
              ))}
            </ul>
          </details>
        )}
        {handoff.status !== "closed" && (
          <form onSubmit={send} className="tr-stack pc-reply">
            <Field
              id="reply"
              label="Reply to the customer"
              hint={mine ? `Sent as ${api.operator}.` : "Claim the conversation to reply."}
            >
              {(control) => (
                <Textarea
                  {...control}
                  rows={3}
                  maxLength={2000}
                  value={text}
                  disabled={!mine}
                  onChange={(e) => setText(e.target.value)}
                />
              )}
            </Field>
            <div>
              <Button type="submit" variant="primary" disabled={!mine || busy || !text.trim()}>
                <Icon icon={SendHorizontal} />
                Send reply
              </Button>
            </div>
          </form>
        )}
      </section>
      <Copilot api={api} handoffId={id} />
    </div>
  );
}
