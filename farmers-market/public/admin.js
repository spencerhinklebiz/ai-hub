let B = null;          // bootstrap: settings, locations, vendors, products, dates
let ORDERS = [];
let POS = new Map();   // vendor_id -> order to that farm for the selected market day
let tab = location.hash.slice(1) || 'orders';
if (tab === 'pickup') tab = 'market';
// Which location the packer / market-day person is working on, remembered on this device.
let pickLoc = localStorage.getItem('fm_loc') || 'all';

const show = (id, on) => $(id).classList.toggle('hidden', !on);

async function boot() {
  try { B = await api('/api/admin/bootstrap'); }
  catch (e) { if (e.status === 401) { show('#login', true); show('#app', false); return; } throw e; }
  show('#login', false); show('#app', true); show('#logout', true);
  setMoney(B.settings);
  $('#mName').textContent = B.settings.market_name;
  renderDates();
  await loadOrders();
}

function renderDates() {
  const cur = $('#date').value || B.settings.next_pickup_date;
  const dates = new Map(B.dates.map(d => [d.pickup_date, d.n]));
  if (!dates.has(B.settings.next_pickup_date)) dates.set(B.settings.next_pickup_date, 0);
  $('#date').innerHTML = [...dates.entries()].sort((a, b) => b[0].localeCompare(a[0])).map(([d, n]) =>
    `<option value="${d}" ${d === cur ? 'selected' : ''}>${niceDate(d, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })} · ${n} order${n === 1 ? '' : 's'}${d === B.settings.next_pickup_date ? ' (next)' : ''}</option>`).join('');
}

async function loadOrders() {
  const d = encodeURIComponent($('#date').value);
  const [orders, pos] = await Promise.all([api('/api/admin/orders?date=' + d), api('/api/admin/purchase-orders?date=' + d)]);
  ORDERS = orders; POS = new Map(pos.map(po => [po.vendor_id, po]));
  render();
}
const live = () => ORDERS.filter(o => o.status !== 'cancelled');
const vendorName = id => B.vendors.find(v => v.id === id)?.name || 'Unknown farm';

function render() {
  $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  show('#dateBar', ['orders', 'farms', 'packing', 'market'].includes(tab));
  ({ orders: renderOrders, farms: renderFarms, packing: renderPacking, market: renderMarket,
     catalog: renderCatalog, settings: renderSettings }[tab] || renderOrders)();
}
$('#tabs').onclick = e => { const b = e.target.closest('[data-tab]'); if (!b) return; tab = b.dataset.tab; location.hash = tab; render(); };
$('#date').onchange = loadOrders;
$('#refresh').onclick = async () => { B = await api('/api/admin/bootstrap'); renderDates(); loadOrders(); };

function payPill(o) {
  if (o.amount_paid >= o.total - 0.001) return '<span class="pill paid">Paid</span>';
  if (o.amount_paid > 0) return `<span class="pill due">Paid ${money(o.amount_paid)}</span>`;
  if (o.deposit_due > 0) return `<span class="pill due">Awaiting SINPE ${money(o.deposit_due)}</span>`;
  return '<span class="pill">Pay at pickup</span>';
}
function statusPill(o) {
  return o.status === 'picked_up' ? '<span class="pill done">Picked up</span>'
    : o.status === 'cancelled' ? '<span class="pill cancel">Cancelled</span>'
    : o.packed_at ? '<span class="pill packed">Packed</span>' : '<span class="pill">Not packed</span>';
}
const byName = (a, b) => a.customer_name.localeCompare(b.customer_name);

// Location chooser shared by Packing and Market day. allowAll: offer "All locations".
function locChooser(allowAll) {
  const counts = id => live().filter(o => id === 'all' || o.location_id === id).length;
  const opts = (allowAll ? [['all', 'All locations']] : []).concat(B.locations.map(l => [String(l.id), l.name]));
  return `<div class="chips no-print" style="margin-bottom:14px">${opts.map(([id, n]) =>
    `<button class="chip ${pickLoc === id ? 'on' : ''}" data-loc="${id}">${esc(n)} · ${counts(id === 'all' ? 'all' : Number(id))}</button>`).join('')}</div>`;
}
$('#view').addEventListener('click', e => {
  const c = e.target.closest('[data-loc]'); if (!c) return;
  pickLoc = c.dataset.loc; localStorage.setItem('fm_loc', pickLoc); render();
});

