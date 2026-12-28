import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";

import { PageHeader } from "../components/AppShell";
import { Button, buttonClass } from "../components/Button";
import { Banner, ErrorState, Skeleton } from "../components/Feedback";
import { TextField, checkAll, useField } from "../components/Field";
import { Money } from "../components/Money";
import { ApiError, newIdempotencyKey } from "../lib/api";
import { formatPaise, parseRupees } from "../lib/money";
import { useTopup, useWallet } from "../lib/queries";
import type { Transaction } from "../lib/types";

const QUICK_AMOUNTS = [500_00, 2_000_00, 10_000_00];

/** tooLarge: what to say when the amount is over maxPaise, e.g. "You can add up to ₹500.00 more today." */
export function amountProblem(value: string, maxPaise: number, tooLarge: string): string | null {
  const parsed = parseRupees(value);
  if (!parsed.ok) {
    return {
      empty: "Enter an amount.",
      format: "Enter an amount in rupees, like 1,250 or 1250.50.",
      decimals: "Use at most 2 digits after the decimal point.",
      zero: "Enter an amount above ₹0.",
      too_large: tooLarge,
    }[parsed.reason];
  }
  if (parsed.paise > maxPaise) return tooLarge;
  return null;
}

/** Pattern: Form page. */
export function AddMoneyPage() {
  const wallet = useWallet();
  const topup = useTopup();
  const remaining = wallet.data ? Math.max(0, wallet.data.topup_daily_limit_paise - wallet.data.topped_up_today_paise) : 0;
  const amount = useField((v) =>
    remaining === 0 && v.trim() !== ""
      ? "You've reached today's limit. You can add more tomorrow."
      : amountProblem(v, remaining, `You can add up to ${formatPaise(remaining)} more today.`),
  );
  const [done, setDone] = useState<Transaction | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // One key per attempt. "Try again" after a dropped connection reuses it, so the money is added at most once.
  const attempt = useRef<{ key: string; paise: number } | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setProblem(null);
    setDone(null);
    if (!checkAll([amount])) return;
    const parsed = parseRupees(amount.value);
    if (!parsed.ok) return;
    if (attempt.current?.paise !== parsed.paise) attempt.current = { key: newIdempotencyKey(), paise: parsed.paise };
    try {
      const txn = await topup.mutateAsync({ amount_paise: parsed.paise, key: attempt.current.key });
      attempt.current = null;
      amount.setValue("");
      setDone(txn);
    } catch (err) {
      if (err instanceof ApiError && err.code === "DAILY_TOPUP_LIMIT") {
        attempt.current = null;
        const left = (err.details as { remaining_paise?: number } | null)?.remaining_paise ?? 0;
        amount.setError(left > 0 ? `That's over today's limit. You can add up to ${formatPaise(left)} more today.` : "You've reached today's limit. You can add more tomorrow.");
      } else if (err instanceof ApiError && err.status !== 0 && err.status < 500) {
        attempt.current = null;
        setProblem(err.message);
      } else {
        // Unknown outcome (network or server): keep the key so a retry can't add the money twice.
        setProblem("We couldn't confirm the top-up. Try again: if it already went through, it won't be added twice.");
      }
    }
  }

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Add money">
        {wallet.data && (
          <p className="text-muted">
            Balance <Money paise={wallet.data.balance_paise} className="text-ink" />
          </p>
        )}
      </PageHeader>
      <p className="-mt-4 mb-8 text-muted">This is demo money for trying PaisaFlow. It can't be paid out or sent to a bank.</p>

      {wallet.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : wallet.isError ? (
        <ErrorState error={wallet.error} onRetry={() => wallet.refetch()} what="your wallet" />
      ) : (
        <form noValidate onSubmit={submit} className="space-y-6">
          {done && (
            <Banner tone="success">
              <p>
                Added <Money paise={done.amount_paise} />. Your balance is now <Money paise={done.balance_after_paise} />.
              </p>
              <Link to="/" className="mt-1 inline-flex min-h-11 items-center font-medium underline underline-offset-4">
                Back to home
              </Link>
            </Banner>
          )}
          {problem && <Banner>{problem}</Banner>}

          <TextField
            label="Amount"
            field={amount}
            prefix="₹"
            inputMode="decimal"
            autoComplete="off"
            placeholder="0.00"
            hint={
              <>
                You can add <Money paise={remaining} /> more today.
              </>
            }
          />

          <fieldset>
            <legend className="mb-2 text-sm font-medium">Quick amounts</legend>
            <div className="flex flex-wrap gap-2">
              {QUICK_AMOUNTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  className="min-h-11 cursor-pointer rounded-md border border-rule px-4 tabular-nums hover:border-field hover:bg-tint"
                  onClick={() => {
                    amount.setValue((p / 100).toString());
                    amount.setError(null);
                  }}
                >
                  {formatPaise(p).replace(/\.00$/, "") /* whole rupees: "₹2,000" reads faster than "₹2,000.00" */}
                </button>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-wrap items-center gap-3 border-t border-rule pt-6">
            <Button type="submit" loading={topup.isPending} loadingLabel="Adding…">
              Add money
            </Button>
            <Link to="/" className={buttonClass("ghost")}>
              Cancel
            </Link>
          </div>
        </form>
      )}
    </div>
  );
}
