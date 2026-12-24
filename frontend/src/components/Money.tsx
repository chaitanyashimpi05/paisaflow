import { formatPaise } from "../lib/money";

interface Props {
  paise: number;
  /** "signed": +₹500.00 green / −₹500.00 red. "plain": ₹500.00 in the current text colour. */
  variant?: "plain" | "signed";
  className?: string;
}

/**
 * Every amount on screen goes through here: Indian grouping, equal-width digits, a real minus sign.
 * Written once (no hidden duplicate for screen readers): they read "₹", "+" and "−" (U+2212) correctly,
 * and copying an amount gives exactly what's on screen.
 */
export function Money({ paise, variant = "plain", className = "" }: Props) {
  const signed = variant === "signed";
  const tone = signed ? (paise < 0 ? "text-debit" : "text-credit") : "";
  return <span className={`tabular-nums whitespace-nowrap ${tone} ${className}`}>{formatPaise(paise, { sign: signed ? "always" : "auto" })}</span>;
}
