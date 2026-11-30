import { describe, expect, it, vi } from "vitest";
import { STORAGE_KEY, WidgetApi, WidgetError } from "./api";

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
