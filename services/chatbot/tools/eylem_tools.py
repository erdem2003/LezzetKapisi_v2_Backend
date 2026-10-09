"""
Chef v2 eylem araçları (#88 · hafiza/chef-v2.md §22) — rezervasyon taslağı, rezervasyonlarım,
çekiliş sonucu, yakındaki fırsatlar.

ONAY KULLANICIDA, YAZMA MOBİLDE: bu araçların hiçbiri yazmaz. `propose_reservation` uygunluğu
kontrol edip TASLAK kart döner; kullanıcı "Onayla ve ayır"a basınca mobil, rezervasyonu kendi
JWT'siyle `POST /business-api/businesses/{id}/rezervasyon` ucuna gönderir. İptal de aynı:
kart → onay → `DELETE /rezervasyonlarim/{id}`. Böylece Chef salt okunur kalır ve model bir
yazma işlemini kullanıcı görmeden tetikleyemez (LangGraph interrupt'ına gerek kalmadı).

KİMLİK PARAMETRE DEĞİL (kisisel_tools ile aynı gerekçe): kullanıcı kimliği `kimlik.kim()`.

TOOL SAYISI: 33 → 37. Yönlendirici (yonlendirici.py) bunları yalnız "eylem" niyetinde bağlar;
diğer sorularda modelin gördüğü araç sayısı artmaz.
"""

from datetime import date, datetime, time, timedelta, timezone

from langchain_core.tools import tool

from services.chatbot import db, kimlik
from services.chatbot.repository import business_repo
from services.chatbot.tools.common import bos, isletme_idleri, yanit

# Türkiye 2016'dan beri yıl boyu UTC+3 (yaz saati yok). ZoneInfo slim imajda tzdata ister.
_IST = timezone(timedelta(hours=3))
_KIMLIKSIZ = "Kullanıcı bilgisi alınamadı; giriş yapmadan bu işlem yapılamaz."


def _tarih(metin: str) -> "date | None":
    m = (metin or "").strip().casefold()
    bugun = datetime.now(_IST).date()
    if m in ("", "bugun", "bugün", "bu akşam", "bu aksam", "bu gece"):
        return bugun
    if m in ("yarin", "yarın", "yarın akşam", "yarin aksam"):
        return bugun + timedelta(days=1)
    try:
        return date.fromisoformat(m)
    except ValueError:
        return None


def _saat(metin: str) -> "time | None":
    try:
        s, d = (metin or "").strip().replace(".", ":").split(":")[:2]
        return time(int(s), int(d))
    except (ValueError, TypeError):
        return None


@tool
async def propose_reservation(
    tarih: str, saat: str, kisi: int = 2,
    business_names: list[str] = None, business_ids: list[str] = None,
) -> dict:
    """Bir işletmede masa ayırtmak için TASLAK hazırlar: istenen saat uygun mu bakar, uygun
    değilse en yakın boş saatleri önerir. Rezervasyonu YAPMAZ; kullanıcı kartta onaylar.

    tarih: "YYYY-MM-DD" ya da "bugün"/"yarın". saat: "HH:MM" (ör. "20:00"). kisi: 1-20.
    İşletmeyi business_names (ad) ya da business_ids ile ver.
    Kullanıcı "X'te yarın 20:00 için 4 kişilik masa ayırt", "bu akşama yer var mı",
    "rezervasyon yap" dediğinde çağır. Saat söylemediyse "20:00" kullan."""
    if not kimlik.kim():
        return bos("rezervasyon_taslak", _KIMLIKSIZ)
    gun, saat_ = _tarih(tarih), _saat(saat)
    if gun is None or saat_ is None:
        return bos("rezervasyon_taslak", "Tarih ya da saat anlaşılamadı; kullanıcıya hangi gün ve saat olduğunu sor.")
    ids = await isletme_idleri(business_ids, business_names)
    if not ids:
        return bos("rezervasyon_taslak", "İşletme bulunamadı; adını UYDURMA, kullanıcıya hangi işletme olduğunu sor.")
    bid = ids[0]
    isletme = (await business_repo.by_ids(db.business_http(), [bid]) or [{}])[0]
    uygun = await business_repo.rezervasyon_uygun(db.business_http(), bid, gun, max(1, min(kisi, 20)))
    if not uygun.get("aktif"):
        return bos("rezervasyon_taslak", f"{isletme.get('business_name', 'Bu işletme')} uygulamadan rezervasyon almıyor.")
    hedef = datetime.combine(gun, saat_, tzinfo=_IST)
    slotlar = uygun.get("slotlar") or []
    istenen = next((s for s in slotlar if datetime.fromisoformat(s["baslangic"]).astimezone(_IST) == hedef), None)
    bos_slotlar = [s for s in slotlar if s.get("uygun")]
    # Alternatifler: istenen saate en yakın 3 boş slot.
    alternatif = sorted(bos_slotlar, key=lambda s: abs(datetime.fromisoformat(s["baslangic"]).astimezone(_IST) - hedef))[:3]
    kart = {
        "business_id": str(bid),
        "business_name": isletme.get("business_name"),
        "profile_photo": isletme.get("profile_photo"),
        "baslangic": hedef.isoformat(),
        "kisi": kisi,
        "uygun": bool(istenen and istenen.get("uygun")),
        "onay_gerekir": not uygun.get("otomatik_onay", True),
        "iptal_son_dk": uygun.get("iptal_son_dk"),
        "alternatifler": [s["baslangic"] for s in alternatif],
        "en_yakin": uygun.get("en_yakin"),
    }
    if kart["uygun"]:
        kart["alternatifler"] = []
    return yanit("rezervasyon_taslak", [kart])


