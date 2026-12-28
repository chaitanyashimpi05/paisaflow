import { lazy, Suspense } from "react";
import { Link } from "react-router";

import { buttonClass } from "../components/Button";
import { EmptyState, ErrorState, Skeleton } from "../components/Feedback";
import { Money } from "../components/Money";
import { Passbook, PassbookSkeleton } from "../components/Passbook";
import { firstName } from "../lib/format";
import { useMe, useSummary, useTransactions, useWallet } from "../lib/queries";
import { usePageTitle } from "../lib/title";

// The chart library is large, so it loads only when the dashboard needs it.
const FlowChart = lazy(() => import("../components/FlowChart").then((m) => ({ default: m.FlowChart })));

/** Pattern: Dashboard. The balance leads; the chart and the latest passbook lines follow. */
export function DashboardPage() {
  usePageTitle("Home");
  const { data: me } = useMe();
  const wallet = useWallet();
  const summary = useSummary(30);
  const recent = useTransactions({}, 5);
  const items = recent.data?.pages[0]?.items ?? [];
  // With nothing to send, adding money is the only useful next step, so it leads.
  const nothingToSend = wallet.data?.balance_paise === 0;
  const quiet = summary.data?.every((d) => d.money_in_paise === 0 && d.money_out_paise === 0) ?? false;

  return (
    <div className="mx-auto max-w-4xl">
      <section aria-labelledby="balance-label" className="border-b border-rule pb-8">
        <p className="text-muted">{me ? `Good to see you, ${firstName(me.name)}.` : "\u00a0"}</p>
        <h1 id="balance-label" className="mt-6 text-base font-medium text-muted">
          Balance
        </h1>
        {wallet.isPending ? (
          <Skeleton className="mt-2 h-16 w-72 max-w-full" />
        ) : wallet.isError ? (
          <div className="mt-2">
            <ErrorState error={wallet.error} onRetry={() => wallet.refetch()} what="your balance" />
          </div>
        ) : (
          <>
            <p className="display-figures mt-1 text-6xl md:text-7xl">
              <Money paise={wallet.data.balance_paise} />
            </p>
            <p className="mt-2 text-sm text-muted">
              Added today: <Money paise={wallet.data.topped_up_today_paise} /> of your <Money paise={wallet.data.topup_daily_limit_paise} /> daily limit
            </p>
          </>
        )}
        <div className="mt-6 flex flex-wrap gap-3">
          {nothingToSend ? (
            <>
              <Link to="/add-money" className={buttonClass("primary")}>
                Add money
              </Link>
              <Link to="/send" className={buttonClass("secondary")}>
                Send money
              </Link>
            </>
          ) : (
            <>
              <Link to="/send" className={buttonClass("primary")}>
                Send money
              </Link>
              <Link to="/add-money" className={buttonClass("secondary")}>
                Add money
              </Link>
            </>
          )}
        </div>
      </section>

      <section aria-labelledby="flow-title" className="border-b border-rule py-8">
        <h2 id="flow-title" className="text-xl">
          Money in and out, last 30 days
        </h2>
        <div className="mt-4">
          {summary.isPending ? (
            <Skeleton className="h-56 w-full" />
          ) : summary.isError ? (
            <ErrorState error={summary.error} onRetry={() => summary.refetch()} what="the chart" />
          ) : quiet ? (
            // An all-zero chart is just an axis reading ₹0 ₹0 ₹0: say it in words instead.
            <p className="max-w-prose py-6 text-muted">No money came in or went out in the last 30 days. Once you add or send some, each day shows up here as a bar.</p>
          ) : (
            <Suspense fallback={<Skeleton className="h-56 w-full" />}>
              <FlowChart days={summary.data} />
            </Suspense>
          )}
        </div>
      </section>

      <section aria-labelledby="recent-title" className="pt-8">
        <div className="flex items-baseline justify-between gap-4">
          <h2 id="recent-title" className="text-xl">
            Recent activity
          </h2>
          {items.length > 0 && (
            <Link to="/history" className="inline-flex min-h-11 items-center font-medium underline underline-offset-4">
              View all history
            </Link>
          )}
        </div>
        <div className="mt-2">
          {recent.isPending ? (
            <PassbookSkeleton />
          ) : recent.isError ? (
            <ErrorState error={recent.error} onRetry={() => recent.refetch()} what="your recent activity" />
          ) : items.length === 0 ? (
            <EmptyState
              title="No transactions yet"
              body="Add some demo money to your wallet, then send a little to a friend. Every payment shows up here like a passbook line."
              action={
                // Secondary: the balance section above already leads with Add money as the main action.
                <Link to="/add-money" className={buttonClass("secondary")}>
                  Add money
                </Link>
              }
            />
          ) : (
            <Passbook items={items} caption="Your five most recent transactions" />
          )}
        </div>
      </section>
    </div>
  );
}
