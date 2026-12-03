let B = null;          // bootstrap: settings, locations, vendors, products, dates
let ORDERS = [];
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
  ORDERS = await api('/api/admin/orders?date=' + encodeURIComponent($('#date').value));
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

// ---------- Farm orders (one per vendor) ----------
function farmTotals() {
  const farms = new Map(); // vendor_id -> Map(key -> {name, unit, total, byLoc:{locId: qty}, value})
  for (const o of live()) for (const i of o.items) {
    if (!farms.has(i.vendor_id)) farms.set(i.vendor_id, new Map());
    const key = i.product_name + '|' + i.unit;
    const f = farms.get(i.vendor_id);
    const row = f.get(key) || { name: i.product_name, unit: i.unit, total: 0, byLoc: {}, value: 0 };
    row.total += i.qty; row.value += i.qty * i.price;
    row.byLoc[o.location_id] = (row.byLoc[o.location_id] || 0) + i.qty;
    f.set(key, row);
  }
  return farms;
}

function farmMessage(vendor, rows) {
  const date = niceDate($('#date').value);
  const lines = rows.map(r => `• ${qtyText(r.total)} × ${r.name} (${r.unit})`).join('\n');
  const locs = B.locations.map(l => {
    const items = rows.filter(r => r.byLoc[l.id]).map(r => `${qtyText(r.byLoc[l.id])} × ${r.name}`);
    return items.length ? `${l.name}: ${items.join(', ')}` : null;
  }).filter(Boolean).join('\n');
  return `Hi ${vendor.name}! Here is the ${B.settings.market_name} order for ${date}:\n\n${lines}\n\nBy pickup location:\n${locs}\n\nThank you!`;
}

function renderFarms() {
  const farms = farmTotals();
  const vendors = B.vendors.filter(v => farms.has(v.id));
  $('#view').innerHTML = vendors.length ? `
    <p class="muted no-print">One order per farm, added up from every customer order. Tap “Send on WhatsApp” to open a ready-to-send message to that farm.</p>
    ${vendors.map(v => {
      const rows = [...farms.get(v.id).values()].sort((a, b) => a.name.localeCompare(b.name));
      const msg = farmMessage(v, rows);
      return `<div class="sheet-card">
        <h2><span>${esc(v.name)}</span><span class="muted" style="font-size:1rem">${niceDate($('#date').value)}</span></h2>
        <table>
          <tr><th>Product</th><th class="n">Total</th>${B.locations.map(l => `<th class="n">${esc(l.name)}</th>`).join('')}<th class="n">Retail value</th></tr>
          ${rows.map(r => `<tr><td><strong>${esc(r.name)}</strong> <span class="muted">(${esc(r.unit)})</span></td>
            <td class="n"><strong>${qtyText(r.total)}</strong></td>
            ${B.locations.map(l => `<td class="n">${r.byLoc[l.id] ? qtyText(r.byLoc[l.id]) : '–'}</td>`).join('')}
            <td class="n">${money(r.value)}</td></tr>`).join('')}
        </table>
        <div class="actions" style="margin-top:12px">
          ${v.phone ? `<a class="btn wa" target="_blank" href="${waLink(v.phone, msg)}">Send on WhatsApp</a>` : '<span class="notice" style="margin:0">Add this farm’s phone number in “Products &amp; farms” to send on WhatsApp.</span>'}
          <button class="btn light" data-copy="${esc(msg)}">Copy message</button>
        </div>
      </div>`;
    }).join('')}` : '<p class="muted">No orders for this market day yet.</p>';
}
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
