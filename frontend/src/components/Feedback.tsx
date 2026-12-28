import { useState, type ReactNode } from "react";

import { ApiError } from "../lib/api";
import { Button } from "./Button";

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden="true" />;
}

/**
 * Empty views always say what belongs here, why it's useful, and offer one action.
 * level: h2 directly under a page's h1, h3 inside a section that already has an h2 (no skipped levels).
 */
export function EmptyState({ title, body, action, level = 3 }: { title: string; body: string; action?: ReactNode; level?: 2 | 3 }) {
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <div className="py-10">
      <Heading className="text-lg font-semibold">{title}</Heading>
      <p className="mt-1 max-w-prose text-muted">{body}</p>
      {action && <div className="mt-4 flex flex-wrap gap-2">{action}</div>}
    </div>
  );
}

/** A short banner for problems that block the whole form or section. */
export function Banner({ tone = "error", children }: { tone?: "error" | "warn" | "success"; children: ReactNode }) {
  const tones = {
    error: "border-debit text-ink",
    warn: "border-warn bg-warn-bg text-ink",
    success: "border-credit text-ink",
  };
  return (
    <div role={tone === "success" ? "status" : "alert"} className={`rounded-md border-l-4 bg-raised px-4 py-3 ${tones[tone]}`}>
      {children}
    </div>
  );
}

function messageFor(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Something went wrong on our side. Try again in a moment.";
}

/** A failed load: say what happened, offer Try again, and let support get the details without showing them. */
export function ErrorState({ error, onRetry, what = "this" }: { error: unknown; onRetry?: () => void; what?: string }) {
  const [copied, setCopied] = useState(false);
  const details = error instanceof ApiError ? error.supportText() : JSON.stringify({ error: String(error), page: location.pathname });
  return (
    <Banner>
      <p className="font-medium">Couldn't load {what}</p>
      <p className="mt-1">{messageFor(error)}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {onRetry && (
          <Button variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        )}
        <Button
          variant="ghost"
          onClick={() => {
            void navigator.clipboard?.writeText(details).then(() => setCopied(true));
          }}
        >
          {copied ? "Copied" : "Copy error details"}
        </Button>
      </div>
    </Banner>
  );
}

export function DemoBadge() {
  return (
    <span
      className="inline-flex shrink-0 items-center rounded-full border border-field px-2 py-0.5 text-xs font-medium whitespace-nowrap text-muted"
      title="Demo money for trying PaisaFlow. It can't be paid out or sent to a bank."
    >
      Demo money
    </span>
  );
}
