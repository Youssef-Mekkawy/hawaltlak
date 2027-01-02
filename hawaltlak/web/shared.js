// State, server calls and the windows that both pages use.
import { WORDS } from "./words.js";

export const S = { L: "ar", all: [], data: [], P: {}, suggestions: [], filters: [], me: "", show: false, open: new Set() };
try { S.L = localStorage.getItem("hawaltlak-lang") === "en" ? "en" : "ar"; } catch {}

export const $ = id => document.getElementById(id);
export const t = k => WORDS[S.L][k] ?? k;
export const esc = s => String(s ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
export const num = v => v == null ? "؟" : v.toLocaleString("en-US", { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 });
export const sum = a => a.reduce((x, p) => x + (p.s === "ok" ? Math.round(p.a * 100) : 0), 0) / 100;
const loc = () => S.L === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
const when = (d, o) => new Date(d).toLocaleString(loc(), o);
export const day = d => d ? when(d, { day: "numeric", month: "short", year: "numeric" }) : t("nodate");
export const longDay = d => d ? when(d, { weekday: "long", day: "numeric", month: "long" }) : t("nodate");
export const hour = d => d ? when(d, { hour: "numeric", minute: "2-digit", hour12: true }) : "";
export const month = k => k ? when(k + "-01T00:00", { month: "long", year: "numeric" }) : t("nodate");
export const typeOk = (p, ty) => !ty || p.ty === ty || (ty === "bank" && (p.ty === "account" || p.ty === "iban"));
export const TYPES = ["phone", "address", "bank", "account", "iban", "wallet", "card"];

// ---------- private numbers ----------
export const hide = v => {
  if (!v) return t("who");
  if (v.includes("*")) return v.replace(/[*\s]+/g, " •••• ");
  const [a, b] = v.split("@");
  return b ? a.slice(0, Math.min(4, Math.ceil(a.length / 2))) + "••••@" + b : a.length < 9 ? "••••" + a.slice(-4) : a.slice(0, 4) + (a.length > 11 ? " •••• " : "•••") + a.slice(-4);
};
const full = v => !v ? t("who") : /^EG/.test(v) ? v.replace(/(.{4})(?=.)/g, "$1 ") : v;
export const isOpen = k => S.show || S.open.has(String(k));
export const sec = (k, v) => `<bdi data-k="${k}" data-full="${esc(v)}">${esc(isOpen(k) ? full(v) : hide(v))}</bdi>`;
const eyeSvg = on => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="shrink-0" aria-hidden="true"><path d="M2 12s3.500-7 10-7 10 7 10 7-3.500 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>${on ? "" : '<path d="M4 20L20 4"/>'}</svg>`;
export const eye = (k, c = "btn w-full mt-3") => `<button class="${c} inline-flex items-center justify-center gap-2" data-eye="${k}" aria-pressed="${isOpen(k)}">${eyeSvg(isOpen(k))}<span>${t(isOpen(k) ? "hidden" : "shown")}</span></button>`;
const src = id => `/api/pictures/${id}?show=${isOpen(id)}`;
export function secrets() {
  document.querySelectorAll("[data-full]").forEach(e => e.textContent = (isOpen(e.dataset.k) ? full : hide)(e.dataset.full));
  document.querySelectorAll("[data-eye]").forEach(b => { const on = isOpen(b.dataset.eye); b.setAttribute("aria-pressed", on); b.innerHTML = eyeSvg(on) + `<span>${t(on ? "hidden" : "shown")}</span>`; });
  document.querySelectorAll("img[data-pic]").forEach(i => { if (!i.src.endsWith(src(i.dataset.pic))) i.src = src(i.dataset.pic); });
  const all = $("eyeAll"); all.innerHTML = eyeSvg(S.show); all.setAttribute("aria-pressed", S.show); all.title = t(S.show ? "hiddenall" : "shownall"); all.setAttribute("aria-label", all.title);
}

// ---------- server ----------
const raws = b => b instanceof FormData || b instanceof Blob;
export async function api(method, path, body, raw) {
  let r;
  try {
    r = await fetch("/api/" + path, { method, headers: { "X-Hawaltlak": "1", ...(body && !raws(body) ? { "Content-Type": "application/json" } : {}) }, body: raws(body) ? body : body && JSON.stringify(body) });
  } catch { throw Object.assign(new Error("offline"), { code: "offline" }); }
  if (!r.ok) { const e = await r.json().catch(() => ({})); if (e.error === "locked") showLock(); throw Object.assign(new Error(e.error), { code: e.error || "other", info: e }); }
  return raw ? r : r.json();
}
export const errorText = e => { const k = "e_" + (e.code || "other"); if (!e.code) console.error(e); const v = k in WORDS.en ? t(k) : t("e_other"); return typeof v === "function" ? v(e.info || {}) : v; };

export async function load() {
  const d = await api("GET", "state"); S.damaged = d.damaged;
  S.P = Object.fromEntries(Object.entries(d.people).map(([k, p]) => [k, { n: p.name, a: p.accounts, own: p.own_name }]));
  S.all = d.payments.map(p => ({
    id: p.id, f: String(p.sender ?? 0), fa: p.sender_account, to: String(p.receiver ?? 0), ta: p.receiver_account, ty: p.receiver_type, a: p.amount, d: p.date || "", r: p.reference || "",
    dir: p.direction,
    s: Object.keys(p.problems).length ? "check" : p.status === "successful" ? "ok" : "fail", status: p.status, note: p.note, problems: p.problems, options: p.options, deleted: p.deleted,
    text: [p.reference, p.sender_account, p.receiver_account, p.amount, p.amount?.toFixed(2), p.sender_name, p.receiver_name, d.people[p.sender]?.name, d.people[p.receiver]?.name].join(" ").toLowerCase(),
  }));
  S.data = S.all.filter(p => !p.deleted);
  S.suggestions = d.suggestions.map(g => g.map(String));
  S.filters = d.settings.filters || [];
  S.me = d.me ? String(d.me) : "";
  drawAll();
}
let drawers = [];
export const onDraw = f => drawers.push(f);
export const drawAll = () => { drawers.forEach(f => f()); secrets(); };

// A person's name, safe for HTML. The marks keep "SARA M****" correct inside Arabic text.
export const rawName = k => { const p = S.P[k]; return "\u2068" + (p ? p.n || hide(p.a[0]) : t("who")) + "\u2069" + (p && k === S.me ? ` (${t("me")})` : ""); };
export const nm = k => esc(rawName(k));
export const matches = (p, q) => !q || p.text.includes(q);
const western = v => v.replace(/[٠-٩۰-۹]/g, d => d.charCodeAt(0) & 15).replace(/٬/g, "").replace(/٫/g, ".");
export const query = v => western(v).trim().toLowerCase().replace(/(\d),(?=\d)/g, "$1");
export const fill = (el, first, items) => { const v = el.value; el.innerHTML = `<option value="">${first}</option>` + items.map(([a, b]) => `<option value="${a}">${b}</option>`).join(""); el.value = items.some(i => i[0] === v) ? v : ""; };

// + received in green, − paid. Transfers that are not mine have no sign.
export const signed = p => p.s === "check" || !["in", "out"].includes(p.dir) ? num(p.a) : `<span class="${p.dir === "in" ? "text-ok" : ""}"><bdi dir="ltr">${p.dir === "in" ? "+" : "−"}${num(p.a)}</bdi></span>`;
export const flows = rows => ({ in: sum(rows.filter(p => p.dir === "in")), out: sum(rows.filter(p => p.dir === "out")) });

// ---------- windows ----------
let undo, timer;
export function toast(m, u) {
  undo = u; $("toast").innerHTML = `<span>${m}</span>${u ? `<button class="min-h-[44px] px-3 font-semibold underline" data-undo>${t("undo")}</button>` : ""}`;
  $("toast").hidden = false; clearTimeout(timer); timer = setTimeout(() => $("toast").hidden = true, 7000);
}
let clicks = null, closed = null;
export function open(html, handler, onClose) { $("dlg").innerHTML = html; clicks = handler; closed = onClose; if (!$("dlg").open) $("dlg").showModal(); $("dlg").scrollTop = 0; }
export const shut = () => $("dlg").open && $("dlg").close();
export const head = h => `<div class="mb-4 flex items-center gap-3"><h2 class="m-0 flex-1 font-head text-xl font-medium">${h}</h2><button class="btn" data-close>${t("close")}</button></div>`;
$("dlg").addEventListener("click", e => { if (e.target === $("dlg") || e.target.closest("[data-close]")) return shut(); clicks?.(k => e.target.closest(`[data-${k}]`), e); });
$("dlg").addEventListener("close", () => { const f = closed; clicks = closed = null; f?.(); });
document.addEventListener("click", e => {
  if (e.target.closest("[data-undo]")) { undo?.(); $("toast").hidden = true; }
  const b = e.target.closest("[data-eye]");
  if (b) { const k = b.dataset.eye; if (S.show) { S.show = false; S.open.clear(); } else S.open.has(k) ? S.open.delete(k) : S.open.add(k); secrets(); }
});
export const busy = async (b, f) => { if (b.disabled) return; b.disabled = true; try { await f(); } catch (e) { toast(errorText(e)); } finally { b.disabled = false; } };

// ---------- one payment ----------
const badges = { ok: "bg-okbg text-ok", check: "bg-hotbg text-hot", fail: "bg-badbg text-bad" };
export const badge = p => `<span class="inline-block rounded-md px-2 text-sm ${badges[p.s]}">${p.s === "ok" ? "✓ " : p.s === "fail" ? "✕ " : ""}${t(p.s)}</span>`;
const line = (k, v) => `<div class="flex justify-between gap-3 border-t border-line py-2 text-sm"><span class="text-mute">${k}</span><span class="text-end font-medium break-words">${v}</span></div>`;
export const card = p => `<div class="rounded-xl border border-line bg-card p-4">
  <button class="mx-auto mb-3 block max-h-[230px] overflow-hidden rounded-lg border border-line" data-big="${p.id}" title="${t("big")}"><img data-pic="${p.id}" src="${src(p.id)}" alt="${t("big")}" class="mx-auto w-[210px]"></button>
  <div class="text-center"><p class="mx-auto my-1 w-fit px-3 font-head text-3xl font-semibold">${signed(p)} <span class="text-lg">${t("egp")}</span></p>${badge(p)}${p.dir ? ` <span class="inline-block rounded-md bg-pick px-2 text-sm text-brand">${t(p.dir)}</span>` : ""}</div>
  <div class="mt-3">${line(t("from"), `${nm(p.f)}<br><span class="font-normal text-mute">${sec(p.id, p.fa)}</span>`)}${line(t("to"), `${nm(p.to)}<br><span class="font-normal text-mute">${t(p.ty)} ${sec(p.id, p.ta)}</span>`)}${line(t("date"), `${day(p.d)} ${hour(p.d)}`)}${line(t("ref"), p.r ? `<bdi>${esc(p.r)}</bdi>` : t("noref"))}${p.note ? line(t("note"), esc(p.note)) : ""}</div>${eye(p.id)}</div>
  ${p.deleted ? `<button class="pri mt-3 w-full" data-restore="${p.id}">${t("restore")}</button>` : `
  ${p.s === "check" ? `<button class="mt-3 min-h-[48px] w-full rounded-lg bg-hot px-4 font-semibold text-hotbg" data-check="${p.id}">${t("start")}</button>` : ""}
  ${S.P[p.to] ? `<button class="pri mt-3 h-auto min-h-[44px] w-full py-2" data-chat="${p.to}">${t("allof")} ${nm(p.to)}</button>` : ""}
  <div class="mt-2 grid grid-cols-3 gap-2"><button class="btn !px-1" data-edit="${p.id}">${t("edit")}</button><button class="btn !px-1 text-sm" data-copy="${esc(p.r)}" ${p.r ? "" : "disabled"}>${t("copy")}</button><button class="btn !px-1 text-bad" data-del="${p.id}">${t("del")}</button></div>`}`;

let goChat = () => {};
export const onChat = f => goChat = f;
export async function cardClick(hit) {
  const b = k => hit(k);
  if (b("big")) return window.open(src(b("big").dataset.big), "_blank", "noopener");
  if (b("check")) return review([+b("check").dataset.check]);
  if (b("chat")) { shut(); return goChat(b("chat").dataset.chat); }
  if (b("edit")) return review([+b("edit").dataset.edit], true);
  if (b("copy")) { const e = b("copy"); try { await navigator.clipboard.writeText(e.dataset.copy); toast(t("copied")); } catch { toast(esc(e.dataset.copy)); } return; }
  if (b("del")) return remove(+b("del").dataset.del);
  if (b("restore")) return busy(b("restore"), async () => { await api("POST", `payments/${b("restore").dataset.restore}/restore`); shut(); await load(); toast(t("restored")); });
}
async function remove(id) {
  try { await api("DELETE", "payments/" + id); shut(); await load(); toast(t("deleted"), async () => { await api("POST", `payments/${id}/restore`); load(); }); } catch (e) { toast(errorText(e)); }
}
export const details = (id, message = "") => { const p = S.all.find(x => x.id === id); if (p) open(head(t("details")) + (message && `<p class="mb-3 mt-0 rounded-xl bg-pick p-3 text-center text-lg font-semibold">${message}</p>`) + card(p), cardClick); };

// ---------- confirm or edit, one picture at a time ----------
const FIELDS = ["amount", "date", "reference", "sender_account", "receiver_account", "receiver_type", "status"];
export function review(ids = S.data.filter(p => p.s === "check").map(p => p.id), all = false) {
  let i = 0;
  const step = () => {
    const p = S.all.find(x => x.id === ids[i]);
    if (!p) { if (all || ids.length === 1) return shut(); const left = S.data.some(x => x.s === "check"); return open(`<div class="py-6 text-center"><p class="mb-6 font-head text-2xl font-medium">${t(left ? "later" : "alldone")}</p><button class="big w-full" data-close>${t("fine")}</button></div>`); }
    const now = { amount: p.a ?? "", date: p.d, reference: p.r, sender_account: p.fa || "", receiver_account: p.ta || "", receiver_type: p.ty === "wallet" ? "wallet" : "phone", status: p.status === "unknown" ? "" : p.status };
    const asked = all || p.problems.quality ? FIELDS : FIELDS.filter(k => k in p.problems);
    const pick = (k, items) => `<div class="mt-1 grid grid-cols-2 gap-2">${items.map(([v, l]) => `<label class="flex min-h-[48px] cursor-pointer items-center justify-center gap-2 rounded-xl border border-line px-2 has-[:checked]:border-brand has-[:checked]:bg-pick"><input type="radio" name="${k}" value="${v}" ${now[k] === v ? "checked" : ""}>${l}</label>`).join("")}</div>`;
    const input = k => k === "status" ? pick(k, [["successful", t("ok")], ["failed", t("fail")]]) : k === "receiver_type" ? pick(k, [["phone", t("phone")], ["wallet", t("wallet")]])
      : `<input id="f-${k}" name="${k}" class="fld mt-1" ${k === "amount" ? 'type="number" step="0.01" min="0" inputmode="decimal"' : k === "date" ? 'type="datetime-local"' : `type="text" dir="ltr" autocomplete="off"${k === "reference" ? ` inputmode="numeric" placeholder="${t("optional")}"` : ""}`} value="${esc(now[k])}">`;
    const field = k => {
      const bad = k in p.problems, seen = (p.options[k] || []).filter(v => String(v) !== "");
      const label = `<span class="font-semibold">${t(k)}</span>${bad ? ` <span class="text-sm text-hot">${t(now[k] || seen.length ? "unclear" : "missing")}</span>` : ""}`;
      return `<div class="mb-3 ${bad ? "rounded-xl bg-hotbg p-3" : ""}">${k === "status" || k === "receiver_type" ? `<div>${label}</div>` : `<label for="f-${k}">${label}</label>`}${bad && seen.length > 1 || bad && seen.length && !now[k] ? `<div class="mt-1 flex flex-wrap gap-2">${seen.map(v => `<button type="button" class="big" data-use="${k}" data-value="${esc(k === "date" ? String(v).replace(" ", "T") : v)}">${k === "amount" ? num(v) : `<bdi>${esc(v)}</bdi>`}</button>`).join("")}</div>` : ""}${input(k)}</div>`;
    };
    const others = FIELDS.filter(k => !asked.includes(k));
    open(head(all ? t("edit") : ids.length > 1 ? t("step")(i + 1, ids.length) : t("check"))
      + (ids.length > 1 ? `<div class="mb-4 h-2 rounded-full bg-soft"><div class="h-2 rounded-full bg-brand" style="width:${(i + 1) / ids.length * 100}%"></div></div>` : "")
      + `<div class="mb-4 max-h-[44vh] overflow-y-auto rounded-xl border border-line bg-soft"><img src="/api/pictures/${p.id}?show=true" alt="" class="mx-auto w-full max-w-[380px]"></div>
      <form id="fix" novalidate><p class="mb-3 mt-0 text-lg font-semibold">${p.problems.quality ? t("small") : t("look")}</p>${asked.map(field).join("")}
      ${others.length ? `<details class="mb-3"><summary class="min-h-[44px] cursor-pointer py-2 text-brand">${t("rest")}</summary>${others.map(field).join("")}</details>` : ""}
      <div id="fixe" class="mb-2 text-bad" role="alert"></div><button class="big w-full">${t("okb")}</button></form>
      ${all ? "" : `<div class="mt-2 grid grid-cols-2 gap-2"><button class="alt" data-skip>${t("skip")}</button><button class="alt text-bad" data-drop>${t("del")}</button></div>`}`,
    async (hit) => {
      if (hit("use")) { const b = hit("use"); $("f-" + b.dataset.use).value = b.dataset.value; }
      if (hit("skip")) { i++; step(); }
      if (hit("drop")) { await api("DELETE", "payments/" + p.id).catch(e => toast(errorText(e))); await load(); i++; step(); toast(t("deleted"), async () => { await api("POST", `payments/${p.id}/restore`); load(); }); }
    });
    $("fix").onsubmit = async e => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(e.target));
      const send = { ...d, amount: d.amount === "" ? null : +d.amount, reference: d.reference || null, status: d.status || "unknown" };
      try { await api("PATCH", "payments/" + p.id, send); await load(); toast(t("saveddone")); i++; step(); }
      catch (x) { $("fixe").innerHTML = errorText(x) + (x.code === "same_reference" ? ` <button type="button" class="font-semibold underline" data-drop>${t("repeatdel")}</button>` : ""); }
    };
  };
  if (ids.length) step();
}

