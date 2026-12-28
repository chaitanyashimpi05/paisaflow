import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { Button } from "../components/Button";
import { Banner, DemoBadge } from "../components/Feedback";
import { TextField, checkAll, useField } from "../components/Field";
import { ThemeToggle } from "../components/ThemeToggle";
import { ApiError, api } from "../lib/api";
import { minutesFromSeconds } from "../lib/format";
import { queryClient } from "../lib/queries";
import { usePageTitle } from "../lib/title";
import type { User } from "../lib/types";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const validateEmail = (v: string) =>
  v.trim() === "" ? "Enter your email address." : EMAIL_RE.test(v.trim()) ? null : "Enter an email address like name@example.com.";

/** Pattern: Form page. One narrow column, the form is the whole job of the page. */
function AuthLayout({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  usePageTitle(title);
  return (
    <div className="min-h-dvh">
      <header className="mx-auto flex max-w-[80rem] items-center gap-3 px-4 py-3 md:px-8">
        <span className="display-title text-2xl">PaisaFlow</span>
        <DemoBadge />
        <span className="ml-auto">
          <ThemeToggle />
        </span>
      </header>
      <main id="main" className="mx-auto w-full max-w-md px-4 pt-10 pb-16">
        <h1 className="display-title text-4xl">{title}</h1>
        <p className="mt-2 text-muted">{intro}</p>
        <div className="mt-8">{children}</div>
      </main>
    </div>
  );
}

function rateLimitMessage(err: ApiError): string {
  const seconds = (err.details as { retry_after_seconds?: number } | null)?.retry_after_seconds ?? 60;
  const minutes = minutesFromSeconds(seconds);
  return `Too many attempts for now. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
}

function useAfterAuth() {
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  return (user: User) => {
    queryClient.clear(); // nothing from a previous account may survive into this one
    queryClient.setQueryData(["me"], user);
    navigate(from, { replace: true });
  };
}

export function LoginPage() {
  const email = useField(validateEmail);
  const password = useField((v) => (v === "" ? "Enter your password." : null));
  const [problem, setProblem] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const done = useAfterAuth();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setProblem(null);
    if (!checkAll([email, password])) return;
    setPending(true);
    try {
      done(await api.post<User>("/auth/login", { email: email.value.trim(), password: password.value }));
    } catch (err) {
      if (err instanceof ApiError && err.code === "INVALID_CREDENTIALS") {
        setProblem("That email and password don't match an account. Check both and try again.");
      } else if (err instanceof ApiError && err.code === "RATE_LIMITED") {
        setProblem(rateLimitMessage(err));
      } else {
        setProblem(err instanceof ApiError ? err.message : "We couldn't log you in. Try again in a moment.");
      }
      password.setValue("");
    } finally {
      setPending(false);
    }
  }

  return (
    <AuthLayout title="Log in" intro="Your demo wallet. Demo money only, and never any bank details.">
      <form noValidate onSubmit={submit} className="space-y-5">
        {problem && <Banner>{problem}</Banner>}
        <TextField label="Email" field={email} type="email" autoComplete="email" inputMode="email" spellCheck={false} />
        <TextField label="Password" field={password} type="password" autoComplete="current-password" />
        <Button type="submit" loading={pending} loadingLabel="Logging in…" className="w-full">
          Log in
        </Button>
      </form>
      <p className="mt-6 text-muted">
        New here?{" "}
        <Link to="/signup" className="font-medium text-ink underline underline-offset-4">
          Create an account
        </Link>
      </p>
    </AuthLayout>
  );
}

export function SignupPage() {
  const name = useField((v) => (v.trim() === "" ? "Enter your name." : v.trim().length > 100 ? "Use 100 characters or fewer." : null));
  const email = useField(validateEmail);
  const password = useField((v) =>
    v.length < 8 ? "Use at least 8 characters." : v.length > 128 ? "Use 128 characters or fewer." : null,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const done = useAfterAuth();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setProblem(null);
    if (!checkAll([name, email, password])) return;
    setPending(true);
    try {
      done(await api.post<User>("/auth/signup", { name: name.value.trim(), email: email.value.trim(), password: password.value }));
    } catch (err) {
      if (err instanceof ApiError && err.code === "EMAIL_TAKEN") {
        email.setError("An account already uses this email. Log in instead, or use another email.");
        email.focus();
      } else if (err instanceof ApiError && err.code === "RATE_LIMITED") {
        setProblem(rateLimitMessage(err));
      } else {
        setProblem(err instanceof ApiError ? err.message : "We couldn't create your account. Try again in a moment.");
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <AuthLayout title="Create your account" intro="You'll get a wallet of demo money to add, send and track. None of it is real.">
      <form noValidate onSubmit={submit} className="space-y-5">
        {problem && <Banner>{problem}</Banner>}
        <TextField label="Full name" field={name} autoComplete="name" maxLength={100} hint="Shown to people who send you money." />
        <TextField label="Email" field={email} type="email" autoComplete="email" inputMode="email" spellCheck={false} />
        <TextField label="Password" field={password} type="password" autoComplete="new-password" hint="At least 8 characters." />
        <Button type="submit" loading={pending} loadingLabel="Creating account…" className="w-full">
          Create account
        </Button>
      </form>
      <p className="mt-6 text-muted">
        Already have an account?{" "}
        <Link to="/login" className="font-medium text-ink underline underline-offset-4">
          Log in
        </Link>
      </p>
    </AuthLayout>
  );
}
