import { expect, test } from "@playwright/test";
import { PAYMENT, openWidget, say, signIn } from "./support";

test("two operators claim at once, one gets it, replies, and closes", async ({ browser, page }) => {
  const chat = await openWidget(page);
  await say(chat, "I want a refund, the mug arrived broken");
  await expect(chat.getByText("Waiting for a person. You can keep writing; they will see it.")).toBeVisible();

  const ana = await signIn(browser, "Ana");
  const bruno = await signIn(browser, "Bruno");
  const row = (p: typeof ana) => p.getByRole("row").filter({ hasText: "I want a refund, the mug arrived broken" });
  await row(ana).getByRole("link", { name: "Open" }).click();
  await row(bruno).getByRole("link", { name: "Open" }).click();
  await ana.getByRole("button", { name: "Claim" }).click();
  await expect(ana.getByRole("button", { name: "Return to queue" })).toBeVisible();
  await bruno.getByRole("button", { name: "Claim" }).click();
  await expect(bruno.getByRole("alert")).toContainText("Ana has this conversation");
  await expect(bruno.getByLabel("Reply to the customer")).toBeDisabled();

  await expect(chat.getByText("Ana from support is here.")).toBeVisible();
  await ana.getByLabel("Reply to the customer").fill("Hi, I am Ana. I will refund the broken mug.");
  await ana.getByRole("button", { name: "Send reply" }).click();
  await expect(chat.getByText("Ana (support)")).toBeVisible();
  await expect(chat.getByText("Hi, I am Ana. I will refund the broken mug.")).toBeVisible();

  await ana.getByLabel("Ask the copilot").fill(`refund 2490 on ${PAYMENT}`);
  await ana.getByRole("button", { name: "Ask" }).click();
  await expect(ana.getByText(/Refund R\$ 24,90 of R\$ 49,80/)).toBeVisible();
  await ana.getByRole("button", { name: "Confirm refund" }).click();
  await expect(ana.getByText("Refunded")).toBeVisible();

  await ana.getByRole("button", { name: "Close conversation" }).click();
  await expect(chat.getByText("This conversation is closed.")).toBeVisible();
  await chat.getByRole("button", { name: "Start a new conversation" }).click();
  await expect(chat.getByText("Answers from the assistant. A person is one click away.")).toBeVisible();
});
