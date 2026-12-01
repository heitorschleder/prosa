import { expect, test } from "@playwright/test";
import { STORAGE_KEY } from "../src/widget/api";
import { hold, recordingPage, saveGif } from "./record";
import { AGENT_URL, STORE_URL, closeHandoff, operator, placePaidOrder, serviceDown, toolsCalled } from "./sandbox";

test("records a buyer tracking an order and asking for a person", async ({ browser }) => {
  const down = await serviceDown();
  test.skip(down !== null, `needs the Prosa, Balaio and Vintém stacks: ${down}`);
  const { orderId, productId } = await placePaidOrder();
  const rita = operator("Rita");
  const page = await recordingPage(browser);

  // Balaio's storefront embeds the widget itself when its web container has PROSA_WIDGET_URL
  // (balaio ADR 0014); vitrine sets it when it starts both.
  await page.goto(`${STORE_URL}/products/${productId}`);
  await expect(page.getByRole("heading", { name: "Café moído para coado 250 g" })).toBeVisible();
  const launcher = page.getByRole("button", { name: "Chat with support" });
  await expect(
    launcher,
    `the storefront shows no widget: start Balaio with PROSA_WIDGET_URL=${AGENT_URL}/widget/widget.js`,
  ).toBeVisible({ timeout: 10_000 });
  await hold(page, 1000);

  await launcher.click();
  const chat = page.frameLocator('iframe[title="Support chat"]');
  const box = chat.getByRole("textbox", { name: "Message" });
  await expect(box).toBeVisible();
  await hold(page);

  // The buyer writes in Portuguese, as Balaio's buyers do; the 7B model answers in Portuguese too.
  await box.pressSequentially(`Oi! Onde está meu pedido ${orderId}? Comprei com ana@example.com`, { delay: 20 });
  await chat.getByRole("button", { name: "Send" }).click();
  await expect(chat.getByText("The assistant is answering…")).toBeVisible();
  const answers = chat.locator(".pw-message--assistant");
  await expect(answers).toHaveCount(1, { timeout: 90_000 });
  await hold(page, 4000);

  // A failed run must not leave the handoff in the next run's queue.
  let conversationId: string | undefined;
  try {
    await chat.getByRole("button", { name: "Talk to a person" }).click();
    await expect(chat.getByText("Waiting for a person. You can keep writing; they will see it.")).toBeVisible();
    // The frame keeps its conversation in localStorage on the agent's origin.
    const frame = page.frames().find((f) => f.url().startsWith(`${AGENT_URL}/widget/`));
    const stored = await frame?.evaluate((key) => localStorage.getItem(key), STORAGE_KEY);
    if (!stored) throw new Error("the widget frame has no stored conversation");
    conversationId = (JSON.parse(stored) as { id: string }).id;
    await box.pressSequentially("Um dos dois pacotes chegou rasgado.", { delay: 20 });
    await chat.getByRole("button", { name: "Send" }).click();
    await hold(page);

    // The answer came from the order lookup, not from the model's memory.
    expect(await toolsCalled(conversationId)).toContain("track_my_order");

    // Rita takes it from the console (recorded in demo-console); the buyer sees her within a poll.
    await rita.claim(conversationId);
    await expect(chat.getByText("Rita from support is here.")).toBeVisible();
    await rita.reply(conversationId, "Oi Ana, aqui é a Rita. Vou devolver o valor do pacote rasgado.");
    await expect(chat.getByText("Rita (support)")).toBeVisible();
    await hold(page, 3500);

    await saveGif(page, "demo-widget", 960);
  } finally {
    if (conversationId) await closeHandoff(conversationId);
  }
});
