import { beforeEach, describe, expect, it } from "vitest";
import { install } from "./loader";

const ORIGIN = "http://127.0.0.1:8611";

beforeEach(() => {
  document.body.innerHTML = "";
});

function launcher(): HTMLButtonElement {
  const button = document.querySelector<HTMLButtonElement>("button[data-prosa-launcher]");
  if (!button) throw new Error("no launcher");
  return button;
}

function frame(): HTMLIFrameElement {
  const iframe = document.querySelector<HTMLIFrameElement>("iframe[data-prosa-frame]");
  if (!iframe) throw new Error("no frame");
  return iframe;
}

describe("widget loader", () => {
  it("adds one launcher and one hidden frame from the script's origin", () => {
    install(document, `${ORIGIN}/widget/widget.js`);
    install(document, `${ORIGIN}/widget/widget.js`);
    expect(document.querySelectorAll("button[data-prosa-launcher]")).toHaveLength(1);
    expect(frame().src).toBe(`${ORIGIN}/widget/frame.html`);
    expect(frame().title).toBe("Support chat");
    expect(frame().hidden).toBe(true);
    expect(launcher()).toHaveAccessibleName("Chat with support");
    expect(launcher().getAttribute("aria-expanded")).toBe("false");
  });

  it("opens and closes from the launcher", () => {
    install(document, `${ORIGIN}/widget/widget.js`);
    launcher().click();
    expect(frame().hidden).toBe(false);
    expect(launcher().getAttribute("aria-expanded")).toBe("true");
    launcher().click();
    expect(frame().hidden).toBe(true);
  });

  it("closes on a message from the widget origin only, and returns focus", () => {
    install(document, `${ORIGIN}/widget/widget.js`);
    launcher().click();
    window.dispatchEvent(new MessageEvent("message", { origin: "http://evil.example", data: { type: "prosa:close" } }));
    expect(frame().hidden).toBe(false);
    window.dispatchEvent(new MessageEvent("message", { origin: ORIGIN, data: { type: "prosa:close" } }));
    expect(frame().hidden).toBe(true);
    expect(document.activeElement).toBe(launcher());
  });

  it("shows a chat icon next to the label, and a close icon while open", () => {
    install(document, `${ORIGIN}/widget/widget.js`);
    const icon = () => launcher().querySelector("svg");
    expect(icon()).toHaveAttribute("aria-hidden", "true");
    expect(icon()).toHaveAttribute("data-icon", "chat");
    expect(launcher()).toHaveTextContent("Help");
    launcher().click();
    expect(icon()).toHaveAttribute("data-icon", "close");
    window.dispatchEvent(new MessageEvent("message", { origin: ORIGIN, data: { type: "prosa:close" } }));
    expect(icon()).toHaveAttribute("data-icon", "chat");
  });
});
