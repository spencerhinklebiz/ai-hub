// Shared helpers for the shop and admin pages.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let MONEY = { sym: '₡', dec: 0 };
function setMoney(settings) { MONEY = { sym: settings.currency_symbol || '', dec: Number(settings.currency_decimals) || 0 }; }
function money(n) {
  return MONEY.sym + Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: MONEY.dec, maximumFractionDigits: MONEY.dec });
}
function niceDate(iso, opts = { weekday: 'long', month: 'long', day: 'numeric' }) {
  if (!iso) return '';
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-US', opts);
}
function qtyText(q) { return Number.isInteger(q) ? String(q) : String(+q.toFixed(2)); }
// WhatsApp click-to-chat link. Numbers without a country code are treated as Costa Rican (+506).
function waLink(phone, text) {
  let d = String(phone || '').replace(/\D/g, '');
  if (d.length === 8) d = '506' + d;
  return `https://wa.me/${d}?text=${encodeURIComponent(text)}`;
}
async function api(url, opts = {}) {
  const r = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...opts,
    body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.error || 'Something went wrong. Please try again.'); e.status = r.status; throw e; }
  return data;
}
