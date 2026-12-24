import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost";

const base =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 text-base font-medium whitespace-nowrap " +
  "transition-colors duration-150 cursor-pointer aria-busy:cursor-progress";

const variants: Record<Variant, string> = {
  primary: "bg-primary text-on-primary hover:bg-primary/90",
  secondary: "border border-field bg-raised text-ink hover:bg-tint",
  ghost: "text-ink hover:bg-tint",
};

/** For links that look like buttons (react-router <Link className={buttonClass("primary")}>). */
export function buttonClass(variant: Variant = "primary", extra = ""): string {
  return `${base} ${variants[variant]} ${extra}`;
}

/** Shows only after `delayMs`, so fast responses never flash a spinner. */
function useDelayed(active: boolean, delayMs = 100): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!active) return;
    const t = setTimeout(() => setShown(true), delayMs);
    return () => {
      clearTimeout(t);
      setShown(false);
    };
  }, [active, delayMs]);
  return active && shown;
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <svg className={`size-4 motion-safe:animate-spin ${className}`} viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeOpacity="0.3" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  /** While true: a spinner (after 100ms), aria-busy, and repeat clicks are ignored. Never `disabled`. */
  loading?: boolean;
  loadingLabel?: ReactNode;
}

export function Button({ variant = "primary", loading = false, loadingLabel, className = "", type = "button", onClick, children, ...rest }: Props) {
  const showSpinner = useDelayed(loading);
  return (
    <button
      type={type}
      aria-busy={loading || undefined}
      className={buttonClass(variant, className)}
      onClick={(e) => {
        if (loading) {
          e.preventDefault(); // a double-click must not submit twice
          return;
        }
        onClick?.(e);
      }}
      {...rest}
    >
      {showSpinner && <Spinner />}
      {loading && loadingLabel ? loadingLabel : children}
    </button>
  );
}
