/** The chat frame's client for /widget/api. Same origin as the frame, so no CORS and no cookies. */

export type Author = "customer" | "assistant" | "operator" | "system";
export type Status = "bot" | "waiting" | "assigned" | "closed";

export interface WidgetMessage {
  id: number;
  author: Author;
  text: string;
  at: string;
  operatorName?: string;
}

export interface Snapshot {
  id: string;
  status: Status;
  assignedTo: string | null;
  messages: WidgetMessage[];
}

/** `code` is the problem's code from the API, or "network" when the request never got an answer. */
export class WidgetError extends Error {
  constructor(
    readonly code: string,
    readonly status: number,
    detail: string,
  ) {
    super(detail);
  }
}

export const STORAGE_KEY = "prosa.widget.conversation";

const BUYER_PASS = /^sp_[A-Za-z0-9_-]{20,100}$/;

/**
 * The signed-in Balaio buyer's support pass from a `prosa:buyer` message of the loader (Balaio ADR 0019):
 * the pass, null when there is none (or it is malformed), undefined when the message is something else.
 */
export function buyerPassFrom(data: unknown): string | null | undefined {
  if (typeof data !== "object" || data === null || (data as { type?: unknown }).type !== "prosa:buyer") return undefined;
  const pass = (data as { pass?: unknown }).pass;
  return typeof pass === "string" && BUYER_PASS.test(pass) ? pass : null;
}

interface Stored {
  id: string;
  token: string;
  /** Fingerprint of the signed-in buyer's pass this conversation was used with; absent for a guest. */
  buyer?: string;
}

/** FNV-1a: tells two passes apart without keeping either in storage (a pass is 256 random bits). */
function fingerprint(pass: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < pass.length; i++) {
    hash ^= pass.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash.toString(16);
}

export class WidgetApi {
  constructor(
    private readonly base = "",
    private readonly storage: Storage = localStorage,
    private readonly fetchFn: typeof fetch = (...args) => fetch(...args),
  ) {}

  /** Kept in memory only: the host page hands it over again on every open. */
  private buyerPass: string | null = null;

  /**
   * The pass sent with every request from now on; null stops sending one. A conversation a signed-in buyer
   * had is forgotten when the page has no buyer any more or another one: on a shared computer the next
   * person must not see their orders. Returns true when it was forgotten.
   */
  setBuyerPass(pass: string | null): boolean {
    this.buyerPass = pass;
    const stored = this.stored();
    if (stored?.buyer !== undefined && stored.buyer !== (pass ? fingerprint(pass) : undefined)) {
      this.forget();
      return true;
    }
    return false;
  }

  /** The stored conversation, or null when there is none (or the server no longer knows it). */
  async resume(): Promise<Snapshot | null> {
    if (!this.stored()) return null;
    try {
      return await this.fetchMessages(0);
    } catch (e) {
      if (e instanceof WidgetError && e.status === 404) return null;
      throw e;
    }
  }

  fetchMessages(after: number): Promise<Snapshot> {
    return this.call("GET", `?after=${after}`);
  }

  async send(text: string): Promise<Snapshot> {
    await this.ensure();
    return this.call("POST", "/messages", { text });
  }

  async handoff(): Promise<Snapshot> {
    await this.ensure();
    return this.call("POST", "/handoff", {});
  }

  forget(): void {
    this.storage.removeItem(STORAGE_KEY);
  }

  private stored(): Stored | null {
    const raw = this.storage.getItem(STORAGE_KEY);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw) as Partial<Stored>;
      if (typeof parsed.id !== "string" || typeof parsed.token !== "string") return null;
      return typeof parsed.buyer === "string"
        ? { id: parsed.id, token: parsed.token, buyer: parsed.buyer }
        : { id: parsed.id, token: parsed.token };
    } catch {
      return null;
    }
  }

  private creating: Promise<void> | null = null;

  /** Conversations are created on the first message, not on page view; concurrent callers share one. */
  private async ensure(): Promise<void> {
    if (this.stored()) return;
    this.creating ??= this.request<Snapshot & { token: string }>("POST", "/widget/api/conversations")
      .then((created) => {
        this.storage.setItem(STORAGE_KEY, JSON.stringify({ id: created.id, token: created.token }));
      })
      .finally(() => {
        this.creating = null;
      });
    return this.creating;
  }

  private call(method: string, suffix: string, body?: unknown): Promise<Snapshot> {
    const stored = this.stored();
    if (!stored) return Promise.reject(new WidgetError("not-found", 404, "no conversation"));
    if (this.buyerPass && stored.buyer !== fingerprint(this.buyerPass)) {
      // From now on this conversation may hold the buyer's orders.
      this.storage.setItem(STORAGE_KEY, JSON.stringify({ ...stored, buyer: fingerprint(this.buyerPass) }));
    }
    return this.request<Snapshot>(method, `/widget/api/conversations/${stored.id}${suffix}`, body, stored.token);
  }

  private async request<T>(method: string, path: string, body?: unknown, token?: string): Promise<T> {
    const headers: Record<string, string> = {};
    if (token) headers.authorization = `Bearer ${token}`;
    if (this.buyerPass) headers["x-balaio-buyer-pass"] = this.buyerPass;
    if (body !== undefined) headers["content-type"] = "application/json";
    let response: Response;
    try {
      response = await this.fetchFn(`${this.base}${path}`, {
        method,
        headers,
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      });
    } catch {
      throw new WidgetError("network", 0, "Could not reach support.");
    }
    if (response.ok) return (await response.json()) as T;
    const problem = (await response.json().catch(() => ({}))) as { code?: string; detail?: string };
    if (response.status === 404) this.forget();
    throw new WidgetError(problem.code ?? "error", response.status, problem.detail ?? response.statusText);
  }
}
