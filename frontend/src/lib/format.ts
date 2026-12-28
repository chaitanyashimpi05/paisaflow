// Dates are shown in India time, whatever the device's time zone, so a "day" matches the daily limit.

const IST = "Asia/Kolkata";

const dayMonth = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "numeric", month: "short" });
const dayMonthYear = new Intl.DateTimeFormat("en-IN", { timeZone: IST, day: "numeric", month: "short", year: "numeric" });
const time = new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" });
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit" });

/** "24 Dec", or "24 Dec 2025" when it isn't this year. */
export function formatDay(iso: string): string {
  const d = new Date(iso);
  const sameYear = isoDay.format(d).slice(0, 4) === isoDay.format(new Date()).slice(0, 4);
  return (sameYear ? dayMonth : dayMonthYear).format(d);
}

/** "24 Dec 2026, 3:05 pm" */
export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  return `${dayMonthYear.format(d)}, ${time.format(d)}`;
}

/** "3:05 pm" */
export function formatTime(iso: string): string {
  return time.format(new Date(iso));
}

/** A YYYY-MM-DD summary day (already in India time) -> "24 Dec". */
export function formatSummaryDay(day: string): string {
  return dayMonth.format(new Date(`${day}T12:00:00+05:30`));
}

/** Today in India as YYYY-MM-DD, for date inputs. */
export function todayIST(): string {
  return isoDay.format(new Date());
}

/** "Asha Rao" -> "Asha", for friendly copy like "Good to see you, Asha". */
export function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name;
}

/** Whole minutes for "try again in ...", rounded up, at least 1. */
export function minutesFromSeconds(seconds: number): number {
  return Math.max(1, Math.ceil(seconds / 60));
}
