const express = require('express');
const crypto = require('node:crypto');
const path = require('node:path');
const { db, getSettings, saveSettings, tx } = require('./db');

const PORT = process.env.PORT || 3000;
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || 'changeme';
if (!process.env.ADMIN_PASSWORD) console.warn('ADMIN_PASSWORD not set: using "changeme". Set it before going live.');

// Signing key for the admin cookie, kept in the database so logins survive restarts.
let secret = db.prepare("SELECT value FROM settings WHERE key = '_secret'").get()?.value;
if (!secret) {
  secret = crypto.randomBytes(32).toString('hex');
  db.prepare("INSERT INTO settings (key, value) VALUES ('_secret', ?)").run(secret);
}
const adminToken = () => crypto.createHmac('sha256', secret).update('admin:' + ADMIN_PASSWORD).digest('hex');

const app = express();
app.use(express.json({ limit: '200kb' }));
app.use(express.static(path.join(__dirname, 'public'), { extensions: ['html'] }));

const PUBLIC_KEYS = ['market_name', 'tagline', 'currency_symbol', 'currency_decimals', 'next_pickup_date',
  'orders_open', 'cutoff_note', 'sinpe_number', 'sinpe_name', 'deposit_percent', 'allow_full_prepay'];

const bad = (res, msg, code = 400) => res.status(code).json({ error: msg });
const round = (n, d) => { const f = 10 ** d; return Math.round(n * f) / f; };

// ---------- Customer side ----------

app.get('/api/shop', (req, res) => {
  const s = getSettings();
  const settings = Object.fromEntries(PUBLIC_KEYS.map(k => [k, s[k]]));
  const locations = db.prepare('SELECT id, name, details FROM locations WHERE active = 1 ORDER BY sort, id').all();
  const vendors = db.prepare('SELECT id, name, description FROM vendors WHERE active = 1 ORDER BY sort, id').all();
  const products = db.prepare(`SELECT p.id, p.vendor_id, p.name, p.unit, p.price, p.description
    FROM products p JOIN vendors v ON v.id = p.vendor_id
    WHERE p.active = 1 AND v.active = 1 ORDER BY p.sort, p.id`).all();
  for (const v of vendors) v.products = products.filter(p => p.vendor_id === v.id);
  res.json({ settings, locations, vendors: vendors.filter(v => v.products.length) });
});

app.post('/api/orders', (req, res) => {
  const s = getSettings();
  if (s.orders_open !== '1') return bad(res, 'Ordering is closed for this market day.');
  const b = req.body || {};
  const name = String(b.customer_name || '').trim().slice(0, 100);
  const phone = String(b.phone || '').trim().slice(0, 40);
  const email = String(b.email || '').trim().slice(0, 120);
  const notes = String(b.notes || '').trim().slice(0, 1000);
  if (!name) return bad(res, 'Please add your name.');
  if (phone.replace(/\D/g, '').length < 8) return bad(res, 'Please add a phone number we can reach you on.');

  const loc = db.prepare('SELECT id FROM locations WHERE id = ? AND active = 1').get(Number(b.location_id));
  if (!loc) return bad(res, 'Please choose a pickup location.');

  const methods = ['pickup'];
  if (Number(s.deposit_percent) > 0 && s.sinpe_number) methods.push('sinpe_deposit');
  if (s.allow_full_prepay === '1' && s.sinpe_number) methods.push('sinpe_full');
  const method = methods.includes(b.payment_method) ? b.payment_method : 'pickup';

  const getP = db.prepare(`SELECT p.* FROM products p JOIN vendors v ON v.id = p.vendor_id
    WHERE p.id = ? AND p.active = 1 AND v.active = 1`);
  const items = [];
  for (const it of Array.isArray(b.items) ? b.items : []) {
    const qty = Math.floor(Number(it.qty));
    if (!(qty > 0 && qty <= 99)) continue;
    const p = getP.get(Number(it.product_id));
    if (!p) return bad(res, 'One of the items in your basket is no longer available. Please refresh the page.');
    items.push({ p, qty });
  }
  if (!items.length) return bad(res, 'Your basket is empty.');

  const dec = Number(s.currency_decimals) || 0;
  const total = round(items.reduce((t, { p, qty }) => t + p.price * qty, 0), dec);
  const deposit = method === 'sinpe_full' ? total
    : method === 'sinpe_deposit' ? round(total * Number(s.deposit_percent) / 100, dec) : 0;

  const code = tx(() => {
    let c;
    do { c = crypto.randomBytes(4).toString('base64url').replace(/[-_]/g, '').slice(0, 5).toUpperCase(); }
    while (c.length < 5 || db.prepare('SELECT 1 FROM orders WHERE code = ?').get(c));
    const oid = db.prepare(`INSERT INTO orders (code, customer_name, phone, email, location_id, pickup_date,
      payment_method, total, deposit_due, notes, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)`)
      .run(c, name, phone, email, loc.id, s.next_pickup_date, method, total, deposit, notes, new Date().toISOString())
      .lastInsertRowid;
    const addI = db.prepare(`INSERT INTO order_items (order_id, product_id, vendor_id, product_name, unit, price, qty)
      VALUES (?,?,?,?,?,?,?)`);
    for (const { p, qty } of items) addI.run(oid, p.id, p.vendor_id, p.name, p.unit, p.price, qty);
    return c;
  });
  res.json({ code });
});

