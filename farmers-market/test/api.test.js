process.env.DB_PATH = ':memory:';
process.env.ADMIN_PASSWORD = 'test-pw';
const test = require('node:test');
const assert = require('node:assert');
const app = require('../server');

let base, server, cookie = '';
test.before(() => new Promise(r => { server = app.listen(0, () => { base = `http://127.0.0.1:${server.address().port}`; r(); }); }));
test.after(() => server.close());

const call = async (path, opts = {}) => {
  const r = await fetch(base + path, { ...opts, headers: { 'Content-Type': 'application/json', cookie, ...(opts.headers || {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  return { status: r.status, body: await r.json().catch(() => null), headers: r.headers };
};

test('shop lists 3 locations and 6 sample farms', async () => {
  const { body } = await call('/api/shop');
  assert.deepStrictEqual(body.locations.map(l => l.name), ['Montezuma', 'Santa Teresa', 'Tambor']);
  assert.strictEqual(body.vendors.length, 6);
  assert.ok(!('_secret' in body.settings));
});

test('order totals come from server prices, not the client', async () => {
  const shop = (await call('/api/shop')).body;
  const p = shop.vendors[0].products[0];
  const r = await call('/api/orders', { method: 'POST', body: {
    customer_name: 'Ana', phone: '8888 1234', location_id: shop.locations[1].id,
    items: [{ product_id: p.id, qty: 3, price: 1 }] } });
  assert.strictEqual(r.status, 200);
  const o = (await call('/api/orders/' + r.body.code)).body;
  assert.strictEqual(o.total, p.price * 3);
  assert.strictEqual(o.location_name, 'Santa Teresa');
  assert.strictEqual(o.items[0].qty, 3);
});

test('rejects empty basket, missing phone, bad location', async () => {
  const shop = (await call('/api/shop')).body;
  const pid = shop.vendors[0].products[0].id;
  assert.strictEqual((await call('/api/orders', { method: 'POST', body: { customer_name: 'A', phone: '88881234', location_id: 1, items: [] } })).status, 400);
  assert.strictEqual((await call('/api/orders', { method: 'POST', body: { customer_name: 'A', phone: '1', location_id: 1, items: [{ product_id: pid, qty: 1 }] } })).status, 400);
  assert.strictEqual((await call('/api/orders', { method: 'POST', body: { customer_name: 'A', phone: '88881234', location_id: 999, items: [{ product_id: pid, qty: 1 }] } })).status, 400);
});

test('admin needs the password', async () => {
  assert.strictEqual((await call('/api/admin/bootstrap')).status, 401);
  assert.strictEqual((await call('/api/admin/login', { method: 'POST', body: { password: 'nope' } })).status, 401);
  const r = await call('/api/admin/login', { method: 'POST', body: { password: 'test-pw' } });
  cookie = r.headers.get('set-cookie').split(';')[0];
  assert.strictEqual((await call('/api/admin/bootstrap')).status, 200);
});

test('deposit option only when SINPE and percent are set', async () => {
  const shop = (await call('/api/shop')).body;
  const items = [{ product_id: shop.vendors[1].products[0].id, qty: 2 }];
  const base = { customer_name: 'B', phone: '88887777', location_id: shop.locations[0].id, items, payment_method: 'sinpe_deposit' };
  let code = (await call('/api/orders', { method: 'POST', body: base })).body.code;
  assert.strictEqual((await call('/api/orders/' + code)).body.payment_method, 'pickup');
  await call('/api/admin/settings', { method: 'PUT', body: { sinpe_number: '8888 0000', deposit_percent: '50' } });
  code = (await call('/api/orders', { method: 'POST', body: base })).body.code;
  const o = (await call('/api/orders/' + code)).body;
  assert.strictEqual(o.payment_method, 'sinpe_deposit');
  assert.strictEqual(o.deposit_due, o.total / 2);
});

test('closed ordering blocks new orders; admin sees and updates orders', async () => {
  await call('/api/admin/settings', { method: 'PUT', body: { orders_open: '0' } });
  const shop = (await call('/api/shop')).body;
  const r = await call('/api/orders', { method: 'POST', body: { customer_name: 'C', phone: '88880000', location_id: shop.locations[0].id, items: [{ product_id: shop.vendors[0].products[0].id, qty: 1 }] } });
  assert.strictEqual(r.status, 400);
  const orders = (await call('/api/admin/orders')).body;
  assert.strictEqual(orders.length, 3);
  await call('/api/admin/orders/' + orders[0].id, { method: 'PATCH', body: { status: 'picked_up', amount_paid: orders[0].total } });
  const after = (await call('/api/admin/orders')).body[0];
  assert.strictEqual(after.status, 'picked_up');
  assert.strictEqual(after.amount_paid, orders[0].total);
});

test('hidden products cannot be ordered', async () => {
  await call('/api/admin/settings', { method: 'PUT', body: { orders_open: '1' } });
  const shop = (await call('/api/shop')).body;
  const p = shop.vendors[2].products[0];
  await call('/api/admin/products', { method: 'POST', body: { ...p, active: 0 } });
  const r = await call('/api/orders', { method: 'POST', body: { customer_name: 'D', phone: '88880000', location_id: shop.locations[0].id, items: [{ product_id: p.id, qty: 1 }] } });
  assert.strictEqual(r.status, 400);
});

test('packing is saved separately from pickup', async () => {
  const [o] = (await call('/api/admin/orders')).body;
  await call('/api/admin/orders/' + o.id, { method: 'PATCH', body: { packed: true } });
  let after = (await call('/api/admin/orders')).body.find(x => x.id === o.id);
  assert.ok(after.packed_at);
  await call('/api/admin/orders/' + o.id, { method: 'PATCH', body: { status: 'new' } });
  after = (await call('/api/admin/orders')).body.find(x => x.id === o.id);
  assert.ok(after.packed_at, 'undoing pickup keeps it packed');
  await call('/api/admin/orders/' + o.id, { method: 'PATCH', body: { packed: false } });
  after = (await call('/api/admin/orders')).body.find(x => x.id === o.id);
  assert.strictEqual(after.packed_at, '');
});

test('orders to farms: draft, send, confirm, receive, back to draft', async () => {
  const date = '2030-01-05';
  const put = body => call('/api/admin/purchase-orders', { method: 'PUT', body: { vendor_id: 1, pickup_date: date, ...body } });
  let r = await put({ lines: [{ key: 'p1', product_id: 1, name: 'Lettuce mix', unit: 'bag', extra: 2 }] });
  assert.strictEqual(r.body.status, 'draft');
  assert.strictEqual(r.body.sent_at, '');
  r = await put({ status: 'sent', lines: [{ key: 'p1', product_id: 1, name: 'Lettuce mix', unit: 'bag', extra: 2, sent: 5 }] });
  assert.ok(r.body.sent_at);
  const sentAt = r.body.sent_at;
  r = await put({ status: 'received' });
  assert.strictEqual(r.body.sent_at, sentAt, 'sent time is kept');
  assert.ok(r.body.confirmed_at && r.body.received_at);
  assert.strictEqual(r.body.lines[0].sent, 5, 'lines kept when not sent');
  r = await put({ status: 'draft' });
  assert.strictEqual(r.body.received_at, '');
  const list = (await call('/api/admin/purchase-orders?date=' + date)).body;
  assert.strictEqual(list.length, 1);
  assert.strictEqual((await put({ vendor_id: 9999 })).status, 400);
});