// ---------- adding pictures ----------
const isFile = f => /\.(jpe?g|png|webp|bmp|pdf)$/i.test(f.name);
let adding = false;
export function addDialog() {
  if (adding) return progress();
  const choice = (id, k, icon) => `<label for="${id}" class="mb-3 flex min-h-[76px] cursor-pointer items-center gap-4 rounded-xl border border-line px-4 py-3 hover:border-brand hover:bg-soft has-[:focus-visible]:border-brand">
    <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" class="shrink-0 text-brand" aria-hidden="true"><path d="${icon}"/></svg>
    <span><span class="block text-lg font-semibold">${t(k[0])}</span><span class="block text-mute">${t(k[1])}</span></span>
    <input id="${id}" type="file" class="sr-only" ${id === "pickD" ? "webkitdirectory" : id === "pickP" ? 'multiple accept=".pdf"' : 'multiple accept=".jpg,.jpeg,.png,.webp,.bmp"'}></label>`;
  open(head(t("addt")) + `<p class="mb-4 mt-0 text-lg">${t("addp")}</p>`
    + choice("pickF", ["one", "onep"], "M4 4h16v16H4zM4 16l5-5 4 4 3-3 4 4M15 8.500h.01")
    + choice("pickD", ["folder", "folderp"], "M3 6h6l2 2h10v11H3z")
    + choice("pickP", ["pdff", "pdfp"], "M6 2h8l5 5v15H6zM14 2v5h5M9 13h7M9 17h7")
    + `<p class="mb-0 rounded-xl border-2 border-dashed border-line px-4 py-3 text-center text-mute">${t("dragp")}</p>`);
  for (const [id, what] of [["pickF", "pictures"], ["pickD", "folder"], ["pickP", "pdf"]]) {
    $(id).onchange = e => addFiles([...e.target.files]);
    if (S.desktop) $(id).onclick = e => { e.preventDefault(); addPicked(what); };
  }
}
const job = { done: 0, total: 0 };
function progress() {
  open(head(t("addt")) + `<div class="py-6 text-center"><p class="text-xl">${t("reading")}</p><p id="jn" class="font-head text-3xl font-medium"></p><div class="h-3 overflow-hidden rounded-full bg-soft"><div id="jb" class="h-3 rounded-full bg-brand transition-all" style="width:0"></div></div><p class="mt-4 text-mute">${t("keep")}</p></div>`);
  tick();
}
const tick = () => { if ($("jn")) { $("jn").textContent = t("readn")(job.done, job.total); $("jb").style.width = job.done / Math.max(1, job.total) * 100 + "%"; } };
export function addFiles(files) {
  files = files.filter(isFile);
  if (adding) return progress();
  if (!files.length) return toast(t("nofiles"));
  return add(files.length, i => {
    const form = new FormData(); let n = 0, size = 0;
    while (i < files.length && n < 24 && (!n || size + files[i].size < 60e6)) { form.append("files", files[i], files[i].name); size += files[i].size; n++; i++; }
    return [n, api("POST", "import", form, true)];
  });
}
let picking = false;
async function addPicked(what) { // the desktop window: the app reads the files itself
  if (adding) return progress();
  if (picking) return;
  picking = true;
  try {
    const { ticket, count } = await api("POST", "desktop/pick/" + what);
    if (count) await add(count, i => [Math.min(24, count - i), api("POST", "desktop/import", { ticket, start: i }, true)]);
    else if (what === "folder") toast(t("nofiles"));
  } catch (e) { toast(errorText(e)); } finally { picking = false; }
}
// `send(i)` sends the files from number i on, and returns [how many, the answer].
async function add(count, send) {
  $("toast").hidden = true;
  adding = true; Object.assign(job, { done: 0, total: count }); progress();
  const results = []; let error;
  try {
    for (let i = 0; i < count;) { // small groups, so a big folder does not fill the memory
      const [n, answer] = send(i); i += n;
      const reader = (await answer).body.pipeThrough(new TextDecoderStream()).getReader();
      for (let text = "", first = true; ;) {
        const { value, done } = await reader.read(); if (done) break;
        const lines = (text += value).split("\n"); text = lines.pop();
        for (const l of lines) { const x = JSON.parse(l); if (first) { job.total += x.total - n; first = false; } else { results.push(x); job.done++; } tick(); }
      }
    }
  } catch (e) { error = e; }
  adding = false;
  await load().catch(() => {});
  report(results, error);
}
function report(results, error) {
  const only = results.length === 1 && !error && results[0];
  if (only?.payment_id) { // one picture: go straight to it
    if (only.result === "check") return review([only.payment_id]);
    return details(only.payment_id, t({ added: "isnew", deleted: "r_deleted" }[only.result] || "isold"));
  }
  const n = k => results.filter(r => k.includes(r.result)).length, bad = results.filter(r => !["added", "check"].includes(r.result));
  const row = (k, v, c) => v || k === "added" ? `<div class="mb-2 flex min-h-[56px] items-center justify-between rounded-xl px-4 text-lg ${c}"><span>${t(k)}</span><b class="font-head text-2xl font-medium">${v}</b></div>` : "";
  const c = n(["check"]);
  open(head(t("done")(results.length)) + (error ? `<p class="rounded-xl bg-badbg p-3 text-bad">${error.code === "offline" ? errorText(error) : t("stopped")}</p>` : "")
    + row("added", n(["added"]), "bg-okbg text-ok") + row("checks", c, "bg-hotbg text-hot") + row("repeated", n(["repeated", "deleted"]), "bg-soft") + row("other", n(["unreadable", "not_payment", "pdf", "too_big"]), "bg-badbg text-bad")
    + (bad.length ? `<details class="mb-3"><summary class="min-h-[44px] cursor-pointer py-2 text-brand">${t("why")}</summary><ul class="m-0 max-h-[220px] list-none overflow-y-auto p-0 text-sm">${bad.map(r => `<li class="flex justify-between gap-3 border-t border-line py-2"><bdi class="break-all">${esc(r.name)}</bdi><span class="shrink-0 text-mute">${t("r_" + r.result)}</span></li>`).join("")}</ul></details>` : "")
    + (c ? `<button class="big w-full" data-now>${t("start")}</button>` : `<button class="big w-full" data-close>${t("fine")}</button>`), hit => hit("now") && review());
}

