"""
Auth endpoint'leri — /auth/*

  POST /auth/register  → kayıt + doğrulama kodu maili (business veya user)
  POST /auth/verify    → kodu kontrol et → email_verified=true
  POST /auth/resend    → yeni doğrulama kodu gönder
  POST /auth/login     → şifre kontrol → access + refresh token
  POST /auth/refresh   → refresh token → yeni access token
  POST /auth/logout    → refresh token'ı iptal et

Roller (user/business) aynı akıştan geçer; fark sadece credentials.role ve token'daki role.
"""

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from shared import event_bus
from shared.jwt_utils import create_access_token, create_refresh_token, decode_refresh_token

from services.auth.config import settings
from services.auth.db import get_pool
from services.auth.schemas import (
    AccessTokenResponse,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResendRequest,
    TokenResponse,
    VerifyRequest,
)
from services.auth.security import (
    generate_activation_code,
    hash_password,
    hash_token,
    verify_password,
)
from services.auth.repository import credentials_repo as cr
from services.auth.repository import email_verification_repo as ev
from services.auth.repository import refresh_token_repo as rt

router = APIRouter(prefix="/auth", tags=["auth"])

CODE_TTL_MIN = 10   # doğrulama kodunun geçerlilik süresi (dakika)
MAX_ATTEMPTS = 3    # kaç yanlış denemeden sonra yeni kod üretilir
MAX_RESEND = 5      # toplam kaç kez yeni kod üretilebilir (e-posta bombasını sınırlar)


def _now() -> datetime:
    return datetime.now(timezone.utc)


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
async def register(body: RegisterRequest):
    """Kayıt: kimlik oluştur (veya doğrulanmamışın üstüne yaz) + kod üret + maili kuyruğa bırak.

    Transaction YALNIZCA DB işini kapsar; mail kuyruğa commit'ten SONRA bırakılır
    (bkz. _kuyruga_dogrulama_maili). E-posta zaten DOĞRULANMIŞ bir hesaba aitse
    409 döner (squatting koruması).
    """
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

            await ev.create_verification(conn, credential_id, code_hash, expires_at)
    # ← commit oldu, DB bağlantısı serbest. Mail artık kimseyi bekletmiyor.

    await _kuyruga_dogrulama_maili(body.email, code)

    return MessageResponse(message="Kayıt alındı. Doğrulama kodu e-postana gönderildi.")


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
@router.post("/verify", response_model=MessageResponse)
async def verify(body: VerifyRequest):
    """Aktivasyon kodunu doğrular.

    - Doğru kod  → email_verified=true, doğrulama satırı silinir.
    - Yanlış kod → attempts+1; MAX_ATTEMPTS'e ulaşınca yeni kod üretilip mail atılır.
    - Süre dolmuş → yeni kod istenmeli.
    Not: 'yanlış kod' durumunda hata FIRLATILMAZ; yoksa attempts artışı geri alınır.
    """
    new_code_sent = None          # 3. yanlıştan sonra yeni kod üretildiyse dolar
    result: tuple[int, str] | None = None

    pool = get_pool()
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
                elif hash_token(body.code) == v["code_hash"]:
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
                        result = (400, f"Kod yanlış. {kalan} deneme hakkın kaldı.")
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
async def login(body: LoginRequest):
    """Şifre doğru + e-posta doğrulanmışsa access + refresh token verir."""
    pool = get_pool()
    cred = await cr.get_credential_by_email(pool, body.email)

    # Kullanıcı yok veya şifre yanlış → aynı generic mesaj (e-posta sızdırmamak için).
    ok = cred is not None and await asyncio.to_thread(
        verify_password, body.password, cred["password_hash"]
    )
    if not ok:
        raise HTTPException(status_code=401, detail="E-posta veya şifre hatalı.")
    if not cred["email_verified"]:
        raise HTTPException(status_code=403, detail="Önce e-postanı doğrulamalısın.")

    user_id = str(cred["id"])
    access = create_access_token(user_id, cred["role"], settings)
    refresh = create_refresh_token(user_id, cred["role"], settings)

    # Refresh token'ın HASH'i DB'ye (iptal edebilmek için); süresi token ile aynı.
    refresh_expires = _now() + timedelta(days=settings.refresh_token_ttl_days)
    await rt.create_refresh_token(pool, cred["id"], hash_token(refresh), refresh_expires)

    return TokenResponse(access_token=access, refresh_token=refresh)


# ---------------------------------------------------------------------------
# refresh
# ---------------------------------------------------------------------------
@router.post("/refresh", response_model=AccessTokenResponse)
async def refresh(body: RefreshRequest):
    """Geçerli refresh token → yeni access token."""
    # 1) İmza/tip/süre kontrolü (JWT olarak).
    user_id = decode_refresh_token(body.refresh_token, settings)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Geçersiz veya süresi dolmuş refresh token.")

    pool = get_pool()
    # 2) DB kontrolü: iptal edilmiş / bilinmeyen token reddedilir.
    row = await rt.get_active_by_hash(pool, hash_token(body.refresh_token))
    if row is None:
        raise HTTPException(status_code=401, detail="Refresh token geçersiz (iptal edilmiş).")

    # 3) Yeni access token için güncel rol lazım → credential'dan al.
    cred = await cr.get_credential_by_id(pool, row["subject_id"])
    if cred is None:
        raise HTTPException(status_code=401, detail="Kimlik bulunamadı.")

    access = create_access_token(str(cred["id"]), cred["role"], settings)
    return AccessTokenResponse(access_token=access)


# ---------------------------------------------------------------------------
# logout
# ---------------------------------------------------------------------------
@router.post("/logout", response_model=MessageResponse)
async def logout(body: LogoutRequest):
    """Refresh token'ı iptal eder. Token bilinmese bile başarı döner (idempotent)."""
    pool = get_pool()
    await rt.revoke_refresh_token(pool, hash_token(body.refresh_token))
    return MessageResponse(message="Çıkış yapıldı.")