function loadOrders(where, params) {
  const orders = db.prepare(`SELECT o.*, l.name AS location_name FROM orders o
    JOIN locations l ON l.id = o.location_id ${where} ORDER BY o.created_at`).all(...params);
  if (!orders.length) return orders;
  const items = db.prepare(`SELECT i.*, v.name AS vendor_name FROM order_items i
    LEFT JOIN vendors v ON v.id = i.vendor_id
    WHERE i.order_id IN (${orders.map(() => '?').join(',')}) ORDER BY i.vendor_id, i.id`)
    .all(...orders.map(o => o.id));
  for (const o of orders) o.items = items.filter(i => i.order_id === o.id);
  return orders;
}

app.get('/api/orders/:code', (req, res) => {
  const o = loadOrders('WHERE o.code = ?', [String(req.params.code).toUpperCase()])[0];
  if (!o) return bad(res, 'Order not found.', 404);
  const { email, ...safe } = o;
  res.json(safe);
});

// ---------- Admin side ----------

function readCookie(req, name) {
  const m = (req.headers.cookie || '').match(new RegExp('(?:^|;\\s*)' + name + '=([^;]+)'));
  return m ? decodeURIComponent(m[1]) : '';
}
function isAdmin(req) {
  const got = Buffer.from(readCookie(req, 'fm_admin'));
  const want = Buffer.from(adminToken());
  return got.length === want.length && crypto.timingSafeEqual(got, want);
}

app.post('/api/admin/login', (req, res) => {
  const pw = Buffer.from(String(req.body?.password || ''));
  const want = Buffer.from(ADMIN_PASSWORD);
  if (pw.length !== want.length || !crypto.timingSafeEqual(pw, want)) return bad(res, 'Wrong password.', 401);
  const secure = req.secure || req.headers['x-forwarded-proto'] === 'https' ? '; Secure' : '';
  res.setHeader('Set-Cookie', `fm_admin=${adminToken()}; HttpOnly; SameSite=Lax; Path=/; Max-Age=${60 * 60 * 24 * 90}${secure}`);
  res.json({ ok: true });
});
app.post('/api/admin/logout', (req, res) => {
  res.setHeader('Set-Cookie', 'fm_admin=; HttpOnly; Path=/; Max-Age=0');
  res.json({ ok: true });
});

app.use('/api/admin', (req, res, next) => isAdmin(req) ? next() : bad(res, 'Please log in.', 401));

app.get('/api/admin/bootstrap', (req, res) => {
  res.json({
    settings: getSettings(),
    locations: db.prepare('SELECT * FROM locations ORDER BY sort, id').all(),
    vendors: db.prepare('SELECT * FROM vendors ORDER BY sort, id').all(),
    products: db.prepare('SELECT * FROM products ORDER BY vendor_id, sort, id').all(),
    dates: db.prepare(`SELECT pickup_date, COUNT(*) AS n FROM orders WHERE status != 'cancelled'
      GROUP BY pickup_date ORDER BY pickup_date DESC LIMIT 60`).all(),
  });
});

app.get('/api/admin/orders', (req, res) => {
  const date = String(req.query.date || getSettings().next_pickup_date);
  res.json(loadOrders('WHERE o.pickup_date = ?', [date]));
});

app.patch('/api/admin/orders/:id', (req, res) => {
  const o = db.prepare('SELECT * FROM orders WHERE id = ?').get(Number(req.params.id));
  if (!o) return bad(res, 'Order not found.', 404);
  const b = req.body || {};
  const status = ['new', 'picked_up', 'cancelled'].includes(b.status) ? b.status : o.status;
  const paid = b.amount_paid !== undefined ? Math.max(0, Number(b.amount_paid) || 0) : o.amount_paid;
  const locId = b.location_id !== undefined ? Number(b.location_id) : o.location_id;
  const packedAt = b.packed === undefined ? o.packed_at : (b.packed ? new Date().toISOString() : '');
  db.prepare('UPDATE orders SET status = ?, amount_paid = ?, location_id = ?, packed_at = ? WHERE id = ?')
    .run(status, paid, locId, packedAt, o.id);
  res.json({ ok: true });
});