// ---------- saving files ----------
// Returns false if the person cancelled.
async function download(path, body, name) {
  if (S.desktop) { // a window has no download bar, so ask with the save window of the system
    const { ticket } = await api("POST", "desktop/save", { name });
    if (!ticket) return false;
    await api("PUT", "desktop/save/" + ticket, await (await api("POST", path, body, true)).blob());
    return true;
  }
  const blob = await (await api("POST", path, body, true)).blob(), a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  return true;
}
const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(x => String(x).padStart(2, "0")).join("-"); };
export function exporter(kind, rows, words) {
  const E = rows.filter(p => p.s !== "check" && !p.deleted), c = rows.length - E.length;
  if (!E.length) return toast(t("zero"));
  const ds = E.map(p => p.d).sort(), box = (id, k) => `<label class="flex min-h-[46px] items-center gap-3" for="${id}"><input id="${id}" type="checkbox" checked class="h-5 w-5 accent-[#1b62b5]">${t(k)}</label>`;
  open(head(t("what")) + `<div class="rounded-xl border border-line bg-soft p-5"><p class="m-0 font-head text-4xl font-semibold">${num(sum(E))} ${t("egp")}</p><p class="m-0 mt-2">${t("n")(E.length)}</p><p class="m-0">${esc(words) || t("everything")}</p><p class="m-0 text-sm text-mute">${t("period")}: ${day(ds[0])} – ${day(ds.at(-1))}</p></div>
    ${c ? `<p class="mb-0 mt-3 rounded-xl bg-hotbg p-3 text-hot">${t("ask")(c)}</p>` : ""}<div class="my-2">${kind === "pdf" ? box("o1", "cover") + box("o2", "pics") : ""}${box("o3", "hidec")}</div><button class="big w-full" data-file>${t("savef")}</button>`,
  hit => hit("file") && busy(hit("file"), async () => {
    const b = hit("file"); b.textContent = t("making");
    try {
      const saved = await download("export", { ids: E.map(p => p.id), kind, lang: S.L, words: words.replace(/[\u2068\u2069]/g, ""), cover: $("o1")?.checked ?? true, pictures: $("o2")?.checked ?? true, hide: $("o3").checked }, `Hawaltlak ${today()}.${kind}`);
      if (saved) { shut(); toast(t(S.desktop ? "madehere" : "made")); }
    } finally { b.textContent = t("savef"); }
  }));
}
// ---------- PIN ----------
let ticking;
function wait(seconds) { // counts down and keeps the button closed
  clearInterval(ticking);
  const end = Date.now() + seconds * 1000;
  const show = () => {
    const s = Math.ceil((end - Date.now()) / 1000);
    $("lockGo").disabled = $("lockPin").disabled = s > 0; $("lockGo").style.opacity = s > 0 ? .5 : "";
    if (s > 0) return $("lockErr").textContent = errorText({ code: "pin_wait", info: { seconds: s } });
    clearInterval(ticking); $("lockErr").textContent = ""; $("lockPin").focus();
  };
  if (seconds > 0) { show(); ticking = setInterval(show, 500); } else $("lockGo").disabled = $("lockPin").disabled = false;
}
function lockInfo(l) {
  $("lockBtn").hidden = !l.pin; S.desktop = l.desktop; S.strong = l.strong;
  $("lockForgot").hidden = !l.password; $("lockNo").hidden = l.password; $("lockPass").placeholder = t("bpass"); $("lockPass").setAttribute("aria-label", t("bpass"));
  $("lockAsk").textContent = t(l.strong ? "lockedp" : "locked"); $("lockHelp").hidden = l.strong;
  const p = $("lockPin"); if (l.strong) { p.removeAttribute("maxlength"); p.inputMode = "text"; } else { p.maxLength = 8; p.inputMode = "numeric"; }
  p.classList.toggle("tracking-[.4em]", !l.strong);
  if (l.locked) wait(l.wait);
}
export function showLock() {
  if (!$("lock").hidden) return;
  // Take the data out of the page, not only out of sight.
  shut(); $("dlg").innerHTML = ""; $("toast").hidden = true; S.all = S.data = []; S.P = {}; S.suggestions = []; S.show = false; S.open.clear(); drawAll();
  $("lockPin").value = ""; $("lockErr").textContent = ""; $("lock").hidden = false;
  for (const e of document.querySelectorAll("body > header, #home, #chats")) e.inert = true;
  $("lockPin").focus();
  api("GET", "lock").then(lockInfo).catch(() => {}); // a password may have been set since the start
}
const enter = async () => { $("lock").hidden = true; $("lockPass").value = ""; for (const x of document.querySelectorAll("body > header, #home, #chats")) x.inert = false; await start(); };
$("lockOff").onclick = async () => { try { await api("POST", "forgot", { password: $("lockPass").value }); await enter(); toast(t("saveddone")); } catch (x) { $("lockErr").textContent = errorText(x); } };
$("lockPass").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("lockOff").click(); } };
$("lockForm").onsubmit = async e => {
  e.preventDefault();
  try {
    await api("POST", "unlock", { pin: $("lockPin").value });
    await enter();
  } catch (x) { $("lockErr").textContent = errorText(x); $("lockPin").select(); if (x.info?.seconds) wait(x.info.seconds); }
};
export async function start() {
  const l = await api("GET", "lock");
  lockInfo(l);
  if (l.locked) return showLock();
  await load();
  if (S.damaged) open(head(t("dam")) + `<p class="m-0 text-lg">${t("damp")}</p><p class="my-3 text-sm text-mute"><bdi dir="ltr">${esc(S.damaged)}</bdi></p><button class="big w-full" data-set>${t("settings")}</button>`, hit => hit("set") && settingsDialog());
}
export const lockNow = async () => { try { await api("POST", "lock"); showLock(); } catch (e) { toast(errorText(e)); } };
let used = Date.now();
for (const k of ["pointerdown", "keydown", "wheel"]) addEventListener(k, () => used = Date.now(), { passive: true });
setInterval(() => { if (!$("lockBtn").hidden && $("lock").hidden && !adding && Date.now() - used > 15 * 60000) lockNow(); }, 20000);

