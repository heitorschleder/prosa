import { expect, test } from "@playwright/test";
import { hold, recordingPage, saveGif } from "./record";
import { AGENT_URL, OPERATOR_TOKEN, clearQueue, closeHandoff, placePaidOrder, refundedMinor, serviceDown, startHandoff } from "./sandbox";

test("records an operator taking a handoff and refunding through the copilot", async ({ browser }) => {
  const down = await serviceDown();
  test.skip(down !== null, `needs the Prosa, Balaio and Vintém stacks: ${down}`);
  await clearQueue();
  const { orderId, paymentId } = await placePaidOrder();
  const complaint = `Pedido ${orderId}: um dos dois pacotes de café chegou rasgado. Quero o dinheiro de volta por ele.`;
  const conversationId = await startHandoff(complaint);
  const page = await recordingPage(browser);

  try {
    await page.goto(`${AGENT_URL}/console/`);
    await page.getByLabel("Your name").pressSequentially("Rita", { delay: 40 });
    await page.getByLabel("Operator token").fill(OPERATOR_TOKEN);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { name: "Handoff queue" })).toBeVisible();
    const row = page.getByRole("row").filter({ hasText: "chegou rasgado" });
    await expect(row).toHaveCount(1);
    await hold(page);

    await row.getByRole("link", { name: "Open" }).click();
    await hold(page);
    await page.getByRole("button", { name: "Claim" }).click();
    await expect(page.getByRole("button", { name: "Return to queue" })).toBeVisible();
    await page.getByLabel("Reply to the customer").pressSequentially("Oi Ana, vou ver isso agora.", { delay: 20 });
    await page.getByRole("button", { name: "Send reply" }).click();
    await expect(page.getByText("Oi Ana, vou ver isso agora.")).toBeVisible();

    // The copilot does not read the customer's messages; the operator gives it the order.
    const copilot = page.getByRole("list", { name: "Copilot conversation" }).getByRole("listitem");
    const ask = async (question: string) => {
      const before = await copilot.count();
      await page.getByLabel("Ask the copilot").pressSequentially(question, { delay: 15 });
      await page.getByRole("button", { name: "Ask" }).click();
      // The question, a card per tool the copilot used, and its reply are added in one state update,
      // so the count jumps once; at least two means the reply is there.
      await expect.poll(() => copilot.count(), { timeout: 90_000 }).toBeGreaterThanOrEqual(before + 2);
    };
    const proposal = page.getByText("Waiting for your confirmation");
    await ask(`Where is order ${orderId}?`);
    await hold(page, 3000);
    await ask("One of the two packs arrived torn. Propose a refund of R$ 24,90 on its payment.");
    // The 7B model sometimes asks before proposing; the operator answers as they would.
    if (!(await proposal.isVisible())) await ask("Yes, propose it.");
    await expect(proposal).toBeVisible();
    await expect(page.getByText(/Refund R\$ 24,90 of R\$ 49,80/)).toBeVisible();
    await hold(page, 4000);

    await page.getByRole("button", { name: "Confirm refund" }).click();
    await expect(page.getByText("Refunded", { exact: true })).toBeVisible();
    expect(await refundedMinor(paymentId)).toBe(2490);
    await hold(page, 2500);

    await page.getByRole("button", { name: "Close conversation" }).click();
    await expect(page.getByRole("button", { name: "Claim" })).toHaveCount(0);
    await hold(page, 2500);
    // 880 px at 8 fps keeps the GIF under 4 MB; the console has more text moving than the widget.
    await saveGif(page, "demo-console", 880, 8);
  } finally {
    // A failed run must not leave the handoff in the next run's queue.
    await closeHandoff(conversationId);
  }
});