// ---------- Orders to farms ----------
app.get('/api/admin/purchase-orders', (req, res) => {
  const date = String(req.query.date || getSettings().next_pickup_date);
  res.json(db.prepare('SELECT * FROM purchase_orders WHERE pickup_date = ?').all(date)
    .map(po => ({ ...po, lines: JSON.parse(po.lines || '[]') })));
});

const PO_STATUSES = ['draft', 'sent', 'confirmed', 'received'];
const num = v => (v === null || v === undefined || v === '' ? null : Math.max(0, Number(v) || 0));
app.put('/api/admin/purchase-orders', (req, res) => {
  const b = req.body || {};
  const vendorId = Number(b.vendor_id), date = String(b.pickup_date || '');
  if (!db.prepare('SELECT 1 FROM vendors WHERE id = ?').get(vendorId)) return bad(res, 'Unknown farm.');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return bad(res, 'Bad market day.');
  const old = db.prepare('SELECT * FROM purchase_orders WHERE vendor_id = ? AND pickup_date = ?').get(vendorId, date);
  const status = PO_STATUSES.includes(b.status) ? b.status : (old?.status || 'draft');
  const lines = (Array.isArray(b.lines) ? b.lines : JSON.parse(old?.lines || '[]')).slice(0, 200).map(l => ({
    key: String(l.key || '').slice(0, 200), product_id: l.product_id ? Number(l.product_id) : null,
    name: String(l.name || '').slice(0, 120), unit: String(l.unit || '').slice(0, 40),
    extra: num(l.extra) || 0, sent: num(l.sent), received: num(l.received),
  })).filter(l => l.key && l.name);
  const now = new Date().toISOString();
  // Each step keeps the time it first happened; going back to draft clears the later ones.
  const rank = PO_STATUSES.indexOf(status);
  const stamp = (field, step) => rank >= step ? (old?.[field] || now) : '';
  const row = [status, JSON.stringify(lines), String(b.notes ?? old?.notes ?? '').slice(0, 1000),
    stamp('sent_at', 1), stamp('confirmed_at', 2), stamp('received_at', 3), now];
  if (old) db.prepare(`UPDATE purchase_orders SET status=?, lines=?, notes=?, sent_at=?, confirmed_at=?, received_at=?, updated_at=? WHERE id=?`).run(...row, old.id);
  else db.prepare(`INSERT INTO purchase_orders (status, lines, notes, sent_at, confirmed_at, received_at, updated_at, vendor_id, pickup_date)
    VALUES (?,?,?,?,?,?,?,?,?)`).run(...row, vendorId, date);
  const po = db.prepare('SELECT * FROM purchase_orders WHERE vendor_id = ? AND pickup_date = ?').get(vendorId, date);
  res.json({ ...po, lines: JSON.parse(po.lines) });
});

app.put('/api/admin/settings', (req, res) => { saveSettings(req.body || {}); res.json(getSettings()); });

// Generic save for catalog tables (create when no id, update when id given).
const TABLES = {
  vendors: ['name', 'phone', 'description', 'active', 'sort'],
  products: ['vendor_id', 'name', 'unit', 'price', 'description', 'active', 'sort'],
  locations: ['name', 'details', 'active', 'sort'],
};
app.post('/api/admin/:table', (req, res) => {
  const cols = TABLES[req.params.table];
  if (!cols) return bad(res, 'Unknown table.', 404);
  const b = req.body || {};
  if (!String(b.name || '').trim()) return bad(res, 'A name is required.');
  const vals = cols.map(c => c === 'price' ? Number(b[c]) || 0 : (b[c] ?? (c === 'active' ? 1 : c === 'sort' ? 0 : '')));
  if (b.id) {
    db.prepare(`UPDATE ${req.params.table} SET ${cols.map(c => c + ' = ?').join(', ')} WHERE id = ?`).run(...vals, Number(b.id));
    res.json({ id: Number(b.id) });
  } else {
    const id = db.prepare(`INSERT INTO ${req.params.table} (${cols.join(',')}) VALUES (${cols.map(() => '?').join(',')})`).run(...vals).lastInsertRowid;
    res.json({ id: Number(id) });
  }
});

app.get('/healthz', (req, res) => res.send('ok'));

if (require.main === module) app.listen(PORT, () => console.log(`Market app on http://localhost:${PORT}`));
module.exports = app;