function pinDialog(on, remove = false) {
  const box = (id, k) => `<label for="${id}" class="mb-1 mt-3 block font-semibold">${t(k)}</label><input id="${id}" type="password" inputmode="numeric" maxlength="8" autocomplete="off" dir="ltr" class="fld text-center text-xl tracking-[.3em]">`;
  open(head(t(remove ? "pinoff" : on ? "pinchange" : "pinset")) + `<form id="pf">${on ? box("p0", "pinold") : ""}${remove ? "" : box("p1", "pinnew") + box("p2", "pinagain")}<p id="pe" class="my-2 min-h-[26px] text-bad" role="alert"></p><button class="big w-full">${t(remove ? "pinoff" : "savep")}</button></form>`);
  $("pf").onsubmit = async e => {
    e.preventDefault();
    if (!remove && $("p1").value !== $("p2").value) return $("pe").textContent = t("pindiff");
    if (!remove && !$("p1").value) return $("pe").textContent = t("e_pin_digits");
    try { const r = await api("PUT", "pin", { pin: $("p0")?.value || "", new: remove ? "" : $("p1").value }); $("lockBtn").hidden = !r.pin; await settingsDialog(); toast(t("saveddone")); } catch (x) { $("pe").textContent = errorText(x); }
  };
}

const secretBox = (id, k) => `<label for="${id}" class="mb-1 mt-3 block font-semibold">${t(k)}</label><input id="${id}" type="password" autocomplete="off" dir="ltr" class="fld">`;
function passwordDialog() {
  open(head(t("bpass")) + `<form id="wf"><p class="m-0 rounded-xl bg-soft p-3">${t("bpassmem")}</p>${S.strong ? secretBox("w0", "curpass") : ""}${secretBox("w1", "bpassnew") + secretBox("w2", "pinagain")}<p id="we" class="my-2 min-h-[26px] text-bad" role="alert"></p><button class="big w-full">${t("savep")}</button></form>`);
  $("wf").onsubmit = async e => {
    e.preventDefault();
    if ($("w1").value !== $("w2").value) return $("we").textContent = t("passdiff");
    try { await api("PUT", "backups/password", { password: $("w1").value, old: $("w0")?.value || "" }); await settingsDialog(); toast(t("saveddone")); } catch (x) { $("we").textContent = errorText(x); }
  };
}
function strongDialog(on) {
  open(head(t(on ? "strongset" : "strongoff")) + `<form id="sf">${on ? `<p class="m-0">${t("strongp")}</p><p class="mb-0 mt-3 rounded-xl bg-badbg p-3 text-bad">${t("strongwarn")}</p>` : ""}${secretBox("s1", "bpass")}<p id="se" class="my-2 min-h-[26px] text-bad" role="alert"></p><button class="big w-full">${t(on ? "strongset" : "strongoff")}</button></form>`);
  $("sf").onsubmit = async e => {
    e.preventDefault();
    try { await api("PUT", "strong", { on, password: $("s1").value }); lockInfo(await api("GET", "lock")); await settingsDialog(); toast(t("saveddone")); } catch (x) { $("se").textContent = errorText(x); }
  };
}
// Ask for a password only when the backup comes from another PC.
async function restoreWith(send) {
  const done = async () => { shut(); await load(); toast(t("brought")); };
  try { await send(""); await done(); } catch (e) {
    if (e.code !== "need_password") throw e;
    open(head(t("bring")) + `<form id="rf"><label for="r1" class="mb-2 block">${t("askpass")}</label><input id="r1" type="password" autocomplete="off" dir="ltr" class="fld"><p id="re" class="my-2 min-h-[26px] text-bad" role="alert"></p><button class="big w-full">${t("bring")}</button></form>`);
    $("rf").onsubmit = async ev => { ev.preventDefault(); try { await send($("r1").value); await done(); } catch (x) { $("re").textContent = errorText(x); } };
  }
}

