-- Run as an administrator after loading the store, then give the role a password:
--   ALTER ROLE ctxcheck_reader PASSWORD '...';
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ctxcheck_reader') THEN
        CREATE ROLE ctxcheck_reader LOGIN;
    END IF;
END
$$;
GRANT USAGE ON SCHEMA public TO ctxcheck_reader;
GRANT SELECT ON customers, products, orders, order_items, refunds, ad_spend TO ctxcheck_reader;
