import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { api } from "../lib/api";
import { queryClient, useMe } from "../lib/queries";
import { DemoBadge } from "./Feedback";
import { ThemeToggle } from "./ThemeToggle";

const links = [
  { to: "/", label: "Home", end: true },
  { to: "/add-money", label: "Add money" },
  { to: "/send", label: "Send" },
  { to: "/history", label: "History" },
];

function navClass({ isActive }: { isActive: boolean }): string {
  return (
    "inline-flex min-h-11 items-center rounded-md px-3 text-base " +
    (isActive ? "font-medium text-ink underline decoration-2 underline-offset-8" : "text-muted hover:text-ink")
  );
}

export function AppShell() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const location = useLocation();
  // The menu belongs to the page it was opened on, so going to another page closes it without an effect.
  const [menuOpenOn, setMenuOpenOn] = useState<string | null>(null);
  const menuOpen = menuOpenOn === location.pathname;
  const setMenuOpen = (open: boolean) => setMenuOpenOn(open ? location.pathname : null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const all = me?.role === "admin" ? [...links, { to: "/admin", label: "Admin" }] : links;

  // After navigating inside the app, move focus to the new page so keyboard and screen-reader users
  // start at its top. Not on the first load: there the browser's normal order (Skip link, then nav) applies.
  const firstPath = useRef(location.pathname);
  useEffect(() => {
    if (location.pathname === firstPath.current) return;
    firstPath.current = "";
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [location.pathname]);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpenOn(null);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  async function logOut() {
    try {
      await api.post("/auth/logout");
    } finally {
      queryClient.clear();
      queryClient.setQueryData(["me"], null);
      navigate("/login", { replace: true });
    }
  }

  return (
    <div className="min-h-dvh">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-raised focus:px-4 focus:py-2">
        Skip to content
      </a>
      <header className="border-b border-rule">
        <div className="mx-auto flex max-w-[80rem] items-center gap-2 px-4 py-2 md:gap-4 md:px-8">
          <Link to="/" className="display-title mr-1 text-2xl text-ink">
            PaisaFlow
          </Link>
          <DemoBadge />
          <nav aria-label="Main" className="ml-4 hidden md:block">
            <ul className="flex gap-1">
              {all.map((l) => (
                <li key={l.to}>
                  <NavLink to={l.to} end={l.end} className={navClass}>
                    {l.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
          <div className="ml-auto flex items-center gap-1">
            <ThemeToggle />
            <span className="hidden text-sm text-muted xl:inline">{me?.email}</span>
            <button type="button" onClick={logOut} className="hidden min-h-11 cursor-pointer rounded-md px-3 text-base text-muted hover:bg-tint hover:text-ink md:inline-flex md:items-center">
              Log out
            </button>
            <button
              ref={menuButton}
              type="button"
              className="inline-flex size-11 cursor-pointer items-center justify-center rounded-md hover:bg-tint md:hidden"
              aria-expanded={menuOpen}
              aria-controls="mobile-menu"
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              onClick={() => setMenuOpen(!menuOpen)}
            >
              <svg viewBox="0 0 24 24" className="size-6" aria-hidden="true">
                {menuOpen ? (
                  <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                ) : (
                  <path d="M4 7h16M4 12h16M4 17h10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                )}
              </svg>
            </button>
          </div>
        </div>
        {menuOpen && (
          <nav id="mobile-menu" aria-label="Main" className="border-t border-rule px-4 pb-3 md:hidden">
            <ul>
              {all.map((l) => (
                <li key={l.to}>
                  <NavLink to={l.to} end={l.end} className={(s) => `${navClass(s)} w-full`}>
                    {l.label}
                  </NavLink>
                </li>
              ))}
              <li className="mt-2 border-t border-rule pt-2">
                <p className="px-3 text-sm text-muted">{me?.email}</p>
                <button type="button" onClick={logOut} className="inline-flex min-h-11 w-full cursor-pointer items-center rounded-md px-3 text-base text-ink hover:bg-tint">
                  Log out
                </button>
              </li>
            </ul>
          </nav>
        )}
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} className="mx-auto w-full max-w-[80rem] px-4 pt-8 pb-16 outline-none md:px-8">
        <Outlet />
      </main>
    </div>
  );
}

/** Page heading + optional right-aligned actions. The h1 is the only display-face title on a page. */
export function PageHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <h1 className="display-title text-4xl">{title}</h1>
      {children}
    </div>
  );
}