// ---------- Orders ----------
function renderOrders() {
  const L = live();
  const sum = (arr, f) => arr.reduce((t, o) => t + f(o), 0);
  const total = sum(L, o => o.total), paid = sum(L, o => o.amount_paid);
  $('#view').innerHTML = `
    <div class="stats">
      <div class="stat"><span class="muted">Orders</span><b>${L.length}</b></div>
      <div class="stat"><span class="muted">Total sales</span><b>${money(total)}</b></div>
      <div class="stat"><span class="muted">Paid so far</span><b>${money(paid)}</b></div>
      <div class="stat"><span class="muted">Still to collect</span><b>${money(total - paid)}</b></div>
    </div>
    ${ORDERS.length ? B.locations.map(l => {
      const os = ORDERS.filter(o => o.location_id === l.id).sort(byName);
      if (!os.length) return '';
      const lv = os.filter(o => o.status !== 'cancelled');
      return `<h2 class="loc-head"><span>${esc(l.name)}</span><span class="muted">${lv.length} order${lv.length === 1 ? '' : 's'} · ${money(sum(lv, o => o.total))}</span></h2>
        ${os.map(orderCard).join('')}`;
    }).join('') : '<p class="muted">No orders for this market day yet.</p>'}`;
}

function orderCard(o) {
  const msg = `Hi ${o.customer_name}! Your order ${o.code} is ready for pickup at ${o.location_name}. Total: ${money(o.total)}${o.amount_paid ? `, left to pay: ${money(Math.max(0, o.total - o.amount_paid))}` : ''}.`;
  return `<details class="order" data-id="${o.id}">
    <summary>
      <strong style="font-family:monospace">${esc(o.code)}</strong>
      <strong>${esc(o.customer_name)}</strong>
      ${payPill(o)} ${statusPill(o)}
      <span style="margin-left:auto;font-weight:700">${money(o.total)}</span>
    </summary>
    <div class="body">
      <p class="muted" style="margin-top:0">${esc(o.phone)}${o.email ? ' · ' + esc(o.email) : ''} · placed ${new Date(o.created_at).toLocaleString('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit' })}</p>
      <table>${o.items.map(i => `<tr><td>${qtyText(i.qty)} × ${esc(i.product_name)} <span class="muted">(${esc(i.unit)})</span></td>
        <td class="muted">${esc(i.vendor_name || '')}</td><td class="n">${money(i.price * i.qty)}</td></tr>`).join('')}</table>
      ${o.notes ? `<p><strong>Notes:</strong> ${esc(o.notes)}</p>` : ''}
      <div class="bar" style="margin-top:12px">
        <label>Paid <input class="f" style="width:130px;display:inline-block" type="number" min="0" step="any" value="${o.amount_paid}" data-act="paid"></label>
        <button class="btn light small" data-act="fullpaid">Mark fully paid</button>
        <select class="f" style="width:auto" data-act="loc">${B.locations.map(l => `<option value="${l.id}" ${l.id === o.location_id ? 'selected' : ''}>${esc(l.name)}</option>`).join('')}</select>
        ${o.status !== 'picked_up' ? '<button class="btn small" data-act="picked_up">Picked up</button>' : '<button class="btn light small" data-act="new">Undo pickup</button>'}
        ${o.status !== 'cancelled' ? '<button class="btn light small" data-act="cancelled">Cancel order</button>' : '<button class="btn light small" data-act="new">Restore</button>'}
        <a class="btn wa small" target="_blank" href="${waLink(o.phone, msg)}">WhatsApp customer</a>
      </div>
    </div></details>`;
}

async function patchOrder(id, body) {
  await api('/api/admin/orders/' + id, { method: 'PATCH', body });
  const openIds = $$('details.order[open]').map(d => d.dataset.id);
  await loadOrders();
  openIds.forEach(i => { const d = $(`details.order[data-id="${i}"]`); if (d) d.open = true; });
}
$('#view').addEventListener('click', e => {
  const b = e.target.closest('[data-act]'); const card = e.target.closest('[data-id]');
  if (!b || !card || b.tagName !== 'BUTTON') return;
  const o = ORDERS.find(x => x.id === Number(card.dataset.id)); if (!o) return;
  const a = b.dataset.act;
  if (a === 'fullpaid') patchOrder(o.id, { amount_paid: o.total });
  else if (a === 'cancelled' && !confirm(`Cancel order ${o.code} for ${o.customer_name}?`)) return;
  else if (['new', 'picked_up', 'cancelled'].includes(a)) patchOrder(o.id, { status: a });
});
$('#view').addEventListener('change', e => {
  const el = e.target, card = el.closest('[data-id]'); if (!card || !el.dataset.act) return;
  if (el.dataset.act === 'paid') patchOrder(card.dataset.id, { amount_paid: Number(el.value) });
  if (el.dataset.act === 'loc') patchOrder(card.dataset.id, { location_id: Number(el.value) });
});

