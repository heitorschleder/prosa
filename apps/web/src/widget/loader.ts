/**
 * The embed script. A host page adds
 *   <script src="http://127.0.0.1:8611/widget/widget.js" defer></script>
 * and gets a "Help" launcher and the chat in an iframe served from the same origin as the script.
 * The iframe keeps the conversation away from the host page's scripts and styles; the only message
 * the host listens to is "close", and only from that origin.
 */

// Colours are the Balaio theme of Trama, copied as values: the host page does not load Trama.
const STYLE = `
[data-prosa-launcher]{position:fixed;right:16px;bottom:16px;z-index:2147483000;height:40px;padding:0 16px;
border:1px solid #6f3b0c;border-radius:4px;background:#8a4a10;color:#fff;font:600 14px/1 ui-sans-serif,system-ui,
-apple-system,"Segoe UI",Roboto,sans-serif;cursor:pointer}
[data-prosa-launcher]:hover{background:#6f3b0c}
[data-prosa-launcher]:focus-visible{outline:2px solid #a85a14;outline-offset:2px}
[data-prosa-frame]{position:fixed;right:16px;bottom:64px;z-index:2147483000;width:380px;height:600px;
max-height:calc(100vh - 80px);border:1px solid #dcd8d2;border-radius:4px;background:#fff;
box-shadow:0 4px 16px rgba(34,32,29,.16)}
[data-prosa-frame][hidden]{display:none}
@media (max-width:480px){[data-prosa-frame]{inset:0;width:100%;height:100%;max-height:none;border:0;
border-radius:0;box-shadow:none}
[data-prosa-launcher][aria-expanded="true"]{display:none}}
`;

export function install(doc: Document, scriptSrc: string): void {
  if (doc.querySelector("[data-prosa-launcher]")) return;
  const origin = new URL(scriptSrc, doc.baseURI).origin;

  const style = doc.createElement("style");
  style.textContent = STYLE;

  const frame = doc.createElement("iframe");
  frame.dataset.prosaFrame = "";
  frame.id = "prosa-support-chat";
  frame.title = "Support chat";
  frame.src = `${origin}/widget/frame.html`;
  frame.hidden = true;

  const launcher = doc.createElement("button");
  launcher.type = "button";
  launcher.dataset.prosaLauncher = "";
  launcher.textContent = "Help";
  launcher.setAttribute("aria-label", "Chat with support");
  launcher.setAttribute("aria-controls", frame.id);
  launcher.setAttribute("aria-expanded", "false");

  const setOpen = (open: boolean) => {
    frame.hidden = !open;
    launcher.setAttribute("aria-expanded", String(open));
    if (open) {
      frame.focus();
      frame.contentWindow?.postMessage({ type: "prosa:opened" }, origin);
    } else {
      launcher.focus();
    }
  };
  launcher.addEventListener("click", () => setOpen(frame.hidden !== false));
  doc.defaultView?.addEventListener("message", (event: MessageEvent) => {
    if (event.origin !== origin) return;
    const data = event.data as { type?: unknown } | null;
    if (data?.type === "prosa:close") setOpen(false);
  });

  doc.head.append(style);
  doc.body.append(frame, launcher);
}

const current = typeof document !== "undefined" ? (document.currentScript as HTMLScriptElement | null) : null;
if (current?.src) {
  const src = current.src;
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => install(document, src));
  } else {
    install(document, src);
  }
}
