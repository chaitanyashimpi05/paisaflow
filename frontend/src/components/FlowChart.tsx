import { useSyncExternalStore } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from "recharts";

import { formatSummaryDay } from "../lib/format";
import { formatPaise, groupIndian } from "../lib/money";
import type { SummaryDay } from "../lib/types";

/** Axis labels: ₹1.2L, ₹45K, ₹1.5Cr (lakh/crore). Integer maths only, rounded to one decimal place. */
export function compactRupees(paise: number): string {
  const rupees = Math.round(paise / 100);
  const units: [number, string][] = [
    [1_00_00_000, "Cr"],
    [1_00_000, "L"],
    [1_000, "K"],
  ];
  for (const [size, suffix] of units) {
    if (rupees >= size) {
      const tenths = Math.round((rupees * 10) / size);
      return `₹${Math.floor(tenths / 10)}${tenths % 10 ? `.${tenths % 10}` : ""}${suffix}`;
    }
  }
  return `₹${groupIndian(String(rupees))}`;
}

function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      mq.addEventListener("change", cb);
      return () => mq.removeEventListener("change", cb);
    },
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
}

function ChartTooltip({ active, payload, label }: TooltipContentProps) {
  if (!active || !payload?.length) return null;
  const day = payload[0]?.payload as SummaryDay;
  return (
    <div className="rounded-md border border-rule bg-raised px-3 py-2 text-sm shadow-sm">
      <p className="font-medium">{formatSummaryDay(String(label))}</p>
      <p className="text-credit tabular-nums">In {formatPaise(day.money_in_paise)}</p>
      <p className="text-debit tabular-nums">Out {formatPaise(day.money_out_paise)}</p>
    </div>
  );
}

/** Money in (green) and out (red) per day. The chart is visual only; the caption says the same in words. */
export function FlowChart({ days }: { days: SummaryDay[] }) {
  const reducedMotion = usePrefersReducedMotion();
  const totalIn = days.reduce((s, d) => s + d.money_in_paise, 0);
  const totalOut = days.reduce((s, d) => s + d.money_out_paise, 0);

  return (
    <figure>
      <div className="h-56 w-full" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={days} margin={{ top: 8, right: 0, bottom: 0, left: 0 }} barGap={1} barCategoryGap="20%">
            <CartesianGrid vertical={false} stroke="var(--pf-rule)" />
            <XAxis
              dataKey="date"
              tickFormatter={formatSummaryDay}
              tick={{ fill: "var(--pf-muted)", fontSize: 12 }}
              axisLine={{ stroke: "var(--pf-rule)" }}
              tickLine={false}
              interval="preserveStartEnd"
              minTickGap={24}
            />
            <YAxis
              tickFormatter={compactRupees}
              tick={{ fill: "var(--pf-muted)", fontSize: 12 }}
              axisLine={false}
              tickLine={false}
              width={56}
              allowDecimals={false}
            />
            <Tooltip content={ChartTooltip} cursor={{ fill: "var(--pf-tint)" }} />
            <Bar dataKey="money_in_paise" name="In" fill="var(--pf-credit)" radius={[2, 2, 0, 0]} isAnimationActive={!reducedMotion} />
            <Bar dataKey="money_out_paise" name="Out" fill="var(--pf-debit)" radius={[2, 2, 0, 0]} isAnimationActive={!reducedMotion} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
        <span>
          <span className="mr-2 inline-block size-2.5 rounded-sm bg-credit" aria-hidden="true" />
          In <span className="text-ink tabular-nums">{formatPaise(totalIn)}</span>
        </span>
        <span>
          <span className="mr-2 inline-block size-2.5 rounded-sm bg-debit" aria-hidden="true" />
          Out <span className="text-ink tabular-nums">{formatPaise(totalOut)}</span>
        </span>
        <span className="sr-only">over the last {days.length} days.</span>
      </figcaption>
    </figure>
  );
}
