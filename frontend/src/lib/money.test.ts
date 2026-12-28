import { describe, expect, it } from "vitest";

import { axisTicks, compactRupees, formatPaise, groupIndian, parseRupees } from "./money";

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

describe("compactRupees (chart axis labels)", () => {
  it.each([
    [0, "₹0"],
    [950_00, "₹950"],
    [1_000_00, "₹1K"],
    [45_000_00, "₹45K"],
    [99_940_00, "₹99.9K"],
    [2_40_000_00, "₹2.4L"],
    [1_50_00_000_00, "₹1.5Cr"],
  ])("%i paise -> %s", (paise, label) => expect(compactRupees(paise)).toBe(label));

  // Rounding up must move to the next unit, not show "₹100K" (that's ₹1L) or "₹100L" (₹1Cr).
  it.each([
    [99_960_00, "₹1L"],
    [99_95_000_00, "₹1Cr"],
    [99_950_00, "₹1L"],
  ])("%i paise -> %s, not 100 of the smaller unit", (paise, label) => expect(compactRupees(paise)).toBe(label));
});

describe("axisTicks (chart axis: money out below zero, money in above)", () => {
  it("steps by a round amount from the biggest out-day to the biggest in-day", () => {
    // ₹23,000 in and ₹15,000 out: ₹10,000 steps, not ₹11,500.
    expect(axisTicks(23_000_00, 15_000_00)).toEqual([-20_000_00, -10_000_00, 0, 10_000_00, 20_000_00, 30_000_00]);
  });

  it.each([
    [5_000_00, 0, [0, 2_000_00, 4_000_00, 6_000_00]], // ₹2,000 steps
    [4_000_00, 0, [0, 1_000_00, 2_000_00, 3_000_00, 4_000_00]], // exactly a power of ten
    [50_00, 0, [0, 20_00, 40_00, 60_00]], // small amounts: ₹20 steps
    [0, 7_000_00, [-8_000_00, -6_000_00, -4_000_00, -2_000_00, 0]], // only money out
  ])("in %i, out %i paise", (maxIn, maxOut, ticks) => expect(axisTicks(maxIn, maxOut)).toEqual(ticks));

  it("never returns -0 (it would be labelled −₹0)", () => {
    expect(Object.is(axisTicks(5_000_00, 0)[0], 0)).toBe(true);
  });

  it("only returns whole paise", () => {
    for (const t of axisTicks(12_345_67, 9_876_54)) expect(Number.isInteger(t)).toBe(true);
  });
});
