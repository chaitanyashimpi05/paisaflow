import { QueryClient, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api, toQuery } from "./api";
import type { FraudAlert, HistoryFilters, Page, Recipient, Stats, SummaryDay, Transaction, User, Wallet } from "./types";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: true,
      // Don't retry what retrying can't fix (401, 403, 404, validation). Do retry network blips.
      retry: (failures, error) => failures < 2 && (!(error instanceof ApiError) || error.status === 0 || error.status >= 500),
    },
  },
});

export const keys = {
  me: ["me"] as const,
  wallet: ["wallet"] as const,
  summary: (days: number) => ["summary", days] as const,
  transactions: (filters: HistoryFilters, limit: number) => ["transactions", filters, limit] as const,
  alerts: (status: string) => ["alerts", status] as const,
  stats: ["stats"] as const,
};

/** The logged-in user, or null when nobody is logged in. */
export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: async () => {
      try {
        return await api.get<User>("/auth/me");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    staleTime: 60_000,
  });
}

export function useWallet() {
  return useQuery({ queryKey: keys.wallet, queryFn: ({ signal }) => api.get<Wallet>("/wallet", signal) });
}

export function useSummary(days: number) {
  return useQuery({
    queryKey: keys.summary(days),
    queryFn: ({ signal }) => api.get<{ days: SummaryDay[] }>(`/wallet/summary${toQuery({ days })}`, signal).then((r) => r.days),
  });
}

export function useTransactions(filters: HistoryFilters, limit = 20) {
  return useInfiniteQuery({
    queryKey: keys.transactions(filters, limit),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api.get<Page<Transaction>>(`/transactions${toQuery({ ...filters, limit, cursor: pageParam })}`, signal),
    getNextPageParam: (last) => last.next_cursor,
  });
}

/** After money moves, everything that shows money is out of date. */
function useInvalidateMoney() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: keys.wallet }),
      qc.invalidateQueries({ queryKey: ["summary"] }),
      qc.invalidateQueries({ queryKey: ["transactions"] }),
    ]);
}

export function useTopup() {
  const invalidate = useInvalidateMoney();
  return useMutation({
    mutationFn: ({ amount_paise, key }: { amount_paise: number; key: string }) =>
      api.post<Transaction>("/wallet/topup", { amount_paise }, key),
    onSuccess: () => invalidate(),
  });
}

export function usePreview() {
  return useMutation({ mutationFn: (to_email: string) => api.post<Recipient>("/transfers/preview", { to_email }) });
}

export interface TransferInput {
  to_email: string;
  amount_paise: number;
  note: string | null;
  key: string;
}

export function useTransfer() {
  const invalidate = useInvalidateMoney();
  return useMutation({
    mutationFn: ({ key, note, ...rest }: TransferInput) =>
      api.post<Transaction>("/transfers", { ...rest, ...(note ? { note } : {}) }, key),
    onSuccess: () => invalidate(),
  });
}

export function useAlerts(status: "open" | "reviewed" | "all") {
  return useInfiniteQuery({
    queryKey: keys.alerts(status),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api.get<Page<FraudAlert>>(`/admin/fraud-alerts${toQuery({ status: status === "all" ? undefined : status, cursor: pageParam, limit: 20 })}`, signal),
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useStats() {
  return useQuery({ queryKey: keys.stats, queryFn: ({ signal }) => api.get<Stats>("/admin/stats", signal) });
}

export function useReviewAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.patch<FraudAlert>(`/admin/fraud-alerts/${id}`, { status: "reviewed" }),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["alerts"] }), qc.invalidateQueries({ queryKey: keys.stats })]),
  });
}