// ---------- settings ----------
export async function settingsDialog() {
  let b; try { b = await api("GET", "backups"); } catch (e) { return toast(errorText(e)); }
  const on = !$("lockBtn").hidden, size = n => n > 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " KB";
  const part = (h, p) => `<h3 class="mb-1 mt-6 border-t border-line pt-5 font-head text-lg font-medium first:mt-0">${h}</h3><p class="mb-3 mt-0 text-mute">${p}</p>`;
  open(head(t("settings"))
    + part(t("lockh") + (on ? ` <span class="rounded-md bg-okbg px-2 text-sm text-ok">${t("pinon")}</span>` : ""), b.strong ? t("strongon") + ". " + t("strongp") : t("pinp") + " " + t("limitp") + (on ? " " + t("idle") : "") + (b.mode === "pin" && !b.chip ? " " + t("nochip") : ""))
    + (b.strong ? `<div class="grid grid-cols-2 gap-2"><button class="btn" data-lockit>${t("locknow")}</button><button class="btn" data-weak>${t("strongoff")}</button></div>`
      : (on ? `<div class="grid grid-cols-3 gap-2"><button class="btn !px-1" data-pin>${t("pinchange")}</button><button class="btn !px-1" data-nopin>${t("pinoff")}</button><button class="btn !px-1" data-lockit>${t("locknow")}</button></div>` : `<button class="btn w-full" data-pin>${t("pinset")}</button>`)
        + `<button class="btn mt-2 w-full" data-strong>${t("strong")}</button>`)
    + part(t("secure"), t("securep") + " " + t(b.strong ? "bystrong" : b.mode === "pin" ? (b.chip ? "bychip" : "bypin") : b.windows ? "bywin" : "byfile"))
    + `<div class="rounded-xl p-3 ${b.password ? "bg-soft" : "border border-brand"}"><p class="m-0 font-semibold">${t("bpass")}</p><p class="mb-3 mt-1">${t(b.password ? "bpassyes" : "bpassno")}</p><button class="btn w-full" data-pass>${t(b.password ? "bpasschange" : "bpassset")}</button></div>`
    + part(t("daily"), t("dailyp"))
    + `<form id="bf"><div class="flex flex-wrap items-center gap-x-5 gap-y-2"><label class="flex min-h-[44px] items-center gap-3" for="b-on"><input id="b-on" type="checkbox" ${b.on ? "checked" : ""} class="h-5 w-5 accent-[#1b62b5]">${t("pinon")}</label><label class="flex items-center gap-2" for="b-keep">${t("keepn")}<select id="b-keep" class="ctl !mt-0 !w-auto">${[7, 14, 30].map(n => `<option value="${n}" ${b.keep === n ? "selected" : ""}>${t("days")(n)}</option>`).join("")}</select></label></div>
      <label for="b-folder" class="mt-3 block font-semibold">${t("bfolder")}</label><p class="m-0 text-sm text-mute">${t("bfolderp")}</p><div class="mt-1 flex gap-2"><input id="b-folder" class="fld" dir="ltr" autocomplete="off" placeholder="E:\\Backup" value="${esc(b.folder)}">${S.desktop ? `<button type="button" class="btn !h-12 shrink-0" data-folder>${t("choosef")}</button>` : `<button class="pri !h-12">${t("savep")}</button>`}</div><p id="b-err" class="m-0 min-h-[24px] text-bad" role="alert">${b.error ? t("e_backup_failed") : ""}</p></form>
      <button class="btn w-full" data-now>${t("backnow")}</button>
      ${b.files.length ? `<details class="mt-2"><summary class="min-h-[44px] cursor-pointer py-2 text-brand">${t("copies")(b.files.length)}</summary><p class="m-0 break-all text-sm text-mute">${t("where")}: <bdi dir="ltr">${esc(b.path)}</bdi></p><ul class="m-0 max-h-[260px] list-none overflow-y-auto p-0">${b.files.map(f => `<li class="flex items-center gap-2 border-t border-line py-2"><span class="flex-1"><span class="block">${day(f.date)} ${hour(f.date)}</span><span class="text-sm text-mute">${t("k_" + f.kind)} · <bdi>${size(f.size)}</bdi></span></span><button class="btn !px-3" data-bring="${esc(f.name)}">${t("bring")}</button><button class="btn !px-3 text-bad" data-gone="${esc(f.name)}">${t("del")}</button></li>`).join("")}</ul></details>` : `<p class="mb-0 mt-2 text-mute">${t("nocopies")}</p>`}`
    + part(t("onefile"), t("onefilep")) + `<div class="grid gap-2 sm:grid-cols-2"><button class="btn" data-backup>${t("backup")}</button><label class="btn grid cursor-pointer place-items-center" for="b-up">${t("upload")}</label><input id="b-up" type="file" accept=".zip" class="sr-only"></div><p id="u-err" class="m-0 min-h-[24px] text-bad" role="alert"></p>`,
  hit => {
    // Restoring or deleting needs a second press on the same button.
    const twice = (b, f) => { if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = t("sure"); setTimeout(() => { if (b.isConnected) { delete b.dataset.sure; b.textContent = t(b.dataset.bring ? "bring" : "del"); } }, 4000); } else busy(b, f); };
    if (hit("pin")) b.password ? pinDialog(on) : (passwordDialog(), toast(t("e_set_password")));
    if (hit("pass")) passwordDialog();
    if (hit("strong")) b.password ? strongDialog(true) : (passwordDialog(), toast(t("e_set_password")));
    if (hit("weak")) strongDialog(false);
    if (hit("folder")) busy(hit("folder"), async () => { const { folder } = await api("POST", "desktop/folder"); if (folder) { $("b-folder").value = folder; $("bf").requestSubmit(); } });
    if (hit("nopin")) pinDialog(on, true);
    if (hit("lockit")) lockNow();
    if (hit("now")) busy(hit("now"), async () => { await api("POST", "backups"); await settingsDialog(); toast(t("saveddone")); });
    if (hit("bring")) twice(hit("bring"), () => restoreWith(password => api("POST", "backups/restore", { name: hit("bring").dataset.bring, password })));
    if (hit("gone")) twice(hit("gone"), async () => { await api("POST", "backups/delete", { name: hit("gone").dataset.gone }); await settingsDialog(); });
    if (hit("backup")) b.password ? busy(hit("backup"), async () => { if (await download("backup", undefined, `Hawaltlak backup ${today()}.zip`)) toast(t(S.desktop ? "madehere" : "made")); }) : passwordDialog();
  });
  $("bf").onsubmit = async e => { e.preventDefault(); try { await api("PUT", "backups", { on: $("b-on").checked, keep: +$("b-keep").value, folder: $("b-folder").value }); await settingsDialog(); toast(t("saveddone")); } catch (x) { $("b-err").textContent = errorText(x); } };
  $("b-on").onchange = $("b-keep").onchange = () => $("bf").requestSubmit();
  $("b-up").onchange = async e => {
    const file = e.target.files[0], input = e.target;
    try { await restoreWith(password => { const f = new FormData(); f.append("file", file); f.append("password", password); return api("POST", "backups/upload", f); }); input.value = ""; } catch (x) { $("u-err").textContent = errorText(x); input.value = ""; }
  };
}
export const helpDialog = () => open(head(t("help")) + ["h1", "h2", "h3"].map((k, i) => `<div class="mb-4 flex gap-4"><span class="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-brand text-xl font-bold text-onbrand">${i + 1}</span><div><p class="m-0 text-lg font-semibold">${t(k)}</p><p class="m-0 text-mute">${t(k + "p")}</p></div></div>`).join("")
  + `<button class="big w-full" data-close>${t("fine")}</button>`);

