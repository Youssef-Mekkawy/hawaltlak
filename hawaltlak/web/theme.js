// Runs before the page is drawn, so it never flashes the wrong theme.
// The desktop window saves nothing itself, so the app gives it the choices after "#".
try {
  for (const [k, v] of new URLSearchParams(location.hash.slice(1))) if (k === "mode" || k === "lang") localStorage.setItem("hawaltlak-" + k, v);
  if (location.hash) history.replaceState(null, "", "/");
  if (localStorage.getItem("hawaltlak-mode") === "dark") document.documentElement.dataset.mode = "dark";
} catch {}
