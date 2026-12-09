import { describe, expect, it, vi } from "vitest";
import { buyerPassFrom, STORAGE_KEY, WidgetApi, WidgetError } from "./api";

function json(status: number, body: unknown): Response {
  const type = status >= 400 ? "application/problem+json" : "application/json";
  return new Response(JSON.stringify(body), { status, headers: { "content-type": type } });
}

const snapshot = { id: "c1", status: "bot", assignedTo: null, messages: [] };

describe("WidgetApi", () => {
  it("creates the conversation on first send and reuses the stored token", async () => {
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(json(201, { ...snapshot, token: "tok" }))
      .mockResolvedValueOnce(json(200, { ...snapshot, messages: [{ id: 3, author: "customer", text: "hi", at: "" }] }));
    const api = new WidgetApi("", localStorage, fetchFn);
    const result = await api.send("hi");
    expect(result.messages[0]?.text).toBe("hi");
    expect(fetchFn.mock.calls[0]?.[0]).toBe("/widget/api/conversations");
    const [url, init] = fetchFn.mock.calls[1] ?? [];
    expect(url).toBe("/widget/api/conversations/c1/messages");
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer tok");
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}")).toEqual({ id: "c1", token: "tok" });
  });

  it("resumes a stored conversation", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: "c9", token: "t9" }));
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(json(200, { ...snapshot, id: "c9", status: "waiting" }));
    const resumed = await new WidgetApi("", localStorage, fetchFn).resume();
    expect(resumed?.status).toBe("waiting");
    expect(fetchFn.mock.calls[0]?.[0]).toBe("/widget/api/conversations/c9?after=0");
  });

  it("forgets a conversation the server does not know", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: "c9", token: "t9" }));
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(json(404, { code: "not-found", detail: "no" }));
    expect(await new WidgetApi("", localStorage, fetchFn).resume()).toBeNull();
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("maps problem codes to WidgetError", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: "c1", token: "t" }));
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValue(json(503, { code: "model-unavailable", detail: "Ollama is not reachable" }));
    const error = await new WidgetApi("", localStorage, fetchFn).send("hi").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WidgetError);
    expect(error).toMatchObject({ code: "model-unavailable", status: 503 });
  });

  it("turns a network failure into a network error", async () => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: "c1", token: "t" }));
    const fetchFn = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("Failed to fetch"));
    const error = await new WidgetApi("", localStorage, fetchFn).send("hi").catch((e: unknown) => e);
    expect(error).toMatchObject({ code: "network" });
  });

  it("creates one conversation when two requests start before it exists", async () => {
    let created = 0;
    const fetchFn = vi.fn<typeof fetch>(async (input) => {
      if (String(input) === "/widget/api/conversations") {
        created += 1;
        await new Promise((r) => setTimeout(r, 10));
        return json(201, { ...snapshot, id: `c${created}`, token: `t${created}` });
      }
      return json(200, { ...snapshot, status: "waiting" });
    });
    const api = new WidgetApi("", localStorage, fetchFn);
    await Promise.all([api.handoff(), api.handoff()]);
    expect(created).toBe(1);
    const urls = fetchFn.mock.calls.map((c) => String(c[0]));
    expect(urls.filter((u) => u === "/widget/api/conversations/c1/handoff")).toHaveLength(2);
  });
});

describe("buyer pass (Balaio ADR 0019)", () => {
  const PASS = `sp_${"p".repeat(43)}`;

  it("sends the pass when creating the conversation and with each message, and stops after it is cleared", async () => {
    localStorage.clear();
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(json(201, { ...snapshot, token: "tok" }))
      .mockImplementation(async () => json(200, snapshot));
    const api = new WidgetApi("", localStorage, fetchFn);
    api.setBuyerPass(PASS);
    await api.send("where is my order?");
    const header = (call: number) => new Headers(fetchFn.mock.calls[call]?.[1]?.headers).get("x-balaio-buyer-pass");
    expect(header(0)).toBe(PASS);
    expect(header(1)).toBe(PASS);

    // Signing out starts a new conversation, created and continued without the pass.
    fetchFn.mockResolvedValueOnce(json(201, { ...snapshot, id: "c2", token: "tok2" }));
    expect(api.setBuyerPass(null)).toBe(true);
    await api.send("thanks");
    expect(fetchFn.mock.calls[2]?.[0]).toBe("/widget/api/conversations");
    expect(header(2)).toBeNull();
    expect(header(3)).toBeNull();
  });

  it("reads only well-formed buyer messages", () => {
    expect(buyerPassFrom({ type: "prosa:buyer", pass: PASS })).toBe(PASS);
    expect(buyerPassFrom({ type: "prosa:buyer", pass: null })).toBeNull();
    expect(buyerPassFrom({ type: "prosa:buyer", pass: "bs_session" })).toBeNull();
    expect(buyerPassFrom({ type: "prosa:buyer", pass: 42 })).toBeNull();
    expect(buyerPassFrom({ type: "prosa:opened" })).toBeUndefined();
    expect(buyerPassFrom(null)).toBeUndefined();
  });
});

describe("signing out on the host page (Balaio ADR 0019)", () => {
  const A = `sp_${"a".repeat(43)}`;
  const B = `sp_${"b".repeat(43)}`;

  async function talkedAs(pass: string | null): Promise<WidgetApi> {
    localStorage.clear();
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(json(201, { ...snapshot, token: "tok" }))
      .mockImplementation(async () => json(200, snapshot));
    const api = new WidgetApi("", localStorage, fetchFn);
    api.setBuyerPass(pass);
    await api.send("where is my order?");
    return api;
  }

  it("forgets a signed-in buyer's conversation when the page has no buyer any more", async () => {
    const api = await talkedAs(A);
    expect(api.setBuyerPass(null)).toBe(true);
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("forgets it when another buyer signs in, even after a reload of the frame", async () => {
    await talkedAs(A);
    const reloaded = new WidgetApi("", localStorage, vi.fn<typeof fetch>());
    expect(reloaded.setBuyerPass(B)).toBe(true);
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("keeps it for the same buyer, and keeps a guest's conversation when they sign in", async () => {
    const api = await talkedAs(A);
    expect(api.setBuyerPass(A)).toBe(false);
    expect(localStorage.getItem(STORAGE_KEY)).not.toBeNull();

    const guest = await talkedAs(null);
    expect(guest.setBuyerPass(A)).toBe(false);
    expect(localStorage.getItem(STORAGE_KEY)).not.toBeNull();
  });

  it("never stores the pass itself", async () => {
    await talkedAs(A);
    expect(localStorage.getItem(STORAGE_KEY)).not.toContain(A);
  });
});
