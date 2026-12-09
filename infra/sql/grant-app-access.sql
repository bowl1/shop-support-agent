-- Run in the hygge database as its Entra administrator, after Alembic and seed.
-- Runtime identity has no DDL or catalog-write permissions.
GRANT CONNECT ON DATABASE hygge TO hygge_app;
GRANT USAGE ON SCHEMA public TO hygge_app;
GRANT SELECT ON customers, products, orders TO hygge_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON sessions, messages, proposals, actions TO hygge_app;
