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
const labelClass = "mb-1 block text-sm font-medium";
const clearClass = "min-h-11 cursor-pointer text-base font-medium underline underline-offset-4";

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

/** The URL as it is right now (not as it was when a timer started), with some filters changed. */
function currentUrlWith(change: Partial<HistoryFilters>): URLSearchParams {
  const next = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(change)) {
    if (value) next.set(key, value);
    else next.delete(key);
  }
  return next;
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 20 20" className={`size-4 transition-transform motion-reduce:transition-none ${open ? "rotate-180" : ""}`} aria-hidden="true">
      <path d="M5 7.5l5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Pattern: List page. Filters live in the URL, so Back works and a filtered view can be bookmarked. */
export function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const filters = readFilters(params);
  const active = Object.values(filters).some(Boolean);
  const list = useTransactions(filters, 20);
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const ids = { q: useId(), type: useId(), dir: useId(), from: useId(), to: useId(), panel: useId() };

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
      // Read the URL when the timer fires: a filter picked during the pause must not be undone.
      const q = search.trim();
      if ((new URLSearchParams(window.location.search).get("q") ?? "") !== q) {
        setParams(currentUrlWith({ q: q || undefined }), { replace: true });
      }
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a change in the typed text starts the timer
  }, [search]);

  function update(change: Partial<HistoryFilters>) {
    setParams(currentUrlWith(change), { replace: true });
  }

  function clearAll() {
    setSearch("");
    setParams({}, { replace: true });
  }

  const dateProblem = filters.from && filters.to && filters.from > filters.to ? "The start date is after the end date." : null;
  const today = todayIST();
  const filteredEmpty = active && !dateProblem && !list.isPending && !list.isError && items.length === 0;
  // The empty state has its own "Clear all filters", so the bar doesn't repeat it then.
  const showClear = active && !filteredEmpty;

  // On phones, type/direction/dates fold away behind one button, so transactions start on the first screen.
  const [panelOpen, setPanelOpen] = useState(false);
  const panelShown = panelOpen || Boolean(dateProblem);
  const narrowing = [filters.type, filters.direction, filters.from, filters.to].filter(Boolean).length;

  const status = list.isPending
    ? "Loading transactions"
    : filteredEmpty
      ? "No transactions match these filters"
      : list.isError || items.length === 0
        ? ""
        : `${items.length} transaction${items.length === 1 ? "" : "s"} shown${list.hasNextPage ? ", older ones available" : ""}`;

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="History">
        <a href={`/api/transactions/export.csv${toQuery({ ...filters })}`} className={buttonClass("secondary")} download>
          Download CSV
        </a>
      </PageHeader>

      <form role="search" className="grid gap-x-4 gap-y-3 border-b border-rule pb-6 md:grid-cols-[2fr_1fr_1fr_1fr_1fr]" onSubmit={(e) => e.preventDefault()}>
        <div>
          <label htmlFor={ids.q} className={labelClass}>
            Search
          </label>
          <input id={ids.q} type="search" className={control} value={search} maxLength={100} placeholder="Name, email or note" onChange={(e) => setSearch(e.target.value)} />
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 md:hidden">
          <button type="button" className={buttonClass("secondary")} aria-expanded={panelShown} aria-controls={ids.panel} onClick={() => setPanelOpen(!panelOpen)}>
            {narrowing ? `Filters (${narrowing})` : "Filters"}
            <Chevron open={panelShown} />
          </button>
          {showClear && (
            <button type="button" className={clearClass} onClick={clearAll}>
              Clear all filters
            </button>
          )}
        </div>

        <div id={ids.panel} className={`${panelShown ? "grid" : "hidden"} grid-cols-2 gap-x-4 gap-y-3 md:col-span-4 md:grid md:grid-cols-4`}>
          <div className="col-span-2 md:col-span-1">
            <label htmlFor={ids.type} className={labelClass}>
              Type
            </label>
            <select id={ids.type} className={control} value={filters.type ?? ""} onChange={(e) => update({ type: (e.target.value || undefined) as HistoryFilters["type"] })}>
              <option value="">All</option>
              <option value="transfer">Payments</option>
              <option value="topup">Demo money added</option>
            </select>
          </div>
          <div className="col-span-2 md:col-span-1">
            <label htmlFor={ids.dir} className={labelClass}>
              Direction
            </label>
            <select id={ids.dir} className={control} value={filters.direction ?? ""} onChange={(e) => update({ direction: (e.target.value || undefined) as HistoryFilters["direction"] })}>
              <option value="">In and out</option>
              <option value="in">Money in</option>
              <option value="out">Money out</option>
            </select>
          </div>
          <div>
            <label htmlFor={ids.from} className={labelClass}>
              From
            </label>
            <input id={ids.from} type="date" className={control} min="2000-01-01" max={today} value={filters.from ?? ""} onChange={(e) => update({ from: e.target.value || undefined })} />
          </div>
          <div>
            <label htmlFor={ids.to} className={labelClass}>
              To
            </label>
            <input id={ids.to} type="date" className={control} min="2000-01-01" max={today} value={filters.to ?? ""} onChange={(e) => update({ to: e.target.value || undefined })} />
          </div>
        </div>

        {(dateProblem || showClear) && (
          <div className={`flex flex-wrap items-center gap-4 md:col-span-5 ${dateProblem ? "" : "max-md:hidden"}`}>
            {dateProblem && (
              <p className="text-sm text-debit" role="alert">
                {dateProblem} Change one of the dates.
              </p>
            )}
            {showClear && (
              <button type="button" className={`${clearClass} max-md:hidden`} onClick={clearAll}>
                Clear all filters
              </button>
            )}
          </div>
        )}
      </form>

      {/* A short spoken summary instead of a live region around the whole table, which would read every row aloud. */}
      <p role="status" className="sr-only">
        {status}
      </p>
      <div className="mt-2">
        {dateProblem ? null : list.isPending ? (
          <PassbookSkeleton rows={8} />
        ) : list.isError ? (
          <div className="mt-4">
            <ErrorState error={list.error} onRetry={() => list.refetch()} what="your history" />
          </div>
        ) : items.length === 0 ? (
          active ? (
            <EmptyState
              level={2}
              title="No transactions match these filters"
              body="Try a shorter search or a wider date range."
              action={
                <Button variant="secondary" onClick={clearAll}>
                  Clear all filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              level={2}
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
