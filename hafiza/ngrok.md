# ngrok dalı — yerelde dene, telefonda gör, sonra canlıya al

> Kullanıcı kararı (2026-09-26): yeni servis/özellik önce **`ngrok` dalında** yerel yığında
> (Docker + nginx gateway) denenir. Telefon ngrok tüneli üzerinden bu yerel yığına bağlanır.
> İş bitince `master`/`render`'a alınır ve Render'a çıkar.

## Neden ayrı dal

- **`render`/`master`:** canlı ortam. Render bu daldan deploy eder, gateway Vercel'dir.
- **`ngrok`:** yerel yığın ve nginx gateway (`gateway/nginx.conf`, 8080). ngrok bu kapıyı internete açar.
  Render'ın kısıtları (SMTP engeli, uyuyan servisler, 512 MB) burada yok. Yeni işin gerçek davranışı önce burada görülür.

## Akış

```bash
# 1) Backend — ngrok dalında
git checkout ngrok
docker compose up -d --build              # çekirdek yığın + nginx gateway (localhost:8080)
python -m pytest -q                        # testler

# 2) Tünel (açık kaldıkça yaşar, Ctrl+C kapatır)
bash scripts/ngrok_baslat.sh              # "Tunel acik: https://<ad>.ngrok-free.app" yazar

# 3) Mobil — local.properties'e dokunmadan ngrok adresiyle derle, telefona kur
cd ../LezzetKapisiv2
./gradlew assembleDebug -PapiBaseUrl=https://<ad>.ngrok-free.app/
adb -s <telefon-seri-no> install -r app/build/outputs/apk/debug/app-debug.apk

# 4) Her şey çalışıyorsa canlıya
git checkout render && git merge ngrok && git push origin render   # Render deploy eder
```

- **Mesajlaşma WebSocket'i:** `-PapiBaseUrl`'den türetilir (`wss://<ad>.ngrok-free.app/`). nginx ve ngrok yükseltmeyi taşır.
- **Canlı APK:** parametresiz `./gradlew assembleDebug`. `local.properties` canlı adreste kalır.
- **ngrok adresi:** ücretsiz hesapta sabittir (hesabın dev domain'i). Değişirse APK yeni adresle yeniden derlenir.

## Güvenlik (ngrok gateway'i internete açar)

- `/…/internal/…` uçları nginx'te zaten dışarıya kapalıdır; ayrıca iç token ister.
- **Grafana (`/admin/grafana/`) ngrok üzerinden kapalıdır.** Bu rotada kimlik kontrolü yok; `$host ~* ngrok` → 404.
  Yerelden (`localhost:8080`) erişim sürer.
- nginx hız sınırları geçerli. Tünel yalnız test sırasında açık tutulur.
- **Yerel veri:** yerel veritabanındaki test verisi tünel açıkken internetten erişilebilir hâle gelir (yetki kurallarıyla).
  Gerçek kişisel veri yerel yığına konmaz.

## Fark: yerelde çalışıp canlıda çalışmayanlar

- **Mail (SMTP):** yerelde gider, Render ücretsiz planında engelli. Çözüm HTTPS tabanlı bir mail servisi, karar bekliyor.
- **Yemek tanıma (YOLO) ve BERT:** yerelde `--profile ai` ile çalışır, canlıda bellek yüzünden kapalıdır.
