CREATE TABLE products (product_id BIGINT PRIMARY KEY, price_cents BIGINT);
CREATE TABLE stock (product_id BIGINT REFERENCES products(product_id), units INT);
CREATE VIEW stock_report AS SELECT p.product_id, s.units FROM products p JOIN stock s ON p.product_id=s.product_id;
