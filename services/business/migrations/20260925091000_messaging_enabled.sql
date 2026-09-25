-- Faz 8 (#64) — işletme mesajlaşmayı açıp kapatabilsin.
--
-- Neden burada: bu bir İŞLETME AYARIDIR (profilin parçası), mesajın kendisi değil.
-- message_db'de tutulsaydı işletme profili tek bir yerden okunamaz, her profil
-- yanıtı ikinci bir servise sormak zorunda kalırdı.
--
-- Varsayılan true: mevcut işletmelerin davranışı değişmesin. Kapatmak açık bir
-- karardır; kullanıcının mesaj kutusu sessizce yok olmaz.
--
-- Engelleme (business_blocks) ise message_db'dedir ve BİLEREK burada değil:
-- engel mesaj akışının kuralıdır; business servisi düşse bile uygulanmalıdır.

-- migrate:up

ALTER TABLE businesses
    ADD COLUMN messaging_enabled BOOLEAN NOT NULL DEFAULT true;

-- migrate:down

ALTER TABLE businesses DROP COLUMN IF EXISTS messaging_enabled;
