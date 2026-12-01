/**
 * The chat frame's DOM. Built once by mountView; update() changes only what the state changed, so
 * the composer keeps its text and focus across polls and errors, and messages are appended, never
 * re-rendered (screen readers announce each new one once through the log's live region).
 */
import { initials } from "@heitorschleder/trama";
import { Headset, MessageSquarePlus, MessagesSquare, SendHorizontal, X } from "lucide";
import { markSvg } from "../brand/mark";
import type { Status, WidgetMessage } from "./api";
import { icon } from "./icons";

export interface WidgetState {
  /** "new": no conversation yet (created on the first message). */
  status: Status | "new";
  assignedTo: string | null;
  messages: WidgetMessage[];
  pending: boolean;
  error: string | null;
}

export interface Handlers {
  send(text: string): void;
  handoff(): void;
  restart(): void;
  close(): void;
}

export interface View {
  update(state: WidgetState): void;
  clearComposer(): void;
  focusComposer(): void;
}

const STATUS_LINE: Record<WidgetState["status"], (assignedTo: string | null) => string> = {
  new: () => "Answers from the assistant. A person is one click away.",
  bot: () => "Answers from the assistant. A person is one click away.",
  waiting: () => "Waiting for a person. You can keep writing; they will see it.",
  assigned: (name) => `${name ?? "Someone"} from support is here.`,
  closed: () => "This conversation is closed.",
};

/** Who the buyer is talking to, under the title; the dot repeats it in colour. */
const WHO: Record<WidgetState["status"], (assignedTo: string | null) => [string, "on" | "wait" | "off"]> = {
  new: () => ["Assistant", "on"],
  bot: () => ["Assistant", "on"],
  waiting: () => ["Waiting for a person", "wait"],
  assigned: (name) => [`${name ?? "Someone"}, support`, "on"],
  closed: () => ["Conversation closed", "off"],
};

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string> = {},
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

function authorLabel(m: WidgetMessage): string {
  switch (m.author) {
    case "customer":
      return "You";
    case "assistant":
      return "Assistant";
    case "operator":
      return `${m.operatorName ?? "Support"} (support)`;
    case "system":
      return "";
  }
}

/** The assistant's avatar: the Prosa mark on the accent colour. Decorative; the name is written next to it. */
function assistantAvatar(size: "sm" | "md"): HTMLElement {
  const avatar = el("span", { class: `tr-avatar tr-avatar--${size} pw-avatar--assistant`, "aria-hidden": "true" });
  avatar.append(markSvg("pw-mark"));
  return avatar;
}

/** A person's initials (Trama's rule). `label` makes it an image named after them. */
function personAvatar(name: string, size: "sm" | "md", label: boolean): HTMLElement {
  const attrs: Record<string, string> = { class: `tr-avatar tr-avatar--${size}` };
  if (label) {
    attrs.role = "img";
    attrs["aria-label"] = name.trim() || "Unknown";
  } else {
    attrs["aria-hidden"] = "true";
  }
  return el("span", attrs, initials(name));
}

