import { lazy, Suspense } from "react";
import { Link, Navigate, Outlet, createBrowserRouter, useLocation } from "react-router";

import { AppShell, PageHeader } from "./components/AppShell";
import { buttonClass } from "./components/Button";
import { ErrorState, Skeleton } from "./components/Feedback";
import { useMe } from "./lib/queries";
import { AddMoneyPage } from "./pages/AddMoneyPage";
import { LoginPage, SignupPage } from "./pages/AuthPages";
import { DashboardPage } from "./pages/DashboardPage";
import { HistoryPage } from "./pages/HistoryPage";
import { SendPage } from "./pages/SendPage";

// Only admins ever open this page, so regular users never download it.
const AdminPage = lazy(() => import("./pages/AdminPage").then((m) => ({ default: m.AdminPage })));

function BootSkeleton() {
  return (
    <div className="mx-auto max-w-4xl px-4 pt-20" aria-busy="true" aria-label="Loading">
      <Skeleton className="h-6 w-40" />
      <Skeleton className="mt-6 h-16 w-72 max-w-full" />
    </div>
  );
}

/** Logged-in pages. The server checks the session on every request; this only decides what to show. */
function RequireAuth() {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) return <BootSkeleton />;
  if (me.isError)
    return (
      <div className="mx-auto max-w-xl px-4 pt-20">
        <ErrorState error={me.error} onRetry={() => me.refetch()} what="PaisaFlow" />
      </div>
    );
  if (!me.data) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}

function GuestOnly() {
  const me = useMe();
  if (me.isPending) return <BootSkeleton />;
  if (me.data) return <Navigate to="/" replace />;
  return <Outlet />;
}

function RequireAdmin() {
  const { data: me } = useMe();
  if (me?.role !== "admin")
    return (
      <div className="mx-auto max-w-xl">
        <PageHeader title="Admin only" />
        <p className="text-muted">This page is for PaisaFlow admins. Your account doesn't have admin access.</p>
        <Link to="/" className={`${buttonClass("primary")} mt-6`}>
          Go to home
        </Link>
      </div>
    );
  return <Outlet />;
}

function NotFound() {
  return (
    <div className="mx-auto max-w-xl">
      <PageHeader title="Page not found" />
      <p className="text-muted">There's no page at this address. It may have moved, or the link may have a typo.</p>
      <Link to="/" className={`${buttonClass("primary")} mt-6`}>
        Go to home
      </Link>
    </div>
  );
}

export const router = createBrowserRouter([
  {
    element: <GuestOnly />,
    children: [
      { path: "/login", element: <LoginPage /> },
      { path: "/signup", element: <SignupPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppShell />,
        children: [
          { path: "/", element: <DashboardPage /> },
          { path: "/add-money", element: <AddMoneyPage /> },
          { path: "/send", element: <SendPage /> },
          { path: "/history", element: <HistoryPage /> },
          { element: <RequireAdmin />, children: [{ path: "/admin", element: <Suspense fallback={<Skeleton className="h-64 w-full" />}><AdminPage /></Suspense> }] },
          { path: "*", element: <NotFound /> },
        ],
      },
    ],
  },
]);
