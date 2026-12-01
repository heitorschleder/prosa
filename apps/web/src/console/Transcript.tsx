import { Avatar } from "@heitorschleder/trama";
import type { WidgetMessage } from "../widget/api";
import { AssistantAvatar, CustomerAvatar } from "./avatars";
import { clock, fullDate } from "./format";

const LABEL: Record<WidgetMessage["author"], (m: WidgetMessage) => string> = {
  customer: () => "Customer",
  assistant: () => "Assistant",
  operator: (m) => `${m.operatorName ?? "Support"} (support)`,
  system: () => "",
};

function AuthorAvatar({ m }: { m: WidgetMessage }) {
  if (m.author === "customer") return <CustomerAvatar size="sm" />;
  if (m.author === "assistant") return <AssistantAvatar size="sm" />;
  return <Avatar name={m.operatorName ?? "Support"} size="sm" decorative />;
}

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
              <AuthorAvatar m={m} />
              <div className="pc-bubble">
                <p className="pc-meta">
                  <span className="pc-author">{LABEL[m.author](m)}</span>{" "}
                  <time dateTime={m.at} title={fullDate(m.at)}>
                    {clock(m.at)}
                  </time>
                </p>
                <p className="pc-text">{m.text}</p>
              </div>
            </>
          )}
        </li>
      ))}
    </ol>
  );
}
