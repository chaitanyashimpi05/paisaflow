import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";

import { PageHeader } from "../components/AppShell";
import { Button, buttonClass } from "../components/Button";
import { Banner, EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import { TextField, checkAll, useField } from "../components/Field";
import { Money } from "../components/Money";
import { ApiError, newIdempotencyKey } from "../lib/api";
import { formatDateTime, minutesFromSeconds } from "../lib/format";
import { formatPaise, parseRupees } from "../lib/money";
import { usePreview, useTransfer, useWallet } from "../lib/queries";
import type { Recipient, Transaction } from "../lib/types";
import { amountProblem } from "./AddMoneyPage";

const MAX_TRANSFER = 2_00_000_00; // matches the API's per-transfer limit
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const STEPS = ["Details", "Review", "Paid"] as const;
type Step = 0 | 1 | 2;

function Steps({ current }: { current: Step }) {
  return (
    <ol className="mb-8 flex gap-6 border-b border-rule pb-3 text-sm" aria-label="Payment steps">
      {STEPS.map((label, i) => (
        <li key={label} aria-current={i === current ? "step" : undefined} className={i === current ? "font-medium text-ink" : "text-muted"}>
          <span className="tabular-nums">{i + 1}.</span> {label}
        </li>
      ))}
    </ol>
  );
}

/** Moves focus to each step's heading, so screen-reader and keyboard users know the step changed. */
function StepHeading({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <h2 ref={ref} tabIndex={-1} className="text-xl outline-none">
      {children}
    </h2>
  );
}

function rateLimited(err: ApiError): string {
  const s = (err.details as { retry_after_seconds?: number } | null)?.retry_after_seconds ?? 60;
  const m = minutesFromSeconds(s);
  return `You've made a lot of payments in a short time. Try again in ${m} minute${m === 1 ? "" : "s"}.`;
}

/** Pattern: Form page, as a 3-step flow: details -> review -> paid. */
export function SendPage() {
  const wallet = useWallet();
  const preview = usePreview();
  const transfer = useTransfer();
  const balance = wallet.data?.balance_paise ?? 0;

  const email = useField((v) =>
    v.trim() === "" ? "Enter the email of the person you're paying." : EMAIL_RE.test(v.trim()) ? null : "Enter an email address like name@example.com.",
  );
  const amount = useField((v) => {
    const basic = amountProblem(v, MAX_TRANSFER, `One payment can be up to ${formatPaise(MAX_TRANSFER)}.`);
    if (basic) return basic;
    const parsed = parseRupees(v);
    return parsed.ok && parsed.paise > balance ? `That's more than your balance of ${formatPaise(balance)}.` : null;
  });
  const note = useField((v) => (v.trim().length > 140 ? "Keep the note to 140 characters." : [...v].some((c) => c.charCodeAt(0) < 32) ? "Remove line breaks from the note." : null));

  const [step, setStep] = useState<Step>(0);
  const [recipient, setRecipient] = useState<Recipient | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [paid, setPaid] = useState<Transaction | null>(null);
  // One key per payment attempt, tied to its exact details. "Try again", and even "Edit details" followed by
  // sending the SAME payment again, reuse it, so a payment whose outcome was unknown can't happen twice.
  // Changing any detail makes it a different payment, with a new key.
  const key = useRef<{ value: string; details: string } | null>(null);
  const amountPaise = (() => {
    const p = parseRupees(amount.value);
    return p.ok ? p.paise : 0;
  })();

  async function toReview(e: FormEvent) {
    e.preventDefault();
    setProblem(null);
    if (!checkAll([email, amount, note])) return;
    try {
      const r = await preview.mutateAsync(email.value.trim().toLowerCase());
      setRecipient(r);
      const details = JSON.stringify([r.email, amountPaise, note.value.trim()]);
      if (key.current?.details !== details) key.current = { value: newIdempotencyKey(), details };
      setStep(1);
    } catch (err) {
      if (err instanceof ApiError && err.code === "RECIPIENT_NOT_FOUND") {
        email.setError("No PaisaFlow account uses this email. Check the spelling, or ask them to sign up.");
        email.focus();
      } else if (err instanceof ApiError && err.code === "SELF_TRANSFER") {
        email.setError("That's your own email. Enter the email of the person you're paying.");
        email.focus();
      } else if (err instanceof ApiError && err.code === "RATE_LIMITED") {
        setProblem(rateLimited(err));
      } else {
        setProblem(err instanceof ApiError ? err.message : "We couldn't check that email. Try again in a moment.");
      }
    }
  }

  async function send() {
    if (!recipient || !key.current) return;
    setProblem(null);
    try {
      const txn = await transfer.mutateAsync({
        to_email: recipient.email,
        amount_paise: amountPaise,
        note: note.value.trim() || null,
        key: key.current.value,
      });
      key.current = null; // done: the next payment, even an identical one, is a new payment
      setPaid(txn);
      setStep(2);
    } catch (err) {
      if (err instanceof ApiError && err.code === "INSUFFICIENT_FUNDS") {
        key.current = null; // definitely not paid
        setStep(0);
        amount.setError("Your balance changed and is now too low for this payment. Enter a smaller amount.");
      } else if (err instanceof ApiError && err.code === "RATE_LIMITED") {
        setProblem(rateLimited(err));
      } else if (err instanceof ApiError && err.status !== 0 && err.status < 500) {
        setProblem(err.message);
      } else {
        setProblem("We couldn't confirm the payment. Try again: if it already went through, you won't pay twice.");
      }
    }
  }

  function startOver() {
    email.setValue("");
    amount.setValue("");
    note.setValue("");
    setRecipient(null);
    setPaid(null);
    key.current = null;
    setStep(0);
  }

  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Send money" />
      <Steps current={step} />
      {problem && (
        <div className="mb-6">
          <Banner>{problem}</Banner>
        </div>
      )}

      {step === 0 &&
        (wallet.isPending ? (
          <Skeleton className="h-72 w-full" />
        ) : wallet.isError ? (
          <ErrorState error={wallet.error} onRetry={() => wallet.refetch()} what="your balance" />
        ) : balance === 0 ? (
          // A form that can't succeed is a dead end: point to the one thing that helps.
          <EmptyState
            level={2}
            title="Nothing to send yet"
            body="Your balance is ₹0.00. Add some demo money first, then come back here to send it."
            action={
              <Link to="/add-money" className={buttonClass("primary")}>
                Add money
              </Link>
            }
          />
        ) : (
          <form noValidate onSubmit={toReview} className="space-y-6">
            {/* Not autoComplete="email": that means "your own email", and the browser would offer it here. */}
            <TextField label="Their email" field={email} type="email" autoComplete="off" inputMode="email" spellCheck={false} />
            <TextField
              label="Amount"
              field={amount}
              prefix="₹"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0.00"
              hint={
                <>
                  Balance <Money paise={balance} />
                </>
              }
            />
            <TextField label="Note (optional)" field={note} multiline maxLength={140} hint={`${140 - note.value.length} characters left`} />
            <div className="flex flex-wrap gap-3 border-t border-rule pt-6">
              <Button type="submit" loading={preview.isPending} loadingLabel="Checking…">
                Review payment
              </Button>
              <Link to="/" className={buttonClass("ghost")}>
                Cancel
              </Link>
            </div>
          </form>
        ))}

      {step === 1 && recipient && (
        <section aria-labelledby="review-heading">
          <StepHeading>
            <span id="review-heading">Check before you send</span>
          </StepHeading>
          <dl className="mt-4 border-t-2 border-ink">
            {[
              ["To", <>{recipient.display_name} <span className="text-muted">({recipient.email})</span></>],
              ["Amount", <Money paise={amountPaise} className="text-xl font-medium" />],
              ["Note", note.value.trim() || <span className="text-muted">No note</span>],
              ["Balance after", <Money paise={balance - amountPaise} />],
            ].map(([term, value]) => (
              <div key={String(term)} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-rule py-3">
                <dt className="text-muted">{term}</dt>
                <dd className="text-right break-words">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-4 text-sm text-muted">Payments can't be cancelled once sent. It's demo money, but treat it like the real thing.</p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button onClick={send} loading={transfer.isPending} loadingLabel="Sending…">
              Send {formatPaise(amountPaise)}
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                setProblem(null);
                setStep(0);
              }}
            >
              Edit details
            </Button>
          </div>
        </section>
      )}

      {step === 2 && paid && recipient && (
        <section aria-labelledby="paid-heading">
          <StepHeading>
            <span id="paid-heading">
              Sent <Money paise={paid.amount_paise} /> to {paid.counterparty.name}
            </span>
          </StepHeading>
          {/* The passbook entry, with the cashier's stamp pressed onto it: beside the details from 768px,
              under them on phones, where a column kept free for it would squeeze the date and note. */}
          <div className="relative mt-6 overflow-hidden border-y-2 border-ink py-5">
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 md:pr-32">
              <dt className="text-muted">Date</dt>
              <dd>{formatDateTime(paid.created_at)}</dd>
              <dt className="text-muted">To</dt>
              <dd className="break-words">{paid.counterparty.name}</dd>
              <dt className="text-muted">Amount</dt>
              <dd>
                <Money paise={-paid.amount_paise} variant="signed" />
              </dd>
              <dt className="text-muted">Balance</dt>
              <dd>
                <Money paise={paid.balance_after_paise} />
              </dd>
              {paid.note && (
                <>
                  <dt className="text-muted">Note</dt>
                  <dd className="break-words">{paid.note}</dd>
                </>
              )}
            </dl>
            <div
              className="stamp pointer-events-none mt-4 mr-3 ml-auto flex h-[4.5rem] w-24 flex-col items-center justify-center rounded-md border-[3px] border-double border-stamp text-stamp md:absolute md:top-1/2 md:right-6 md:mr-0 md:-mt-9"
              aria-hidden="true"
            >
              <span className="display-title text-2xl tracking-wide uppercase">Paid</span>
              <span className="text-xs tabular-nums">{new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" }).format(new Date(paid.created_at))}</span>
            </div>
          </div>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button onClick={startOver}>Send another payment</Button>
            <Link to="/history" className={buttonClass("secondary")}>
              View history
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}
