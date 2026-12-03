let SHOP = null;
const PRODUCTS = new Map();
let cart = JSON.parse(localStorage.getItem('fm_cart') || '{}');        // productId -> qty
let me = JSON.parse(localStorage.getItem('fm_me') || '{}');            // remembered name/phone/location

function saveCart() { localStorage.setItem('fm_cart', JSON.stringify(cart)); }

async function load() {
  SHOP = await api('/api/shop');
  const s = SHOP.settings;
  setMoney(s);
  document.title = 'Order · ' + s.market_name;
  $('#mName').textContent = s.market_name;
  $('#mTag').textContent = s.tagline;
  $('#mPickup').textContent = 'Next pickup: ' + niceDate(s.next_pickup_date);
  if (s.orders_open !== '1') $('#closed').classList.remove('hidden');
  if (s.cutoff_note && s.orders_open === '1') { $('#cutoff').textContent = s.cutoff_note; $('#cutoff').classList.remove('hidden'); }

  // Drop anything from an old basket that is no longer for sale.
  SHOP.vendors.forEach(v => v.products.forEach(p => PRODUCTS.set(String(p.id), { ...p, vendor: v.name })));
  for (const id of Object.keys(cart)) if (!PRODUCTS.has(id)) delete cart[id];
  saveCart();

  if (!SHOP.locations.some(l => l.id === me.location_id)) me.location_id = null;
  renderLocations();
  renderCatalog();
  renderCartBar();
}

function renderLocations() {
  $('#locs').innerHTML = SHOP.locations.map(l =>
    `<button class="chip ${me.location_id === l.id ? 'on' : ''}" data-loc="${l.id}">${esc(l.name)}</button>`).join('');
  $('#cLoc').innerHTML = '<option value="">Choose…</option>' + SHOP.locations.map(l =>
    `<option value="${l.id}" ${me.location_id === l.id ? 'selected' : ''}>${esc(l.name)}${l.details ? ' · ' + esc(l.details) : ''}</option>`).join('');
}
$('#locs').addEventListener('click', e => {
  const b = e.target.closest('[data-loc]'); if (!b) return;
  me.location_id = Number(b.dataset.loc);
  localStorage.setItem('fm_me', JSON.stringify(me));
  renderLocations();
});

function qtyControl(id) {
  const q = cart[id] || 0;
  return q
    ? `<div class="qty"><button data-dec="${id}" aria-label="Remove one">−</button><span>${q}</span><button class="plus" data-inc="${id}" aria-label="Add one">+</button></div>`
    : `<button class="btn small" data-inc="${id}">Add</button>`;
}

function renderCatalog() {
  const term = $('#search').value.trim().toLowerCase();
  const vendors = SHOP.vendors.map(v => ({ ...v,
    products: v.products.filter(p => !term || (p.name + ' ' + v.name + ' ' + p.description).toLowerCase().includes(term)) }))
    .filter(v => v.products.length);
  $('#vnav').innerHTML = vendors.map(v => `<a href="#v${v.id}">${esc(v.name)}</a>`).join('');
  $('#catalog').innerHTML = vendors.length ? vendors.map(v => `
    <section class="vendor" id="v${v.id}">
      <h2>${esc(v.name)}</h2>
      ${v.description ? `<p class="desc">${esc(v.description)}</p>` : ''}
      ${v.products.map(p => `
        <div class="prod">
          <div class="info">
            <div class="name">${esc(p.name)}</div>
            <div class="meta">${money(p.price)} / ${esc(p.unit)}${p.description ? ' · ' + esc(p.description) : ''}</div>
          </div>
          <div data-q="${p.id}">${qtyControl(p.id)}</div>
        </div>`).join('')}
    </section>`).join('') : '<p class="muted">Nothing matches that search.</p>';
}
$('#search').addEventListener('input', renderCatalog);

document.addEventListener('click', e => {
  const inc = e.target.closest('[data-inc]'), dec = e.target.closest('[data-dec]');
  if (!inc && !dec) return;
  const id = (inc || dec).dataset.inc || (inc || dec).dataset.dec;
  cart[id] = Math.max(0, Math.min(99, (cart[id] || 0) + (inc ? 1 : -1)));
  if (!cart[id]) delete cart[id];
  saveCart();
  $$(`[data-q="${id}"]`).forEach(el => el.innerHTML = qtyControl(id));
  renderCartBar();
  if ($('#sheet').classList.contains('open')) renderCartLines();
});

function cartTotals() {
  let count = 0, total = 0;
  for (const [id, q] of Object.entries(cart)) { const p = PRODUCTS.get(id); if (p) { count += q; total += p.price * q; } }
  return { count, total };
}

