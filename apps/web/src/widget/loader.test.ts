import { beforeEach, describe, expect, it, vi } from "vitest";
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

  describe("buyer pass from the host page (Balaio ADR 0019)", () => {
    const PASS = `sp_${"p".repeat(43)}`;

    function setMeta(content: string | null) {
      document.head.querySelector('meta[name="prosa-buyer-pass"]')?.remove();
      if (content === null) return;
      const meta = document.createElement("meta");
      meta.name = "prosa-buyer-pass";
      meta.content = content;
      document.head.append(meta);
    }

    function posted(): { type: string; pass?: string | null }[] {
      const win = frame().contentWindow;
      if (!win) throw new Error("no frame window");
      return (vi.mocked(win.postMessage).mock.calls as unknown[][])
        .filter((call) => call[1] === ORIGIN)
        .map((call) => call[0] as { type: string; pass?: string | null });
    }

    function spyOnFrame() {
      const win = frame().contentWindow;
      if (!win) throw new Error("no frame window");
      vi.spyOn(win, "postMessage").mockImplementation(() => undefined);
    }

    it("hands the page's current pass to the frame when it loads and on every open", () => {
      setMeta(PASS);
      install(document, `${ORIGIN}/widget/widget.js`);
      spyOnFrame();
      frame().dispatchEvent(new Event("load"));
      expect(posted()).toContainEqual({ type: "prosa:buyer", pass: PASS });

      setMeta(null); // the buyer signed out on a client navigation
      launcher().click();
      expect(posted().at(-2)).toEqual({ type: "prosa:buyer", pass: null });
    });

    it("sends no pass when the page has none", () => {
      setMeta(null);
      install(document, `${ORIGIN}/widget/widget.js`);
      spyOnFrame();
      launcher().click();
      expect(posted()).toContainEqual({ type: "prosa:buyer", pass: null });
    });
  });
});
