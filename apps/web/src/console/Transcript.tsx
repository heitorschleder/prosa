import type { WidgetMessage } from "../widget/api";
import { clock, fullDate } from "./format";

const LABEL: Record<WidgetMessage["author"], (m: WidgetMessage) => string> = {
  customer: () => "Customer",
  assistant: () => "Assistant",
  operator: (m) => `${m.operatorName ?? "Support"} (support)`,
  system: () => "",
};

export function Transcript({ messages }: { messages: WidgetMessage[] }) {
  return (
    <ol className="pc-transcript" aria-label="Conversation with the customer">
      {messages.map((m) => (
        <li key={m.id} className={`pc-line pc-line--${m.author}`}>
          {m.author === "system" ? (
            <p className="pc-system">
              {m.text} <time dateTime={m.at}>{clock(m.at)}</time>
            </p>
          ) : (
            <>
              <p className="pc-meta">
                <span className="pc-author">{LABEL[m.author](m)}</span>{" "}
                <time dateTime={m.at} title={fullDate(m.at)}>
                  {clock(m.at)}
                </time>
              </p>
              <p className="pc-text">{m.text}</p>
            </>
          )}
        </li>
      ))}
    </ol>
  );
}
