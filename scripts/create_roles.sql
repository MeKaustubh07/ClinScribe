-- Run once per database server, as an administrator, when the owner of the tables
-- (clinscribe) is not allowed to create roles. Safe to run again.
--
--   psql -d postgres -f scripts/create_roles.sql
--
-- clinscribe_app is the role the API works as: it can read, and add rows; it cannot
-- change or delete anything. It has no login of its own here: the API connects as
-- clinscribe and switches to it (SET ROLE). A deployment gives it its own login.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clinscribe_app') THEN
        CREATE ROLE clinscribe_app NOLOGIN;
    END IF;
END $$;
GRANT clinscribe_app TO clinscribe;
