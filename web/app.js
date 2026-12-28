"use strict";
const SECTIONS = [
  ["today", "Tambahan hari ini"], ["big", "Penawaran besar"],
  ["expiring", "Segera kedaluwarsa"], ["permanent", "Gratis permanen"],
  ["claimed", "Sudah diklaim"], ["collection", "Koleksi saya"],
];
const WARN = { needs_card: "Perlu kartu", identity_verify: "Verifikasi identitas",
  auto_renew: "Perpanjangan otomatis", region_lock: "Wilayah tertentu",
  new_user_only: "Pengguna baru" };
const VER = { terverifikasi: "TERVERIFIKASI", sebagian: "SEBAGIAN",
  belum: "BELUM TERVERIFIKASI" };
let sections = {}, current = "today";

const $ = (s) => document.querySelector(s);
const safeUrl = (u) => /^https?:\/\//i.test(String(u ?? "")) ? esc(u) : "#";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function countdown(deadline) {
  if (!deadline) return "";
  const ms = new Date(deadline) - Date.now();
  if (ms <= 0) return "kedaluwarsa";
  const d = Math.floor(ms / 864e5), h = Math.floor(ms / 36e5) % 24,
        m = Math.floor(ms / 6e4) % 60;
  return d > 0 ? `sisa ${d}h ${h}j` : `sisa ${h}j ${String(m).padStart(2, "0")}m`;
}

function price(o) {
  if (o.price_original == null) return "";
  const cur = esc(o.currency || "USD");
  return `<div class="price"><s>${cur} ${o.price_original.toFixed(2)}</s>
    → <b>${cur} ${(o.price_promo || 0).toFixed(2)}</b></div>`;
}

function card(o) {
  const warns = Object.entries(o.warnings || {})
    .filter(([, v]) => v).map(([k]) => `<span class="warn">${WARN[k] || k}</span>`).join("");
  return `<article class="card">
    <div class="row"><span class="rank rank-${esc(o.rank)}">${esc(o.rank)}</span>
      <span class="cat">${esc(o.category_label)}</span>
      <span class="ver ver-${esc(o.verification_status || "belum")}">${
        VER[o.verification_status] || VER.belum}</span>
      ${o.deadline ? `<span class="countdown" data-dl="${esc(o.deadline)}">${countdown(o.deadline)}</span>` : ""}
    </div>
    <h2>${esc(o.title)}</h2>
    ${price(o)}
    ${o.description ? `<p class="desc">${esc(o.description)}</p>` : ""}
    ${o.requirements ? `<p class="req">Syarat: ${esc(o.requirements)}</p>` : ""}
    ${(o.claim_steps || []).length ? `<ol class="steps">${o.claim_steps
      .map((st) => `<li>${esc(st)}</li>`).join("")}</ol>` : ""}
    ${(o.verification_evidence || []).length ? `<p class="req">Bukti cek: ${
      esc(o.verification_evidence.join("; "))}</p>` : ""}
    ${warns ? `<div class="warns">${warns}</div>` : ""}
    <p class="req">Sumber: ${esc(o.source)} · update ${esc((o.last_seen || "").slice(0, 10))}</p>
    <div class="actions">
      <a class="claim" href="${safeUrl(o.claim_url || o.url)}" target="_blank" rel="noopener noreferrer">Klaim resmi</a>
      <button type="button" data-act="collected" data-id="${esc(o.id)}"
        aria-pressed="${!!o.collected}">${o.collected ? "Terkoleksi" : "Koleksi"}</button>
      <button type="button" data-act="claimed" data-id="${esc(o.id)}"
        aria-pressed="${!!o.claimed}">${o.claimed ? "Sudah diklaim" : "Tandai klaim"}</button>
    </div>
  </article>`;
}

function render() {
  const q = $("#q").value.trim().toLowerCase(), cat = $("#cat").value;
  let items = sections[current] || [];
  if (cat) items = items.filter((o) => o.category === cat);
  if (q) items = items.filter((o) =>
    (o.title + " " + o.description).toLowerCase().includes(q));
  $("#list").innerHTML = items.length ? items.map(card).join("")
    : `<div class="empty">Tidak ada penawaran di bagian ini.
       Jalankan scan, atau longgarkan filter.</div>`;
  document.querySelectorAll("#tabs button").forEach((b) =>
    b.setAttribute("aria-selected", String(b.dataset.section === current)));
}

async function load() {
  sections = await (await fetch("/api/sections")).json();
  const stats = await (await fetch("/api/stats")).json();
  const active = Object.values(stats.active_by_category).reduce((a, b) => a + b, 0);
  const ver = stats.active_by_verification || {};
  $("#meta").textContent =
    `${active} aktif · S:${stats.active_by_rank.S || 0} A:${stats.active_by_rank.A || 0} ` +
    `B:${stats.active_by_rank.B || 0} C:${stats.active_by_rank.C || 0} · ` +
    `tutor terverifikasi:${ver.terverifikasi || 0} sebagian:${ver.sebagian || 0} ` +
    `belum:${ver.belum || 0}`;
  $("#tabs").innerHTML = SECTIONS.map(([key, label]) =>
    `<button type="button" data-section="${key}">${label} (${(sections[key] || []).length})</button>`
  ).join("");
  const cats = [...new Map(Object.values(sections).flat()
    .map((o) => [o.category, o.category_label])).entries()];
  $("#cat").innerHTML = '<option value="">Semua kategori</option>' +
    cats.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("");
  if (!(sections[current] || []).length && (sections.big || []).length) current = "big";
  render();
}

$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-section]");
  if (b) { current = b.dataset.section; render(); }
});
$("#q").addEventListener("input", render);
$("#cat").addEventListener("change", render);
$("#list").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-act]");
  if (!b) return;
  const pressed = b.getAttribute("aria-pressed") === "true";
  await fetch("/api/state", { method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ offer_id: b.dataset.id, [b.dataset.act]: !pressed }) });
  load();
});
$("#scan").addEventListener("click", async (e) => {
  e.target.disabled = true; e.target.textContent = "Memindai…";
  await fetch("/api/scan", { method: "POST",
    headers: { "Content-Type": "application/json" }, body: "{}" });
  e.target.disabled = false; e.target.textContent = "Scan sekarang";
  load();
});
setInterval(() => document.querySelectorAll(".countdown").forEach(
  (el) => { el.textContent = countdown(el.dataset.dl); }), 60000);
load();