// ---------- Order from farms ----------
// Customer quantities come live from orders; the office adds extras, places the order,
// then tracks it: sent -> confirmed by farmer -> received (with what actually arrived).
const lineKey = i => i.product_id ? 'p' + i.product_id : i.product_name + '|' + i.unit;
function farmTotals() {
  const farms = new Map(); // vendor_id -> Map(key -> {key, product_id, name, unit, total, byLoc})
  for (const o of live()) for (const i of o.items) {
    if (!farms.has(i.vendor_id)) farms.set(i.vendor_id, new Map());
    const f = farms.get(i.vendor_id), key = lineKey(i);
    const row = f.get(key) || { key, product_id: i.product_id, name: i.product_name, unit: i.unit, total: 0, byLoc: {} };
    row.total += i.qty;
    row.byLoc[o.location_id] = (row.byLoc[o.location_id] || 0) + i.qty;
    f.set(key, row);
  }
  return farms;
}
// Everything known about one farm's order: customer demand merged with the office's saved order.
function farmOrder(vid, totals = farmTotals()) {
  const po = POS.get(vid) || { vendor_id: vid, status: 'draft', lines: [], notes: '' };
  const cust = totals.get(vid) || new Map();
  const saved = new Map(po.lines.map(l => [l.key, l]));
  const keys = [...new Set([...cust.keys(), ...saved.keys()])];
  const lines = keys.map(k => {
    const c = cust.get(k), l = saved.get(k) || {};
    const customers = c?.total || 0, extra = l.extra || 0;
    return { key: k, product_id: c?.product_id ?? l.product_id, name: c?.name ?? l.name, unit: c?.unit ?? l.unit,
      byLoc: c?.byLoc || {}, customers, extra, qty: customers + extra, sent: l.sent ?? null, received: l.received ?? null };
  }).filter(l => l.qty > 0 || l.sent)   // keep lines the farm was told about, even if now zero
    .sort((a, b) => a.name.localeCompare(b.name));
  const changed = po.status !== 'draft' && po.status !== 'received' && lines.some(l => l.qty !== (l.sent || 0));
  return { po, lines, changed };
}
const toStore = lines => lines.map(({ key, product_id, name, unit, extra, sent, received }) => ({ key, product_id, name, unit, extra, sent, received }));
async function savePO(vid, patch) {
  const po = await api('/api/admin/purchase-orders', { method: 'PUT', body: { vendor_id: vid, pickup_date: $('#date').value, ...patch } });
  POS.set(vid, po);
  if (tab === 'farms') renderFarms();
  return po;
}

