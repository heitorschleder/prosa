import { expect, type Browser, type FrameLocator, type Page } from "@playwright/test";

export const HOST = "http://127.0.0.1:8698/";
export const AGENT = "http://127.0.0.1:8699";
export const ORDER = "5bd7aa93-0000-4000-a000-000000002658";
export const PAYMENT = "1454e78f-0000-4000-a000-000000006133";

export async function openWidget(page: Page): Promise<FrameLocator> {
  await page.goto(HOST);
  await page.getByRole("button", { name: "Chat with support" }).click();
  const chat = page.frameLocator('iframe[title="Support chat"]');
  await expect(chat.getByRole("heading", { name: "Support" })).toBeVisible();
  return chat;
}

export async function say(chat: FrameLocator, text: string): Promise<void> {
  await chat.getByRole("textbox", { name: "Message" }).fill(text);
  await chat.getByRole("button", { name: "Send" }).click();
}

export async function signIn(browser: Browser, name: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto(`${AGENT}/console/`);
  await page.getByLabel("Your name").fill(name);
  await page.getByLabel("Operator token").fill("sandbox-operator-token");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Handoff queue" })).toBeVisible();
  return page;
}
