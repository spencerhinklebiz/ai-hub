// Database layer: built-in node:sqlite, one file on disk.
const { DatabaseSync } = require('node:sqlite');
const path = require('node:path');
const fs = require('node:fs');

const DB_PATH = process.env.DB_PATH || path.join(__dirname, 'data', 'market.db');
fs.mkdirSync(path.dirname(DB_PATH), { recursive: true });

const db = new DatabaseSync(DB_PATH);
db.exec(`
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS locations (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, details TEXT DEFAULT '',
  active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS vendors (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT DEFAULT '',
  description TEXT DEFAULT '', active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY, vendor_id INTEGER NOT NULL REFERENCES vendors(id),
  name TEXT NOT NULL, unit TEXT DEFAULT 'each', price REAL NOT NULL DEFAULT 0,
  description TEXT DEFAULT '', active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL,
  customer_name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT DEFAULT '',
  location_id INTEGER NOT NULL REFERENCES locations(id),
  pickup_date TEXT NOT NULL,
  payment_method TEXT NOT NULL,          -- 'pickup' | 'sinpe_deposit' | 'sinpe_full'
  total REAL NOT NULL, deposit_due REAL NOT NULL DEFAULT 0,
  amount_paid REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'new',    -- 'new' | 'picked_up' | 'cancelled'
  notes TEXT DEFAULT '', created_at TEXT NOT NULL
);

-- What the office orders from each farm for a market day.
-- lines: JSON [{key, product_id, name, unit, extra, sent, received}]
CREATE TABLE IF NOT EXISTS purchase_orders (
  id INTEGER PRIMARY KEY, vendor_id INTEGER NOT NULL REFERENCES vendors(id),
  pickup_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',  -- 'draft' | 'sent' | 'confirmed' | 'received'
  lines TEXT NOT NULL DEFAULT '[]', notes TEXT DEFAULT '',
  sent_at TEXT DEFAULT '', confirmed_at TEXT DEFAULT '', received_at TEXT DEFAULT '',
  updated_at TEXT NOT NULL,
  UNIQUE (vendor_id, pickup_date)
);

CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER, vendor_id INTEGER NOT NULL, product_name TEXT NOT NULL,
  unit TEXT, price REAL NOT NULL, qty REAL NOT NULL
);
`);

// Columns added after v0.1: add them to existing databases.
const orderCols = db.prepare('PRAGMA table_info(orders)').all().map(c => c.name);
if (!orderCols.includes('packed_at')) db.exec("ALTER TABLE orders ADD COLUMN packed_at TEXT DEFAULT ''");

const DEFAULT_SETTINGS = {
  market_name: 'Organic Farmers Market',
  tagline: 'Order fresh from local farms. Pick up at the market.',
  currency_symbol: '₡',
  currency_decimals: '0',
  next_pickup_date: nextWeekday(6), // next Saturday
  orders_open: '1',
  cutoff_note: 'Orders close Thursday at 6 pm.',
  sinpe_number: '',
  sinpe_name: '',
  deposit_percent: '0',            // 0 = deposit option hidden
  allow_full_prepay: '0',
  admin_whatsapp: '',
};

function nextWeekday(dow) {
  const d = new Date();
  d.setDate(d.getDate() + ((dow - d.getDay() + 7) % 7 || 7));
  return d.toISOString().slice(0, 10);
}

function seed() {
  const has = db.prepare('SELECT COUNT(*) AS n FROM settings').get().n;
  if (has) return;
  const setS = db.prepare('INSERT INTO settings (key, value) VALUES (?, ?)');
  for (const [k, v] of Object.entries(DEFAULT_SETTINGS)) setS.run(k, v);

  const addL = db.prepare('INSERT INTO locations (name, details, sort) VALUES (?, ?, ?)');
  ['Montezuma', 'Santa Teresa', 'Tambor'].forEach((n, i) => addL.run(n, '', i));

  // Sample catalog so the app can be tried right away. Replace in Admin › Catalog.
  const sample = [
    ['Sample Farm 1 · Greens', [['Lettuce mix', 'bag', 2000], ['Kale', 'bunch', 1500], ['Arugula', 'bag', 1800]]],
    ['Sample Farm 2 · Fruit', [['Papaya', 'each', 1200], ['Pineapple', 'each', 1500], ['Bananas', 'hand', 1000]]],
    ['Sample Farm 3 · Eggs & Dairy', [['Eggs', 'dozen', 3000], ['Fresh cheese', '500 g', 3500]]],
    ['Sample Farm 4 · Bakery', [['Sourdough loaf', 'loaf', 4000], ['Banana bread', 'loaf', 3500]]],
    ['Sample Farm 5 · Roots & Herbs', [['Sweet potato', 'kg', 1200], ['Ginger', '250 g', 1000], ['Turmeric', '250 g', 1200], ['Basil', 'bunch', 800]]],
    ['Sample Farm 6 · Pantry', [['Raw honey', '500 ml', 6000], ['Coffee beans', '340 g', 5500], ['Coconut oil', '500 ml', 5000]]],
  ];
  const addV = db.prepare('INSERT INTO vendors (name, sort) VALUES (?, ?)');
  const addP = db.prepare('INSERT INTO products (vendor_id, name, unit, price, sort) VALUES (?, ?, ?, ?, ?)');
  sample.forEach(([vname, prods], i) => {
    const vid = addV.run(vname, i).lastInsertRowid;
    prods.forEach(([n, u, p], j) => addP.run(vid, n, u, p, j));
  });
}
seed();

function getSettings() {
  const out = { ...DEFAULT_SETTINGS };
  for (const r of db.prepare('SELECT key, value FROM settings').all()) out[r.key] = r.value;
  return out;
}

function saveSettings(obj) {
  const up = db.prepare('INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value');
  for (const k of Object.keys(DEFAULT_SETTINGS)) if (k in obj) up.run(k, String(obj[k] ?? ''));
}

function tx(fn) {
  db.exec('BEGIN');
  try { const r = fn(); db.exec('COMMIT'); return r; }
  catch (e) { db.exec('ROLLBACK'); throw e; }
}

module.exports = { db, getSettings, saveSettings, tx, DB_PATH };
