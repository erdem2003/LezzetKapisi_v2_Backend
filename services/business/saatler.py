"""
Çalışma saatleri (#1) — "şu an açık mı" hesabı ve doğrulaması.

NEDEN PYTHON'DA (SQL'de değil):
  `open_now` ZAMANA bağlıdır; profil satırı ise CACHE'lenir (business:profile:{id},
  24 saat TTL). Hesaplanmış değeri cache'e yazmak, cache'i 5 dakika sonra YANLIŞ
  yapardı. Bu yüzden cache SABİT veriyi (opening_hours) tutar, `open_now` her yanıtta
  yeniden hesaplanır. Hesap yine BACKEND'dedir (rule.md KURAL 4: iş mantığı mobilde değil).

  Not: FİLTRE (`?open_now=true`) SQL'de kalır — orada LIMIT'ten önce elemek gerekiyor
  (bkz. businesses_repo._ACIK_MI). Aynı kural iki yerde: biri eleme, biri gösterim.

BİÇİM:
    {"1": [["09:00", "22:00"]],            # Pazartesi tek aralık
     "2": [["09:00","14:00"],["16:00","22:00"]],   # öğle arası kapanan esnaf lokantası
     "7": []}                              # Pazar kapalı
  Anahtar: ISO gün numarası "1"–"7" (1=Pazartesi). SQL tarafındaki to_char(now(),'ID')
  ile birebir aynı numaralandırma.

GECE YARISINI AŞAN ARALIK: ["18:00","02:00"] → bitiş <= başlangıç ise "şu an >= başlangıç
VEYA şu an < bitiş" olarak okunur (kebapçı 02:00'a kadar açık).
"""

from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")

GUN_ADLARI = {
    "1": "Pazartesi", "2": "Salı", "3": "Çarşamba", "4": "Perşembe",
    "5": "Cuma", "6": "Cumartesi", "7": "Pazar",
}


def gecerli_mi(opening_hours) -> "str | None":
    """Biçim doğrulaması. Sorun varsa Türkçe hata metni, yoksa None döner.

    Uçta (POST/PATCH) çağrılır: bozuk bir JSON şemasının veritabanına girmesi,
    onu okuyan her sorguyu ve mobil ekranı sessizce bozardı."""
    if opening_hours is None:
        return None
    if not isinstance(opening_hours, dict):
        return "opening_hours bir nesne olmalı (gün numarası → aralık listesi)."

    for gun, araliklar in opening_hours.items():
        if gun not in GUN_ADLARI:
            return f"Geçersiz gün anahtarı: {gun!r}. 1–7 arası olmalı (1=Pazartesi)."
        if not isinstance(araliklar, list):
            return f"{GUN_ADLARI[gun]} için aralık listesi bekleniyor."
        for aralik in araliklar:
            if not isinstance(aralik, list) or len(aralik) != 2:
                return f"{GUN_ADLARI[gun]}: her aralık [başlangıç, bitiş] olmalı."
            for saat in aralik:
                if not isinstance(saat, str) or not _saat_gecerli(saat):
                    return f"{GUN_ADLARI[gun]}: saat 'HH:MM' biçiminde olmalı ({saat!r})."
    return None


def _saat_gecerli(saat: str) -> bool:
    """'HH:MM' mi? (24 saat, sıfır dolgulu — SQL'deki metin karşılaştırması buna dayanır.)"""
    if len(saat) != 5 or saat[2] != ":":
        return False
    try:
        sa, dk = int(saat[:2]), int(saat[3:])
    except ValueError:
        return False
    return 0 <= sa <= 23 and 0 <= dk <= 59


def acik_mi(opening_hours, simdi: datetime | None = None) -> "bool | None":
    """Şu an açık mı? Saat bilgisi girilmemişse None (mobil rozeti hiç göstermez).

    None ile False FARKLIDIR: "bilmiyoruz" ile "kapalı" aynı şey değil; kapalı yazmak
    saatini girmemiş işletmeye haksızlık olurdu."""
    if not opening_hours:
        return None

    an = simdi or datetime.now(TZ)
    gun = str(an.isoweekday())               # 1=Pazartesi ... 7=Pazar
    dun = str(7 if an.isoweekday() == 1 else an.isoweekday() - 1)
    hhmm = an.strftime("%H:%M")

    for aralik in opening_hours.get(gun, []) or []:
        bas, bit = aralik[0], aralik[1]
        if bit <= bas:                        # gece yarısını aşıyor
            if hhmm >= bas or hhmm < bit:
                return True
        elif bas <= hhmm < bit:
            return True

    # DÜNDEN sarkan aralık: dün 18:00–02:00 açtıysa bugün saat 01:00'de hâlâ açıktır.
    for aralik in opening_hours.get(dun, []) or []:
        bas, bit = aralik[0], aralik[1]
        if bit <= bas and hhmm < bit:
            return True

    return False