// ---------- my accounts ----------
const accountKind = a => a.includes("@") ? "address" : a.includes("*") ? "card" : a.startsWith("EG") ? "iban" : /^01[0125]\d{8}$/.test(a) ? "phonew" : "account";
export function mineDialog() {
  const me = S.P[S.me], count = {};
  S.data.forEach(p => [p.f, p.to].forEach(k => { if (k !== S.me && S.P[k]) count[k] = (count[k] || 0) + 1; }));
  const top = Object.keys(count).sort((a, b) => count[b] - count[a]).slice(0, 8);
  open(head(t("mine")) + `<p class="mb-4 mt-0 text-mute">${t("minep")}</p>
    ${me ? `<label for="mn" class="font-semibold">${t("mename")}</label><div class="mb-4 mt-1 flex gap-2"><input id="mn" class="fld" maxlength="80" value="${esc(me.n)}"><button class="alt !min-h-[48px]" data-myname>${t("savep")}</button></div>
      <ul class="m-0 list-none p-0">${me.a.map(a => `<li class="flex items-center gap-3 border-t border-line py-2"><span class="flex-1"><span class="block text-sm text-mute">${t(accountKind(a))}</span>${sec("mine", a)}</span><button class="btn !px-3 text-bad" data-rem="${esc(a)}">${t("rem")}</button></li>`).join("")}</ul>${eye("mine", "btn mt-1 w-full")}` : `<p class="rounded-xl bg-soft p-3">${t("nomine")}</p>`}
    <form id="mf" class="mt-5"><label for="ma" class="font-semibold">${t("addacc")}</label><div class="mt-1 flex gap-2"><input id="ma" class="fld" dir="ltr" autocomplete="off" placeholder="${t("accph")}"><button class="pri !h-12">${t("addb")}</button></div><p id="me-err" class="m-0 min-h-[24px] text-bad" role="alert"></p></form>
    ${top.length ? `<p class="mb-1 mt-3 font-semibold">${t("whoami")}</p><ul class="m-0 list-none p-0">${top.map(k => `<li class="flex items-center gap-3 border-t border-line py-2"><span class="flex-1"><span class="block">${nm(k)}</span><span class="text-sm text-mute">${esc(S.P[k].a.map(hide).join(" · "))}</span></span><button class="btn !px-3" data-isme="${k}">${t("isme")}</button></li>`).join("")}</ul>` : ""}`,
  hit => {
    const act = (b, f) => busy(b, async () => { await f(); await load(); mineDialog(); });
    if (hit("myname")) act(hit("myname"), () => api("PATCH", "people/" + S.me, { name: $("mn").value }));
    if (hit("rem")) act(hit("rem"), () => api("POST", "me/remove", { account: hit("rem").dataset.rem }));
    if (hit("isme")) act(hit("isme"), () => api("POST", "me", { person: +hit("isme").dataset.isme }));
  });
  $("mf").onsubmit = async e => {
    e.preventDefault();
    try { await api("POST", "me", { account: $("ma").value.trim() }); await load(); mineDialog(); } catch (x) { $("me-err").textContent = errorText(x); }
  };
}

