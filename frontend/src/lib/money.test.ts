import { describe, expect, it } from "vitest";

import { formatPaise, groupIndian, parseRupees } from "./money";

describe("groupIndian", () => {
  it.each([
    ["0", "0"],
    ["999", "999"],
    ["1000", "1,000"],
    ["125000", "1,25,000"],
    ["10000000", "1,00,00,000"], // one crore
    ["123456789", "12,34,56,789"],
  ])("%s -> %s", (input, expected) => expect(groupIndian(input)).toBe(expected));
});

describe("formatPaise", () => {
  it("formats rupees and paise with Indian grouping", () => {
    expect(formatPaise(12_500_000)).toBe("₹1,25,000.00");
    expect(formatPaise(12_500_050)).toBe("₹1,25,000.50");
    expect(formatPaise(5)).toBe("₹0.05");
    expect(formatPaise(0)).toBe("₹0.00");
  });

  it("uses a real minus sign, and + only when asked", () => {
    expect(formatPaise(-50_000)).toBe("\u2212₹500.00");
    expect(formatPaise(50_000, { sign: "always" })).toBe("+₹500.00");
    expect(formatPaise(-50_000, { sign: "never" })).toBe("₹500.00");
    expect(formatPaise(0, { sign: "always" })).toBe("₹0.00");
  });

  it("is exact where floating point is not", () => {
    // 0.1 + 0.2 in floats is 0.30000000000000004; paise integers never drift.
    expect(formatPaise(10 + 20)).toBe("₹0.30");
    expect(formatPaise(Number.MAX_SAFE_INTEGER)).toBe("₹9,00,71,99,25,47,409.91");
  });

  it("refuses non-integers instead of silently rounding", () => {
    expect(() => formatPaise(1.5)).toThrow(RangeError);
    expect(() => formatPaise(Number.NaN)).toThrow(RangeError);
  });
});

describe("parseRupees", () => {
  it.each([
    ["1250", 125_000],
    ["1,250.5", 125_050],
    ["₹ 1,25,000.50", 12_500_050],
    ["  42.07 ", 4_207],
    [".5", 50],
    ["0.01", 1],
    ["100.", 10_000],
  ])("%j -> %i paise", (input, paise) => expect(parseRupees(input)).toEqual({ ok: true, paise }));

  it.each([
    ["", "empty"],
    ["   ", "empty"],
    ["abc", "format"],
    ["-100", "format"],
    ["1e3", "format"],
    ["12.345", "decimals"],
    ["0", "zero"],
    ["0.00", "zero"],
    ["1234567890123", "too_large"],
  ])("%j is refused (%s)", (input, reason) => expect(parseRupees(input)).toEqual({ ok: false, reason }));
});