function renderCartBar() {
  const { count, total } = cartTotals();
  $('#cartbar').classList.toggle('hidden', !count);
  document.body.classList.toggle('has-cart', !!count);
  $('#cbCount').textContent = `${count} item${count === 1 ? '' : 's'}`;
  $('#cbTotal').textContent = money(total);
}

function renderCartLines() {
  const byVendor = {};
  for (const [id, q] of Object.entries(cart)) {
    const p = PRODUCTS.get(id); if (!p) continue;
    (byVendor[p.vendor] ||= []).push({ p, q, id });
  }
  const { total } = cartTotals();
  $('#cartLines').innerHTML = Object.keys(byVendor).length ? Object.entries(byVendor).map(([v, lines]) => `
    <div class="card">
      <div class="muted" style="font-weight:600">${esc(v)}</div>
      ${lines.map(({ p, q, id }) => `
        <div class="line" style="align-items:center">
          <div><div>${esc(p.name)}</div><div class="muted" style="font-size:.9rem">${money(p.price)} / ${esc(p.unit)}</div></div>
          <div style="display:flex;align-items:center;gap:12px"><div data-q="${id}">${qtyControl(id)}</div><strong>${money(p.price * q)}</strong></div>
        </div>`).join('')}
    </div>`).join('') + `<div class="card"><div class="line total" style="border:0;margin:0;padding:0"><span>Total</span><span>${money(total)}</span></div></div>`
    : '<p class="muted">Your basket is empty.</p>';
  renderPayOpts(total);
  $('#placeBtn').disabled = !Object.keys(cart).length || SHOP.settings.orders_open !== '1';
}

function renderPayOpts(total) {
  const s = SHOP.settings, pct = Number(s.deposit_percent);
  const opts = [['pickup', 'Pay at pickup', 'Cash or SINPE Móvil when you collect your order.']];
  if (pct > 0 && s.sinpe_number) opts.push(['sinpe_deposit', `Pay a ${pct}% deposit now (${money(total * pct / 100)})`,
    `By SINPE Móvil to ${esc(s.sinpe_number)}${s.sinpe_name ? ' (' + esc(s.sinpe_name) + ')' : ''}. The rest at pickup.`]);
  if (s.allow_full_prepay === '1' && s.sinpe_number) opts.push(['sinpe_full', `Pay in full now (${money(total)})`,
    `By SINPE Móvil to ${esc(s.sinpe_number)}${s.sinpe_name ? ' (' + esc(s.sinpe_name) + ')' : ''}.`]);
  const cur = $('input[name=pay]:checked')?.value || 'pickup';
  $('#payOpts').innerHTML = opts.map(([v, t, d]) => `
    <label class="radio"><input type="radio" name="pay" value="${v}" ${v === cur ? 'checked' : ''}>
      <span><strong>${t}</strong><br><span class="muted">${d}</span></span></label>`).join('');
}

function openSheet(open) {
  $('#sheet').classList.toggle('open', open);
  $('#sheetBg').classList.toggle('open', open);
  document.body.style.overflow = open ? 'hidden' : '';
  if (open) {
    $('#cName').value ||= me.name || '';
    $('#cPhone').value ||= me.phone || '';
    $('#cEmail').value ||= me.email || '';
    renderLocations();
    renderCartLines();
  }
}
$('#openCart').onclick = () => openSheet(true);
$('#closeCart').onclick = () => openSheet(false);
$('#sheetBg').onclick = () => openSheet(false);

$('#checkout').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('#err'); err.classList.add('hidden');
  const body = {
    customer_name: $('#cName').value, phone: $('#cPhone').value, email: $('#cEmail').value,
    location_id: Number($('#cLoc').value), notes: $('#cNotes').value,
    payment_method: $('input[name=pay]:checked')?.value || 'pickup',
    items: Object.entries(cart).map(([product_id, qty]) => ({ product_id: Number(product_id), qty })),
  };
  $('#placeBtn').disabled = true; $('#placeBtn').textContent = 'Placing order…';
  try {
    const { code } = await api('/api/orders', { method: 'POST', body });
    me = { name: body.customer_name, phone: body.phone, email: body.email, location_id: body.location_id };
    localStorage.setItem('fm_me', JSON.stringify(me));
    const mine = JSON.parse(localStorage.getItem('fm_orders') || '[]'); mine.unshift(code);
    localStorage.setItem('fm_orders', JSON.stringify(mine.slice(0, 20)));
    cart = {}; saveCart();
    location.href = '/order?code=' + code;
  } catch (ex) {
    err.textContent = ex.message; err.classList.remove('hidden');
    $('#placeBtn').disabled = false; $('#placeBtn').textContent = 'Place order';
  }
});

load().catch(e => { $('#catalog').innerHTML = `<div class="notice err">${esc(e.message)}</div>`; });
