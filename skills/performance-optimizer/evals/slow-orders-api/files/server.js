const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');
const db = new DatabaseSync(':memory:');
db.exec(`CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, description TEXT);
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, created_at TEXT, status TEXT);
CREATE TABLE items(id INTEGER PRIMARY KEY, order_id INTEGER, product_id INTEGER, qty INTEGER, price INTEGER);`);
db.exec('BEGIN');
const p = db.prepare('INSERT INTO products VALUES(?,?,?)');
for (let i = 1; i <= 500; i++) p.run(i, 'Product ' + i, 'Lorem ipsum '.repeat(40));
const o = db.prepare('INSERT INTO orders VALUES(?,?,?,?)');
const it = db.prepare('INSERT INTO items(order_id,product_id,qty,price) VALUES(?,?,?,?)');
for (let i = 1; i <= 5000; i++) {
  o.run(i, i % 25 + 1, new Date(1.7e12 + (i * 7919 % 5000) * 6e4).toISOString(), i % 3 ? 'paid' : 'open');
  for (let j = 0; j < 4; j++) it.run(i, (i * 13 + j * 7) % 500 + 1, j + 1, 100 + (i * j) % 900);
}
db.exec('COMMIT');

function formatMoney(yen) {
  return new Intl.NumberFormat('ja-JP', { style: 'currency', currency: 'JPY' }).format(yen);
}

function getOrders(customerId) {
  const orders = db.prepare('SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC').all(customerId);
  for (const order of orders) {
    order.items = db.prepare('SELECT * FROM items WHERE order_id = ?').all(order.id);
    let total = 0;
    for (const item of order.items) {
      const product = db.prepare('SELECT * FROM products WHERE id = ?').get(item.product_id);
      item.product_name = product.name;
      item.price_label = formatMoney(item.price);
      total += item.qty * item.price;
    }
    order.total_label = formatMoney(total);
  }
  return orders;
}

http.createServer((req, res) => {
  const m = req.url.match(/^\/customers\/(\d+)\/orders$/);
  if (!m) { res.statusCode = 404; return res.end(); }
  const body = JSON.stringify(getOrders(Number(m[1])));
  res.setHeader('Content-Type', 'application/json');
  res.end(body);
}).listen(process.env.PORT || 3000);
process.on('SIGTERM', () => process.exit());
process.on('SIGINT', () => process.exit());
