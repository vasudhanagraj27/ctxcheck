DROP TABLE IF EXISTS ad_spend, refunds, order_items, orders, products, customers;

CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    first_ordered_at timestamptz,          -- first completed order
    acquisition_channel text               -- channel of that order
);

CREATE TABLE products (
    product_id integer PRIMARY KEY,
    name text NOT NULL,
    category text NOT NULL,
    unit_price numeric(12, 2) NOT NULL,
    unit_cost numeric(12, 2) NOT NULL
);

CREATE TABLE orders (
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers,
    ordered_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('completed', 'cancelled')),
    channel text NOT NULL
);

CREATE TABLE order_items (
    order_item_id integer PRIMARY KEY,
    order_id integer NOT NULL REFERENCES orders,
    product_id integer NOT NULL REFERENCES products,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(12, 2) NOT NULL,
    unit_cost numeric(12, 2) NOT NULL,
    discount numeric(12, 2) NOT NULL CHECK (discount >= 0)
);

CREATE TABLE refunds (
    refund_id integer PRIMARY KEY,
    order_item_id integer NOT NULL REFERENCES order_items,
    refunded_at timestamptz NOT NULL,
    amount numeric(12, 2) NOT NULL CHECK (amount > 0)
);

CREATE TABLE ad_spend (
    ad_spend_id integer PRIMARY KEY,
    spend_date date NOT NULL,
    channel text NOT NULL,
    amount numeric(12, 2) NOT NULL CHECK (amount >= 0)
);
