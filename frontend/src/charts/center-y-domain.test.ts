import { describe, expect, it } from "vitest";
import { centerYDomainsOn } from "./y-domain-utils";

describe("centerYDomainsOn", () => {
  it("leaves domains untouched when no center is given", () => {
    const domains = { left: [0, 10] as [number, number] };
    expect(centerYDomainsOn(domains, undefined)).toBe(domains);
    expect(centerYDomainsOn(domains, Number.NaN)).toBe(domains);
  });

  it("centers on the value, keeping the widest side's reach", () => {
    // mostly-up window: high is 8 above open, low only 2 below
    expect(centerYDomainsOn({ left: [98, 108] }, 100).left).toEqual([92, 108]);
    // mostly-down window: mirrored
    expect(centerYDomainsOn({ left: [92, 102] }, 100).left).toEqual([92, 108]);
  });

  it("centers every axis independently", () => {
    const out = centerYDomainsOn({ left: [0, 10], right: [4, 5] }, 5);
    expect(out.left).toEqual([0, 10]);
    expect(out.right).toEqual([4, 6]);
  });
});
