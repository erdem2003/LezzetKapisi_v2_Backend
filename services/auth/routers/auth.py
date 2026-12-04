"""
Auth endpoint'leri — /auth/*

  POST /auth/register  → kayıt + doğrulama kodu maili (business veya user)
  POST /auth/verify    → kodu kontrol et → email_verified=true
  POST /auth/resend    → yeni doğrulama kodu gönder
  POST /auth/login      → şifre kontrol → access + refresh token
  POST /auth/refresh    → refresh token → yeni access + YENİ refresh token (rotasyon)
  POST /auth/logout     → refresh token'ı iptal et
  POST /auth/logout-all → kullanıcının tüm oturumlarını iptal et (access token ister)
  POST /auth/sifre-sifirla/iste    → şifremi unuttum: e-postaya 6 haneli kod
  POST /auth/sifre-sifirla/onayla  → kod + yeni şifre → şifre değişir, tüm oturumlar kapanır
  POST /auth/google      → Google kimlik jetonu → hesap bul/aç → access + refresh token

Roller (user/business) aynı akıştan geçer; fark sadece credentials.role ve token'daki role.
"""

import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from shared import event_bus
from shared import ratelimit
from shared.internal_auth import require_internal_token
from shared.auth_dep import CurrentUser, get_current_user
from shared.jwt_utils import create_access_token, create_refresh_token, decode_refresh_token

from services.auth.config import settings
from services.auth.db import get_pool
from services.auth.schemas import (
    SifreDegistirRequest,
    DeleteAccountRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResendRequest,
    TokenResponse,
    VerifyRequest,
    DeviceTokenRequest,
    DeviceTokensOut,
    GoogleGirisRequest,
    SifreSifirlaIsteRequest,
    SifreSifirlaOnaylaRequest,
)
from services.auth.security import (
    generate_activation_code,
    hash_password,
    hash_token,
    verify_password,
)
from services.auth.repository import admin_repo
from services.auth.repository import credentials_repo as cr
from services.auth.repository import device_tokens_repo as dt_repo
from services.auth.repository import email_verification_repo as ev
from services.auth.repository import refresh_token_repo as rt

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("auth")

CODE_TTL_MIN = 10   # doğrulama kodunun geçerlilik süresi (dakika)
MAX_ATTEMPTS = 3    # kaç yanlış denemeden sonra yeni kod üretilir
MAX_RESEND = 5      # toplam kaç kez yeni kod üretilebilir (e-posta bombasını sınırlar)

# Sabit bcrypt hash — hesap YOKKEN de bcrypt'in tam süresi kadar beklensin diye.
# Olmadan: cred is None kısa-devre yapıp bcrypt hiç çalışmazdı → "hesap yok" yanıtı
# "şifre yanlış" yanıtından ölçülebilir derecede HIZLI dönerdi. Mesaj aynı olsa da
# yanıt SÜRESİ e-postanın kayıtlı olup olmadığını sızdırırdı (zamanlama yan-kanalı).
_DUMMY_HASH = "$2b$12$bILQw/IL7InplPfVlWu3uOd1mp/vfJZAwuB2dujHY1BA5tfrr6uEK"


