import type { Browser, Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../..", import.meta.url));

const size = { width: 1280, height: 720 };

/**
 * A new page whose video starts now. Demos seed their data first, so the GIF does not open on
 * seconds of blank page while orders are paid.
 */
export async function recordingPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({
    viewport: size,
    recordVideo: { dir: mkdtempSync(join(tmpdir(), "prosa-video-")), size },
  });
  return context.newPage();
}

/** Closes the page, then turns its recorded video into docs/images/<name>.gif. */
export async function saveGif(page: Page, name: string, width: number, fps = 10): Promise<string> {
  const video = page.video();
  if (!video) throw new Error("No video for this page: open it with recordingPage()");
  await page.context().close();
  const work = mkdtempSync(join(tmpdir(), "prosa-demo-"));
  const webm = join(work, `${name}.webm`);
  await video.saveAs(webm);
  await video.delete();
  const gif = join(repoRoot, "docs", "images", `${name}.gif`);
  try {
    execFileSync("bash", [join(repoRoot, "scripts", "demo-gif.sh"), webm, gif, String(width), String(fps)], { stdio: "inherit" });
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
  return gif;
}

/** Holds the current screen long enough for a viewer to read it. */
export const hold = (page: Page, ms = 1500) => page.waitForTimeout(ms);