function farmMessage(vendor, { lines, po }) {
  const date = niceDate($('#date').value);
  const list = lines.filter(l => l.qty > 0).map(l => `• ${qtyText(l.qty)} × ${l.name} (${l.unit})`).join('\n');
  const locs = B.locations.map(loc => {
    const items = lines.filter(l => l.byLoc[loc.id]).map(l => `${qtyText(l.byLoc[loc.id])} × ${l.name}`);
    return items.length ? `${loc.name}: ${items.join(', ')}` : null;
  }).filter(Boolean);
  const extras = lines.filter(l => l.extra > 0).map(l => `${qtyText(l.extra)} × ${l.name}`);
  return `Hi ${vendor.name}! Here is the ${B.settings.market_name} order for ${date}:\n\n${list}` +
    (locs.length ? `\n\nBy pickup location:\n${locs.join('\n')}` : '') +
    (extras.length ? `\nExtra for the market: ${extras.join(', ')}` : '') +
    (po.notes ? `\n\nNote: ${po.notes}` : '') + `\n\nThank you! Please reply to confirm.`;
}
function updateMessage(vendor, { lines }) {
  const diffs = lines.filter(l => l.qty !== (l.sent || 0)).map(l =>
    `• ${l.name}: ${l.qty ? `now ${qtyText(l.qty)}` : 'cancel, none needed'} (was ${qtyText(l.sent || 0)})`);
  const all = lines.filter(l => l.qty > 0).map(l => `• ${qtyText(l.qty)} × ${l.name} (${l.unit})`);
  return `Hi ${vendor.name}, a change to our order for ${niceDate($('#date').value)}:\n\n${diffs.join('\n')}\n\nNew full order:\n${all.join('\n')}\n\nThank you!`;
}
const when = iso => iso ? new Date(iso).toLocaleString('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '';
function poPill(po) {
  return po.status === 'sent' ? `<span class="pill due">Ordered ${when(po.sent_at)}</span>`
    : po.status === 'confirmed' ? `<span class="pill paid">Confirmed by farm</span>`
    : po.status === 'received' ? `<span class="pill done">Received ${when(po.received_at)}</span>`
    : '<span class="pill">Not ordered yet</span>';
}

function renderFarms() {
  const totals = farmTotals();
  const vids = B.vendors.filter(v => totals.has(v.id) || POS.has(v.id)).map(v => v.id);
  const all = vids.map(id => farmOrder(id, totals));
  const count = st => all.filter(f => f.po.status === st).length;
  const others = B.vendors.filter(v => v.active && !vids.includes(v.id));
  $('#view').innerHTML = (vids.length ? `
    <div class="stats no-print">
      <div class="stat"><span class="muted">Not ordered yet</span><b>${count('draft')}</b></div>
      <div class="stat"><span class="muted">Waiting for farmer</span><b>${count('sent')}</b></div>
      <div class="stat"><span class="muted">Confirmed</span><b>${count('confirmed')}</b></div>
      <div class="stat"><span class="muted">Received</span><b>${count('received')}</b></div>
    </div>
    ${all.some(f => f.changed) ? '<div class="notice">Customers changed some orders after you ordered from the farm. Look for “Send update” below.</div>' : ''}
    ${vids.map((vid, n) => farmCard(B.vendors.find(v => v.id === vid), all[n])).join('')}`
    : '<p class="muted">No customer orders for this market day yet. You can still order from a farm below.</p>') +
    (others.length ? `<div class="sheet-card no-print"><strong>Order from another farm</strong>
      <div class="bar" style="margin:8px 0 0"><select class="f" style="width:auto" id="otherFarm">${others.map(v => `<option value="${v.id}">${esc(v.name)}</option>`).join('')}</select>
      <button class="btn light small" data-po-new>Start an order</button></div></div>` : '');
}

function farmCard(v, f) {
  const { po, lines, changed } = f, st = po.status;
  const editable = st !== 'received';
  const showSent = st !== 'draft', showRec = st === 'confirmed' || st === 'received';
  const msg = farmMessage(v, f);
  const unlisted = B.products.filter(p => p.vendor_id === v.id && p.active && !lines.some(l => l.key === 'p' + p.id));
  const short = lines.filter(l => l.received !== null && l.received < (l.sent ?? l.qty));
  const locText = l => B.locations.filter(x => l.byLoc[x.id]).map(x => `${esc(x.name)} ${qtyText(l.byLoc[x.id])}`).join(' · ');
  let actions = '';
  if (st === 'draft') actions = (v.phone
      ? `<a class="btn wa" target="_blank" href="${waLink(v.phone, msg)}" data-po-place>Place order on WhatsApp</a>`
      : '<span class="notice" style="margin:0">Add this farm’s WhatsApp number in “Products &amp; farms” to order in one tap.</span>') +
    `<button class="btn light" data-po-place>Mark as ordered</button><button class="btn light" data-copy="${esc(msg)}">Copy message</button>`;
  else if (st === 'sent') actions = `<button class="btn" data-po-status="confirmed">Farmer confirmed</button><button class="btn light" data-po-status="draft">Back to not ordered</button>`;
  else if (st === 'confirmed') actions = `<button class="btn" data-po-receive>Delivery received</button><button class="btn light" data-po-status="sent">Not confirmed yet</button>`;
  else actions = `<button class="btn light" data-po-status="confirmed">Reopen delivery</button>`;
  if (changed) {
    const up = updateMessage(v, f);
    actions = (v.phone ? `<a class="btn accent" target="_blank" href="${waLink(v.phone, up)}" data-po-update>Send update on WhatsApp</a>` : '') +
      `<button class="btn light" data-po-update data-copy="${esc(up)}">${v.phone ? 'Copy update' : 'Copy update and mark sent'}</button>` + actions;
  }
  return `<div class="sheet-card" data-vid="${v.id}">
    <h2><span>${esc(v.name)}</span><span>${poPill(po)}</span></h2>
    ${changed ? '<div class="notice">Customer orders changed since this was sent. Rows in orange are different from what the farm has.</div>' : ''}
    <table>
      <tr><th>Product</th><th class="n">Customers</th><th class="n">Extra</th><th class="n">To order</th>
        ${showSent ? '<th class="n">Ordered</th>' : ''}${showRec ? '<th class="n">Arrived</th>' : ''}</tr>
      ${lines.map(l => `<tr data-key="${esc(l.key)}" class="${showSent && st !== 'received' && l.qty !== (l.sent || 0) ? 'diff' : ''}">
        <td><strong>${esc(l.name)}</strong> <span class="muted">(${esc(l.unit)})</span>${locText(l) ? `<div class="muted small">${locText(l)}</div>` : ''}</td>
        <td class="n">${l.customers ? qtyText(l.customers) : '–'}</td>
        <td class="n">${editable ? `<input class="qin" type="number" min="0" step="any" value="${l.extra || ''}" placeholder="0" data-po-extra>` : (l.extra ? qtyText(l.extra) : '–')}</td>
        <td class="n"><strong>${qtyText(l.qty)}</strong></td>
        ${showSent ? `<td class="n">${l.sent === null ? '–' : qtyText(l.sent)}</td>` : ''}
        ${showRec ? `<td class="n">${st === 'confirmed' ? `<input class="qin" type="number" min="0" step="any" value="${l.received ?? ''}" placeholder="${qtyText(l.sent ?? l.qty)}" data-po-rec>`
          : `<span class="${l.received < (l.sent ?? l.qty) ? 'short' : ''}">${qtyText(l.received ?? 0)}</span>`}</td>` : ''}
      </tr>`).join('')}
    </table>
    ${st === 'received' && short.length ? `<div class="notice"><strong>Arrived short:</strong> ${short.map(l => {
      const who = live().filter(o => o.items.some(i => lineKey(i) === l.key)).map(o => `${esc(o.customer_name)} (${esc(o.location_name)})`);
      return `${esc(l.name)}, ${qtyText(l.received)} of ${qtyText(l.sent ?? l.qty)} arrived${who.length ? `. Ordered by ${who.join(', ')}` : ''}`;
    }).join('<br>')}</div>` : ''}
    <div class="bar no-print" style="margin:10px 0 0">
      ${editable && unlisted.length ? `<select class="f" style="width:auto" data-po-addsel>${unlisted.map(p => `<option value="${p.id}">${esc(p.name)} (${esc(p.unit)})</option>`).join('')}</select>
        <button class="btn light small" data-po-add>Add extra</button>` : ''}
      ${editable ? `<input class="f" style="flex:1;min-width:200px" placeholder="Note to the farmer (optional)" value="${esc(po.notes)}" data-po-note>` : ''}
    </div>
    <div class="actions" style="margin-top:12px">${actions}</div>
  </div>`;
}

$('#view').addEventListener('change', e => {
  const card = e.target.closest('[data-vid]'); if (!card || tab !== 'farms') return;
  const vid = Number(card.dataset.vid), f = farmOrder(vid);
  if (e.target.matches('[data-po-extra]')) {
    const l = f.lines.find(x => x.key === e.target.closest('[data-key]').dataset.key);
    l.extra = Math.max(0, Number(e.target.value) || 0);
    savePO(vid, { lines: toStore(f.lines) });
  } else if (e.target.matches('[data-po-note]')) savePO(vid, { notes: e.target.value });
});
$('#view').addEventListener('click', e => {
  if (tab !== 'farms') return;
  if (e.target.closest('[data-po-new]')) return savePO(Number($('#otherFarm').value), { lines: [] });
  const card = e.target.closest('[data-vid]'); if (!card) return;
  const vid = Number(card.dataset.vid), f = farmOrder(vid);
  // Use what is typed on screen, even if it has not been saved yet.
  $$('[data-po-extra]', card).forEach(i => {
    const l = f.lines.find(x => x.key === i.closest('[data-key]').dataset.key);
    if (l) { l.extra = Math.max(0, Number(i.value) || 0); l.qty = l.customers + l.extra; }
  });
  const note = card.querySelector('[data-po-note]'); if (note) f.po.notes = note.value;
  const markSent = () => toStore(f.lines.map(l => ({ ...l, sent: l.qty })));
  if (e.target.closest('[data-po-place]')) {
    if (!f.lines.some(l => l.qty > 0)) { e.preventDefault(); return alert('Nothing to order from this farm yet.'); }
    savePO(vid, { status: 'sent', lines: markSent(), notes: f.po.notes });   // the WhatsApp link still opens
  } else if (e.target.closest('[data-po-update]')) savePO(vid, { lines: markSent() });
  else if (e.target.closest('[data-po-status]')) savePO(vid, { status: e.target.closest('[data-po-status]').dataset.poStatus });
  else if (e.target.closest('[data-po-add]')) {
    const p = B.products.find(x => x.id === Number(card.querySelector('[data-po-addsel]').value));
    f.lines.push({ key: 'p' + p.id, product_id: p.id, name: p.name, unit: p.unit, extra: 1, sent: null, received: null });
    savePO(vid, { lines: toStore(f.lines) });
  } else if (e.target.closest('[data-po-receive]')) {
    const got = new Map($$('[data-po-rec]', card).map(i => [i.closest('[data-key]').dataset.key, i.value]));
    const lines = f.lines.map(l => ({ ...l, received: got.get(l.key) === '' || got.get(l.key) === undefined ? (l.sent ?? l.qty) : Number(got.get(l.key)) }));
    savePO(vid, { status: 'received', lines: toStore(lines) });
  }
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-copy]'); if (!b) return;
  try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = 'Copied ✓'; }
  catch { prompt('Copy this message:', b.dataset.copy); }
});

