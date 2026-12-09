import "@heitorschleder/trama/styles.css";
import "@heitorschleder/trama/themes/prosa.css";
import "./widget.css";
import { buyerPassFrom, WidgetApi, WidgetError, type Snapshot } from "./api";
import { mountView, type WidgetState } from "./view";

const POLL_MS = 2000;

function message(error: unknown): string {
  if (!(error instanceof WidgetError)) return "Something went wrong. Try again.";
  switch (error.code) {
    case "model-unavailable":
      return "The assistant is unavailable right now. Try again, or talk to a person.";
    case "bot-turn-limit":
      return error.message;
    case "network":
      return "Could not reach support. Check your connection and try again.";
    case "conversation-changed":
      return "Something changed while you were writing, so your message was not sent. Send it again.";
    default:
      return `Support could not take your message (error ${error.status}). Try again.`;
  }
}

function start(root: HTMLElement): void {
  const api = new WidgetApi();
  let state: WidgetState = { status: "new", assignedTo: null, messages: [], pending: false, error: null };
  let polling = false;

  const lastId = () => state.messages.at(-1)?.id ?? 0;
  const set = (patch: Partial<WidgetState>) => {
    state = { ...state, ...patch };
    view.update(state);
  };
  const merge = (snapshot: Snapshot) => {
    const byId = new Map(state.messages.map((m) => [m.id, m]));
    for (const m of snapshot.messages) byId.set(m.id, m);
    set({
      status: snapshot.status,
      assignedTo: snapshot.assignedTo,
      messages: [...byId.values()].sort((a, b) => a.id - b.id),
    });
  };
  const refresh = async () => {
    try {
      merge(await api.fetchMessages(lastId()));
    } catch (e) {
      if (e instanceof WidgetError && e.status === 404) restart();
    }
  };
  const restart = () => {
    api.forget();
    set({ status: "new", assignedTo: null, messages: [], pending: false, error: null });
    view.focusComposer();
  };

  const view = mountView(root, {
    async send(text) {
      set({ pending: true, error: null });
      try {
        merge(await api.send(text));
        view.clearComposer();
        set({ pending: false });
      } catch (e) {
        set({ pending: false, error: e instanceof WidgetError && e.code === "conversation-closed" ? null : message(e) });
        if (e instanceof WidgetError && (e.code === "conversation-changed" || e.code === "conversation-closed")) {
          await refresh();
          if (e.code === "conversation-changed" && (state.status === "waiting" || state.status === "assigned")) {
            set({
              error:
                "A person was asked to join, so the assistant did not answer that message. Send it again for them.",
            });
          }
        }
      }
    },
    async handoff() {
      set({ error: null });
      try {
        merge(await api.handoff());
      } catch (e) {
        set({ error: message(e) });
      }
    },
    restart,
    close() {
      window.parent.postMessage({ type: "prosa:close" }, "*");
    },
  });
  view.update(state);

  window.setInterval(() => {
    if (polling || state.status === "new" || state.status === "closed" || document.hidden) return;
    polling = true;
    void refresh().finally(() => {
      polling = false;
    });
  }, POLL_MS);
  window.addEventListener("message", (event: MessageEvent) => {
    const data = event.data as { type?: unknown } | null;
    if (data?.type === "prosa:opened") view.focusComposer();
    // Only the page that embeds the chat says who is signed in there (Balaio ADR 0019, ADR 0013 here).
    const pass = event.source === window.parent ? buyerPassFrom(data) : undefined;
    if (pass !== undefined && api.setBuyerPass(pass)) restart();
  });

  api
    .resume()
    .then((snapshot) => {
      if (snapshot) merge(snapshot);
    })
    .catch((e: unknown) => set({ error: message(e) }));
}

const root = document.getElementById("prosa-widget");
if (root) start(root);
