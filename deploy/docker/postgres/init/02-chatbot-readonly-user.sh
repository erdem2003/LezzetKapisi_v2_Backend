#!/bin/bash
# Chatbot için SALT OKUNUR veritabanı kullanıcısı.
#
# NEDEN VAR:
#   Chatbot, tool'larıyla menu_db ve business_db'yi DOĞRUDAN okur (bkz. servis
#   README'si — bilinçli bir CQRS/read-model ödünü). Bu ödünün tek koşulu var:
#   chatbot ASLA yazamamalı. Bunu koda güvenerek değil, VERİTABANINA ZORLATARAK
#   garantiliyoruz — kod hatası, prompt injection ya da LLM'in ürettiği bir
#   sorgu bile veriyi bozamaz. En kötü ihtimalde sorgu "permission denied" alır.
#
#   Bu, "chatbot başka servisin DB'sine dokunmasın" kuralının gevşetilmiş ama
#   KONTROLLÜ hali: okuma serbest, yazma veritabanı seviyesinde imkânsız.
#
# NE VERİLİR:  CONNECT + USAGE + SELECT (mevcut ve İLERİDE eklenecek tablolara)
# NE VERİLMEZ: INSERT / UPDATE / DELETE / TRUNCATE / DDL
#
# Not: Bu betik yalnızca konteyner İLK kez kurulurken çalışır. Mevcut bir
# kuruluma elle uygulamak için: deploy/docker/postgres/chatbot_ro.sql
set -e

CHATBOT_RO_PASSWORD="${CHATBOT_RO_PASSWORD:-chatbot_ro}"

echo "  -> chatbot_ro (salt okunur) kullanicisi olusturuluyor"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" \
  -c "CREATE ROLE chatbot_ro LOGIN PASSWORD '${CHATBOT_RO_PASSWORD}';"

for db in "menu_db" "business_db"; do
  echo "  -> $db uzerinde SELECT yetkisi veriliyor"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<-EOSQL
    GRANT CONNECT ON DATABASE $db TO chatbot_ro;
    GRANT USAGE ON SCHEMA public TO chatbot_ro;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO chatbot_ro;

    -- İleride eklenecek tablolar için de otomatik SELECT (migration sonrası
    -- yetki vermeyi unutma riskini ortadan kaldırır).
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO chatbot_ro;
EOSQL
done

echo "  -> chatbot_ro hazir (yalnizca SELECT)"
