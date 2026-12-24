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

/** For a screen reader: "₹1,250.50" reads fine, but "−₹500.00" should be "minus ₹500.00". */
export function spokenPaise(paise: number): string {
  return paise < 0 ? `minus ${formatPaise(-paise)}` : formatPaise(paise);
}