// ---------- Packing ----------
// Item ticks are a packer's working marks, kept on this device; "Packed" is saved for everyone.
const ticks = id => new Set(JSON.parse(localStorage.getItem('fm_tick_' + id) || '[]'));
function setTick(id, itemId, on) {
  const t = ticks(id); on ? t.add(itemId) : t.delete(itemId);
  localStorage.setItem('fm_tick_' + id, JSON.stringify([...t]));
}
function renderPacking() {
  const L = live().filter(o => o.status !== 'picked_up' || o.packed_at)
    .filter(o => pickLoc === 'all' || o.location_id === Number(pickLoc));
  const order = (a, b) => (a.location_id - b.location_id) || byName(a, b);
  const todo = L.filter(o => !o.packed_at).sort(order), done = L.filter(o => o.packed_at).sort(order);
  const pct = L.length ? Math.round(done.length / L.length * 100) : 0;
  const card = o => {
    const t = ticks(o.id), all = o.items.every(i => t.has(i.id));
    return `<div class="pack ${o.packed_at ? 'is-packed' : ''}" data-id="${o.id}">
      <div class="pack-head">
        <strong style="font-size:1.15rem">${esc(o.customer_name)}</strong>
        <span class="muted" style="font-family:monospace">${esc(o.code)}</span>
        <span class="pill">${esc(o.location_name)}</span>
        <span style="margin-left:auto" class="muted">${o.items.length} item${o.items.length === 1 ? '' : 's'}</span>
      </div>
      ${o.notes ? `<div class="pack-note">Note: ${esc(o.notes)}</div>` : ''}
      ${o.packed_at ? '' : o.items.map(i => `<label class="tick"><input type="checkbox" data-tick="${i.id}" ${t.has(i.id) ? 'checked' : ''}>
        <span><strong>${qtyText(i.qty)} ×</strong> ${esc(i.product_name)} <span class="muted">(${esc(i.unit)} · ${esc(i.vendor_name || '')})</span></span></label>`).join('')}
      <div class="actions" style="margin-top:10px">
        ${o.packed_at ? `<span class="pill packed">Packed ✓</span><button class="btn light small" data-pack="0">Undo</button>`
          : `<button class="btn ${all ? 'accent' : 'light'}" data-pack="1">Mark packed</button>`}
      </div></div>`;
  };
  $('#view').innerHTML = locChooser(true) + (L.length ? `
    <div class="progress"><div style="width:${pct}%"></div></div>
    <p><strong>${done.length} of ${L.length} packed</strong>${todo.length ? '' : ' · all done'}</p>
    ${todo.map(card).join('')}
    ${done.length ? `<h2 class="loc-head"><span>Packed</span></h2>${done.map(card).join('')}` : ''}`
    : '<p class="muted">No orders to pack here.</p>');
}
$('#view').addEventListener('change', e => {
  const c = e.target.closest('[data-tick]'); if (!c) return;
  const id = Number(c.closest('[data-id]').dataset.id);
  setTick(id, Number(c.dataset.tick), c.checked);
  renderPacking();
});
$('#view').addEventListener('click', async e => {
  const b = e.target.closest('[data-pack]'); if (!b) return;
  const id = Number(b.closest('[data-id]').dataset.id);
  const o = ORDERS.find(x => x.id === id);
  if (b.dataset.pack === '1' && !o.items.every(i => ticks(id).has(i.id))
      && !confirm(`Not every item is ticked for ${o.customer_name}. Mark packed anyway?`)) return;
  b.disabled = true;
  await patchOrder(id, { packed: b.dataset.pack === '1' });
});

