# Canlı Ortam Sırları — hangisi ne işe yarar

Render'daki her servise girilen değerlerin ne olduğu, kimin kullandığı ve sızarsa ne
olacağı. **Değerler burada yazmaz**; yalnızca ne oldukları anlatılır. Değerler
`.env.render.sirlar` dosyasında (repoya girmez) ve Render'ın kendi Environment
ekranında durur.

---

## JWT_SECRET
**Ne:** Giriş yapan kullanıcıya verilen erişim jetonunu (access token) imzalayan anahtar.
**Kim kullanır:** Altı servisin hepsi. auth jetonu **üretir**, diğerleri **doğrular**.
**Neden hepsinde aynı olmalı:** Business servisi, auth'un imzaladığı jetonu aynı anahtarla
doğrular. Bir serviste farklı olursa o servis her isteği "geçersiz jeton" diye reddeder.
**Sızarsa:** Saldırgan istediği kullanıcı adına geçerli jeton üretebilir — şifreye gerek
kalmadan herkesin hesabına girebilir. En kritik sır budur.
**Değişirse:** O anda açık olan tüm oturumlar düşer, kullanıcılar yeniden giriş yapar.

## INTERNAL_TOKEN
**Ne:** Servislerin birbirine "ben de bu sistemin parçasıyım" demek için kullandığı ortak
parola. `X-Internal-Token` başlığında gider.
**Kim kullanır:** Servisler ve worker'lar. Örnek: rating worker, business servisinin
`/business-api/internal/recompute` ucunu çağırırken bunu gönderir.
**Neden hepsinde aynı:** Çağıran ile çağrılan tarafın aynı değeri bilmesi gerekir.
**Mobil uygulamada ASLA bulunmaz** — yalnızca backend bileşenleri bilir.
**Sızarsa:** Dışarıdan biri iç uçları çağırabilir: istatistik yeniden hesaplatabilir,
kullanıcı verisi silebilir. Ücretsiz planda servisler public olduğu için bu sırrın
önemi arttı (Kubernetes'te ağ seviyesinde de kapalıydılar).
**Kod:** `shared/internal_token.py` (gönderen) · `shared/internal_auth.py` (doğrulayan;
token tanımsızsa uç 503 döner, açık bırakmaz).

## QR_SIGNING_SECRET
**Ne:** İşletmedeki QR kodlarının ve çekiliş kuponlarının içindeki imzayı üreten anahtar.
**Kim kullanır:** business ve menu servisleri (biri üretir, diğeri doğrular → aynı olmalı).
**Ne işe yarar:** Kullanıcı QR okuttuğunda "bu kod gerçekten bizim ürettiğimiz kod mu,
yoksa biri kendi mi yazdı" sorusunun cevabı. İmza tutmazsa kupon kabul edilmez.
**Sızarsa:** Sahte kupon/QR üretilebilir — kullanılmamış ödül gibi görünen kodlar.
**Kod:** `shared/qr_sign.py`

## AUTH_DB_URL · USER_DB_URL · BUSINESS_DB_URL · MENU_DB_URL
**Ne:** Her servisin **kendi** veritabanına bağlantı adresi; kullanıcı adı ve şifre içinde.
**Neden dört ayrı:** Database-per-service kuralı — bir servis başka servisin verisine
doğrudan dokunamaz. Aynı Postgres örneğinde dört ayrı veritabanı var:
`auth_db`, `user_db`, `business_db`, `menu_db`.
**Sızarsa:** Veritabanına doğrudan erişim. Şu an ağ tarafı `0.0.0.0/0` açık olduğu için
tek koruma bu adresteki şifre — bu yüzden en dikkat edilmesi gereken ikinci sır.

## SMTP_USER · SMTP_PASSWORD
**Ne:** E-posta gönderen Gmail hesabı ve onun **uygulama şifresi** (hesabın asıl şifresi
değil, Google'ın uygulamalar için ürettiği 16 haneli şifre).
**Kim kullanır:** mail worker — doğrulama kodu ve hoş geldin e-postalarını gönderir.
**Sızarsa:** Senin adresinden e-posta gönderilebilir. Google hesabından o uygulama
şifresini iptal etmek yeterli, ana şifreyi değiştirmek gerekmez.

## OPENAI_API_KEY
**Ne:** OpenAI faturalandırma anahtarı.
**Kim kullanır:** chatbot servisi — sohbet cevabı, RAG için embedding üretimi ve sesli
yorumun metne çevrilmesi (Whisper).
**Sızarsa:** Senin hesabına **para harcanır**. Sızdığından şüphelenirsen OpenAI panelinden
anahtarı iptal edip yenisini üret.

---

## Sır olmayan, ama karıştırılan değerler

- `REDIS_QUEUE_URL` / `REDIS_CACHE_URL`: Render'ın iç ağındaki Redis adresi, şifresiz.
  Dışarıdan erişilemez, bu yüzden `render.yaml` içinde açıkça yazılı.
- `GOMULU_WORKERLAR`: Hangi worker'ın o servisin içinde çalışacağını söyler
  (`mail`, `account`, `rating,push,cekilis`). Sır değil, yapılandırma.
- `INTERNAL_TOKEN` ile `JWT_SECRET` farkı: JWT **kullanıcıyı** tanıtır, INTERNAL_TOKEN
  **servisi** tanıtır. Biri "sen kimsin", diğeri "sen bizden misin" sorusunu cevaplar.

## Sır değiştirmek gerekirse

1. Yeni değeri üret (`python -c "import secrets;print(secrets.token_hex(32))"`).
2. Render'da o değeri kullanan **tüm** servislerde aynı anda güncelle — biri eski kalırsa
   servisler birbirini reddeder.
3. `JWT_SECRET` değişirse kullanıcılar yeniden giriş yapar; `INTERNAL_TOKEN` değişirse
   worker'lar kısa süre 403 alır, yeniden dağıtım sonrası düzelir.
