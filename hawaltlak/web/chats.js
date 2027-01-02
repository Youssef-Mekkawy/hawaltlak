// The second page: choose a person and see all their transfers, like a chat.
import { S, $, t, esc, num, sum, longDay, hour, month, typeOk, TYPES, sec, eye, nm, rawName, hide, matches, query, fill, badge, details, review, exporter, api, load, onDraw, drawAll, personDialog, mineDialog, signed, busy, toast } from "./shared.js";

const c = k => $("c-" + k), F = ["q", "other", "month", "type", "status", "min", "max"];
let mode = "to", who = "", more = false, summary = false, goHome = () => {};
export const onTable = f => goHome = f;
const sides = () => mode === "from" ? ["f", "to"] : ["to", "f"];
// When my accounts are known: "to" is what I paid, "from" is what I received, "others" is between other people.
const mine = p => !S.me || (mode === "to" ? p.dir === "out" || p.dir === "self" : mode === "from" ? p.dir === "in" || p.dir === "self" : !p.dir);
const found = () => { const q = query(c("q").value); return S.data.filter(p => mine(p) && matches(p, q)); };

function rows() {
  const [a, b] = sides(), v = k => c(k).value;
  return found().filter(p => (!who || p[a] === who) && (!v("other") || p[b] === v("other")) && (!v("month") || p.d.slice(0, 7) === v("month")) && typeOk(p, v("type")) && (!v("status") || p.s === v("status"))
    && (!v("min") || p.a >= +v("min")) && (!v("max") || p.a <= +v("max"))).sort((x, y) => !x.d - !y.d || y.d.localeCompare(x.d) || y.id - x.id);
}
const face = k => `<span class="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-pick text-xl font-bold text-brand" aria-hidden="true">${k ? esc((S.P[k]?.n || S.P[k]?.a[0] || "?")[0].toUpperCase()) : '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="9" cy="8" r="3.500"/><path d="M2.500 20c0-4 3-6 6.500-6s6.500 2 6.500 6M16 5a3.500 3.500 0 0 1 0 6.500M18 14.500c2.200.8 3.500 2.700 3.500 5.500"/></svg>'}</span>`;