// ---------- Market day (one location at a time) ----------
function renderMarket() {
  if (pickLoc === 'all' || !B.locations.some(l => String(l.id) === pickLoc)) pickLoc = String(B.locations[0]?.id);
  const l = B.locations.find(x => String(x.id) === pickLoc);
  const os = live().filter(o => o.location_id === l.id).sort(byName);
  const waiting = os.filter(o => o.status !== 'picked_up'), gone = os.filter(o => o.status === 'picked_up');
  const due = waiting.reduce((t, o) => t + Math.max(0, o.total - o.amount_paid), 0);
  const row = o => `<div class="cust" data-id="${o.id}">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <strong style="font-size:1.1rem">${esc(o.customer_name)}</strong>
      <span class="muted" style="font-family:monospace">${esc(o.code)}</span>
      <span class="muted">${esc(o.phone)}</span>
      ${payPill(o)} ${statusPill(o)}
      <span style="margin-left:auto"><strong>${o.amount_paid >= o.total ? 'Paid' : 'Collect ' + money(o.total - o.amount_paid)}</strong></span>
      ${o.status !== 'picked_up' ? '<button class="btn small" data-act="picked_up">Picked up</button>' : '<button class="btn light small" data-act="new">Undo</button>'}
    </div>
    <ul>${o.items.map(i => `<li>${qtyText(i.qty)} × ${esc(i.product_name)} <span class="muted">(${esc(i.unit)})</span></li>`).join('')}</ul>
    ${o.notes ? `<div class="muted">Notes: ${esc(o.notes)}</div>` : ''}
  </div>`;
  $('#view').innerHTML = locChooser(false) + `<div class="sheet-card">
    <h2><span>${esc(l.name)}</span><span class="muted" style="font-size:1rem">${niceDate($('#date').value)} · ${waiting.length} to hand out · ${money(due)} to collect</span></h2>
    ${os.length ? waiting.map(row).join('') + (gone.length ? `<h3 class="muted no-print" style="margin-top:16px">Picked up (${gone.length})</h3>` + gone.map(row).join('') : '')
      : '<p class="muted">No orders for this location yet.</p>'}
  </div>`;
}

