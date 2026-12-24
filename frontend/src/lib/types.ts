// The API's shapes (backend/app/schemas). Money is always integer paise.

export type Role = "user" | "admin";

export interface User {
  id: number;
  name: string;
  email: string;
  role: Role;
}

export interface Wallet {
  balance_paise: number;
  currency: "INR";
  topup_daily_limit_paise: number;
  topped_up_today_paise: number;
  is_demo_money: true;
}

export interface Counterparty {
  name: string;
  email: string | null; // null = the system wallet ("PaisaFlow demo money")
}

export interface Transaction {
  id: string;
  type: "topup" | "transfer";
  direction: "in" | "out";
  amount_paise: number;
  counterparty: Counterparty;
  note: string | null;
  status: string;
  created_at: string;
  balance_after_paise: number;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface SummaryDay {
  date: string; // YYYY-MM-DD, India time
  money_in_paise: number;
  money_out_paise: number;
}

export interface Recipient {
  display_name: string;
  email: string;
}

export interface Person {
  name: string;
  email: string;
}

export type AlertReason = "velocity" | "large_amount" | "large_new_receiver";

export interface FraudAlert {
  id: number;
  reason: AlertReason;
  status: "open" | "reviewed";
  created_at: string;
  reviewed_at: string | null;
  reviewed_by: Person | null;
  transaction: {
    id: string;
    amount_paise: number;
    note: string | null;
    created_at: string;
    sender: Person;
    receiver: Person;
  };
}

export interface Stats {
  users: number;
  transactions: number;
  open_alerts: number;
  total_user_balance_paise: number;
  system_wallet_balance_paise: number;
  ledger_sum_paise: number;
  wallets_out_of_sync: number;
  books_balanced: boolean;
}

export interface HistoryFilters {
  q?: string;
  type?: "topup" | "transfer";
  direction?: "in" | "out";
  from?: string;
  to?: string;
}
