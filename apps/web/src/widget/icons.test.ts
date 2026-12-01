import { Send } from "lucide";
import { describe, expect, it } from "vitest";
import { markSvg } from "../brand/mark";
import { icon } from "./icons";

describe("frame icons", () => {
  it("draws a lucide icon at a kit size, hidden from screen readers", () => {
    const svg = icon(Send, "md");
    expect(svg.tagName.toLowerCase()).toBe("svg");
    expect(svg.getAttribute("class")).toBe("tr-icon tr-icon--md");
    expect(svg.getAttribute("aria-hidden")).toBe("true");
    expect(svg.getAttribute("focusable")).toBe("false");
    expect(svg.querySelector("path")).not.toBeNull();
  });

  it("draws the Prosa mark as a decorative svg", () => {
    const svg = markSvg("pw-mark");
    expect(svg.getAttribute("class")).toBe("pw-mark");
    expect(svg.getAttribute("aria-hidden")).toBe("true");
  });
});
