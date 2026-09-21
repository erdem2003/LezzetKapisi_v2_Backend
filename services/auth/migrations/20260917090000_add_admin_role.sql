-- #52 — Admin rolu. credentials.role CHECK'e 'admin' eklenir.
--
-- NEDEN yeni migration, eskisi degistirilmedi: dbmate gecmis migration'lari asla
-- degistirmez (zaten uygulanmis olabilir). Constraint DROP + yeniden ADD ile genisletilir.
--
-- Admin hesabi KAYIT EKRANINDAN ACILMAZ: services/auth/schemas.py'deki register
-- body'si role'u Literal["user","business"] ile sinirliyor, "admin" API'den asla
-- gecemiyor. Bu satir yalnizca DB'nin seed/elle acilan admin hesabini REDDETMEMESI
-- icindir.

-- migrate:up
ALTER TABLE credentials DROP CONSTRAINT credentials_role_check;
ALTER TABLE credentials ADD CONSTRAINT credentials_role_check
    CHECK (role = ANY (ARRAY['user'::text, 'business'::text, 'admin'::text]));

-- migrate:down
ALTER TABLE credentials DROP CONSTRAINT credentials_role_check;
ALTER TABLE credentials ADD CONSTRAINT credentials_role_check
    CHECK (role = ANY (ARRAY['user'::text, 'business'::text]));
