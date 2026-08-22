# Push bildirimi kurulumu (#13) — SENİN YAPMAN GEREKEN 5 ADIM

Backend ve mobilin **Firebase gerektirmeyen tamamı yazıldı ve çalışıyor**. Geriye kalan
tek şey, yalnızca senin hesabınla yapılabilecek olan Firebase projesi.

## Şu an ne çalışıyor

| Parça | Durum |
|---|---|
| `stream:push` + Push Worker (retry/DLQ dahil) | ✅ ayakta, canlıda doğrulandı |
| `device_tokens` tablosu + 4 uç | ✅ 17 test yeşil |
| Yeni yorum / işletme cevabı → bildirim üretimi | ✅ canlıda doğrulandı |
| Mobil: jeton kaydetme/silme, bildirim izni | ✅ derleniyor |
| **Gerçek gönderim (FCM)** | ⏸ **kuru mod** — bildirimi loglar, göndermez |

> **Kuru mod nedir:** Worker bildirimi hazırlar, alıcının cihazlarını çözer, göndermiş
> gibi loglar. Akışın tamamı test edilebilir; yalnızca telefon bip diye ötmez.
> Kimlik bilgisi eklendiği anda **kod değişmeden** gerçek gönderime geçer.

---

## "Firebase yok" kuralını çiğniyor muyuz?

Hayır — ve jüri sorarsa cevap bu:

| | |
|---|---|
| **Yasak olan** | Firebase'in **veri katmanı**: Auth (kimlik), Firestore (veritabanı), Storage (dosya). v1'in bağımlılığı buydu ve v2'de tamamen kaldırıldı. |
| **Kullanılan** | FCM yalnızca **taşıyıcı**. Veri tutmaz, sorgulanmaz, kimlik doğrulamaz. Bildirimin Google'ın altyapısından telefona ulaşmasını sağlar. |

Alternatifi WebSocket/SSE'dir ama **uygulama kapalıyken çalışmaz** — bildirimin varlık
sebebi tam olarak o durumdur. Android'de arka plan bildirimi için pratikte tek yol FCM.

---

## Adımlar

### 1. Firebase projesi aç
[console.firebase.google.com](https://console.firebase.google.com) → **Proje ekle** →
adı `lezzet-kapisi` (Analytics gerekmez, kapatabilirsin).

### 2. Android uygulamasını kaydet
Proje ayarları → **Uygulama ekle → Android**
- Paket adı: `com.bitirmeprojesi.lezzetkapisiv2`
- İnen **`google-services.json`** dosyasını `LezzetKapisiv2/app/` klasörüne koy.

⚠️ Bu dosya repoya **girmez** (`.gitignore`'da). v1'de `firebase_connect.json` repoya
konmuştu; o hata tekrarlanmıyor.

### 3. Mobil tarafı aç
`app/build.gradle.kts` — bağımlılık ve eklenti ekle:

```kotlin
// en üstte
plugins {
    id("com.google.gms.google-services")
}

dependencies {
    implementation(platform("com.google.firebase:firebase-bom:33.7.0"))
    implementation("com.google.firebase:firebase-messaging")
}
```

Kök `build.gradle.kts`:
```kotlin
plugins {
    id("com.google.gms.google-services") version "4.4.2" apply false
}
```

Sonra `app/src/main/java/.../push/PushServisi.kt` dosyasını oluştur:

```kotlin
package com.bitirmeprojesi.lezzetkapisiv2.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/**
 * #13 — FCM'den gelen bildirimleri karşılar ve jeton yenilenince sunucuya bildirir.
 *
 * Jeton NEDEN kendiliğinden yenilenir: uygulama yeniden kurulunca, veri temizlenince
 * ya da Google gerekli gördüğünde. Yenilenen jeton sunucuya bildirilmezse bildirimler
 * ESKİ jetona gider ve sessizce kaybolur — bu yüzden onNewToken şart.
 */
class PushServisi : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        // Uygulama açıkken: doğrudan kaydet. Kapalıyken: bir sonraki açılışta
        // MainActivity zaten kaydediyor (çift kayıt zararsız — sunucu upsert yapıyor).
        val app = applicationContext as LezzetApp
        kotlinx.coroutines.GlobalScope.launch {
            app.authRepository.registerDeviceToken(token)
        }
    }

    override fun onMessageReceived(mesaj: RemoteMessage) {
        // Sunucu "notification" bloğu gönderiyor → uygulama ARKA PLANDAYKEN Android
        // bildirimi kendi çizer, buraya hiç uğramaz. Bu metot yalnız uygulama AÇIKKEN
        // çalışır; istersen burada uygulama içi bir şerit gösterebilirsin.
    }
}
```

Manifest'e (`<application>` içine):
```xml
<service
    android:name=".push.PushServisi"
    android:exported="false">
    <intent-filter>
        <action android:name="com.google.firebase.MESSAGING_EVENT" />
    </intent-filter>
</service>
```

### 4. Backend'e servis hesabı anahtarı ver
Firebase Console → **Proje ayarları → Servis hesapları → Yeni özel anahtar oluştur**
→ inen JSON'u projede repo DIŞINDA bir yere koy (ör. `C:\gizli\fcm-lezzet.json`).

`.env`:
```
FCM_PROJECT_ID=lezzet-kapisi
FCM_CREDENTIALS_FILE=/secrets/fcm.json
```

`docker-compose.yaml` → `push-worker` altına dosyayı bağla:
```yaml
    volumes:
      - C:\gizli\fcm-lezzet.json:/secrets/fcm.json:ro
```

### 5. Doğrula
```bash
docker compose up -d --build push-worker
docker compose logs push-worker --tail 5
```
"KURU MOD" uyarısı **kaybolmalı**. Sonra telefonunla giriş yap, başka bir hesapla
işletmene yorum yaz → bildirim düşmeli.

---

## Sorun giderme

| Belirti | Sebep |
|---|---|
| Log'da hâlâ "KURU MOD" | `FCM_PROJECT_ID` ya da `FCM_CREDENTIALS_FILE` boş / dosya konteynerde yok |
| "Cihaz kaydi yok, bildirim atlandi" | Telefon jetonu göndermemiş — uygulamada giriş yapıldı mı, `google-services.json` yerinde mi |
| Bildirim gelmiyor ama log "gonderildi" diyor | Android 13+ bildirim izni verilmemiş olabilir (Ayarlar → Uygulama → Bildirimler) |
| `stream:push:dlq` doluyor | `python -m scripts.dlq stream:push` ile bak — genelde geçersiz servis hesabı |