def _access_token(cred) -> str:
    """Faz 10: çalışanın token'ı bağlı işletmeyi (`biz`) ve şifre değiştirme zorunluluğunu
    (`sd`) taşır; refresh'te de credential'dan tazelenir (işletme değişemez ama bayrak değişir)."""
    isletme = str(cred["isletme_id"]) if cred["isletme_id"] else None
    return create_access_token(str(cred["id"]), cred["role"], settings,
                               isletme_id=isletme, sifre_degismeli=cred["sifre_degismeli"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Hız sınırı (güvenlik denetimi 2026-09-25)
# ---------------------------------------------------------------------------
# NEDEN UYGULAMADA: /auth/ için nginx'te 1 r/s sınırı var ama CANLIDA nginx yok —
# Vercel doğrudan Render'a yönlendiriyor. Sınır yalnız gateway'de kalınca canlıda
# şifre denemesi, kod kaba kuvveti ve e-posta bombası sınırsızdı.
# İki anahtar birlikte: E-POSTA (tek hesaba yönelik saldırı) + IP (çok hesaba tarama).
# Sayaç cache Redis'inde; Redis yoksa fail-open (ratelimit modülünün kararı).
SINIRLAR = {
    # kapsam: (limit, pencere_sn)
    "login_eposta": (10, 900),
    "login_ip": (30, 900),
    "register_eposta": (3, 3600),
    "register_ip": (10, 3600),
    "verify_eposta": (10, 3600),
    "resend_eposta": (5, 3600),
    "sifirla_iste_eposta": (3, 3600),
    "sifirla_iste_ip": (10, 3600),
    "sifirla_onayla_eposta": (10, 3600),
    "google_ip": (30, 900),
}


def _askida_mi(cred) -> bool:
    bitis = cred["askiya_bitis"] if cred is not None else None
    return bitis is not None and bitis > _now()


def _aski_mesaji(cred) -> str:
    bitis = cred["askiya_bitis"]
    sure = "kalıcı olarak" if bitis.year >= 9999 else f"{bitis.strftime('%d.%m.%Y %H:%M')} tarihine kadar"
    sebep = f" Sebep: {cred['askiya_sebebi']}" if cred["askiya_sebebi"] else ""
    return f"Hesabın {sure} askıya alındı.{sebep}"


def _ip_ozeti(ip: str) -> str:
    """KVKK: IP düz saklanmaz. HMAC ile özetlenir; sır IP_HASH_SECRET (yoksa JWT sırrından türer)."""
    import hashlib
    import hmac
    sir = (settings.ip_hash_secret or f"ip:{settings.jwt_secret}").encode()
    return hmac.new(sir, ip.encode(), hashlib.sha256).hexdigest()


def _istemci_ip(request: Request) -> str:
    """Vercel/Render arkasında gerçek istemci X-Forwarded-For'un İLK değeridir."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "bilinmiyor"


async def _sinirla(kapsam: str, anahtar: str) -> None:
    limit, pencere = SINIRLAR[kapsam]
    izin, _ = await ratelimit.hit(f"auth_{kapsam}", anahtar.lower(), limit, pencere)
    if not izin:
        log.warning("Auth hiz siniri asildi: %s", kapsam)
        raise HTTPException(
            status_code=429,
            detail="Çok fazla deneme. Bir süre sonra tekrar dene.",
            headers={"Retry-After": str(pencere)},
        )


async def _kuyruga_dogrulama_maili(email: str, code: str) -> None:
    """Doğrulama kodu mailini kuyruğa bırakır (Mail Worker gönderir).

    TRANSACTION'IN DIŞINDA, commit'ten SONRA çağrılır: SMTP ~2 sn sürüyordu ve
    transaction'ın içindeydi; eşzamanlı kayıtlarda asyncpg havuzu tükeniyordu.

    Bu publish BEST-EFFORT DEĞİL (yıldız/yorum event'lerinden farkı bu): kuyruğa
    bırakılamazsa 503 döner. Sebebi — yıldız event'i kaybolursa ortalama biraz geç
    güncellenir, kimse etkilenmez; doğrulama maili kaybolursa kullanıcı kodu HİÇ
    alamaz ve hesap kullanılamaz hale gelir. Kullanıcı birazdan tekrar kayıt/resend
    denediğinde doğrulanmamış kaydın üstüne yazılır (claim_or_create_credential),
    yani tekrar denemek temiz çalışır.
    """
    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {
                "type": event_bus.EVENT_MAIL_VERIFICATION,
                "email": email,
                "code": code,
            },
        )
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail="Doğrulama kodu şu an gönderilemiyor, birazdan tekrar dene.",
        ) from e


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------
@router.post("/register", status_code=201, response_model=MessageResponse)
async def register(body: RegisterRequest, request: Request):
    """Kayıt: kimlik oluştur (veya doğrulanmamışın üstüne yaz) + kod üret + maili kuyruğa bırak.

    Transaction YALNIZCA DB işini kapsar; mail kuyruğa commit'ten SONRA bırakılır
    (bkz. _kuyruga_dogrulama_maili). E-posta zaten DOĞRULANMIŞ bir hesaba aitse
    409 döner (squatting koruması).
    """
    await _sinirla("register_ip", _istemci_ip(request))
    await _sinirla("register_eposta", body.email)

    code = generate_activation_code()
    code_hash = hash_token(code)
    password_hash = await asyncio.to_thread(hash_password, body.password)  # bcrypt bloklayıcı
    expires_at = _now() + timedelta(minutes=CODE_TTL_MIN)

    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            credential_id = await cr.claim_or_create_credential(
                conn, body.email, password_hash, body.role
            )
            if credential_id is None:
                raise HTTPException(status_code=409, detail="Bu e-posta zaten kayıtlı.")

            # #4 (test raporu 2026-11-24) — KVKK / kullanım koşulları onayının izi.
            # Aynı transaction: hesap açılıp onay kaydı düşmezse kayıt da olmamış sayılır.
            for onay in body.onaylar:
                await conn.execute(
                    "INSERT INTO yasal_onaylar (credential_id, belge, surum) VALUES ($1, $2, $3)",
                    credential_id, onay.belge, onay.surum,
                )

            gonderim = await ev.create_verification(conn, credential_id, code_hash, expires_at)
            if gonderim > MAX_RESEND:
                # Yeniden kayıt bir yeniden gönderimdir; sınır aşılınca kod yazılmaz
                # (raise transaction'ı geri alır) ve mail gitmez.
                raise HTTPException(
                    status_code=429, detail="Çok fazla kod istendi. Bir süre sonra tekrar dene."
                )
    # ← commit oldu, DB bağlantısı serbest. Mail artık kimseyi bekletmiyor.

    # Faz 9 — "aynı adresten çok hesap" uyarısı için IP ÖZETİ (best-effort; kayıt bozulmaz).
    try:
        await admin_repo.kayit_ip_yaz(pool, credential_id, _ip_ozeti(_istemci_ip(request)))
        await admin_repo.eski_ip_ozetlerini_sil(pool)      # 30 gün saklama, tembel
    except Exception as e:
        log.warning("IP ozeti yazilamadi: %s", e)

    await _kuyruga_dogrulama_maili(body.email, code)

    return MessageResponse(message="Kayıt alındı. Doğrulama kodu e-postana gönderildi.")


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
@router.post("/verify", response_model=MessageResponse)
async def verify(body: VerifyRequest):
    """Aktivasyon kodunu (ve şifreyi) doğrular.

    - Doğru kod  → email_verified=true, doğrulama satırı silinir.
    - Yanlış kod → attempts+1; MAX_ATTEMPTS'e ulaşınca yeni kod üretilip mail atılır.
    - Süre dolmuş → yeni kod istenmeli.
    Not: 'yanlış kod' durumunda hata FIRLATILMAZ; yoksa attempts artışı geri alınır.
    """
    await _sinirla("verify_eposta", body.email)
    new_code_sent = None          # 3. yanlıştan sonra yeni kod üretildiyse dolar
    result: tuple[int, str] | None = None

    pool = get_pool()
    # Şifre kontrolü transaction'ın DIŞINDA (bcrypt ~250 ms; bağlantıyı tutmasın).
    # Hesap yoksa da dummy hash'e karşı çalışır — zamanlama yan kanalı olmasın (login ile aynı).
    on_kayit = await cr.get_credential_by_email(pool, body.email)
    kontrol_hash = on_kayit["password_hash"] if on_kayit is not None else _DUMMY_HASH
    sifre_ok = await asyncio.to_thread(verify_password, body.password, kontrol_hash)

    async with pool.acquire() as conn:
        async with conn.transaction():
            cred = await cr.get_credential_by_email(conn, body.email)
            if cred is None:
                result = (404, "Bu e-postayla kayıt bulunamadı.")
            elif cred["email_verified"]:
                result = (200, "E-posta zaten doğrulanmış.")
            else:
                v = await ev.get_verification_for_update(conn, cred["id"])
                if v is None:
                    result = (400, "Aktif doğrulama kodu yok. Yeni kod iste.")
                elif v["expires_at"] <= _now():
                    result = (400, "Kodun süresi doldu. Yeni kod iste.")
                elif (sifre_ok and cred["password_hash"] == kontrol_hash
                      and hash_token(body.code) == v["code_hash"]):
                    # Şifre de doğru olmalı (bkz. VerifyRequest). Hash karşılaştırması: iki
                    # okuma arasında yeniden kayıt şifreyi değiştirdiyse doğrulama geçmez.
                    await cr.set_email_verified(conn, cred["id"])
                    await ev.delete_verification(conn, cred["id"])
                    result = (200, "E-posta doğrulandı. Artık giriş yapabilirsin.")
                else:
                    attempts = await ev.increment_attempts(conn, cred["id"])
                    if attempts >= MAX_ATTEMPTS:
                        if v["resend_count"] >= MAX_RESEND:
                            result = (429, "Çok fazla hatalı deneme. Bir süre sonra tekrar dene.")
                        else:
                            new_code_sent = generate_activation_code()
                            new_expires = _now() + timedelta(minutes=CODE_TTL_MIN)
                            await ev.reset_with_new_code(
                                conn, cred["id"], hash_token(new_code_sent), new_expires
                            )
                            # Mail transaction'ın DIŞINDA kuyruğa bırakılır (aşağıda);
                            # new_code_sent dolu kalarak bunu işaret eder.
                            #
                            # 400 (200 DEĞİL): doğrulama BAŞARISIZ oldu. Yeni kod göndermek
                            # bir yan etki; işlemin sonucu değil. 200 dönseydi çağıran taraf
                            # bunu "doğrulandı" sanardı — mesaj metnine bakmadan ayırt etmesi
                            # imkânsız olurdu (mobilde tam olarak bu hata yaşandı).
                            result = (400, f"{MAX_ATTEMPTS} kez yanlış girildi. E-postana YENİ kod gönderildi.")
                    else:
                        kalan = MAX_ATTEMPTS - attempts
                        # Kod mu şifre mi yanlış, SÖYLENMEZ: söylenseydi saldırgan ikisini
                        # ayrı ayrı deneyebilirdi.
                        result = (400, f"Kod veya şifre yanlış. {kalan} deneme hakkın kaldı.")
    # ← commit oldu

    # 3 yanlış denemeden sonra yeni kod üretildiyse maili şimdi kuyruğa bırak.
    if new_code_sent is not None:
        await _kuyruga_dogrulama_maili(body.email, new_code_sent)

    status, message = result
    if status == 200:
        return MessageResponse(message=message)
    return JSONResponse(status_code=status, content={"detail": message})


# ---------------------------------------------------------------------------
# resend
# ---------------------------------------------------------------------------
@router.post("/resend", response_model=MessageResponse)
async def resend(body: ResendRequest):
    """Yeni doğrulama kodu üretip gönderir (süre dolduysa veya kullanıcı isterse)."""
    await _sinirla("resend_eposta", body.email)
    new_code = generate_activation_code()
    expires_at = _now() + timedelta(minutes=CODE_TTL_MIN)
    result: tuple[int, str] | None = None
    kod_uretildi = False          # yalnızca gerçekten yeni kod yazıldıysa mail kuyruğa girer

    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            cred = await cr.get_credential_by_email(conn, body.email)
            if cred is None:
                result = (404, "Bu e-postayla kayıt bulunamadı.")
            elif cred["email_verified"]:
                result = (400, "E-posta zaten doğrulanmış.")
            else:
                v = await ev.get_verification_for_update(conn, cred["id"])
                if v is not None and v["resend_count"] >= MAX_RESEND:
                    result = (429, "Çok fazla kod istendi. Bir süre sonra tekrar dene.")
                else:
                    if v is None:
                        await ev.create_verification(conn, cred["id"], hash_token(new_code), expires_at)
                    else:
                        await ev.reset_with_new_code(conn, cred["id"], hash_token(new_code), expires_at)
                    kod_uretildi = True      # mail transaction'ın DIŞINDA kuyruğa bırakılacak
                    result = (200, "Yeni doğrulama kodu e-postana gönderildi.")
    # ← commit oldu

    if kod_uretildi:
        await _kuyruga_dogrulama_maili(body.email, new_code)

    status, message = result
    if status == 200:
        return MessageResponse(message=message)
    return JSONResponse(status_code=status, content={"detail": message})


# ---------------------------------------------------------------------------
# login
# ---------------------------------------------------------------------------
@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request):
    """Şifre doğru + e-posta doğrulanmışsa access + refresh token verir."""
    await _sinirla("login_ip", _istemci_ip(request))
    await _sinirla("login_eposta", body.email)
    pool = get_pool()
    cred = await cr.get_credential_by_email(pool, body.email)

    # Kullanıcı yok veya şifre yanlış → aynı generic mesaj (e-posta sızdırmamak için).
    # bcrypt HER İKİ durumda da çalışır (hesap yoksa sabit dummy hash'e karşı) —
    # yoksa yanıt süresi mesajdan bağımsız olarak hesabın var olup olmadığını sızdırırdı.
    password_hash = cred["password_hash"] if cred is not None else _DUMMY_HASH
    verified = await asyncio.to_thread(verify_password, body.password, password_hash)
    ok = cred is not None and verified
    if not ok:
        raise HTTPException(status_code=401, detail="E-posta veya şifre hatalı.")
    if not cred["email_verified"]:
        raise HTTPException(status_code=403, detail="Önce e-postanı doğrulamalısın.")
    if _askida_mi(cred):
        raise HTTPException(status_code=403, detail=_aski_mesaji(cred))

    user_id = str(cred["id"])
    access = _access_token(cred)
    refresh = create_refresh_token(user_id, cred["role"], settings)

    # Refresh token'ın HASH'i DB'ye (iptal edebilmek için); süresi token ile aynı.
    refresh_expires = _now() + timedelta(days=settings.refresh_token_ttl_days)
    await rt.create_refresh_token(pool, cred["id"], hash_token(refresh), refresh_expires)

    return TokenResponse(access_token=access, refresh_token=refresh,
                         sifre_degismeli=cred["sifre_degismeli"])


# ---------------------------------------------------------------------------
# refresh
# ---------------------------------------------------------------------------
def _ardil_jti(oncul_hash: str) -> str:
    """#20 — ardılın jti'si öncülden türetilir (HMAC, JWT sırrıyla). Sırrı bilmeyen
    türetemez; öncül hash'leri benzersiz olduğu için ardıl jti'leri de benzersizdir."""
    return hmac.new(settings.jwt_secret.encode(), b"refresh-ardil:" + oncul_hash.encode(),
                    hashlib.sha256).hexdigest()[:32]


def _ardil_token(cred, oncul_hash: str, expire: datetime) -> str:
    return create_refresh_token(str(cred["id"]), cred["role"], settings,
                                jti=_ardil_jti(oncul_hash), expire=expire)


async def _kayip_yanit_tekrari(pool, oncul_hash: str, subject_id) -> "TokenResponse | None":
    """#20 (test raporu 2026-11-24) — yakılmış token'ın tekrarı, yanıtı kaybolmuş bir
    rotasyonun TEKRAR DENEMESİ mi?

    Olay: rotasyon sunucuda oldu, yanıt ağda kayboldu, istemci aynı öncülü tekrar gönderdi
    → eskiden "çalıntı" sayılıp kullanıcının bütün oturumları kapanıyordu.

    Kural: öncül son N sn içinde yakılmışsa VE ardılı hiç kullanılmamışsa, AYNI ardılı
    yeniden üretip döndür. YENİ bir zincir AÇILMAZ: çalınmış bir kopya pencere içinde gelse
    bile meşru kullanıcıyla aynı zinciri paylaşır; ikisinden biri ardılı kullandığında
    diğerinin sonraki kullanımı yine yeniden kullanım olarak yakalanır. Ardıl kullanılmışsa,
    pencere geçmişse ya da yeniden üretilen token kayıttakiyle eşleşmiyorsa (ör. rol değişti)
    None döner ve çağıran eski davranışla tüm oturumları kapatır."""
    ardil = await rt.get_unused_successor(pool, oncul_hash, settings.refresh_tekrar_penceresi_sn)
    if ardil is None:
        return None
    cred = await cr.get_credential_by_id(pool, subject_id)
    if cred is None or _askida_mi(cred):
        return None
    token = _ardil_token(cred, oncul_hash, ardil["expires_at"])
    if hash_token(token) != ardil["token_hash"]:
        return None
    log.info("Refresh tekrar denemesi (kaybolan yanit) — ayni ardil dondu: subject=%s", subject_id)
    return TokenResponse(access_token=_access_token(cred), refresh_token=token,
                         sifre_degismeli=cred["sifre_degismeli"])


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest):
    """Geçerli refresh token → yeni access + YENİ refresh token (rotasyon, C4).

    Her yenilemede eski refresh token yakılır ve yenisi basılır. İki kazancı var:

    1) Çalınan bir kopyanın ömrü, meşru uygulamanın bir sonraki yenilemesine kadar
       kısalır (30 gün yerine dakikalar).
    2) HIRSIZLIK GÖRÜNÜR OLUR: yakılmış bir token ikinci kez gelirse bu kaza değildir
       — aynı token'ın iki sahibi var demektir. O anda kullanıcının TÜM oturumları
       iptal edilir; meşru kullanıcı şifresiyle geri girer, hırsız giremez.
    """
    # 1) İmza/tip/süre kontrolü (JWT olarak).
    user_id = decode_refresh_token(body.refresh_token, settings)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Geçersiz veya süresi dolmuş refresh token.")

    pool = get_pool()
    gelen_hash = hash_token(body.refresh_token)

    # 2) Token'ı DURUMUNA BAKMADAN bul: "hiç yok" ile "yakılmış" ayrımı gerekiyor.
    row = await rt.get_by_hash(pool, gelen_hash)
    if row is None:
        raise HTTPException(status_code=401, detail="Refresh token geçersiz.")

    # 3) HARCANMIŞ token yeniden geldi = çalıntı sinyali → tüm oturumları kapat.
    #    (Çıkış yapılmış token'lar SİLİNDİĞİ için buraya düşmez — bkz. repository.)
    if row["revoked"]:
        # #20 — kaybolan yanıtın tekrarı mı? (pencere içinde + ardıl hiç kullanılmamış)
        tekrar = await _kayip_yanit_tekrari(pool, gelen_hash, row["subject_id"])
        if tekrar is not None:
            return tekrar
        await rt.delete_all_for_subject(pool, row["subject_id"])
        log.warning(
            "Refresh token yeniden kullanildi (calinti olabilir) — tum oturumlar iptal edildi: subject=%s",
            row["subject_id"],
        )
        raise HTTPException(
            status_code=401,
            detail="Oturum güvenliği nedeniyle tüm oturumlar kapatıldı. Lütfen tekrar giriş yap.",
        )

    if row["expires_at"] <= _now():
        raise HTTPException(status_code=401, detail="Refresh token süresi dolmuş.")

    # 4) Yeni token'lar için güncel rol lazım → credential'dan al.
    cred = await cr.get_credential_by_id(pool, row["subject_id"])
    if cred is None:
        raise HTTPException(status_code=401, detail="Kimlik bulunamadı.")
    if _askida_mi(cred):
        # Askıdaki hesap oturum uzatamaz (askıya alırken refresh'ler zaten silinir; bu
        # kontrol yarışta arada kalan istek içindir).
        raise HTTPException(status_code=401, detail=_aski_mesaji(cred))

    # #20 — ardıl DETERMİNİSTİK: jti öncülden türetilir, exp saniyeye yuvarlanıp DB'ye de
    # aynen yazılır. Yanıt yolda kaybolup aynı öncül tekrar gelirse AYNI token üretilebilir.
    yeni_expires = (_now() + timedelta(days=settings.refresh_token_ttl_days)).replace(microsecond=0)
    yeni_refresh = _ardil_token(cred, gelen_hash, yeni_expires)

    # 5) ROTASYON — tek transaction: ya ikisi de olur ya hiçbiri.
    #    Ayrı ayrı olsaydı araya düşen bir hata ya kullanıcıyı token'sız bırakır
    #    (eski iptal, yeni yok) ya da iki geçerli token üretirdi.
    yaris = False
    async with pool.acquire() as conn:
        async with conn.transaction():
            if await rt.mark_rotated(conn, gelen_hash):
                ardil_id = await rt.create_refresh_token(
                    conn, cred["id"], hash_token(yeni_refresh), yeni_expires
                )
                await rt.set_replaced_by(conn, gelen_hash, ardil_id)
            else:
                # Aynı token'ı başka bir istek bizden önce çevirdi: ikinci kullanım.
                yaris = True
    if yaris:
        # Aynı token'la eşzamanlı ikinci istek (ör. istemcinin bağlantı hatası tekrarı, ilki
        # henüz yanıtlanmadan): ilki ardılı bastıysa aynı ardılı döndür.
        tekrar = await _kayip_yanit_tekrari(pool, gelen_hash, row["subject_id"])
        if tekrar is not None:
            return tekrar
        await rt.delete_all_for_subject(pool, row["subject_id"])
        log.warning("Refresh token eszamanli yeniden kullanildi — tum oturumlar iptal: subject=%s",
                    row["subject_id"])
        raise HTTPException(
            status_code=401,
            detail="Oturum güvenliği nedeniyle tüm oturumlar kapatıldı. Lütfen tekrar giriş yap.",
        )

    access = _access_token(cred)
    return TokenResponse(access_token=access, refresh_token=yeni_refresh,
                         sifre_degismeli=cred["sifre_degismeli"])


# ---------------------------------------------------------------------------
# logout
# ---------------------------------------------------------------------------
@router.post("/sifre-degistir", response_model=TokenResponse)
async def sifre_degistir(body: SifreDegistirRequest, user: CurrentUser = Depends(get_current_user)):
    """Faz 10 — şifre değiştirme (çalışanın ilk girişinde zorunlu). Eski şifre istenir.
    Tüm oturumlar kapanır ve bu cihaza yeni token çifti verilir: geçici şifreyi bilen
    başka bir cihaz (ör. işletme sahibi) açık kalmasın."""
    pool = get_pool()
    cred = await cr.get_credential_with_password(pool, UUID(user.user_id))
    if cred is None:
        raise HTTPException(status_code=404, detail="Kimlik bulunamadı.")
    if not await asyncio.to_thread(verify_password, body.eski_sifre, cred["password_hash"]):
        raise HTTPException(status_code=403, detail="Mevcut şifre hatalı.")
    if body.eski_sifre == body.yeni_sifre:
        raise HTTPException(status_code=422, detail="Yeni şifre eskisiyle aynı olamaz.")
    yeni_hash = await asyncio.to_thread(hash_password, body.yeni_sifre)
    async with pool.acquire() as conn, conn.transaction():
        await cr.sifre_guncelle(conn, UUID(user.user_id), yeni_hash)
        await rt.delete_all_for_subject(conn, UUID(user.user_id))
    guncel = await cr.get_credential_by_id(pool, UUID(user.user_id))
    refresh = create_refresh_token(user.user_id, guncel["role"], settings)
    await rt.create_refresh_token(pool, guncel["id"], hash_token(refresh),
                                  _now() + timedelta(days=settings.refresh_token_ttl_days))
    return TokenResponse(access_token=_access_token(guncel), refresh_token=refresh)


# ---------------------------------------------------------------------------
# şifremi unuttum (2026-12-04)
# ---------------------------------------------------------------------------
SIFIRLAMA_MAX_DENEME = 5     # bu kadar yanlış koddan sonra kod geçersiz; yenisi istenir
SIFIRLAMA_MAX_GONDERIM = 5   # bir sıfırlama satırı yaşadıkça en fazla kaç kod gider
_SIFIRLAMA_YANITI = "Bu e-postaya kayıtlı bir hesap varsa sıfırlama kodu gönderildi."


async def _kuyruga_sifirlama_maili(email: str, code: str) -> None:
    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {"type": event_bus.EVENT_MAIL_SIFRE_SIFIRLAMA, "email": email, "code": code},
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail="Kod şu an gönderilemiyor, birazdan tekrar dene.") from e


@router.post("/sifre-sifirla/iste", response_model=MessageResponse)
async def sifre_sifirla_iste(body: SifreSifirlaIsteRequest, request: Request):
    """1. adım: hesap varsa e-postaya 6 haneli kod gider.

    Yanıt HESAP OLSA DA OLMASA DA AYNIDIR: "bu e-posta kayıtlı mı" sorusu bu uçtan
    cevaplanamamalı (hesap taraması). Askıdaki ve çalışan hesaplara kod gitmez — çalışanın
    şifresini işletme sahibi yönetir (internal /calisan/{id}/sifre)."""
    await _sinirla("sifirla_iste_ip", _istemci_ip(request))
    await _sinirla("sifirla_iste_eposta", body.email)
    pool = get_pool()
    cred = await cr.get_credential_by_email(pool, body.email)
    if cred is None or _askida_mi(cred) or cred["isletme_id"] is not None:
        return MessageResponse(message=_SIFIRLAMA_YANITI)

    code = generate_activation_code()
    gonderim = await pool.fetchval(
        """INSERT INTO sifre_sifirlama (credential_id, kod_hash, bitis)
           VALUES ($1, $2, $3)
           ON CONFLICT (credential_id) DO UPDATE
              SET kod_hash = EXCLUDED.kod_hash, bitis = EXCLUDED.bitis, deneme = 0,
                  gonderim = sifre_sifirlama.gonderim + 1
            WHERE sifre_sifirlama.gonderim < $4
           RETURNING gonderim""",
        cred["id"], hash_token(code), _now() + timedelta(minutes=CODE_TTL_MIN), SIFIRLAMA_MAX_GONDERIM,
    )
    if gonderim is None:
        # Sınır doldu: yeni kod yazılmadı. Yanıt yine aynı (sızıntı yok); kod gitmez.
        log.warning("Sifre sifirlama gonderim siniri doldu: %s", cred["id"])
        return MessageResponse(message=_SIFIRLAMA_YANITI)
    await _kuyruga_sifirlama_maili(cred["email"], code)
    return MessageResponse(message=_SIFIRLAMA_YANITI)


@router.post("/sifre-sifirla/onayla", response_model=MessageResponse)
async def sifre_sifirla_onayla(body: SifreSifirlaOnaylaRequest):
    """2. adım: kod doğruysa şifre değişir, e-posta doğrulanmış sayılır (kod o adrese gitti)
    ve TÜM oturumlar kapanır — şifreyi çalan biri açık oturumda kalmasın."""
    await _sinirla("sifirla_onayla_eposta", body.email)
    pool = get_pool()
    hata = HTTPException(status_code=400, detail="Kod hatalı ya da süresi dolmuş.")
    cred = await cr.get_credential_by_email(pool, body.email)
    if cred is None:
        raise hata
    kayit = await pool.fetchrow("SELECT * FROM sifre_sifirlama WHERE credential_id = $1", cred["id"])
    if kayit is None or kayit["bitis"] < _now() or kayit["deneme"] >= SIFIRLAMA_MAX_DENEME:
        raise hata
    if not hmac.compare_digest(kayit["kod_hash"], hash_token(body.kod)):
        await pool.execute("UPDATE sifre_sifirlama SET deneme = deneme + 1 WHERE credential_id = $1", cred["id"])
        raise hata

    yeni_hash = await asyncio.to_thread(hash_password, body.yeni_sifre)
    async with pool.acquire() as conn, conn.transaction():
        await cr.sifre_guncelle(conn, cred["id"], yeni_hash)
        if not cred["email_verified"]:
            await cr.set_email_verified(conn, cred["id"])
        await conn.execute("DELETE FROM sifre_sifirlama WHERE credential_id = $1", cred["id"])
        await rt.delete_all_for_subject(conn, cred["id"])
    return MessageResponse(message="Şifren değişti. Yeni şifrenle giriş yapabilirsin.")


# ---------------------------------------------------------------------------
# Google ile giriş (2026-12-04)
# ---------------------------------------------------------------------------
def _google_jetonu_dogrula(id_token: str) -> dict:
    """Jetonu Google'ın açık anahtarlarıyla doğrular (imza, süre, iss, aud).
    Bloklayıcı (anahtarlar HTTP ile iner, önbelleklenir) → to_thread ile çağrılır."""
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token as g_id_token
    bilgi = g_id_token.verify_oauth2_token(id_token, g_requests.Request(), audience=None)
    if bilgi.get("aud") not in settings.google_client_ids:
        raise ValueError("aud eslesmedi")
    return bilgi


@router.post("/google", response_model=TokenResponse)
async def google_giris(body: GoogleGirisRequest, request: Request):
    """Google kimlik jetonu → hesabı bul ya da aç → bizim access + refresh çiftimiz.

    - Google e-postayı doğrulamış olmalı (email_verified); yoksa reddedilir.
    - Aynı e-postayla hesap VARSA ona girilir (Google adresin sahibi olduğunu kanıtladı).
      O hesap henüz DOĞRULANMAMIŞSA şifresi sıfırlanır: doğrulanmamış kayıt, adresin sahibi
      olmayan biri tarafından açılmış olabilir; onun koyduğu şifre geçerli kalmamalı.
    - Hesap YOKSA 'user' rolüyle açılır, şifresi rastgele (bilinmez). İstenirse sonra
      "Şifremi unuttum" ile şifre konur. İşletme hesapları e-posta kaydıyla açılır.
    - Profil (kişiselleştirme) yoksa mobil, /user-api/users/me 404'ünden anlayıp sihirbaza götürür.
    """
    await _sinirla("google_ip", _istemci_ip(request))
    if not settings.google_client_ids:
        raise HTTPException(status_code=503, detail="Google ile giriş şu an kullanılamıyor.")
    try:
        bilgi = await asyncio.to_thread(_google_jetonu_dogrula, body.id_token)
    except Exception as e:
        log.info("Google jetonu reddedildi: %s", e)
        raise HTTPException(status_code=401, detail="Google girişi doğrulanamadı.")
    email = (bilgi.get("email") or "").strip().lower()
    if not email or not bilgi.get("email_verified"):
        raise HTTPException(status_code=401, detail="Google hesabının e-postası doğrulanmamış.")

    pool = get_pool()
    cred = await cr.get_credential_by_email(pool, email)
    if cred is not None and cred["isletme_id"] is not None:
        raise HTTPException(status_code=403, detail="Çalışan hesapları Google ile giriş yapamaz.")
    if cred is not None and _askida_mi(cred):
        raise HTTPException(status_code=403, detail=_aski_mesaji(cred))

    rastgele_hash = await asyncio.to_thread(hash_password, secrets.token_urlsafe(32))
    async with pool.acquire() as conn, conn.transaction():
        if cred is None:
            kimlik = await cr.create_credential(conn, email, rastgele_hash, "user")
            for onay in body.onaylar:
                await conn.execute(
                    "INSERT INTO yasal_onaylar (credential_id, belge, surum) VALUES ($1, $2, $3)",
                    kimlik, onay.belge, onay.surum,
                )
        else:
            kimlik = cred["id"]
            if not cred["email_verified"]:
                await cr.sifre_guncelle(conn, kimlik, rastgele_hash)
        if cred is None or not cred["email_verified"]:
            await cr.set_email_verified(conn, kimlik)
    if cred is None:
        try:
            await admin_repo.kayit_ip_yaz(pool, kimlik, _ip_ozeti(_istemci_ip(request)))
        except Exception as e:
            log.warning("IP ozeti yazilamadi: %s", e)

    guncel = await cr.get_credential_by_id(pool, kimlik)
    refresh = create_refresh_token(str(kimlik), guncel["role"], settings)
    await rt.create_refresh_token(pool, kimlik, hash_token(refresh),
                                  _now() + timedelta(days=settings.refresh_token_ttl_days))
    return TokenResponse(access_token=_access_token(guncel), refresh_token=refresh,
                         sifre_degismeli=guncel["sifre_degismeli"])


@router.post("/logout", response_model=MessageResponse)
async def logout(body: LogoutRequest):
    """Oturumu kapatır. Token bilinmese bile başarı döner (idempotent).

    Kaydı SİLER, 'harcandı' diye işaretlemez: işaretleseydi bu token sonradan bir kez
    daha gelince (ör. eski bir cihaz) sistem bunu çalıntı sanıp kullanıcının tüm
    oturumlarını boşuna kapatırdı.
    """
    pool = get_pool()
    await rt.delete_refresh_token(pool, hash_token(body.refresh_token))
    return MessageResponse(message="Çıkış yapıldı.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all(user: CurrentUser = Depends(get_current_user)):
    """Kullanıcının TÜM cihazlardaki oturumlarını kapatır ("telefonumu kaybettim").

    Refresh token değil ACCESS token ister: elinde geçerli access token olan zaten
    o hesabın sahibidir; ayrıca hangi cihazdan çağrıldığı fark etmeksizin hepsini
    kapatmak istiyoruz. Kendi refresh token'ın da iptal olur — yeniden giriş gerekir.
    """
    pool = get_pool()
    await rt.delete_all_for_subject(pool, UUID(user.user_id))
    log.info("Tum oturumlar kapatildi: subject=%s", user.user_id)
    return MessageResponse(message="Tüm cihazlardaki oturumlar kapatıldı.")


# ---------------------------------------------------------------------------
# #18 — Hesap silme (KVKK / GDPR "unutulma hakkı")
# ---------------------------------------------------------------------------
@router.delete("/account", response_model=MessageResponse)
async def delete_account(
    body: DeleteAccountRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Hesabı siler: kimlik kaydı gider, tüm oturumlar yakılır, kalan servislere
    silme event'i bırakılır.

    ŞİFRE TEKRARI ZORUNLU: access token'ı ele geçiren biri (ör. açık kalmış bir cihaz)
    hesabı silememeli. Geri dönüşü olmayan işlemler ikinci bir kanıt ister.

    ⚠️ BEST-EFFORT DEĞİL: event kuyruğa bırakılamazsa uç **503** döner ve kimlik SİLİNMEZ.
    Ters sırada olsaydı (önce sil, sonra yayınla) kuyruk düştüğünde kimlik silinir ama
    profil/menü/yorum verisi 4 veritabanında öksüz kalırdı — KVKK açısından kabul edilemez.
    Bu, C2'deki `stream:mail` kararının aynısıdır (DURUM.md §2.1).

    Neden dağıtık: kullanıcı verisi 4 ayrı veritabanında ve tek transaction YOK. Silme
    Account Worker tarafından, her servisin kendi internal ucu HTTP ile çağrılarak yapılır
    (worker başka servisin DB'sine dokunmaz). İşler idempotent olduğu için event iki kez
    işlense de sonuç değişmez."""
    pool = get_pool()
    cred = await cr.get_credential_with_password(pool, UUID(user.user_id))
    if cred is None:
        raise HTTPException(status_code=404, detail="Kimlik bulunamadı.")
    if not verify_password(body.password, cred["password_hash"]):
        raise HTTPException(status_code=403, detail="Şifre hatalı.")
    if cred["role"] == "employee":
        # Çalışan hesabını işletmesi yönetir (business `calisanlar` satırı öksüz kalmasın).
        raise HTTPException(status_code=403, detail="Çalışan hesabını yalnız işletmen silebilir.")
    calisanlar = await cr.isletme_calisanlari(pool, UUID(user.user_id)) if cred["role"] == "business" else []

    # 1) ÖNCE event: patlarsa hiçbir şey silinmemiş olur (fail-fast).
    try:
        await event_bus.publish(
            event_bus.STREAM_ACCOUNT_DELETED,
            {"sub_id": user.user_id, "role": cred["role"]},
        )
    except Exception as e:
        log.error("Hesap silme event'i kuyruğa bırakılamadı: %s", e)
        raise HTTPException(
            status_code=503,
            detail="Hesap silme şu an başlatılamıyor, lütfen biraz sonra tekrar dene.",
        )

    # 2) Sonra kimlik + oturumlar (refresh_tokens/email_verifications CASCADE ile gider).
    await cr.delete_credential(pool, UUID(user.user_id))
    # Faz 10: çalışan kimlikleri FK CASCADE ile gitti; ellerindeki access token da düşsün.
    for c in calisanlar:
        try:
            await event_bus.aski_isaretle(str(c), settings.access_token_ttl_min * 60)
        except Exception as e:
            log.warning("çalışan token'ı düşürülemedi (en geç token ömründe biter): %s", e)
    log.info("Hesap silindi: subject=%s role=%s calisan=%d", user.user_id, cred["role"], len(calisanlar))
    return MessageResponse(message="Hesabın silindi. Verilerin kaldırılıyor.")


# ---------------------------------------------------------------------------
# #13 — Cihaz jetonu (push bildirimi)
#
# Jeton auth_db'de tutuluyor çünkü bir HESABA ait ve `credentials` her iki rolü de
# (user + business) tutan tek tablo. Push Worker bu tabloyu doğrudan okumaz;
# aşağıdaki internal uçtan sorar (worker başka servisin DB'sine dokunmaz).
# ---------------------------------------------------------------------------
@router.post("/device-token", status_code=204)
async def register_device_token(
    body: DeviceTokenRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Cihazı bildirimlere kaydeder. Mobil bunu HER AÇILIŞTA çağırır — FCM jetonu
    kendiliğinden yenilenebiliyor ve eski jetona gönderilen bildirim sessizce kaybolur."""
    await dt_repo.upsert_token(get_pool(), body.token, UUID(user.user_id), body.platform)


@router.delete("/device-token", status_code=204)
async def unregister_device_token(
    body: DeviceTokenRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Çıkışta cihazı bildirimlerden düşürür.

    Silinmezse: telefonu devreden ya da çıkış yapan kullanıcının cihazına, hesabıyla
    ilgili bildirimler düşmeye devam ederdi."""
    await dt_repo.delete_token(get_pool(), body.token, UUID(user.user_id))


@router.get(
    "/internal/device-tokens/{subject_id}",
    response_model=DeviceTokensOut,
    dependencies=[Depends(require_internal_token)],
)
async def internal_device_tokens(subject_id: UUID):
    """İÇ UÇ — Push Worker çağırır: "bu hesabın hangi cihazları var?" """
    tokens = await dt_repo.tokens_for(get_pool(), subject_id)
    return {"subject_id": subject_id, "tokens": tokens}


@router.post(
    "/internal/device-tokens/prune",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_prune_tokens(body: list[str]):
    """İÇ UÇ — Push Worker, FCM'in "geçersiz" dediği jetonları buraya bildirir.

    Temizlenmezse ölü jetonlar her bildirimde boşuna denenir ve tablo şişer."""
    await dt_repo.delete_dead_tokens(get_pool(), body)
