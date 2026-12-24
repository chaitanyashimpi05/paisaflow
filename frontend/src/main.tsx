import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource-variable/anek-latin/standard.css";
import "./index.css";

import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { router } from "./App";
import { setUnauthorizedHandler } from "./lib/api";
import { keys, queryClient } from "./lib/queries";

// The session ended (expired, logged out in another tab): forget the user; the route guard sends them to login.
setUnauthorizedHandler(() => {
  queryClient.clear();
  queryClient.setQueryData(keys.me, null);
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
