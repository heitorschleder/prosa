import { expect, test, type Page } from "@playwright/test";
import { ORDER, PAYMENT, openWidget, say, signIn } from "./support";

// SCREENSHOTS=1 npm run e2e -- screenshots  → docs/screenshots/*.png
test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 to refresh docs/screenshots");

const OUT = "../../docs/screenshots";
const WIDTHS = [390, 1440] as const;

async function shot(page: Page, name: string, width: number): Promise<void> {
  await page.screenshot({ path: `${OUT}/${name}-${width}.png` });
}

for (const width of WIDTHS) {
  test(`widget and console at ${width}px`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
    const page = await context.newPage();
    const chat = await openWidget(page);
    await shot(page, "widget-new", width);
    await say(chat, `Where is order ${ORDER}? My email is ana.souza@example.com`);
    await expect(chat.getByText(/Your order is confirmed/)).toBeVisible();
    await shot(page, "widget-bot", width);
    await say(chat, "The mug arrived broken, I want a refund");
    await expect(chat.getByText("Waiting for a person. You can keep writing; they will see it.")).toBeVisible();
    await shot(page, "widget-waiting", width);

    const ana = await signIn(browser, "Ana");
    await ana.setViewportSize({ width, height: 900 });
    await expect(ana.getByRole("table")).toBeVisible();
    await shot(ana, "console-queue", width);
    await ana.getByRole("row").filter({ hasText: "The mug arrived broken" }).getByRole("link", { name: "Open" }).click();
    await ana.getByRole("button", { name: "Claim" }).click();
    await ana.getByLabel("Reply to the customer").fill("Hi, I am Ana. Sorry about the mug; I am refunding it now.");
    await ana.getByRole("button", { name: "Send reply" }).click();
    await ana.getByLabel("Ask the copilot").fill(`refund 2490 on ${PAYMENT}`);
    await ana.getByRole("button", { name: "Ask" }).click();
    await expect(ana.getByRole("button", { name: "Confirm refund" })).toBeVisible();
    await ana.getByRole("heading", { name: "Customer conversation" }).scrollIntoViewIfNeeded();
    await ana.screenshot({ path: `${OUT}/console-conversation-${width}.png`, fullPage: true });

    await expect(chat.getByText("Ana (support)")).toBeVisible();
    await shot(page, "widget-assigned", width);

    // Model down: the error keeps the text and offers a person.
    await chat.getByRole("button", { name: "Close" }).click();
    await page.evaluate(() => localStorage.clear());
    await context.close();
  });
}
