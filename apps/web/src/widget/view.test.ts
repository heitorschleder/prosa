import { getByRole, getByText, queryByRole } from "@testing-library/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { WidgetMessage } from "./api";
import { mountView, type View, type WidgetState } from "./view";

const handlers = { send: vi.fn(), handoff: vi.fn(), restart: vi.fn(), close: vi.fn() };
const base: WidgetState = { status: "new", assignedTo: null, messages: [], pending: false, error: null };
let root: HTMLElement;
let view: View;

beforeEach(() => {
  document.body.innerHTML = "";
  root = document.createElement("div");
  document.body.append(root);
  view = mountView(root, handlers);
  vi.clearAllMocks();
});

const msg = (id: number, author: WidgetMessage["author"], text: string, operatorName?: string): WidgetMessage => ({
  id,
  author,
  text,
  at: "2026-11-30T10:00:00Z",
  ...(operatorName ? { operatorName } : {}),
});

describe("widget view", () => {
  it("offers a person while the assistant answers", () => {
    view.update(base);
    expect(getByText(root, "Answers from the assistant. A person is one click away.")).toBeVisible();
    getByRole(root, "button", { name: "Talk to a person" }).click();
    expect(handlers.handoff).toHaveBeenCalledOnce();
  });

  it("shows the waiting state without the handoff button", () => {
    view.update({ ...base, status: "waiting" });
    expect(getByText(root, "Waiting for a person. You can keep writing; they will see it.")).toBeVisible();
    expect(queryByRole(root, "button", { name: "Talk to a person" })).toBeNull();
  });

  it("names the person who joined", () => {
    view.update({ ...base, status: "assigned", assignedTo: "Ana" });
    expect(getByText(root, "Ana from support is here.")).toBeVisible();
  });

  it("closed hides the composer and offers a new conversation", () => {
    view.update({ ...base, status: "closed" });
    expect(getByText(root, "This conversation is closed.")).toBeVisible();
    expect(queryByRole(root, "textbox")).toBeNull();
    getByRole(root, "button", { name: "Start a new conversation" }).click();
    expect(handlers.restart).toHaveBeenCalledOnce();
  });

  it("labels authors and appends messages once", () => {
    const messages = [msg(1, "customer", "hi"), msg(2, "assistant", "hello"), msg(3, "operator", "Ana here", "Ana")];
    view.update({ ...base, status: "assigned", assignedTo: "Ana", messages });
    view.update({ ...base, status: "assigned", assignedTo: "Ana", messages: [...messages, msg(4, "system", "Ana closed the conversation")] });
    const log = getByRole(root, "log");
    expect(log.querySelectorAll("li")).toHaveLength(4);
    expect(getByText(log, "You")).toBeVisible();
    expect(getByText(log, "Assistant")).toBeVisible();
    expect(getByText(log, "Ana (support)")).toBeVisible();
  });

  it("sends with Enter, keeps Shift+Enter for a new line, and keeps text on error", () => {
    view.update(base);
    const box = getByRole(root, "textbox", { name: "Message" }) as HTMLTextAreaElement;
    box.value = "where is my order";
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", shiftKey: true, bubbles: true }));
    expect(handlers.send).not.toHaveBeenCalled();
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(handlers.send).toHaveBeenCalledWith("where is my order");
    view.update({ ...base, error: "The assistant is unavailable right now. Try again, or talk to a person." });
    expect(getByRole(root, "alert")).toHaveTextContent("The assistant is unavailable right now.");
    expect(box.value).toBe("where is my order");
  });

  it("disables sending while an answer is pending and says so", () => {
    view.update({ ...base, pending: true });
    expect(getByRole(root, "button", { name: "Send" })).toBeDisabled();
    expect(getByText(root, "The assistant is answering…")).toBeVisible();
  });

  it("does not send blank text", () => {
    view.update(base);
    getByRole(root, "button", { name: "Send" }).click();
    expect(handlers.send).not.toHaveBeenCalled();
  });

  it("Escape asks to close", () => {
    view.update(base);
    root.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(handlers.close).toHaveBeenCalledOnce();
  });

  it("scrolls the message area to the newest message", () => {
    const area = root.querySelector<HTMLElement>(".pw-body");
    if (!area) throw new Error("no message area");
    // jsdom has no layout: pretend the messages overflow the area.
    Object.defineProperty(area, "scrollHeight", { configurable: true, value: 900 });
    view.update({ ...base, status: "assigned", assignedTo: "Rita", messages: [msg(1, "operator", "Oi Ana", "Rita")] });
    expect(area.scrollTop).toBe(900);
  });

  it("leaves the buyer's scroll position alone when a poll brings nothing new", () => {
    const area = root.querySelector<HTMLElement>(".pw-body");
    if (!area) throw new Error("no message area");
    Object.defineProperty(area, "scrollHeight", { configurable: true, value: 900 });
    const state: WidgetState = { ...base, status: "waiting", messages: [msg(1, "customer", "Oi")] };
    view.update(state);
    area.scrollTop = 0;
    view.update(state);
    expect(area.scrollTop).toBe(0);
  });
});
