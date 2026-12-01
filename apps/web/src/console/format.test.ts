import { describe, expect, it } from "vitest";
import { waitTone } from "./format";

const now = Date.parse("2026-11-30T10:30:00Z");
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();

describe("waitTone", () => {
  it("turns amber at 5 minutes and red at 15", () => {
    expect(waitTone(ago(4), now)).toBe("neutral");
    expect(waitTone(ago(5), now)).toBe("warning");
    expect(waitTone(ago(14), now)).toBe("warning");
    expect(waitTone(ago(15), now)).toBe("danger");
  });

  it("has no tone without a time", () => {
    expect(waitTone(null, now)).toBeNull();
  });
});