// ---------- Catalog ----------
function renderCatalog() {
  $('#view').innerHTML = `
    <p class="muted">Changes save as soon as you leave a box. Untick “For sale” to hide a product or farm without deleting it.</p>
    ${B.vendors.map(v => `
      <div class="sheet-card cat">
        <table data-table="vendors" data-row='${JSON.stringify({ id: v.id })}'>
          <tr><th>Farm name</th><th>WhatsApp / phone</th><th>Description</th><th>For sale</th></tr>
          <tr><td><input data-k="name" value="${esc(v.name)}"></td><td><input data-k="phone" value="${esc(v.phone)}" placeholder="8888 8888"></td>
            <td><input data-k="description" value="${esc(v.description)}"></td><td><input type="checkbox" data-k="active" ${v.active ? 'checked' : ''} style="width:auto"></td></tr>
        </table>
        <table style="margin-top:10px">
          <tr><th>Product</th><th>Unit</th><th>Price</th><th>Description</th><th>For sale</th></tr>
          ${B.products.filter(p => p.vendor_id === v.id).map(p => productRow(p)).join('')}
          ${productRow({ vendor_id: v.id, name: '', unit: 'each', price: '', description: '', active: 1 })}
        </table>
      </div>`).join('')}
    <div class="sheet-card cat">
      <h2>Add a farm</h2>
      <table data-table="vendors" data-row='{}'><tr>
        <td><input data-k="name" placeholder="Farm name"></td><td><input data-k="phone" placeholder="WhatsApp number"></td>
        <td><input data-k="description" placeholder="Short description (optional)"></td></tr></table>
    </div>
    <div class="sheet-card cat">
      <h2>Pickup locations</h2>
      <table><tr><th>Name</th><th>Details shown to customers (place, time)</th><th>Active</th></tr>
      ${B.locations.map(l => `<tbody data-table="locations" data-row='${JSON.stringify({ id: l.id, sort: l.sort })}'><tr>
        <td><input data-k="name" value="${esc(l.name)}"></td><td><input data-k="details" value="${esc(l.details)}" placeholder="e.g. Saturday 9–12, next to the bakery"></td>
        <td><input type="checkbox" data-k="active" ${l.active ? 'checked' : ''} style="width:auto"></td></tr></tbody>`).join('')}
      <tbody data-table="locations" data-row='{"sort":99}'><tr><td><input data-k="name" placeholder="Add a location"></td><td><input data-k="details"></td><td></td></tr></tbody>
      </table>
    </div>`;
}
function productRow(p) {
  const row = p.id ? { id: p.id, vendor_id: p.vendor_id, sort: p.sort } : { vendor_id: p.vendor_id };
  return `<tbody data-table="products" data-row='${JSON.stringify(row)}'><tr>
    <td><input data-k="name" value="${esc(p.name)}" placeholder="${p.id ? '' : '+ Add a product'}"></td>
    <td><input data-k="unit" value="${esc(p.unit)}" style="max-width:110px"></td>
    <td><input data-k="price" type="number" min="0" step="any" value="${p.price}" style="max-width:120px"></td>
    <td><input data-k="description" value="${esc(p.description)}"></td>
    <td><input type="checkbox" data-k="active" ${p.active ? 'checked' : ''} style="width:auto"></td></tr></tbody>`;
}
$('#view').addEventListener('change', async e => {
  const box = e.target.closest('[data-table]'); if (!box || tab !== 'catalog') return;
  const body = JSON.parse(box.dataset.row);
  $$('[data-k]', box).forEach(i => body[i.dataset.k] = i.type === 'checkbox' ? (i.checked ? 1 : 0) : i.value);
  if (!String(body.name || '').trim()) return;   // wait until a name is typed
  try {
    const { id } = await api('/api/admin/' + box.dataset.table, { method: 'POST', body });
    const isNew = !body.id;
    body.id = id; box.dataset.row = JSON.stringify(body);
    e.target.style.background = '#e6f5ea'; setTimeout(() => e.target.style.background = '', 700);
    if (isNew) { B = await api('/api/admin/bootstrap'); renderCatalog(); }
    else B = await api('/api/admin/bootstrap');
  } catch (ex) { alert(ex.message); }
});

