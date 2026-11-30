import { vi } from "vitest";

type Handler = (init: RequestInit | undefined, url: string) => [number, unknown];

/** A fetch that answers "METHOD /path" routes; unmatched requests fail the test loudly. */
export function fakeFetch(routes: Record<string, Handler>) {
  return vi.fn<typeof fetch>(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const handler = routes[`${method} ${url}`] ?? routes[`${method} ${url.split("?")[0]}`];
    if (!handler) throw new Error(`unexpected request ${method} ${url}`);
    const [status, body] = handler(init, url);
    const type = status >= 400 ? "application/problem+json" : "application/json";
    return new Response(JSON.stringify(body), { status, headers: { "content-type": type } });
  });
}

export const bodyOf = (init: RequestInit | undefined): Record<string, unknown> =>
  JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
