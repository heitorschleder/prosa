import { randomUUID } from "node:crypto";

/**
 * Sample data for the demos, made through the services' own APIs: a Balaio seller and product, an
 * order paid by Pix through Vintém's sandbox bank, and widget conversations handed to a person.
 */

export const AGENT_URL = process.env.AGENT_URL ?? "http://127.0.0.1:8611";
export const STORE_URL = process.env.STORE_URL ?? "http://127.0.0.1:8423";
const CATALOG_URL = process.env.BALAIO_CATALOG_URL ?? "http://127.0.0.1:8420";
const ORDERS_URL = process.env.BALAIO_ORDERS_URL ?? "http://127.0.0.1:8421";
const VINTEM_URL = process.env.VINTEM_URL ?? "http://127.0.0.1:8411";
export const OPERATOR_TOKEN = process.env.OPERATOR_TOKEN ?? "sandbox-operator-token";
const OPERATOR = { Authorization: `Bearer ${OPERATOR_TOKEN}` };
const ADMIN = { Authorization: `Bearer ${process.env.BALAIO_ADMIN_TOKEN ?? "sandbox-admin-token"}` };
/** Vintém's sample merchant, the one Balaio's compose file pays through and Prosa reads. */
const VINTEM = { Authorization: `Bearer ${process.env.VINTEM_API_KEY ?? "vk_test_SamplePadariaCentralSandbox00001"}` };

