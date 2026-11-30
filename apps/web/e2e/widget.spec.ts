import { expect, test } from "@playwright/test";
import { ORDER, openWidget, say } from "./support";

test("a buyer tracks their own order and only with the right email", async ({ page }) => {
  const chat = await openWidget(page);
  await say(chat, `Where is order ${ORDER}? My email is ana.souza@example.com`);
  await expect(chat.getByText("Your order is confirmed. Your package is in transit.")).toBeVisible();
  await say(chat, `And ${ORDER} with someone@example.com?`);
  await expect(chat.getByText("I could not find an order with that number and email. Please check both.")).toBeVisible();
});

test("asking for a person while the assistant answers wins, and the late answer never shows", async ({ page }) => {
  const chat = await openWidget(page);
  await say(chat, "hello");
  await expect(chat.getByText(/From the documentation/)).toBeVisible();
  await say(chat, "this one is slow");
  await expect(chat.getByText("The assistant is answering…")).toBeVisible();
  await chat.getByRole("button", { name: "Talk to a person" }).click();
  await expect(chat.getByText("Waiting for a person. You can keep writing; they will see it.")).toBeVisible();
  await expect(chat.getByRole("alert")).toContainText(
    "A person was asked to join, so the assistant did not answer that message. Send it again for them.",
  );
  await expect(chat.getByRole("textbox", { name: "Message" })).toHaveValue("this one is slow");
  await page.waitForTimeout(1000);
  await expect(chat.getByText("Here is a late answer.")).toHaveCount(0);
});

test("the conversation survives a reload, and Escape returns focus to the launcher", async ({ page }) => {
  const chat = await openWidget(page);
  await say(chat, "hello there");
  await expect(chat.getByText(/From the documentation/)).toBeVisible();
  await page.reload();
  const again = await openWidget(page);
  await expect(again.getByText("hello there")).toBeVisible();
  await again.getByRole("textbox", { name: "Message" }).press("Escape");
  await expect(page.locator('iframe[title="Support chat"]')).toBeHidden();
  await expect(page.getByRole("button", { name: "Chat with support" })).toBeFocused();
});

test("on a phone the open chat covers the page and the launcher does not cover the composer", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const chat = await openWidget(page);
  await expect(page.getByRole("button", { name: "Chat with support" })).toBeHidden();
  await chat.getByRole("button", { name: "Send" }).click({ trial: true });
  await chat.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("button", { name: "Chat with support" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Chat with support" })).toBeFocused();
  await page.close();
});