function draw() {
  const others = S.me && S.data.some(p => !p.dir);
  if (mode === "others" && !others) mode = "to";
  const [a, b] = sides(), all = found(), G = {};
  all.forEach(p => (G[p[a]] ||= []).push(p));
  if (who && !G[who]) who = "";
  const ids = Object.keys(G).sort((x, y) => sum(G[y]) - sum(G[x]));
  c("side").innerHTML = [["to", S.me ? "iout" : "pay"], ["from", S.me ? "iin" : "got"], ...(others ? [["others", "others"]] : [])].map(([m, l]) => `<button data-m="${m}" aria-pressed="${mode === m}" class="min-h-[44px] flex-1 rounded-lg px-1 ${others ? "text-[15px]" : ""} ${mode === m ? "bg-card font-semibold text-brand" : "text-mute"}">${t(l)}</button>`).join("");
  c("list").innerHTML = ["", ...ids].map(k => {
    const g = k ? G[k] : all, n = g.filter(p => p.s === "check").length;
    return `<button data-who="${k}" aria-pressed="${who === k}" class="flex w-full items-center gap-3 border-b border-line px-4 py-3 text-start ${who === k ? "bg-pick" : "hover:bg-soft"}">${face(k)}<span class="flex-1"><span class="block truncate font-semibold">${k ? nm(k) : t("every")}</span><span class="block text-sm text-mute">${t("n")(g.length)}</span></span><span class="text-end"><span class="block font-semibold">${num(sum(g))}</span>${n ? `<span class="inline-block rounded-full bg-hotbg px-2 text-sm font-semibold text-hot" title="${t("check")}">${S.L === "ar" ? "؟" : "?"} ${n}</span>` : ""}</span></button>`;
  }).join("");
  const pool = who ? G[who] : all;
  fill(c("other"), t(mode === "from" ? "toAll" : "fromAll"), [...new Set(pool.map(p => p[b]))].filter(k => S.P[k]).map(k => [k, `${t(mode === "from" ? "to" : "from")}: ${nm(k)}`]));
  fill(c("month"), t("months"), [...new Set(pool.map(p => p.d.slice(0, 7)).filter(Boolean))].sort().reverse().map(m => [m, month(m)]));
  fill(c("type"), t("all"), TYPES.map(k => [k, t(k)]));
  fill(c("status"), t("all"), ["ok", "check", "fail"].map(k => [k, t(k)]));
  const R = rows(), P = S.P[who], chk = S.data.filter(p => p.s === "check").length;
  c("who").textContent = who ? rawName(who) : t("every");
  c("edit").hidden = !P;
  c("acc").innerHTML = P ? (P.a.length > 1 ? t("accounts")(P.a.length) + ": " : "") + P.a.map(v => sec(who, v)).join(" · ") + " " + eye(who, "ms-1 min-h-[32px] align-middle text-brand underline") : t("only");
  c("total").innerHTML = `${num(sum(R))} <span class="text-lg">${t("egp")}</span>`;
  c("count").textContent = t("n")(R.length);
  c("moreBtn").textContent = t(more ? "fewer" : "choices"); c("moreBtn").setAttribute("aria-expanded", more); c("more").hidden = !more;
  c("sumBtn").textContent = t(summary ? "nosum" : "sum"); c("sumBtn").setAttribute("aria-expanded", summary);
  c("pdf").textContent = t("expdf")(R.filter(p => p.s !== "check").length);
  const M = {}; R.forEach(p => (M[p.d.slice(0, 7)] ||= []).push(p));
  const ks = Object.keys(M).sort((x, y) => !x - !y || y.localeCompare(x)), top = Math.max(1, ...ks.map(k => sum(M[k])));
  const side = a, group = S.suggestions.find(g => g.some(k => S.data.some(p => p[side] === k)));
  c("feed").innerHTML = (chk ? `<div class="mb-4 flex flex-wrap items-center gap-3 rounded-2xl bg-hotbg p-4 text-hot"><p class="m-0 min-w-[200px] flex-1 text-lg font-semibold">${t("ask")(chk)}</p><button class="min-h-[52px] rounded-xl bg-hot px-5 text-lg font-semibold text-hotbg" data-ask>${t("start")}</button></div>` : "")
    + (group ? `<div class="mb-4 rounded-2xl border border-brand bg-card p-4"><p class="m-0 font-semibold">${t("suggest")}</p><ul class="my-2 list-none p-0">${group.map(k => `<li>${nm(k)} <span class="text-sm text-mute">${esc(S.P[k].a.map(hide).join(" · "))}</span></li>`).join("")}</ul><div class="grid gap-2 sm:grid-cols-2"><button class="big" data-yes="${group}">${t("yes")}</button><button class="alt" data-no="${group}">${t("no")}</button></div></div>` : "")
    + (summary ? `<div class="mb-5 rounded-2xl border border-line bg-card p-4">${ks.filter(Boolean).map(k => `<div class="mb-2 grid grid-cols-[130px_1fr_auto] items-center gap-3 text-base"><span>${month(k)}</span><span class="h-4 rounded-full bg-soft"><span class="block h-4 rounded-full bg-brand" style="width:${sum(M[k]) / top * 100}%"></span></span><span class="font-semibold">${num(sum(M[k]))}</span></div>`).join("")}</div>` : "")
    + (ks.map(k => `<h3 class="mx-auto my-3 w-fit rounded-full border border-line bg-card px-4 text-base font-semibold">${month(k)}</h3><div class="grid gap-3">${M[k].map(p => `<button data-id="${p.id}" class="rounded-2xl border border-line bg-card p-4 text-start hover:border-brand"><span class="flex items-start justify-between gap-3"><span class="text-2xl font-bold leading-tight">${signed(p)} <span class="text-base">${t("egp")}</span></span>${badge(p)}</span><span class="mt-1 block">${!who || mode !== "from" ? `${t("from")} <b>${nm(p.f)}</b> ` : ""}${!who || mode === "from" ? `${t("to")} <b>${nm(p.to)}</b>` : ""}</span><span class="block text-base text-mute">${longDay(p.d)}${p.d ? (S.L === "ar" ? "، " : ", ") + hour(p.d) : ""}</span><span class="block text-sm text-mute">${t(p.ty)}</span></button>`).join("")}</div>`).join("")
      || `<div class="py-14 text-center"><p class="text-lg">${t(S.data.length ? "none" : "empty")}</p><button class="alt" data-reset>${t("clear")}</button></div>`);
}
onDraw(draw);
export function person(k) { F.forEach(f => c(f).value = ""); mode = !S.me || S.data.some(p => p.to === k && (p.dir === "out" || p.dir === "self")) ? "to" : S.data.some(p => p.f === k && p.dir === "in") ? "from" : "others"; who = k; c("root").dataset.view = "thread"; drawAll(); c("scroll").scrollTop = 0; }