// ---------- one person ----------
export function personDialog(k, done) {
  const p = S.P[k]; if (!p) return;
  const others = Object.keys(S.P).filter(x => x !== k).sort((a, b) => rawName(a).localeCompare(rawName(b)));
  open(head(t("person")) + `<label for="pn" class="font-semibold">${t("pname")}</label><div class="mb-5 mt-1 flex gap-2"><input id="pn" class="fld" maxlength="80" value="${esc(p.n)}"><button class="pri !h-12" data-rename>${t("savep")}</button></div>
    ${p.a.map(a => `<p class="m-0 border-t border-line py-2">${sec(k, a)}</p>`).join("")}${eye(k)}
    ${p.a.length > 1 ? `<button class="btn mt-2 w-full" data-split>${t("split")}</button>` : ""}
    ${others.length ? `<label for="po" class="mt-6 block font-semibold">${t("same")}</label><div class="mt-1 flex gap-2"><select id="po" class="fld"><option value="">${t("choose")}</option>${others.map(o => `<option value="${o}">${nm(o)} · ${esc(hide(S.P[o].a[0]))}</option>`).join("")}</select><button class="pri !h-12" data-join>${t("join")}</button></div>` : ""}`,
  hit => {
    const act = (b, f, m) => busy(b, async () => { await f(); shut(); await load(); toast(t(m)); done?.(); });
    if (hit("rename")) act(hit("rename"), () => api("PATCH", "people/" + k, { name: $("pn").value }), "saveddone");
    if (hit("split")) act(hit("split"), () => api("POST", `people/${k}/split`), "saveddone");
    if (hit("join") && $("po").value) act(hit("join"), () => api("POST", "people/merge", { ids: [+k, +$("po").value] }), "joined");
  });
}
