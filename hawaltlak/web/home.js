// The first page: totals, filters, the table and charts.
import { S, $, t, esc, num, sum, day, hour, month, typeOk, TYPES, sec, nm, rawName, matches, query, fill, badge, card, cardClick, details, review, exporter, api, load, onDraw, drawAll, addDialog, mineDialog, signed, flows, toast } from "./shared.js";

const F = ["q", "from", "to", "dir", "type", "status", "d1", "d2", "min"];
let later = false, limit = 20, newest = true, sel = 0, charts = false;
const get = () => Object.fromEntries(F.map(k => [k, $(k).value]));
const draw = () => { drawHome(); };
export const setFilters = o => { F.forEach(k => $(k).value = o[k] || ""); limit = 20; drawAll(); };
const same = (a, b) => F.every(k => (a[k] || "") === (b[k] || ""));

function rows() {
  const f = get(), q = query(f.q), bin = f.status === "bin";
  return S.all.filter(p => p.deleted === bin && (!f.from || p.f === f.from) && (!f.to || p.to === f.to) && (!f.dir || (p.dir || "others") === f.dir) && typeOk(p, f.type) && (!f.status || bin || p.s === f.status)
    && (!f.d1 || p.d.slice(0, 10) >= f.d1) && (!f.d2 || (p.d && p.d.slice(0, 10) <= f.d2)) && (!f.min || p.a >= +f.min) && matches(p, q))
    .sort((a, b) => !a.d - !b.d || (newest ? b.d.localeCompare(a.d) || b.id - a.id : a.d.localeCompare(b.d) || a.id - b.id));
}
export const words = f => {
  const w = [];
  if (f.from) w.push(`${t("from")} ${rawName(f.from)}`);
  if (f.to) w.push(`${t("to")} ${rawName(f.to)}`);
  if (f.dir) w.push(t(f.dir));
  if (f.type) w.push(t(f.type));
  if (f.status) w.push(t(f.status));
  if (f.d1) w.push(`${t("d1")} ${f.d1}`);
  if (f.d2) w.push(`${t("d2")} ${f.d2}`);
  if (f.min) w.push(`${t("min")} ${num(+f.min)}`);
  if (f.q) w.push(`"${f.q}"`);
  return w.join(S.L === "ar" ? "، " : ", ");
};
const icons = { phone: "M7 2h10v20H7zM11 18h2", wallet: "M3 6h15v3h3v10H3zM16 14h.5", address: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM16 8v6a2.500 2.500 0 0 0 5 0v-2a9 9 0 1 0-4 7.500", account: "M3 9l9-6 9 6zM5 9v9M10 9v9M14 9v9M19 9v9M3 20h18", card: "M2 5h20v14H2zM2 10h20", unknown: "M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 18h.01" };
icons.iban = icons.account;
const icon = ty => `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" class="shrink-0 text-brand" aria-hidden="true"><path d="${icons[ty]}"/></svg>`;
const bars = (h, o) => { const x = Math.max(1, ...o.map(e => e[1])); return `<div><h3 class="m-0 mb-3 font-head text-lg font-medium">${h}</h3>${o.map(e => `<div class="mb-3"><div class="flex justify-between gap-2 text-sm"><bdi>${e[0]}</bdi><span>${num(e[1])}</span></div><div class="h-3 rounded-full bg-soft"><div class="h-3 rounded-full bg-brand" style="width:${e[1] / x * 100}%"></div></div></div>`).join("")}</div>`; };
const group = (a, k, name) => { const g = {}; a.forEach(p => (g[p[k]] ||= []).push(p)); return Object.entries(g).map(([x, l]) => [name(x), sum(l)]).sort((x, y) => y[1] - x[1]).slice(0, 8); };
const range = back => { const d = new Date(), a = new Date(d.getFullYear(), d.getMonth() - back, 1), b = new Date(d.getFullYear(), d.getMonth() - back + 1, 0), s = x => [x.getFullYear(), x.getMonth() + 1, x.getDate()].map(v => String(v).padStart(2, "0")).join("-"); return [s(a), s(b)]; };

function drawHome() {
  const people = side => [...new Set(S.data.map(p => p[side]))].filter(k => S.P[k]).sort((a, b) => rawName(a).localeCompare(rawName(b)));
  const label = k => nm(k) + (S.P[k].a.length > 1 ? ` (${t("accounts")(S.P[k].a.length)})` : "");
  fill($("from"), t("all"), people("f").map(k => [k, label(k)]));
  fill($("to"), t("all"), people("to").map(k => [k, label(k)]));
  fill($("dir"), t("all"), S.me ? ["in", "out", "self", "others"].map(k => [k, t(k)]) : []);
  $("dirBox").hidden = !S.me;
  $("filters").classList.toggle("lg:grid-cols-7", !S.me);
  $("filters").classList.toggle("lg:grid-cols-4", !!S.me);
  fill($("type"), t("all"), TYPES.map(k => [k, t(k)]));
  fill($("status"), t("all"), ["ok", "check", "fail", "bin"].map(k => [k, t(k)]));
  const R = rows(), f = get(), good = R.filter(p => p.s === "ok"), chk = R.filter(p => p.s === "check").length;
  $("total").innerHTML = `${num(sum(R))} <span class="text-2xl font-medium">${t("egp")}</span>`;
  $("count").textContent = R.length;
  const w = flows(R);
  $("flow").innerHTML = S.me ? ["in", "out"].map(k => `<button data-dir="${k}" aria-pressed="${f.dir === k}" class="min-h-[44px] rounded-lg border px-4 ${f.dir === k ? "border-brand bg-pick" : "border-line bg-card hover:bg-soft"}">${t(k)} <b class="font-head font-medium ${k === "in" ? "text-ok" : ""}"><bdi dir="ltr">${k === "in" ? "+" : "−"}${num(w[k])}</bdi></b></button>`).join("") : "";
  $("ask-me").innerHTML = S.me || later || !S.data.length ? "" : `<div class="mb-6 flex flex-wrap items-center gap-3 rounded-xl border border-brand bg-pick p-4"><div class="min-w-[220px] flex-1"><p class="m-0 text-lg font-semibold">${t("whoami")}</p><p class="m-0">${t("whoamip")}</p></div><button class="pri" data-mine>${t("setmine")}</button><button class="btn" data-later>${t("notnow")}</button></div>`;
  const need = S.data.filter(p => p.s === "check").length;
  $("needsN").textContent = need;
  for (const [k, on] of [["bg-hotbg", need], ["text-hot", need], ["bg-card", !need], ["text-ink", !need]]) $("needs").classList.toggle(k, !!on);
  $("found").textContent = t("n")(R.length);
  $("sort").textContent = t(newest ? "newest" : "oldest");
  if (!R.some(p => p.id === sel)) sel = R[0]?.id ?? 0;
  $("list").innerHTML = R.slice(0, limit).map((p, i) => `<button data-id="${p.id}" aria-pressed="${p.id === sel}" class="grid w-full grid-cols-[1fr_auto] gap-x-4 gap-y-1 px-4 py-3 text-start md:grid-cols-[104px_1fr_1.25fr_90px_112px] md:items-center ${i ? "border-t border-line" : ""} ${p.id === sel ? "lg:bg-soft" : ""} hover:bg-soft">
    <span class="order-3 text-sm text-mute md:order-none">${day(p.d)}<span class="md:block"> ${hour(p.d)}</span></span>
    <span class="order-2 col-span-2 md:order-none md:col-span-1"><span class="text-mute md:hidden">${t("from")} </span><span class="block truncate max-md:inline">${nm(p.f)}</span><span class="hidden truncate text-sm text-mute md:block">${sec(p.id, p.fa)}</span></span>
    <span class="order-1 flex items-center gap-2 md:order-none">${icon(p.ty)}<span><bdi class="font-medium">${nm(p.to)}</bdi><span class="block text-sm text-mute">${t(p.ty)} ${sec(p.id, p.ta)}</span></span></span>
    <span class="order-1 font-head text-lg font-medium md:order-none">${signed(p)}</span><span class="order-4 md:order-none">${badge(p)}</span></button>`).join("")
    || (S.all.length ? `<div class="p-8 text-center"><p class="m-0 mb-3">${t("none")}</p><button class="btn" data-clear>${t("clear")}</button></div>`
      : `<div class="px-6 py-14 text-center"><p class="m-0 font-head text-2xl font-medium">${t("empty")}</p><p class="mb-6 mt-2 text-lg text-mute">${t("emptyp")}</p><button class="big" data-first>${t("add")}</button></div>`);
  $("more").hidden = R.length <= limit;
  $("more").textContent = t("more")(Math.min(20, R.length - limit));
  const p = S.all.find(x => x.id === sel);
  if (p && matchMedia("(min-width:1024px)").matches) $("side").innerHTML = card(p); else $("side").innerHTML = "";
  $("side").style.visibility = p ? "" : "hidden";
  $("chartBtn").textContent = t(charts ? "hide" : "show"); $("chartBtn").setAttribute("aria-expanded", charts); $("charts").hidden = !charts;
  if (charts) $("charts").innerHTML = bars(t("pm"), Object.entries(good.reduce((o, x) => ((o[x.d.slice(0, 7)] ||= []).push(x), o), {})).sort().slice(-12).map(([k, l]) => [month(k), sum(l)]))
    + bars(t("pr"), group(good, "to", nm)) + `<div class="grid gap-8">${bars(t("ps"), group(good, "f", nm))}${bars(t("pt"), group(good, "ty", t))}</div>`;
  $("pdf").textContent = t("expdf")(f.status === "bin" ? 0 : R.length - chk);
  $("scope").textContent = `${t("scope")} ${words(f) || t("everything")}${chk ? t("skipped")(chk) : ""}`;
  const chip = (a, l, on) => `<button class="h-11 rounded-full border px-4 ${on ? "border-brand bg-brand text-onbrand" : "border-line bg-card hover:bg-soft"}" ${a} aria-pressed="${!!on}">${l}</button>`;
  const saved = S.filters.findIndex(s => same(s, f));
  $("chips").innerHTML = [["month", 0], ["last", 1]].map(([k, b]) => { const [a, z] = range(b); return chip(`data-m="${b}"`, t(k), f.d1 === a && f.d2 === z); }).join("")
    + S.filters.map((s, i) => chip(`data-s="${i}"`, "★ " + esc(words(s)), i === saved)).join("")
    + (words(f) ? (saved < 0 ? `<button class="h-11 px-3 text-brand underline" data-save>${t("save")}</button>` : `<button class="h-11 px-3 text-brand underline" data-unsave>${t("unsave")}</button>`) + `<button class="h-11 px-3 text-brand underline" data-clear>${t("clear")}</button>` : "");
}
onDraw(draw);
const store = async list => { await api("PUT", "settings/filters", list); await load(); };

$("home").addEventListener("click", e => { if (e.target.closest("[data-clear]")) setFilters({}); if (e.target.closest("[data-first]")) addDialog();
  if (e.target.closest("[data-mine]")) mineDialog();
  if (e.target.closest("[data-later]")) { later = true; drawAll(); }
  const b = e.target.closest("[data-dir]"); if (b) { $("dir").value = $("dir").value === b.dataset.dir ? "" : b.dataset.dir; drawAll(); } });
$("list").addEventListener("click", e => {
  const b = e.target.closest("[data-id]"); if (!b) return;
  sel = +b.dataset.id;
  if (matchMedia("(min-width:1024px)").matches) { drawAll(); $("list").querySelector(`[data-id="${sel}"]`)?.focus({ preventScroll: true }); } else details(sel);
});
matchMedia("(min-width:1024px)").addEventListener("change", () => $("lock").hidden && drawAll());
$("side").addEventListener("click", e => cardClick(k => e.target.closest(`[data-${k}]`)));
$("chips").addEventListener("click", async e => {
  const b = e.target.closest("button"), f = get(); if (!b) return;
  try {
    if (b.dataset.m) { const [a, z] = range(+b.dataset.m), on = f.d1 === a && f.d2 === z; setFilters({ ...f, d1: on ? "" : a, d2: on ? "" : z }); }
    else if (b.dataset.s) setFilters(b.getAttribute("aria-pressed") === "true" ? {} : S.filters[b.dataset.s]);
    else if ("save" in b.dataset) { await store([...S.filters, f]); toast(t("saved")); }
    else if ("unsave" in b.dataset) await store(S.filters.filter(s => !same(s, f)));
  } catch { toast(t("e_other")); }
});
F.forEach(k => $(k).addEventListener("input", () => { limit = 20; drawAll(); }));
$("needs").onclick = () => review();
$("sort").onclick = () => { newest = !newest; drawAll(); };
$("more").onclick = () => { limit += 20; drawAll(); };
$("chartBtn").onclick = () => { charts = !charts; drawAll(); if (charts) $("charts").scrollIntoView({ block: "center" }); };
$("pdf").onclick = () => exporter("pdf", rows(), words(get()));
$("xls").onclick = () => exporter("xlsx", rows(), words(get()));
