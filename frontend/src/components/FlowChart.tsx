import { useEffect, useState, useSyncExternalStore } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from "recharts";

import { formatSummaryDay } from "../lib/format";
import { axisTicks, compactRupees, formatPaise } from "../lib/money";
import type { SummaryDay } from "../lib/types";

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

type ChartDay = SummaryDay & { money_out_below: number };

function ChartTooltip({ active, payload, label }: TooltipContentProps) {
  if (!active || !payload?.length) return null;
  const day = payload[0]?.payload as ChartDay;
  return (
    <div className="rounded-md border border-rule bg-raised px-3 py-2 text-sm shadow-sm">
      <p className="font-medium">{formatSummaryDay(String(label))}</p>
      <p className="text-credit tabular-nums">In {formatPaise(day.money_in_paise)}</p>
      <p className="text-debit tabular-nums">Out {formatPaise(day.money_out_paise)}</p>
    </div>
  );
}

/** Axis labels follow the passbook: money out is shown with a minus sign. */
function axisRupees(value: number): string {
  return value < 0 ? `−${compactRupees(-value)}` : compactRupees(value);
}

/**
 * Money in and out per day: in rises above the line, out drops below it, so the two never depend on
 * colour alone (green and red look the same to red-green colour-blind people). The chart is visual
 * only; the caption says the same in words.
 */
export function FlowChart({ days }: { days: SummaryDay[] }) {
  const reducedMotion = usePrefersReducedMotion();
  const totalIn = days.reduce((s, d) => s + d.money_in_paise, 0);
  const totalOut = days.reduce((s, d) => s + d.money_out_paise, 0);
  const data: ChartDay[] = days.map((d) => ({ ...d, money_out_below: -d.money_out_paise }));
  const ticks = axisTicks(Math.max(0, ...days.map((d) => d.money_in_paise)), Math.max(0, ...days.map((d) => d.money_out_paise)));

  // A hover tooltip can cover other bars, so Escape hides it until the pointer moves again.
  const [tooltipHidden, setTooltipHidden] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setTooltipHidden(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <figure>
      <div className="h-56 w-full" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          {/* accessibilityLayer off: it makes the chart a Tab stop, but this chart is hidden from screen readers
              (the caption below says the same in words), and a hidden Tab stop is an unnamed dead end. */}
          <BarChart
            data={data}
            margin={{ top: 8, right: 0, bottom: 0, left: 0 }}
            barCategoryGap="20%"
            stackOffset="sign"
            accessibilityLayer={false}
            onMouseMove={() => setTooltipHidden(false)}
          >
            <CartesianGrid vertical={false} stroke="var(--pf-rule)" />
            <XAxis
              dataKey="date"
              tickFormatter={formatSummaryDay}
              tick={{ fill: "var(--pf-muted)", fontSize: 12 }}
              axisLine={false}
              tickLine={false}
              interval="preserveStartEnd"
              minTickGap={24}
            />
            <YAxis
              ticks={ticks}
              domain={[ticks[0] ?? 0, ticks.at(-1) ?? 0]}
              interval={0}
              tickFormatter={axisRupees}
              tick={{ fill: "var(--pf-muted)", fontSize: 12 }}
              axisLine={false}
              tickLine={false}
              width={60}
              allowDecimals={false}
            />
            <Tooltip content={ChartTooltip} cursor={{ fill: "var(--pf-tint)" }} active={tooltipHidden ? false : undefined} />
            <Bar dataKey="money_in_paise" stackId="flow" name="In" fill="var(--pf-credit)" radius={[2, 2, 0, 0]} isAnimationActive={!reducedMotion} />
            <Bar dataKey="money_out_below" stackId="flow" name="Out" fill="var(--pf-debit)" radius={[0, 0, 2, 2]} isAnimationActive={!reducedMotion} />
            <ReferenceLine y={0} stroke="var(--pf-field)" />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {/* The key shows direction by shape as well as colour: up for in, down for out, like the bars. */}
      <figcaption className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
        <span>
          <svg viewBox="0 0 10 10" className="mr-2 inline-block size-2.5 fill-credit align-baseline" aria-hidden="true">
            <path d="M5 1l4.5 8h-9z" />
          </svg>
          In <span className="text-ink tabular-nums">{formatPaise(totalIn)}</span>
        </span>
        <span>
          <svg viewBox="0 0 10 10" className="mr-2 inline-block size-2.5 fill-debit align-baseline" aria-hidden="true">
            <path d="M5 9L.5 1h9z" />
          </svg>
          Out <span className="text-ink tabular-nums">{formatPaise(totalOut)}</span>
        </span>
        <span className="sr-only">over the last {days.length} days.</span>
      </figcaption>
    </figure>
  );
}