async function call<T>(method: string, url: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${url} answered ${response.status}: ${await response.text()}`);
  return (await response.json()) as T;
}

/** Null when every stack the demos need answers, otherwise what is down. */
export async function serviceDown(): Promise<string | null> {
  const checks: [string, string][] = [
    ["Prosa agent", `${AGENT_URL}/health`],
    ["Balaio storefront", STORE_URL],
    ["Balaio orders", `${ORDERS_URL}/actuator/health`],
    ["Vintém payments", `${VINTEM_URL}/actuator/health`],
  ];
  for (const [name, url] of checks) {
    try {
      if (!(await fetch(url, { signal: AbortSignal.timeout(3_000) })).ok) return `${name} at ${url} is not healthy`;
    } catch {
      return `${name} at ${url} is not running`;
    }
  }
  return null;
}

export interface PaidOrder {
  orderId: string;
  productId: string;
  paymentId: string;
}

/** Two packs of coffee (R$ 49,80) from a new sample seller, bought by Ana Lima and paid by Pix. */
export async function placePaidOrder(): Promise<PaidOrder> {
  const seller = await call<{ apiKey: string }>(
    "POST",
    `${CATALOG_URL}/admin/sellers`,
    { slug: `demo-${randomUUID().slice(0, 8)}`, name: "Café Monte Verde (sample)" },
    ADMIN,
  );
  const product = await call<{ id: string }>(
    "POST",
    `${CATALOG_URL}/seller/products`,
    { sku: "CMV-250", title: "Café moído para coado 250 g", categorySlug: "cafe", priceMinor: 2490, currency: "BRL", status: "ACTIVE" },
    { Authorization: `Bearer ${seller.apiKey}` },
  );
  await call("PUT", `${ORDERS_URL}/admin/stock/${product.id}`, { available: 5 }, ADMIN);

  const cart = await call<{ id: string }>("POST", `${ORDERS_URL}/carts`);
  await call("PUT", `${ORDERS_URL}/carts/${cart.id}/items/${product.id}`, { quantity: 2 });
  const order = await call<{ id: string }>("POST", `${ORDERS_URL}/carts/${cart.id}/checkout`, {
    buyer: { name: "Ana Lima", email: "ana@example.com" },
    shippingAddress: {
      recipient: "Ana Lima",
      street: "Rua Mateus Leme",
      number: "1450",
      district: "São Francisco",
      city: "Curitiba",
      state: "PR",
      postalCode: "80530-010",
    },
  });
  await call("POST", `${ORDERS_URL}/orders/${order.id}/payments`, { method: "PIX" }, { "Idempotency-Key": `demo-${order.id}` });

  // Play the payer's bank: find the charge Vintém created for this order and pay it.
  const list = await call<{ data: { id: string; description: string; pix: { txid: string } | null }[] }>(
    "GET",
    `${VINTEM_URL}/payments?limit=50`,
    undefined,
    VINTEM,
  );
  const charge = list.data.find((payment) => payment.description.includes(order.id) && payment.pix);
  if (!charge?.pix) throw new Error(`no Pix charge on Vintém for order ${order.id}`);
  await call("POST", `${VINTEM_URL}/sandbox/pix/${charge.pix.txid}/pay`);

  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    const { status } = await call<{ status: string }>("GET", `${ORDERS_URL}/orders/${order.id}`);
    if (status === "CONFIRMED") return { orderId: order.id, productId: product.id, paymentId: charge.id };
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`order ${order.id} was not confirmed within 60 s of the Pix payment`);
}

export async function refundedMinor(paymentId: string): Promise<number> {
  return (await call<{ refundedMinor: number }>("GET", `${VINTEM_URL}/payments/${paymentId}`, undefined, VINTEM)).refundedMinor;
}

/**
 * A buyer's widget conversation already handed to a person, with one message for them. The handoff
 * comes first, so the message is stored for the person and the model is not called.
 */
export async function startHandoff(text: string): Promise<string> {
  const widget = `${AGENT_URL}/widget/api/conversations`;
  const { id, token } = await call<{ id: string; token: string }>("POST", widget);
  const visitor = { Authorization: `Bearer ${token}` };
  await call("POST", `${widget}/${id}/handoff`, { reason: "Customer asked for a person" }, visitor);
  await call("POST", `${widget}/${id}/messages`, { text }, visitor);
  return id;
}

type Status = "waiting" | "assigned" | "closed";

export async function handoffs(status: Status): Promise<{ id: string; assignedTo: string | null }[]> {
  return (await call<{ data: { id: string; assignedTo: string | null }[] }>("GET", `${AGENT_URL}/handoffs?status=${status}`, undefined, OPERATOR)).data;
}

export async function toolsCalled(id: string): Promise<string[]> {
  return (await call<{ toolCalls: { name: string }[] }>("GET", `${AGENT_URL}/handoffs/${id}`, undefined, OPERATOR)).toolCalls.map((t) => t.name);
}

/** The handoff API as an operator named `name` uses it from the console. */
export function operator(name: string) {
  const act = (id: string, verb: "claim" | "close") => call("POST", `${AGENT_URL}/handoffs/${id}/${verb}`, { operator: name }, OPERATOR);
  return {
    claim: (id: string) => act(id, "claim"),
    close: (id: string) => act(id, "close"),
    reply: (id: string, text: string) => call("POST", `${AGENT_URL}/handoffs/${id}/messages`, { operator: name, text }, OPERATOR),
  };
}

/**
 * Handoffs other runs left open would show in the console's queue. The demo stops unless asked to
 * close them (DEMO_CLEAR_QUEUE=1), because closing writes to conversations it did not start.
 */
export async function clearQueue(): Promise<void> {
  const open = [...(await handoffs("waiting")), ...(await handoffs("assigned"))];
  if (open.length === 0) return;
  if (process.env.DEMO_CLEAR_QUEUE !== "1") {
    throw new Error(`${open.length} handoffs are still open; close them in the console, or rerun with DEMO_CLEAR_QUEUE=1`);
  }
  for (const handoff of open) await closeHandoff(handoff.id);
}

/** Closes a handoff whatever its state, as its holder or as "Demo dispatcher" when nobody has it. */
export async function closeHandoff(id: string): Promise<void> {
  const { handoff } = await call<{ handoff: { status: Status; assignedTo: string | null } }>("GET", `${AGENT_URL}/handoffs/${id}`, undefined, OPERATOR);
  if (handoff.status === "closed") return;
  const holder = operator(handoff.assignedTo ?? "Demo dispatcher");
  if (!handoff.assignedTo) await holder.claim(id);
  await holder.close(id);
}
