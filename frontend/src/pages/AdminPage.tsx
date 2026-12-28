import { useState } from "react";

import { PageHeader } from "../components/AppShell";
import { Button } from "../components/Button";
import { Banner, EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import { Money } from "../components/Money";
import { ApiError } from "../lib/api";
import { formatDateTime } from "../lib/format";
import { useAlerts, useReviewAlert, useStats } from "../lib/queries";
import type { AlertReason, FraudAlert } from "../lib/types";

const REASONS: Record<AlertReason, string> = {
  velocity: "5 or more payments within a minute",
  large_amount: "Large payment (₹50,000 or more)",
  large_new_receiver: "₹10,000 or more to someone new",
};

type Tab = "open" | "reviewed" | "all";
const TABS: [Tab, string][] = [
  ["open", "Open"],
  ["reviewed", "Reviewed"],
  ["all", "All"],
];

function Stats() {
  const stats = useStats();
  if (stats.isPending) return <Skeleton className="h-32 w-full" />;
  if (stats.isError) return <ErrorState error={stats.error} onRetry={() => stats.refetch()} what="the system totals" />;
  const s = stats.data;
  const figures: [string, React.ReactNode][] = [
    ["Users", <span className="tabular-nums">{s.users.toLocaleString("en-IN")}</span>],
    ["Transactions", <span className="tabular-nums">{s.transactions.toLocaleString("en-IN")}</span>],
    ["Open alerts", <span className="tabular-nums">{s.open_alerts.toLocaleString("en-IN")}</span>],
    ["In user wallets", <Money paise={s.total_user_balance_paise} />],
    ["Demo money issued", <Money paise={-s.system_wallet_balance_paise} />],
  ];
  return (
    <section aria-labelledby="totals-title" className="border-b border-rule pb-8">
      <h2 id="totals-title" className="text-xl">
        System totals
      </h2>
      <div className="mt-4">
        {s.books_balanced ? (
          <Banner tone="success">The books balance: every wallet matches its ledger, and all ledger lines add up to ₹0.00.</Banner>
        ) : (
          <Banner>
            The books don't balance. {s.wallets_out_of_sync} wallet{s.wallets_out_of_sync === 1 ? "" : "s"} differ from the ledger, and the ledger adds up to{" "}
            <Money paise={s.ledger_sum_paise} />. Stop payments and investigate before anything else.
          </Banner>
        )}
      </div>
      {/* Five across only from 1280px: at 768px a figure like ₹2,40,000.00 doesn't fit a fifth of the row. */}
      <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-3 xl:grid-cols-5">
        {figures.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-muted">{label}</dt>
            <dd className="display-figures mt-1 text-3xl">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function AlertRow({ alert }: { alert: FraudAlert }) {
  const review = useReviewAlert();
  const [problem, setProblem] = useState<string | null>(null);
  const t = alert.transaction;

  async function markReviewed() {
    setProblem(null);
    try {
      await review.mutateAsync(alert.id);
    } catch (err) {
      setProblem(
        err instanceof ApiError && err.code === "SELF_REVIEW"
          ? "This alert is on your own payment, so another admin has to review it."
          : err instanceof ApiError
            ? err.message
            : "We couldn't mark this reviewed. Try again.",
      );
    }
  }

  // Reason and amount share the top line; the details get the full width below, and on phones the
  // action goes underneath them instead of squeezing them into a narrow column.
  return (
    <li className="border-b border-rule py-4">
      <div className="flex items-baseline justify-between gap-4">
        <p className="font-medium">{REASONS[alert.reason]}</p>
        <Money paise={t.amount_paise} className="text-lg font-medium" />
      </div>
      <div className="mt-1 flex flex-col gap-3 md:flex-row md:items-end md:justify-between md:gap-6">
        <div className="min-w-0">
          <p className="break-words">
            {t.sender.name} <span className="text-muted">({t.sender.email})</span> paid {t.receiver.name}{" "}
            <span className="text-muted">({t.receiver.email})</span>
          </p>
          <p className="mt-1 text-sm text-muted">
            {formatDateTime(t.created_at)}
            {t.note ? `, note: “${t.note}”` : ""}
          </p>
        </div>
        <div className="shrink-0">
          {alert.status === "open" ? (
            <Button variant="secondary" loading={review.isPending} loadingLabel="Saving…" onClick={markReviewed}>
              Mark reviewed
            </Button>
          ) : (
            <p className="text-sm text-muted md:text-right">
              Reviewed by {alert.reviewed_by?.name ?? "an admin"}
              <br />
              {alert.reviewed_at && formatDateTime(alert.reviewed_at)}
            </p>
          )}
        </div>
      </div>
      {problem && (
        <p className="mt-2 text-sm text-debit" role="alert">
          {problem}
        </p>
      )}
    </li>
  );
}

function Alerts() {
  const [tab, setTab] = useState<Tab>("open");
  const alerts = useAlerts(tab);
  const items = alerts.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section aria-labelledby="alerts-title" className="pt-8">
      <h2 id="alerts-title" className="text-xl">
        Fraud alerts
      </h2>
      <p className="mt-1 max-w-prose text-muted">Flagged payments still went through. Look at each one and mark it reviewed; senders aren't told about flags.</p>
      <div className="mt-4 inline-flex rounded-md border border-field p-1" role="group" aria-label="Show alerts">
        {TABS.map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={tab === value}
            onClick={() => setTab(value)}
            className={`min-h-11 cursor-pointer rounded px-4 ${tab === value ? "bg-primary font-medium text-on-primary" : "text-ink hover:bg-tint"}`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="mt-2">
        {alerts.isPending ? (
          <div className="mt-4 space-y-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-20 w-full" />
            ))}
          </div>
        ) : alerts.isError ? (
          <div className="mt-4">
            <ErrorState error={alerts.error} onRetry={() => alerts.refetch()} what="the alerts" />
          </div>
        ) : items.length === 0 ? (
          tab === "open" ? (
            <EmptyState
              title="No open alerts"
              body="New flagged payments appear here for review. Reviewed ones stay in the Reviewed tab."
              action={
                <Button variant="secondary" onClick={() => setTab("reviewed")}>
                  Show reviewed alerts
                </Button>
              }
            />
          ) : (
            <EmptyState
              title={tab === "reviewed" ? "No reviewed alerts yet" : "No alerts yet"}
              body="Payments that look unusual are flagged automatically and listed here."
              action={
                tab === "reviewed" ? (
                  <Button variant="secondary" onClick={() => setTab("open")}>
                    Show open alerts
                  </Button>
                ) : undefined
              }
            />
          )
        ) : (
          <>
            <ul>
              {items.map((a) => (
                <AlertRow key={a.id} alert={a} />
              ))}
            </ul>
            {alerts.hasNextPage && (
              <div className="mt-6">
                <Button variant="secondary" loading={alerts.isFetchingNextPage} loadingLabel="Loading…" onClick={() => alerts.fetchNextPage()}>
                  Show older alerts
                </Button>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}

/** Pattern: Dashboard (admin). The server checks the admin role on every request; this page only hides links. */
export function AdminPage() {
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="Admin" />
      <Stats />
      <Alerts />
    </div>
  );
}
