"""
Auth repository katmanı — ham SQL (asyncpg). ORM yok.

Her dosya bir tabloya karşılık gelir:
  - credentials_repo         -> credentials
  - email_verification_repo  -> email_verifications
  - refresh_token_repo       -> refresh_tokens

Tüm fonksiyonlar ilk parametre olarak `db` alır: bir Pool ya da Connection.
  - Pool verirsen  : her sorgu havuzdan otomatik bağlantı alır (tek sorgular için).
  - Connection ver : bir transaction içinde birden çok sorguyu birlikte çalıştırırsın
                     (ör. register: credential + verification tek transaction).
"""
