/**
 * Money is always an integer number of paise (₹1 = 100 paise), exactly like the API.
 * Nothing here uses floating-point maths: 0.1 + 0.2 !== 0.3 in JavaScript, and money must never drift.
 */

const MINUS = "\u2212"; // a real minus sign, the same width as "+"

/** "125000" -> "1,25,000": Indian grouping (last 3 digits, then groups of 2). */
export function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${digits.slice(-3)}`;
}

type SignMode = "auto" | "always" | "never";

/**
 * 12500050 -> "₹1,25,000.50".
 * sign: "auto" shows − for negatives, "always" also shows + for positives, "never" shows neither.
 */
export function formatPaise(paise: number, { sign = "auto", symbol = true }: { sign?: SignMode; symbol?: boolean } = {}): string {
  if (!Number.isSafeInteger(paise)) throw new RangeError(`not a whole number of paise: ${paise}`);
  const abs = Math.abs(paise);
  const rupees = Math.floor(abs / 100); // exact: integer division of a safe integer
  const rest = String(abs % 100).padStart(2, "0");
  const body = `${symbol ? "₹" : ""}${groupIndian(String(rupees))}.${rest}`;
  if (sign === "never" || paise === 0) return body;
  if (paise < 0) return MINUS + body;
  return sign === "always" ? `+${body}` : body;
}

export type ParseResult =
  | { ok: true; paise: number }
  | { ok: false; reason: "empty" | "format" | "decimals" | "zero" | "too_large" };

/**
 * What the person typed -> paise. Accepts "1250", "1,250.5", "₹ 1,25,000.50".
 * Rejects letters, minus signs, more than 2 decimal places and zero. Parsed as text, never with parseFloat.
 */
export function parseRupees(input: string): ParseResult {
  const cleaned = input.trim().replace(/^₹\s*/, "").replace(/,/g, "");
  if (cleaned === "") return { ok: false, reason: "empty" };
  if (/^\d*\.\d{3,}$/.test(cleaned)) return { ok: false, reason: "decimals" };
  const match = /^(\d+)(?:\.(\d{0,2}))?$|^\.(\d{1,2})$/.exec(cleaned);
  if (!match) return { ok: false, reason: "format" };
  const whole = match[1] ?? "0";
  const fraction = (match[2] ?? match[3] ?? "").padEnd(2, "0");
  if (whole.replace(/^0+/, "").length > 12) return { ok: false, reason: "too_large" }; // keeps us far below 2^53
  const paise = Number(whole) * 100 + Number(fraction);
  if (paise === 0) return { ok: false, reason: "zero" };
  return { ok: true, paise };
}

// Smallest first: thousand, lakh, crore.
const COMPACT_UNITS: [number, string][] = [
  [1_000, "K"],
  [1_00_000, "L"],
  [1_00_00_000, "Cr"],
];

/**
 * Short labels for chart axes: ₹950, ₹45K, ₹1.2L, ₹1.5Cr (Indian lakh and crore), rounded to one decimal.
 * The unit is the largest one the amount reaches, unless rounding carries it into the next one:
 * ₹99,960 is "₹1L", never "₹100K".
 */
export function compactRupees(paise: number): string {
  const rupees = Math.round(paise / 100);
  let pick: [number, string] | undefined;
  let next: [number, string] | undefined;
  for (const [i, unit] of COMPACT_UNITS.entries()) {
    if (rupees >= unit[0]) {
      pick = unit;
      next = COMPACT_UNITS[i + 1];
    }
  }
  if (!pick) return `₹${groupIndian(String(rupees))}`;
  let [size, suffix] = pick;
  let tenths = Math.round((rupees * 10) / size);
  if (next && tenths * size >= next[0] * 10) {
    [size, suffix] = next;
    tenths = Math.round((rupees * 10) / size);
  }
  return `₹${Math.floor(tenths / 10)}${tenths % 10 ? `.${tenths % 10}` : ""}${suffix}`;
}

/**
 * Lines for a chart axis that runs from the biggest day of money out (below zero) to the biggest day of
 * money in (above zero): about four steps of ₹1, 2 or 5 times a power of ten, so the labels read ₹10K,
 * ₹20K rather than ₹11.5K. Takes and returns paise.
 */
export function axisTicks(maxInPaise: number, maxOutPaise: number): number[] {
  const rough = Math.max((maxInPaise + maxOutPaise) / 100 / 4, 1); // rupees per step, before rounding
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = 100 * power * ([1, 2, 5].find((m) => rough <= m * power) ?? 10);
  const bottom = Math.ceil(maxOutPaise / step) * step;
  const top = Math.ceil(maxInPaise / step) * step;
  const ticks: number[] = [];
  for (let t = -bottom; t <= top; t += step) ticks.push(t === 0 ? 0 : t); // never -0
  return ticks;
}

/** For a screen reader: "₹1,250.50" reads fine, but "−₹500.00" should be "minus ₹500.00". */
export function spokenPaise(paise: number): string {
  return paise < 0 ? `minus ${formatPaise(-paise)}` : formatPaise(paise);
}
