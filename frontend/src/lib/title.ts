import { useEffect } from "react";

/**
 * Each page gets its own browser-tab title, e.g. "History – PaisaFlow". Screen readers announce it
 * when the page changes, and it is what people see in their tabs and history (WCAG 2.4.2 Page Titled).
 * Never put money in it: titles show up in shared screens and browser history.
 */
export function usePageTitle(title: string): void {
  useEffect(() => {
    document.title = title ? `${title} – PaisaFlow` : "PaisaFlow";
  }, [title]);
}
