/** The operator console's client: the handoff queue and the copilot (A2) APIs, operator token in a header. */
import type { WidgetMessage } from "../widget/api";

export type HandoffStatus = "bot" | "waiting" | "assigned" | "closed";

export interface QueueItem {
  id: string;
  status: HandoffStatus;
  reason: string | null;
  handoffAt: string | null;
  assignedTo: string | null;
  createdAt: string;
  lastCustomerMessage: string;
  waitingMessages: number;
}

export interface Handoff {
  id: string;
  status: HandoffStatus;
  reason: string | null;
  handoffAt: string | null;
  assignedTo: string | null;
  assignedAt: string | null;
  closedAt: string | null;
  createdAt: string;
}

export interface ToolCallTrace {
  name: string;
  arguments: Record<string, unknown>;
  isError: boolean;
  at?: string;
}

export interface HandoffDetail {
  handoff: Handoff;
  messages: WidgetMessage[];
  toolCalls: ToolCallTrace[];
}

export type ActionStatus = "PENDING" | "EXECUTED" | "FAILED" | "REJECTED" | "EXPIRED";

export interface Action {
  id: string;
  kind: string;
  paymentId: string;
  amountMinor: number;
  currency: string;
  summary: string;
  status: ActionStatus;
  attempts: number;
  error: string | null;
  expiresAt: string;
}

export interface CopilotTurn {
  reply: string;
  toolCalls: ToolCallTrace[];
  actions: Action[];
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    detail: string,
    readonly body: Record<string, unknown> = {},
  ) {
    super(detail);
  }
}

export interface Session {
  token: string;
  operator: string;
}

const SESSION_KEY = "prosa.console.session";

export function loadSession(storage: Storage = sessionStorage): Session | null {
  try {
    const parsed = JSON.parse(storage.getItem(SESSION_KEY) ?? "null") as Partial<Session> | null;
    return parsed && typeof parsed.token === "string" && typeof parsed.operator === "string"
      ? { token: parsed.token, operator: parsed.operator }
      : null;
  } catch {
    return null;
  }
}

export function saveSession(session: Session | null, storage: Storage = sessionStorage): void {
  if (session) storage.setItem(SESSION_KEY, JSON.stringify(session));
  else storage.removeItem(SESSION_KEY);
}

export class ConsoleApi {
  constructor(
    private readonly session: Session,
    private readonly fetchFn: typeof fetch = (...args) => fetch(...args),
    private readonly onUnauthorized: () => void = () => {},
  ) {}

  get operator(): string {
    return this.session.operator;
  }

  /** Checks the token with a cheap authenticated call. */
  async verify(): Promise<void> {
    await this.queue("waiting");
  }

  async queue(status: "waiting" | "assigned" | "closed"): Promise<QueueItem[]> {
    return (await this.request<{ data: QueueItem[] }>("GET", `/handoffs?status=${status}`)).data;
  }

  handoff(id: string): Promise<HandoffDetail> {
    return this.request("GET", `/handoffs/${id}`);
  }

  claim(id: string): Promise<Handoff> {
    return this.request("POST", `/handoffs/${id}/claim`, { operator: this.operator });
  }

  release(id: string): Promise<Handoff> {
    return this.request("POST", `/handoffs/${id}/release`, { operator: this.operator });
  }

  close(id: string): Promise<Handoff> {
    return this.request("POST", `/handoffs/${id}/close`, { operator: this.operator });
  }

  reply(id: string, text: string): Promise<{ messageId: number }> {
    return this.request("POST", `/handoffs/${id}/messages`, { operator: this.operator, text });
  }

  async createCopilot(): Promise<string> {
    return (await this.request<{ id: string }>("POST", "/conversations")).id;
  }

  /** The copilot conversation so far: the operator's questions, the copilot's text replies, its actions. */
  async copilotHistory(conversationId: string): Promise<{ lines: { role: "operator" | "copilot"; text: string }[]; actions: Action[] }> {
    const body = await this.request<{ messages: { role: string; content: string }[]; actions: Action[] }>(
      "GET",
      `/conversations/${conversationId}`,
    );
    const lines = body.messages
      .filter((m) => (m.role === "user" || m.role === "assistant") && m.content)
      .map((m) => ({ role: m.role === "user" ? ("operator" as const) : ("copilot" as const), text: m.content }));
    return { lines, actions: body.actions };
  }

  copilotSend(conversationId: string, text: string): Promise<CopilotTurn> {
    return this.request("POST", `/conversations/${conversationId}/messages`, { text });
  }

  confirmAction(id: string): Promise<Action> {
    return this.request("POST", `/actions/${id}/confirm`);
  }

  rejectAction(id: string): Promise<Action> {
    return this.request("POST", `/actions/${id}/reject`);
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { authorization: `Bearer ${this.session.token}` };
    if (body !== undefined) headers["content-type"] = "application/json";
    let response: Response;
    try {
      response = await this.fetchFn(path, {
        method,
        headers,
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      });
    } catch {
      throw new ApiError(0, "Could not reach the Prosa agent service. Check that it is running.");
    }
    if (response.ok) return (await response.json()) as T;
    const problem = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (response.status === 401) this.onUnauthorized();
    const detail = typeof problem.detail === "string" ? problem.detail : response.statusText;
    throw new ApiError(response.status, detail, problem);
  }
}
