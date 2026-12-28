import { formatDay, formatTime } from "../lib/format";
import type { Transaction } from "../lib/types";
import { Money } from "./Money";
import { Skeleton } from "./Feedback";

function details(t: Transaction): { title: string; sub: string | null } {
  if (t.type === "topup") return { title: "Demo money added", sub: t.note };
  const who = t.counterparty.name;
  return { title: t.direction === "out" ? `To ${who}` : `From ${who}`, sub: t.note };
}

/**
 * The signature of the design: history as passbook lines. Wide screens get four columns
 * (Date, Details, Amount, Balance); at 375px the date tucks under the details and the
 * balance under the amount, so nothing scrolls sideways. The time is always on screen,
 * never only in a hover tooltip that touch and keyboard users can't open.
 */
export function Passbook({ items, caption }: { items: Transaction[]; caption: string }) {
  return (
    <table className="w-full border-collapse text-left">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr className="border-b-2 border-ink text-sm text-muted">
          <th scope="col" className="hidden py-2 pr-4 font-medium md:table-cell">
            Date
          </th>
          <th scope="col" className="py-2 pr-4 font-medium">
            Details
          </th>
          <th scope="col" className="py-2 pr-0 text-right font-medium md:pr-4">
            Amount
          </th>
          <th scope="col" className="hidden py-2 text-right font-medium md:table-cell">
            Balance
          </th>
        </tr>
      </thead>
      <tbody>
        {items.map((t) => {
          const d = details(t);
          const signed = t.direction === "in" ? t.amount_paise : -t.amount_paise;
          return (
            <tr key={t.id} className="border-b border-rule align-baseline">
              <td className="hidden py-3 pr-4 whitespace-nowrap text-muted md:table-cell">
                <time dateTime={t.created_at}>
                  <span className="block">{formatDay(t.created_at)}</span>
                  <span className="block text-sm">{formatTime(t.created_at)}</span>
                </time>
              </td>
              <td className="py-3 pr-4">
                <span className="block">{d.title}</span>
                {d.sub && <span className="block text-sm text-muted break-words">{d.sub}</span>}
                <time dateTime={t.created_at} className="block text-sm text-muted md:hidden">
                  {formatDay(t.created_at)}, {formatTime(t.created_at)}
                </time>
              </td>
              <td className="py-3 pr-0 text-right md:pr-4">
                <Money paise={signed} variant="signed" />
                <span className="block text-sm whitespace-nowrap text-muted md:hidden">
                  Bal <Money paise={t.balance_after_paise} />
                </span>
              </td>
              <td className="hidden py-3 text-right md:table-cell">
                <Money paise={t.balance_after_paise} />
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Same footprint as real rows, so nothing jumps when data arrives. */
export function PassbookSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div aria-hidden="true">
      <div className="border-b-2 border-ink py-2">
        <Skeleton className="h-4 w-24" />
      </div>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center justify-between gap-4 border-b border-rule py-4">
          <div className="flex-1">
            <Skeleton className="h-4 w-2/5" />
            <Skeleton className="mt-2 h-3 w-1/4" />
          </div>
          <Skeleton className="h-4 w-24" />
        </div>
      ))}
    </div>
  );
}