c("list").addEventListener("click", e => {
  const b = e.target.closest("[data-who]"); if (!b) return;
  who = b.dataset.who; c("other").value = c("month").value = ""; c("root").dataset.view = "thread"; drawAll(); c("scroll").scrollTop = 0;
  const n = c("list").querySelector(`[data-who="${who}"]`); if (n?.offsetParent) n.focus();
});
c("side").addEventListener("click", e => { const b = e.target.closest("[data-m]"); if (b) { mode = b.dataset.m; who = ""; c("other").value = ""; drawAll(); } });
c("back").onclick = () => c("root").dataset.view = "people";
c("edit").onclick = () => who === S.me ? mineDialog() : personDialog(who);
c("feed").addEventListener("click", e => {
  const hit = k => e.target.closest(`[data-${k}]`);
  if (hit("ask")) review();
  else if (hit("reset")) { F.forEach(k => c(k).value = ""); drawAll(); }
  else if (hit("yes")) busy(hit("yes"), async () => { const ids = hit("yes").dataset.yes.split(",").map(Number); who = ""; await api("POST", "people/merge", { ids }); await load(); toast(t("joined")); });
  else if (hit("no")) busy(hit("no"), async () => { await api("POST", "people/different", { ids: hit("no").dataset.no.split(",").map(Number) }); await load(); });
  else if (hit("id")) { const p = S.data.find(x => x.id === +hit("id").dataset.id); p.s === "check" ? review([p.id]) : details(p.id); }
});
F.forEach(k => c(k).addEventListener("input", () => { if (k === "q" && c("q").value) { who = ""; c("other").value = c("month").value = ""; } drawAll(); }));
c("moreBtn").onclick = () => { more = !more; if (!more) ["type", "status", "min", "max"].forEach(k => c(k).value = ""); drawAll(); };
c("sumBtn").onclick = () => { summary = !summary; drawAll(); c("scroll").scrollTop = 0; };
const words = () => {
  const v = k => c(k).value, from = mode === "from" ? who : v("other"), to = mode !== "from" ? who : v("other");
  return [S.me && t(mode === "to" ? "out" : mode === "from" ? "in" : "others"), from && `${t("from")} ${rawName(from)}`, to && `${t("to")} ${rawName(to)}`, v("month") && month(v("month")), v("type") && t(v("type")), v("status") && t(v("status")), v("min") && `${t("min")} ${num(+v("min"))}`, v("max") && `${t("max")} ${num(+v("max"))}`, v("q") && `"${v("q")}"`].filter(Boolean).join(S.L === "ar" ? "، " : ", ");
};
c("pdf").onclick = () => exporter("pdf", rows(), words());
c("xls").onclick = () => exporter("xlsx", rows(), words());
c("table").onclick = () => {
  const o = c("other").value, m = c("month").value;
  goHome({ from: mode === "from" ? who : o, to: mode !== "from" ? who : o, dir: S.me && !who && !o ? { to: "out", from: "in", others: "others" }[mode] : "", d1: m && m + "-01", d2: m && m + "-" + new Date(+m.slice(0, 4), +m.slice(5), 0).getDate(), type: c("type").value, status: c("status").value, min: c("min").value, max: c("max").value, q: c("q").value });
};