@tool
async def get_my_reservations() -> dict:
    """Kullanıcının yaklaşan ve geçmiş rezervasyonlarını listeler (durum, işletme, saat, kişi).
    Kullanıcı "rezervasyonlarım", "rezervasyonumu iptal et", "saatini değiştir" dediğinde çağır.
    İptal ya da değişikliği SEN yapmazsın: kart üzerinden kullanıcı onaylar."""
    uid = kimlik.kim()
    if not uid:
        return bos("rezervasyon_listesi", _KIMLIKSIZ)
    rows = await business_repo.kullanici_rezervasyonlari(db.business_http(), uid)
    if not rows:
        return bos("rezervasyon_listesi", "Kullanıcının rezervasyonu yok.")
    return yanit("rezervasyon_listesi", rows[:10])


@tool
async def get_my_raffles() -> dict:
    """Kullanıcının katıldığı çekilişler ve kazandığı kuponlar (sonuç, kupon kodu, son kullanma).
    Kullanıcı "çekiliş sonucu", "kazandım mı", "kuponlarım" dediğinde çağır."""
    uid = kimlik.kim()
    if not uid:
        return bos("cekilis_listesi", _KIMLIKSIZ)
    ozet = await business_repo.kullanici_cekilis_ozeti(db.business_http(), uid)
    katildiklari = ozet.get("katildiklari") or []
    if not katildiklari and not ozet.get("kuponlar"):
        return bos("cekilis_listesi", "Kullanıcı henüz bir çekilişe katılmamış.")
    return {**yanit("cekilis_listesi", katildiklari), "kuponlar": ozet.get("kuponlar") or []}


@tool
async def get_deals_nearby(lat: float, lng: float) -> dict:
    """Kullanıcının yakınındaki aktif kampanya ve çekilişler (indirim, ilk siparişe tatlı, çekiliş).
    Kullanıcı "yakınımda fırsat var mı", "indirim/kampanya", "çekiliş var mı" dediğinde çağır.
    lat/lng bağlamdaki KULLANICININ KONUMU'ndan gelir; konum yoksa çağırma, konum iste."""
    f = await business_repo.yakin_firsatlar(db.business_http(), lat, lng)
    liste = ([{**k, "tur": "kampanya"} for k in f.get("kampanyalar") or []]
             + [{**c, "tur": "cekilis"} for c in f.get("cekilisler") or []])
    if not liste:
        return bos("firsat_listesi", "Yakında aktif kampanya ya da çekiliş yok.")
    return yanit("firsat_listesi", liste)


@tool
async def propose_group_decision(business_names: list[str] = None, business_ids: list[str] = None,
                                 baslik: str = "Nerede yesek?") -> dict:
    """Arkadaşlarla "Nerede yesek?" oylaması için TASLAK hazırlar: 2-5 aday işletme + başlık.
    Oylamayı BAŞLATMAZ; kullanıcı kartta arkadaşlarını seçip başlatır (Faz 12 karar odası).
    Kullanıcı "arkadaşlarla karar verelim", "grup oylaması aç", "bunları arkadaşlarıma sor"
    dediğinde çağır. Aday olarak önceki kartlardaki işletmeleri ya da adı geçenleri ver."""
    if not kimlik.kim():
        return bos("karar_taslak", _KIMLIKSIZ)
    ids = await isletme_idleri(business_ids, business_names)
    if len(ids) < 2:
        return bos("karar_taslak", "Oylama için en az 2 aday işletme gerekiyor; kullanıcıdan ya da önceki "
                                   "kartlardan işletme adı al. UYDURMA.")
    isletmeler = await business_repo.by_ids(db.business_http(), ids[:5])
    adaylar = [{"business_id": str(b["business_id"]), "business_name": b.get("business_name"),
                "profile_photo": b.get("profile_photo"), "average_star": b.get("average_star")}
               for b in isletmeler]
    return yanit("karar_taslak", [{"baslik": (baslik or "Nerede yesek?").strip()[:60], "adaylar": adaylar}])  # KararCreate.baslik ≤ 60


# ⚠️ Listeye eklenmeyen tool'u model hiç görmez (ai-katmani skill'i).
EYLEM_TOOLS = [propose_reservation, get_my_reservations, get_my_raffles, get_deals_nearby,
               propose_group_decision]
