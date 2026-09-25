#!/bin/bash
# Postgres konteyneri İLK kez ayağa kalkarken çalışır (yalnızca bir kez).
# database-per-service: her servise ayrı veritabanı oluşturur.
set -e

databases=("auth_db" "user_db" "business_db" "menu_db" "message_db")

for db in "${databases[@]}"; do
  echo "  -> veritabani olusturuluyor: $db"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "postgres" \
    -c "CREATE DATABASE $db;"
done

# business_db yakınlık sorguları için PostGIS gerektirir.
echo "  -> business_db icin PostGIS etkinlestiriliyor"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "business_db" \
  -c "CREATE EXTENSION IF NOT EXISTS postgis;"
