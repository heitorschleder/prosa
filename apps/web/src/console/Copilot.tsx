import { Button, Field, Icon, Notice, StatusBadge, Textarea, type Tone } from "@heitorschleder/trama";
import { Send, Undo2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, type Action, type ConsoleApi, type CopilotLine } from "./api";
import { AssistantAvatar } from "./avatars";
import { ToolCallCard } from "./ToolCallCard";

const ACTION_BADGE: Record<Action["status"], [string, Tone]> = {
  PENDING: ["Waiting for your confirmation", "warning"],
  EXECUTED: ["Refunded", "success"],
  FAILED: ["Failed", "danger"],
  REJECTED: ["Rejected", "neutral"],
  EXPIRED: ["Expired", "neutral"],
};

const key = (handoffId: string) => `prosa.console.copilot.${handoffId}`;

/**
 * The A2 copilot beside a customer conversation. It can look up payments and orders and propose a
 * refund; a refund happens only when the operator presses Confirm here. The copilot does not see the
 * customer's conversation: the operator tells it what to look up.
 */
export function Copilot({ api, handoffId }: { api: ConsoleApi; handoffId: string }) {
  const [conversationId, setConversationId] = useState<string | null>(() => sessionStorage.getItem(key(handoffId)));
  const [lines, setLines] = useState<CopilotLine[]>([]);
  const [actions, setActions] = useState<Action[]>([]);
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  const [deciding, setDeciding] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!conversationId) return;
    let cancelled = false;
    api
      .copilotHistory(conversationId)
      .then((history) => {
        if (cancelled) return;
        setLines(history.lines);
        setActions(history.actions);
      })
      .catch(() => {
        if (!cancelled) {
          sessionStorage.removeItem(key(handoffId));
          setConversationId(null);
        }
      });
    return () => {
      cancelled = true;
    };
    // Restores once per copilot conversation; later turns are added locally.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handoffId]);

  const ask = async (e: FormEvent) => {
    e.preventDefault();
    const question = text.trim();
    if (!question || asking) return;
    setAsking(true);
    setError(null);
    try {
      let cid = conversationId;
      if (!cid) {
        cid = await api.createCopilot();
        sessionStorage.setItem(key(handoffId), cid);
        setConversationId(cid);
      }
      const turn = await api.copilotSend(cid, question);
      setLines((l) => [
        ...l,
        { role: "operator", text: question },
        ...turn.toolCalls.map((call): CopilotLine => ({ role: "tool", call })),
        { role: "copilot", text: turn.reply },
      ]);
      setActions((current) => {
        const byId = new Map(current.map((a) => [a.id, a]));
        for (const a of turn.actions) byId.set(a.id, a);
        return [...byId.values()];
      });
      setText("");
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 503
          ? "The copilot's model is unavailable. Try again in a moment."
          : err instanceof ApiError
            ? err.message
            : "The copilot did not answer. Try again.",
      );
    } finally {
      setAsking(false);
    }
  };

  const decide = async (action: Action, how: "confirm" | "reject") => {
    if (deciding) return;
    setDeciding(action.id);
    setError(null);
    try {
      const updated = how === "confirm" ? await api.confirmAction(action.id) : await api.rejectAction(action.id);
      setActions((current) => current.map((a) => (a.id === updated.id ? updated : a)));
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setError("Vintém is unreachable. Nothing is lost; confirm again in a moment.");
      } else if (err instanceof ApiError && err.status === 409 && isAction(err.body.action)) {
        const closed = err.body.action;
        setActions((current) => current.map((a) => (a.id === closed.id ? closed : a)));
        setError(err.message);
      } else {
        setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
      }
    } finally {
      setDeciding(null);
    }
  };

  return (
    <aside className="tr-stack pc-copilot" aria-labelledby="copilot-title">
      <div className="pc-copilot-head">
        <AssistantAvatar />
        <h2 id="copilot-title">Copilot</h2>
      </div>
      <p className="tr-muted pc-hint">
        Looks up payments and orders and proposes refunds. It does not read the customer&apos;s messages; give it the
        order or payment id. Refunds run only when you confirm them.
      </p>
      {lines.length > 0 && (
        <ol className="pc-copilot-log" aria-label="Copilot conversation">
          {lines.map((line, i) =>
            line.role === "tool" ? (
              <li key={i} className="pc-line pc-line--tool">
                <ToolCallCard call={line.call} />
              </li>
            ) : (
              <li key={i} className={`pc-line pc-line--${line.role === "operator" ? "customer" : "assistant"}`}>
                <p className="pc-meta">
                  <span className="pc-author">{line.role === "operator" ? "You" : "Copilot"}</span>
                </p>
                <p className="pc-text">{line.text}</p>
              </li>
            ),
          )}
        </ol>
      )}
      {actions.map((action) => {
        const [label, tone] = ACTION_BADGE[action.status];
        return (
          <div key={action.id} className="tr-panel pc-action">
            <div className="pc-title-row">
              <Icon icon={Undo2} size="lg" className="pc-action-icon" />
              <h3>Proposed refund</h3>
              <StatusBadge label={label} tone={tone} />
            </div>
            <p>{action.summary}</p>
            {action.error && <p className="tr-muted">{action.error}</p>}
            {action.status === "PENDING" && (
              <div className="pc-actions">
                <Button
                  variant="primary"
                  disabled={deciding !== null}
                  onClick={() => void decide(action, "confirm")}
                >
                  {deciding === action.id ? "Refunding…" : "Confirm refund"}
                </Button>
                {action.attempts === 0 && (
                  <Button disabled={deciding !== null} onClick={() => void decide(action, "reject")}>
                    Reject
                  </Button>
                )}
              </div>
            )}
          </div>
        );
      })}
      {error && <Notice tone="error">{error}</Notice>}
      <form onSubmit={ask} className="tr-stack">
        <Field id="copilot-question" label="Ask the copilot">
          {(control) => (
            <Textarea
              {...control}
              rows={2}
              maxLength={2000}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          )}
        </Field>
        <div>
          <Button type="submit" disabled={asking || !text.trim()}>
            <Icon icon={Send} />
            {asking ? "Asking…" : "Ask"}
          </Button>
        </div>
      </form>
    </aside>
  );
}

function isAction(value: unknown): value is Action {
  return typeof value === "object" && value !== null && "id" in value && "status" in value;
}
