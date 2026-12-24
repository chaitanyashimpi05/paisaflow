import { useEffect, useId, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { PageHeader } from "../components/AppShell";
import { Button, buttonClass } from "../components/Button";
import { EmptyState, ErrorState } from "../components/Feedback";
import { Passbook, PassbookSkeleton } from "../components/Passbook";
import { toQuery } from "../lib/api";
import { todayIST } from "../lib/format";
import { useTransactions } from "../lib/queries";
import type { HistoryFilters } from "../lib/types";

const control = "min-h-11 w-full rounded-md border border-field bg-raised px-3 text-base text-ink";

function readFilters(params: URLSearchParams): HistoryFilters {
  const type = params.get("type");
  const direction = params.get("direction");
  return {
    q: params.get("q") || undefined,
    type: type === "topup" || type === "transfer" ? type : undefined,
    direction: direction === "in" || direction === "out" ? direction : undefined,
    from: params.get("from") || undefined,
    to: params.get("to") || undefined,
  };
}

/** Pattern: List page. Filters live in the URL, so Back works and a filtered view can be bookmarked. */
export function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const filters = readFilters(params);
  const active = Object.values(filters).some(Boolean);
  const list = useTransactions(filters, 20);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const ids = { q: useId(), type: useId(), dir: useId(), from: useId(), to: useId() };

  // Search waits until typing pauses (300ms), instead of querying on every keystroke.
  const [search, setSearch] = useState(filters.q ?? "");
  // If the URL's search changes from outside (Back button, Clear all filters), show it in the box.
  // Done during render (React's "adjust state when a prop changes" pattern), not in an effect.
  const [seenQ, setSeenQ] = useState(filters.q);
  if (filters.q !== seenQ) {
    setSeenQ(filters.q);
    if ((filters.q ?? "") !== search.trim()) setSearch(filters.q ?? "");
  }
  useEffect(() => {
    const t = setTimeout(() => {
      if ((filters.q ?? "") !== search.trim()) update({ q: search.trim() || undefined });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only re-run when the typed text changes
  }, [search]);

  function update(change: Partial<HistoryFilters>) {
    const next = { ...filters, ...change };
    setParams(new URLSearchParams(Object.entries(next).filter(([, v]) => v) as [string, string][]), { replace: true });
  }

  const dateProblem = filters.from && filters.to && filters.from > filters.to ? "The start date is after the end date." : null;
  const today = todayIST();

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="History">
        <a href={`/api/transactions/export.csv${toQuery({ ...filters })}`} className={buttonClass("secondary")} download>
          Download CSV
        </a>
      </PageHeader>

      <form role="search" className="grid gap-4 border-b border-rule pb-6 md:grid-cols-[2fr_1fr_1fr_1fr_1fr]" onSubmit={(e) => e.preventDefault()}>
        <div>
          <label htmlFor={ids.q} className="mb-1 block text-sm font-medium">
            Search
          </label>
          <input id={ids.q} type="search" className={control} value={search} maxLength={100} placeholder="Name, email or note" onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div>
          <label htmlFor={ids.type} className="mb-1 block text-sm font-medium">
            Type
          </label>
          <select id={ids.type} className={control} value={filters.type ?? ""} onChange={(e) => update({ type: (e.target.value || undefined) as HistoryFilters["type"] })}>
            <option value="">All</option>
            <option value="transfer">Payments</option>
            <option value="topup">Demo money added</option>
          </select>
        </div>
        <div>
          <label htmlFor={ids.dir} className="mb-1 block text-sm font-medium">
            Direction
          </label>
          <select id={ids.dir} className={control} value={filters.direction ?? ""} onChange={(e) => update({ direction: (e.target.value || undefined) as HistoryFilters["direction"] })}>
            <option value="">In and out</option>
            <option value="in">Money in</option>
            <option value="out">Money out</option>
          </select>
        </div>
        <div>
          <label htmlFor={ids.from} className="mb-1 block text-sm font-medium">
            From
          </label>
          <input id={ids.from} type="date" className={control} min="2000-01-01" max={today} value={filters.from ?? ""} onChange={(e) => update({ from: e.target.value || undefined })} />
        </div>
        <div>
          <label htmlFor={ids.to} className="mb-1 block text-sm font-medium">
            To
          </label>
          <input id={ids.to} type="date" className={control} min="2000-01-01" max={today} value={filters.to ?? ""} onChange={(e) => update({ to: e.target.value || undefined })} />
        </div>
        {(active || dateProblem) && (
          <div className="flex flex-wrap items-center gap-4 md:col-span-5">
            {dateProblem && (
              <p className="text-sm text-debit" role="alert">
                {dateProblem} Change one of the dates.
              </p>
            )}
            {active && (
              <button type="button" className="min-h-11 cursor-pointer text-base font-medium underline underline-offset-4" onClick={() => setParams({}, { replace: true })}>
                Clear all filters
              </button>
            )}
          </div>
        )}
      </form>

      <div className="mt-2" aria-live="polite" aria-busy={list.isFetching && !list.isFetchingNextPage}>
        {dateProblem ? null : list.isPending ? (
          <PassbookSkeleton rows={8} />
        ) : list.isError ? (
          <div className="mt-4">
            <ErrorState error={list.error} onRetry={() => list.refetch()} what="your history" />
          </div>
        ) : items.length === 0 ? (
          active ? (
            <EmptyState
              title="No transactions match these filters"
              body="Try a shorter search or a wider date range."
              action={
                <Button variant="secondary" onClick={() => setParams({}, { replace: true })}>
                  Clear all filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              title="No transactions yet"
              body="Money you add or send shows up here as passbook lines, newest first."
              action={
                <Link to="/add-money" className={buttonClass("primary")}>
                  Add money
                </Link>
              }
            />
          )
        ) : (
          <>
            <Passbook items={items} caption={active ? "Transactions matching your filters" : "All your transactions, newest first"} />
            <div className="mt-6 flex items-center gap-4">
              {list.hasNextPage ? (
                <Button variant="secondary" loading={list.isFetchingNextPage} loadingLabel="Loading…" onClick={() => list.fetchNextPage()}>
                  Show older transactions
                </Button>
              ) : (
                <p className="text-sm text-muted">That's everything{active ? " matching these filters" : ""}.</p>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
