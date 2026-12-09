/**
 * The embed script. A host page adds
 *   <script src="http://127.0.0.1:8611/widget/widget.js" defer></script>
 * and gets a "Help" launcher and the chat in an iframe served from the same origin as the script.
 * The iframe keeps the conversation away from the host page's scripts and styles; the only message
 * the host listens to is "close", and only from that origin.
 *
 * A host page with signed-in buyers can add <meta name="prosa-buyer-pass" content="sp_..."> (Balaio ADR
 * 0019). The loader reads it when the frame loads and on every open, and hands it to the frame only.
 */

import { createElement, MessageCircle, X, type IconNode } from "lucide";

// Colours are the Prosa theme of Trama, copied as values: the host page does not load Trama.
const STYLE = `
[data-prosa-launcher]{position:fixed;right:16px;bottom:16px;z-index:2147483000;display:inline-flex;
align-items:center;gap:8px;height:44px;padding:0 18px 0 14px;border:1px solid #6a284c;border-radius:999px;
background:#83325e;color:#fff;font:600 14px/1 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
cursor:pointer;box-shadow:0 2px 4px rgb(20 24 24 / .06),0 6px 16px rgb(20 24 24 / .12)}
[data-prosa-launcher]:hover{background:#6a284c}
[data-prosa-launcher]:focus-visible{outline:2px solid #a3427a;outline-offset:2px}
[data-prosa-launcher] svg{width:20px;height:20px;stroke-width:1.75;flex:none}
[data-prosa-frame]{position:fixed;right:16px;bottom:72px;z-index:2147483000;width:380px;height:600px;
max-height:calc(100vh - 88px);border:1px solid #dcd8db;border-radius:4px;background:#fff;
box-shadow:0 2px 4px rgb(20 24 24 / .06),0 6px 16px rgb(20 24 24 / .12)}
[data-prosa-frame][hidden]{display:none}
@media (max-width:480px){[data-prosa-frame]{inset:0;width:100%;height:100%;max-height:none;border:0;
border-radius:0;box-shadow:none}
[data-prosa-launcher][aria-expanded="true"]{display:none}}
`;

function launcherIcon(node: IconNode, name: "chat" | "close"): SVGElement {
  const svg = createElement(node);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.dataset.icon = name;
  return svg;
}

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
  launcher.append(launcherIcon(MessageCircle, "chat"), doc.createTextNode("Help"));
  launcher.setAttribute("aria-label", "Chat with support");
  launcher.setAttribute("aria-controls", frame.id);
  launcher.setAttribute("aria-expanded", "false");

  // Read each time: the host page may sign the buyer in or out on a client navigation.
  const sendBuyer = () => {
    const pass = doc.querySelector<HTMLMetaElement>('meta[name="prosa-buyer-pass"]')?.content || null;
    frame.contentWindow?.postMessage({ type: "prosa:buyer", pass }, origin);
  };
  frame.addEventListener("load", sendBuyer);

  const setOpen = (open: boolean) => {
    frame.hidden = !open;
    launcher.setAttribute("aria-expanded", String(open));
    launcher.querySelector("svg")?.replaceWith(open ? launcherIcon(X, "close") : launcherIcon(MessageCircle, "chat"));
    if (open) {
      frame.focus();
      sendBuyer();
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
