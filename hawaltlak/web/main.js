// Starts the page: language, theme, moving between Home and Chats, and drag and drop.
import { S, $, t, api, start, lockNow, settingsDialog, drawAll, secrets, addDialog, addFiles, helpDialog, mineDialog, onChat, errorText, toast } from "./shared.js";
import { setFilters } from "./home.js";
import { onTable, person } from "./chats.js";

const root = document.documentElement;
const keep = (k, v) => {
  try { localStorage.setItem(k, v); } catch {}
  if (S.desktop) api("PUT", "settings/look", `mode=${root.dataset.mode}&lang=${S.L}`).catch(() => {});
};
function paint() {
  root.lang = S.L; root.dir = S.L === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-t]").forEach(e => e.textContent = t(e.dataset.t));
  $("lang").textContent = t("lang");
  $("c-other").ariaLabel = t("from"); $("c-month").ariaLabel = t("period");
  const dark = root.dataset.mode === "dark", m = $("mode");
  m.title = t(dark ? "light" : "dark"); m.setAttribute("aria-label", m.title);
  m.innerHTML = `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${dark ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.400 1.400M17.600 17.600L19 19M19 5l-1.400 1.400M6.400 17.600L5 19"/>' : '<path d="M20 14.500A8.500 8.500 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500z"/>'}</svg>`;
}
function view() {
  const v = location.hash === "#chats" ? "chats" : "home";
  $("home").hidden = v !== "home"; $("chats").hidden = v !== "chats"; root.classList.toggle("chat", v === "chats");
  for (const k of ["home", "chats"]) k === v ? $("nav-" + k).setAttribute("aria-current", "page") : $("nav-" + k).removeAttribute("aria-current");
}
const go = v => { location.hash = v; view(); scrollTo(0, 0); };
addEventListener("hashchange", () => { view(); scrollTo(0, 0); });
onChat(k => { person(k); go("chats"); });
onTable(f => { setFilters(f); go("home"); });

$("lang").onclick = () => { S.L = S.L === "ar" ? "en" : "ar"; keep("hawaltlak-lang", S.L); paint(); drawAll(); };
$("mode").onclick = () => { root.dataset.mode = root.dataset.mode === "dark" ? "light" : "dark"; keep("hawaltlak-mode", root.dataset.mode); paint(); };
$("eyeAll").onclick = () => { S.show = !S.show; S.open.clear(); secrets(); };
$("add").onclick = addDialog;
$("help").onclick = helpDialog;
$("mine").onclick = mineDialog;
$("settings").onclick = settingsDialog;
$("lockBtn").onclick = lockNow;

// Drop pictures, PDFs or whole folders anywhere on the page.
let depth = 0;
const hasFiles = e => [...(e.dataTransfer?.types || [])].includes("Files");
addEventListener("dragenter", e => { if (hasFiles(e)) { depth++; $("drop").hidden = false; } });
addEventListener("dragleave", e => { if (hasFiles(e) && --depth <= 0) { depth = 0; $("drop").hidden = true; } });
addEventListener("dragover", e => hasFiles(e) && e.preventDefault());
async function walk(entry) {
  if (entry.isFile) return [await new Promise((ok, no) => entry.file(ok, no))];
  const r = entry.createReader(), out = [];
  for (;;) { const part = await new Promise((ok, no) => r.readEntries(ok, no)); if (!part.length) return out; for (const e of part) out.push(...await walk(e)); }
}
addEventListener("drop", async e => {
  if (!hasFiles(e)) return;
  e.preventDefault(); if (!$("lock").hidden) return; depth = 0; $("drop").hidden = true;
  const entries = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry?.()).filter(Boolean), plain = [...e.dataTransfer.files];
  try { addFiles(entries.length ? (await Promise.all(entries.map(walk))).flat() : plain); } catch { toast(t("e_other")); }
});

// Paste a copied screenshot.
addEventListener("paste", e => {
  const pics = [...(e.clipboardData?.files || [])];
  if (pics.length && $("lock").hidden) { e.preventDefault(); addFiles(pics); }
});

paint(); view(); drawAll();
start().catch(e => toast(errorText(e)));