// ---------- Settings ----------
const SETTINGS_FIELDS = [
  ['market_name', 'Market name'], ['tagline', 'Line under the name'],
  ['next_pickup_date', 'Next market day (new orders go to this day)', 'date'],
  ['orders_open', 'Taking orders', 'yesno'], ['cutoff_note', 'Order deadline note shown to customers'],
  ['currency_symbol', 'Currency symbol (₡ or $)'], ['currency_decimals', 'Decimals in prices (0 for colones, 2 for dollars)', 'number'],
  ['sinpe_number', 'SINPE Móvil number (leave blank to only offer pay at pickup)'], ['sinpe_name', 'Name on the SINPE account'],
  ['deposit_percent', 'Deposit percent customers can pay up front (0 = no deposit option)', 'number'],
  ['allow_full_prepay', 'Let customers pay in full up front', 'yesno'],
];
function renderSettings() {
  const s = B.settings;
  $('#view').innerHTML = `<form id="setForm" class="sheet-card" style="max-width:640px">
    ${SETTINGS_FIELDS.map(([k, label, type]) => `<label class="f" for="s_${k}">${label}</label>${type === 'yesno'
      ? `<select class="f" id="s_${k}" name="${k}"><option value="1" ${s[k] === '1' ? 'selected' : ''}>Yes</option><option value="0" ${s[k] !== '1' ? 'selected' : ''}>No</option></select>`
      : `<input class="f" id="s_${k}" name="${k}" type="${type || 'text'}" value="${esc(s[k])}">`}`).join('')}
    <p><button class="btn">Save settings</button> <span id="setMsg" class="muted"></span></p>
    <p class="muted">Weekly routine: after the market, set the next market day here. Orders already placed stay on their own day.</p>
  </form>`;
  $('#setForm').onsubmit = async e => {
    e.preventDefault();
    B.settings = await api('/api/admin/settings', { method: 'PUT', body: Object.fromEntries(new FormData(e.target)) });
    setMoney(B.settings); $('#mName').textContent = B.settings.market_name;
    $('#setMsg').textContent = 'Saved ✓'; renderDates();
  };
}

// ---------- Login ----------
$('#loginForm').onsubmit = async e => {
  e.preventDefault();
  try { await api('/api/admin/login', { method: 'POST', body: { password: $('#pw').value } }); boot(); }
  catch (ex) { $('#loginErr').textContent = ex.message; show('#loginErr', true); }
};
$('#logout').onclick = async () => { await api('/api/admin/logout', { method: 'POST' }); location.reload(); };

boot();
