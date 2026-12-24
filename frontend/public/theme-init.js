// Runs before React: apply the saved theme (or the system one) so there's no flash of the wrong colours.
(function () {
  try {
    var saved = localStorage.getItem("pf-theme");
    var dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark", dark);
  } catch (e) {
    /* storage blocked: fall back to light */
  }
})();