function withIcon(button: HTMLButtonElement, svg: SVGElement): HTMLButtonElement {
  button.prepend(svg);
  return button;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function mountView(root: HTMLElement, handlers: Handlers): View {
  root.classList.add("pw");

  const header = el("header", { class: "pw-header" });
  const avatarSlot = el("span", { class: "pw-header-avatar" });
  let avatarKey = "";
  const heading = el("div", { class: "pw-heading" });
  const title = el("h1", { class: "pw-title", id: "pw-title" }, "Support");
  const who = el("p", { class: "pw-who" });
  const whoDot = el("span", { class: "pw-dot", "aria-hidden": "true" });
  const whoText = el("span");
  who.append(whoDot, whoText);
  heading.append(title, who);
  const sandbox = el("span", { class: "tr-sandbox", title: "Sample data. Orders and people here are not real." }, "Sandbox");
  sandbox.append(el("span", { class: "tr-visually-hidden" }, " Sample data. Orders and people here are not real."));
  const close = withIcon(
    el("button", { type: "button", class: "tr-button tr-button--secondary pw-close", "aria-label": "Close" }),
    icon(X, "md"),
  );
  close.addEventListener("click", () => handlers.close());
  header.append(avatarSlot, heading, sandbox, close);

  const statusBar = el("div", { class: "pw-statusbar" });
  const statusLine = el("p", { class: "pw-status" });
  const handoff = withIcon(
    el("button", { type: "button", class: "tr-button tr-button--secondary" }, "Talk to a person"),
    icon(Headset, "md"),
  );
  handoff.addEventListener("click", () => handlers.handoff());
  statusBar.append(statusLine, handoff);

  const empty = el("div", { class: "pw-empty" });
  const emptyIcon = el("span", { class: "pw-empty-icon" });
  emptyIcon.append(icon(MessagesSquare, "lg"));
  empty.append(
    emptyIcon,
    el("p", { class: "pw-empty-title" }, "Ask the assistant"),
    el(
      "p",
      { class: "tr-muted" },
      "Ask about buying, paying or delivery. To check an order, have its number and the email you used at checkout.",
    ),
  );
  const log = el("ol", { class: "pw-log", role: "log", "aria-live": "polite", "aria-label": "Messages" });
  // The typing indicator: dots for the eye, the sentence for everyone (a status region).
  const typing = el("div", { class: "pw-typing" });
  const dots = el("span", { class: "pw-dots", "aria-hidden": "true" });
  dots.append(el("span"), el("span"), el("span"));
  const pending = el("p", { class: "pw-pending", role: "status" });
  typing.append(assistantAvatar("sm"), dots, pending);
  const error = el("div", { class: "tr-notice tr-notice--error pw-error", role: "alert" });

  const form = el("form", { class: "pw-composer" });
  const label = el("label", { for: "pw-text", class: "tr-visually-hidden" }, "Message");
  const text = el("textarea", { id: "pw-text", class: "tr-input pw-text", rows: "2", maxlength: "2000" });
  const send = withIcon(
    el("button", { type: "submit", class: "tr-button tr-button--primary" }, "Send"),
    icon(SendHorizontal, "md"),
  );
  form.append(label, text, send);
  const submit = () => {
    const value = text.value.trim();
    if (value && !send.disabled) handlers.send(value);
  };
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submit();
  });
  text.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      submit();
    }
  });

  const closedBox = el("div", { class: "pw-closed" });
  const restart = withIcon(
    el("button", { type: "button", class: "tr-button tr-button--primary" }, "Start a new conversation"),
    icon(MessageSquarePlus, "md"),
  );
  restart.addEventListener("click", () => handlers.restart());
  closedBox.append(restart);

  root.setAttribute("aria-labelledby", "pw-title");
  root.addEventListener("keydown", (e) => {
    if (e.key === "Escape") handlers.close();
  });
  const body = el("div", { class: "pw-body" });
  body.append(empty, log, typing);
  root.append(header, statusBar, body, error, form, closedBox);

  const shown = new Set<number>();

  return {
    update(state) {
      statusLine.textContent = STATUS_LINE[state.status](state.assignedTo);
      const [whoLabel, tone] = WHO[state.status](state.assignedTo);
      whoText.textContent = whoLabel;
      whoDot.className = `pw-dot pw-dot--${tone}`;
      // Replaced only when the person changes, so a poll does not rebuild it.
      const person = state.status === "assigned" ? (state.assignedTo ?? "Someone") : null;
      const key = person === null ? "assistant" : `person:${person}`;
      if (key !== avatarKey) {
        avatarKey = key;
        avatarSlot.replaceChildren(person === null ? assistantAvatar("md") : personAvatar(person, "md", true));
      }
      handoff.hidden = !(state.status === "new" || state.status === "bot");
      handoff.disabled = state.pending && state.status === "new";
      let added = false;
      for (const m of state.messages) {
        if (shown.has(m.id)) continue;
        shown.add(m.id);
        added = true;
        const item = el("li", { class: `pw-message pw-message--${m.author}` });
        const author = authorLabel(m);
        if (m.author === "assistant") item.append(assistantAvatar("sm"));
        if (m.author === "operator") item.append(personAvatar(m.operatorName ?? "Support", "sm", false));
        const bubble = el("div", { class: "pw-bubble" });
        if (author) {
          const meta = el("p", { class: "pw-meta" });
          meta.append(el("span", { class: "pw-author" }, author), el("time", { datetime: m.at }, formatTime(m.at)));
          bubble.append(meta);
        }
        bubble.append(el("p", { class: "pw-text-body" }, m.text));
        item.append(bubble);
        log.append(item);
      }
      if (state.messages.length === 0 && log.children.length > 0) {
        log.replaceChildren();
        shown.clear();
      }
      empty.hidden = log.children.length > 0;
      pending.textContent = state.pending && state.status !== "waiting" && state.status !== "assigned"
        ? "The assistant is answering…"
        : "";
      typing.hidden = pending.textContent === "";
      error.textContent = state.error ?? "";
      error.hidden = state.error === null;
      // Only when something arrived: polls run every 2 s and must not undo the buyer's scrolling.
      if (added) body.scrollTop = body.scrollHeight;
      send.disabled = state.pending;
      const closed = state.status === "closed";
      form.hidden = closed;
      closedBox.hidden = !closed;
    },
    clearComposer() {
      text.value = "";
    },
    focusComposer() {
      text.focus();
    },
  };
}
