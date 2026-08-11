-- chatbot_ro — salt okunur kullanıcı (MEVCUT bir kuruluma elle uygulamak için).
--
-- init/02-chatbot-readonly-user.sh yalnızca Postgres konteyneri İLK kez
-- kurulurken çalışır. Volume zaten doluysa çalışmaz; o durumda bu dosya kullanılır:
--
--   docker exec -i lezzet-postgres psql -U lezzet -d postgres \
--       -f - < deploy/docker/postgres/chatbot_ro.sql
--
-- Gerekçe ve yetki listesi için init/02-chatbot-readonly-user.sh başlığına bakın.

-- 1) Kullanıcı (varsa dokunma)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chatbot_ro') THEN
        CREATE ROLE chatbot_ro LOGIN PASSWORD 'chatbot_ro';
    END IF;
END
$$;

-- 2) Yetkiler her iki veritabanında ayrı ayrı verilmeli (GRANT veritabanı
--    kapsamlıdır). Aşağısı \connect ile geçer — psql gerektirir.
\connect menu_db
GRANT CONNECT ON DATABASE menu_db TO chatbot_ro;
GRANT USAGE ON SCHEMA public TO chatbot_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO chatbot_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO chatbot_ro;

\connect business_db
GRANT CONNECT ON DATABASE business_db TO chatbot_ro;
GRANT USAGE ON SCHEMA public TO chatbot_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO chatbot_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO chatbot_ro;
