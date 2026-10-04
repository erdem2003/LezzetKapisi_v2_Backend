"""
Ödüllü reklam uçları — /user-api/odul

  GET  /odul/durum   → bonus krediler + günlük kalan haklar          [JWT]
  POST /odul/talep   → istemci ödülü kendisi talep eder              [JWT, yalnız ODUL_ISTEMCI_TALEBI=true]
  GET  /odul/ssv     → Google AdMob Server-Side Verification callback [KİMLİKSİZ, imzalı]

NEDEN USER SERVİSİ: hak kullanıcının alanı. Ama veri user_db'de DEĞİL — Cache Redis'te
(bkz. shared/odul.py başlığı): ödülü asıl tüketen `shared/ratelimit.py` o Redis'i okuyor.
Bu router DB havuzuna hiç dokunmaz.

İKİ VERİLİŞ YOLU, TEK DEFTER:
  - Canlıda ödül YALNIZ `ssv` ile gelir: Google reklam izlendikten sonra imzalı bir GET
    atar; imza doğrulanmadan hiçbir şey verilmez. Mobil bu uca hiç dokunmaz.
  - `talep` yalnız test reklam birimleri içindir (onlarda SSV çağrısı GELMEZ). Kapalıyken
    403 — açık bırakılırsa reklam izlemeden istek atan herkes kredi basar.
  İkisi de aynı `odul.hak_ver`'e ve aynı `odul:islem:{id}` idempotentlik anahtarına düşer.

SSV KİMLİKSİZ ama gateway'de AÇIK (internal değil): çağıran Google, token taşıyamaz.
Güvenliği ECDSA imzası sağlar; imzasız/bozuk istek 400 alır.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from shared import odul
from shared.auth_dep import CurrentUser, get_current_user
from shared.ratelimit import rate_limit

from services.user.config import settings
from services.user.schemas import OdulDurumOut, OdulTalepOut, OdulTalepRequest

# Dakikada 10: bir reklam en az ~15-30 sn sürer; dakikada 10 talep dürüst istemcinin
# asla ulaşamayacağı, betikle denemeyi hemen kesen bir tavan.
TALEP_LIMITI = rate_limit("odul_talep", limit=10, window_s=60)

router = APIRouter(prefix="/user-api/odul", tags=["odul"])
logger = logging.getLogger("user")

_SISTEM_YOK = "Ödül sistemi şu an kullanılamıyor, biraz sonra tekrar dene."


async def _durum_govdesi(sub: str) -> dict:
    try:
        govde = await odul.durum(sub)
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail=_SISTEM_YOK)
    govde["istemci_talebi"] = settings.odul_istemci_talebi
    return govde


@router.get("/durum", response_model=OdulDurumOut)
async def odul_durum(user: CurrentUser = Depends(get_current_user)):
    """Kalan bonus krediler ve bugün kaç reklamın daha ödül vereceği (None: sınırsız).

    Rol kısıtı YOK: Chef ve sesli yanıt işletme hesabına da açık; sınır onlara da uygulanır."""
    return await _durum_govdesi(user.user_id)


@router.post("/talep", response_model=OdulTalepOut)
async def odul_talep(body: OdulTalepRequest, user: CurrentUser = Depends(TALEP_LIMITI)):
    """İstemci ödülü kendisi talep eder — YALNIZ ODUL_ISTEMCI_TALEBI açıksa.

    Aynı reklam_islem_id ikinci kez → 200 `verildi=false` (hata değil: mobil ağ kopunca
    tekrar dener; ikinci deneme "ödül zaten hesabında" demektir)."""
    if not settings.odul_istemci_talebi:
        raise HTTPException(status_code=403, detail="Ödül yalnızca reklam ağının doğrulamasıyla verilir.")

    hedef = str(body.hedef_id) if body.hedef_id is not None else None
    try:
        verildi = await odul.hak_ver(user.user_id, body.tur, hedef, body.reklam_islem_id)
    except odul.GunlukSinirDoldu:
        raise HTTPException(status_code=429, detail="Bugünkü ödül hakkın doldu.")
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail=_SISTEM_YOK)

    return {"tur": body.tur, "verildi": verildi, "durum": await _durum_govdesi(user.user_id)}


@router.get("/ssv")
async def odul_ssv(request: Request):
    """Google AdMob SSV callback'i. Parametreler FastAPI'ye tek tek bağlanmaz: imza,
    sorgu dizgisinin HAM hâli üzerinden doğrulanır (decode edilip yeniden kurulursa bozulur).

    Yanıt kodlarının anlamı Google'ın yeniden deneme davranışına göre seçildi:
      400 → imza geçersiz (log uyarısı). Sahte istek; tekrar denemenin anlamı yok.
      503 → Redis/anahtar sunucusu erişilemez. Google yeniden dener — ve bu kez işe yarar.
      200 → imza geçerli. Ödül verildi YA DA verilemez (bozuk custom_data, günlük sınır,
            aynı transaction_id). İkinci grupta da 200: imzalı bir isteği tekrar denetmek
            sonucu değiştirmez, yalnız aynı reddi tekrarlatır.
    """
    ham = request.scope.get("query_string", b"").decode("latin-1")
    try:
        p = await odul.ssv_dogrula(ham)
    except odul.SsvGecersiz as e:
        logger.warning("ssv reddedildi: %s", e)
        raise HTTPException(status_code=400, detail="İmza doğrulanamadı.")
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail=_SISTEM_YOK)

    islem_id = p.get("transaction_id") or ""
    cozulen = odul.custom_data_coz(p.get("custom_data", ""))
    try:
        sub = str(UUID(p.get("user_id", "")))
    except ValueError:
        sub = None
    # AdMob konsolundaki "Doğrula" düğmesi user_id/custom_data'sız imzalı bir istek atar;
    # o da buraya düşer ve 200 almalıdır.
    if sub is None or cozulen is None or not (8 <= len(islem_id) <= 128):
        logger.warning("ssv imzali ama odul bilgisi eksik/bozuk (islem=%s)", islem_id[:128])
        return {"verildi": False}

    tur, hedef = cozulen
    try:
        verildi = await odul.hak_ver(sub, tur, hedef, islem_id)
    except odul.GunlukSinirDoldu:
        logger.info("ssv gunluk sinir dolu (tur=%s)", tur)
        return {"verildi": False}
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail=_SISTEM_YOK)
    return {"verildi": verildi}
