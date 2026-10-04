"""
Business istek/yanıt modelleri (pydantic v2).

FastAPI bu modellerle gelen JSON'u otomatik doğrular (kısa isim, geçersiz enlem/boylam,
fazla uzun adres... endpoint'e girmeden 422 döner).

NOT: business_id İSTEKTE ALINMAZ — kimin profili olduğu token'daki sub'dan gelir
(başkası adına profil oluşturulmasın diye). Aynı şekilde email de yok: e-postanın
tek kaynağı auth_db.credentials.
"""

from datetime import date, datetime
from uuid import UUID

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


# ---- İstekler --------------------------------------------------------------

class BusinessCreate(BaseModel):
    """Kişiselleştirme (profil tamamlama) — POST /business-api/businesses.

    Zorunlu: business_name + city + konum (latitude+longitude) + profile_photo.
    Konum haritadan pin ile (lat+lng birlikte), foto Media Service'ten dönen URL ile gelir.
    Bu alanlar mobilde de ⭐ zorunlu; burada da zorunlu kılınarak doğrudan HTTP
    çağrılarında (mobili atlayan istek) da AYNI kural dayatılır (frontend≠tek kapı).
    """
    business_name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    city: str = Field(min_length=1, max_length=2)                    # plaka kodu "06"
    district: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    latitude: float = Field(ge=-90, le=90)                           # haritadan pin — ZORUNLU (lng ile birlikte)
    longitude: float = Field(ge=-180, le=180)                        # haritadan pin — ZORUNLU (lat ile birlikte)
    profile_photo: str = Field(min_length=1, max_length=500)         # Media Service (GCS) URL'i — ZORUNLU
    # --- #1: zengin profil (hepsi OPSİYONEL; kayıt sırasında sorulmaz, sonradan doldurulur) ---
    phone: str | None = Field(default=None, max_length=30)
    website: str | None = Field(default=None, max_length=300)
    price_level: int | None = Field(default=None, ge=1, le=4)        # ₺ … ₺₺₺₺
    opening_hours: dict | None = None                                # {"1":[["09:00","22:00"]], ...}
    amenities: list[str] | None = Field(default=None, max_length=30) # ["wifi","otopark",...]


class StarRequest(BaseModel):
    """İşletmeye yıldız ver — POST /business-api/businesses/{id}/star. 0–5 arası (business_stars CHECK ile aynı)."""
    star_value: float = Field(ge=0, le=5)


class CommentCreate(BaseModel):
    """İşletmeye yorum yaz — POST /business-api/businesses/{id}/comment.

    #23 — lat/lng OPSİYONELDİR. Gönderilirse sunucu, yorumun işletmenin 150 m yakınından
    yazılıp yazılmadığını kendisi hesaplar ("yerinde yazıldı" rozeti). İstemci rozeti
    kendisi İDDİA EDEMEZ; yalnızca ham konumu bildirir."""
    comment: str = Field(min_length=1, max_length=2000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    # #7 — Media Service'ten dönen GCS URL'leri. Dosyanın kendisi BURADAN GEÇMEZ:
    # yükleme mobil → Media Service, buraya yalnız sonuç adresi gelir. En fazla 3
    # (DB'de CHECK ile de zorlanıyor — istemciye güvenilmez).
    photo_urls: list[str] = Field(default_factory=list, max_length=3)


class CommentVoteRequest(BaseModel):
    """#2 — yorum faydalılık oyu. +1 faydalı, -1 faydasız."""
    vote: int = Field(ge=-1, le=1)


class ReportCreate(BaseModel):
    """#3 — yorumu bildir. reason serbest metin (mobil hazır sebep listesi sunar)."""
    reason: str = Field(min_length=3, max_length=300)


class ReplyRequest(BaseModel):
    """#12 — işletmenin yoruma cevabı. reply=null → cevabı kaldırır."""
    reply: str | None = Field(default=None, max_length=1000)


class ResolveReportRequest(BaseModel):
    """#3 — moderasyon kararı (internal). 'reviewed' = incelendi, yorum kalsın;
    'removed' = yorum gizlensin."""
    status: str = Field(pattern="^(reviewed|removed)$")


class ClassifyRequest(BaseModel):
    """NLP Worker'ın internal yazma isteği — yorumun BERT etiket indeksleri (0–7)."""
    labels: list[int]


class BusinessUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    business_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    city: str | None = Field(default=None, min_length=1, max_length=2)
    district: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    profile_photo: str | None = Field(default=None, max_length=500)
    # --- #1 ---
    phone: str | None = Field(default=None, max_length=30)
    website: str | None = Field(default=None, max_length=300)
    price_level: int | None = Field(default=None, ge=1, le=4)
    opening_hours: dict | None = None
    amenities: list[str] | None = Field(default=None, max_length=30)
    # Faz 8 (#64) — mesajlaşmayı kapatma. Kapalıyken kullanıcı yeni sohbet AÇAMAZ;
    # var olan sohbetler kaybolmaz, yalnızca yeni mesaj gönderilemez.
    messaging_enabled: bool | None = None


# ---- Yanıtlar --------------------------------------------------------------

class CityOut(BaseModel):
    """Geo: il (plaka + ad). /geo/cities listesi."""
    plate: str
    city_name: str


class DistrictOut(BaseModel):
    """Geo: ilçe (id + ad). /geo/districts?plate= listesi."""
    district_id: int
    district_name: str


class BusinessOut(BaseModel):
    """İşletme detay yanıtı. location (geography) iç alandır, dışarı verilmez;
    konum latitude/longitude olarak döner."""
    business_id: UUID
    business_name: str
    description: str | None
    city: str
    district: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    profile_photo: str | None
    average_star: float
    total_star: float
    count_star: int
    count_comments: int
    count_clicks: int
    labels: list[int]
    created_at: datetime
    # --- #1: zengin profil ---
    phone: str | None = None
    website: str | None = None
    price_level: int | None = None
    opening_hours: dict | None = None
    amenities: list[str] = []
    # Faz 8 (#64) — mesajlaşma açık mı? Varsayılan true (eski kayıtlar için de).
    messaging_enabled: bool = True
    # open_now BACKEND'de hesaplanır (services/business/saatler.py), veritabanında TUTULMAZ.
    # None = işletme saatini hiç girmemiş ("kapalı" DEĞİL — mobil rozeti hiç göstermez).
    open_now: bool | None = None

    # --- #48: kademeli güven ---
    # İki takım sayaç birlikte döner. average_star'ın ANLAMI DEĞİŞMEDİ (tüm oylar);
    # display_* alanları hangisinin GÖSTERİLECEĞİNİ söyler (eşik kuralı, _guven_bindir).
    average_star_verified: float = 0
    total_star_verified: float = 0
    count_star_verified: int = 0
    count_comments_verified: int = 0
    display_star: float | None = None
    display_star_count: int = 0
    # "verified" (yeşil ✓) · "unverified" (GRİ — kırmızı değil) · "none"
    display_star_source: str = "none"

    # --- #56: hijyen/şikâyet uyarı rozeti ---
    # Yalnız GET /businesses/{id} (detay ucu) doldurur; liste/arama uçlarında False
    # kalır (label_trend'e benzer sorgu her satır için pahalı olurdu — bkz.
    # businesses_repo.hijyen_uyarisi docstring'i).
    hijyen_uyarisi: bool = False

    # --- #60: canlı doluluk göstergesi ---
    # Aynı gerekçeyle yalnız GET /businesses/{id} doldurur (liste uçlarında 0 kalır).
    aktif_checkin: int = 0
    # Faz 10 — liste/yakındakiler rozeti (işletme doluluk girmediyse None)
    doluluk: "DolulukRozetOut | None" = None

class BusinessNearbyOut(BusinessOut):
    """Yakınımdaki (nearby) yanıtı — BusinessOut + kullanıcıya UZAKLIK (metre).
    mesafe_m, PostGIS ST_Distance ile hesaplanır; arayüzde '1.2 km' olarak gösterilir."""
    mesafe_m: float


class MyStarOut(BaseModel):
    """Kullanıcının BU işletmeye verdiği yıldız — GET .../{id}/my-star.
    star_value None → kullanıcı henüz oy vermemiş (mobil boş yıldız gösterir)."""
    star_value: float | None


class CommentOut(BaseModel):
    """İşletme yorumu (herkese açık listede döner). labels/classified NLP'nin iç alanları —
    dışarı verilmez; UI metni + yazarı (sender_id) + tarihi gösterir."""
    comment_id: UUID
    sender_id: UUID
    comment: str
    created_at: datetime
    # --- #12: işletmenin cevabı (yorumla BİRLİKTE döner — ayrı istek gerekmez) ---
    reply: str | None = None
    replied_at: datetime | None = None
    # --- #23: "yerinde yazıldı" rozeti ---
    verified_at_location: bool = False
    # #48 — 0 doğrulanmamış · 1 konum · 2 QR+konum. verified_at_location geriye uyum için
    # duruyor (eski istemciler onu okuyor); yeni istemci kademeyi kullanır.
    verification_level: int = 0
    check_in_id: UUID | None = None
    # --- #2: faydalılık oyu (liste ucunda dolar; tekil yanıtlarda 0) ---
    helpful_up: int = 0
    helpful_down: int = 0
    helpful_score: int = 0
    my_vote: int | None = None          # isteği yapanın oyu (yoksa null)
    # #7 · #22
    photo_urls: list[str] = Field(default_factory=list)
    edited_at: datetime | None = None

class LabelTrendPoint(BaseModel):
    """#27 — bir haftanın etiket sayıları. Anahtarlar labels[8] adlarıyla birebir aynı."""
    hafta: date
    yorum_adet: int
    hijyen: int
    kurye: int
    kotu_lezzet: int
    porsiyon: int
    eksik_urun: int
    fiyat_problemi: int
    genel_olumlu: int
    belirsiz: int


class StarBucket(BaseModel):
    """#12 — yıldız histogramının bir kovası (1–5)."""
    yildiz: int
    adet: int


class ActivityPoint(BaseModel):
    """#12 — günlük aktivite (yıldız + yorum)."""
    gun: date
    yildiz_adet: int
    yildiz_ortalama: float
    yorum_adet: int


class StatisticsOut(BaseModel):
    """#12 — işletme panelinin TEK yanıtı. Yeni tablo yok; hepsi mevcut verilerden türetilir.

    ⚠️ YEMEK istatistikleri BURADA YOK: onlar menu_db'de ve Business servisi oraya join
    atamaz (database-per-service). Mobil, Menu servisinin ucunu ayrıca çağırıp birleştirir."""
    business_id: UUID
    days: int
    average_star: float
    count_star: int
    count_comments: int
    count_clicks: int
    labels: list[int]
    unanswered_comments: int
    # count_clicks ↔ count_comments dönüşümü: "100 kişi baktı, 4'ü yorum yazdı".
    # Üstteki sayaçlar TÜM ZAMANLAR; aşağıdaki window_* alanları seçilen `days` penceresi.
    conversion_pct: float
    window_star_count: int = 0
    window_average_star: float | None = None    # pencerede oy yoksa null
    window_comment_count: int = 0
    star_histogram: list[StarBucket]
    timeseries: list[ActivityPoint]
    label_trend: list[LabelTrendPoint]


class YorumAnaliziOut(BaseModel):
    """Ödüllü reklamla açılan MÜŞTERİ tarafı yorum analizi. İşletme panelinin (#12)
    etiket kısmının alt kümesi: labels + haftalık etiket trendi. Sahip kontrolü YOK —
    bu veri herkese açık yorumlardan türetilir; reklam kilidi ticari bir kapı, gizlilik değil."""
    business_id: UUID
    labels: list[int]
    label_trend: list[LabelTrendPoint]
    hafta: int
    acik_bitis: datetime            # kilidin kapanacağı an (İstanbul saati, +03:00)


class SummaryOut(BaseModel):
    """#15 — yorumların LLM özeti. İstek yolunda LLM ÇAĞRISI YOKTUR: özet cache'ten gelir,
    yorum sınıflandırıldıktan sonra arka planda tazelenir.

    summary None → henüz üretilmemiş (yeterli yorum yok ya da anahtar tanımsız);
    mobil bu durumda bölümü hiç göstermez."""
    business_id: UUID
    summary: str | None
    based_on_comments: int = 0


# --- #46-#47 Check-in (ziyaret doğrulaması) ---------------------------------


class CheckInCreate(BaseModel):
    """"Buradayım" isteği. Kimlik gövdede DEĞİL — JWT'den (sub) okunur.

    qr_payload: masadaki QR'dan okunan HAM metin (lezzetkapisi://checkin?b=..&sig=..).
    Ayrıştırma ve imza doğrulaması SUNUCUDA yapılır — istemcinin "imza geçerli"
    demesine güvenmek, doğrulamayı istemciye devretmek olurdu.
    Yoksa check-in yine açılır ama kademe 1'de (yalnız konum) kalır."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    # accuracy_m: cihazın bildirdiği hata payı. "2 km yanılabilirim" diyen bir konum,
    # 150 m'lik bir iddiayı taşıyamaz (#49).
    accuracy_m: float | None = Field(default=None, ge=0)
    # is_mock: Android Location.isMock. Root'suz cihazda "Fake GPS" uygulamalarını keser.
    # Root'lu cihazı kesmez — dürüstlük notu: maliyeti artırır, imkânsız kılmaz.
    is_mock: bool = False
    qr_payload: str | None = Field(default=None, max_length=512)


class CheckInOut(BaseModel):
    check_in_id: UUID
    business_id: UUID
    level: int                 # 1 = konum, 2 = QR + konum
    created: bool              # false = zaten aktif bir ziyaret vardı (yeni satır açılmadı)
    created_at: datetime
    usable_from: datetime      # bekleme süresi bitince doğrulama başlar
    expires_at: datetime
    distance_m: float
    seconds_left: int


class CheckInStatusOut(BaseModel):
    """Mobilin "Buradayım" kartını çizmek için ihtiyaç duyduğu her şey."""

    active: bool
    check_in_id: UUID | None = None
    level: int = 0
    usable_from: datetime | None = None
    expires_at: datetime | None = None
    seconds_left: int = 0
    # usable_from henüz gelmediyse: kaç saniye sonra doğrulama açılacak
    seconds_until_usable: int = 0


class QrOut(BaseModel):
    """İşletmenin masaya yapıştıracağı QR'ın İÇERİĞİ (görsel değil, metin).

    Görseli mobil çizer (ZXing). Backend'e QR görseli üretme yükü bindirilmedi:
    yeni bir bağımlılık + şablon işi demekti, karşılığında hiçbir şey kazandırmıyordu."""

    business_id: UUID
    payload: str               # lezzetkapisi://checkin?b=..&sig=..
    signature: str


class CommentEditRequest(BaseModel):
    """#22 — Yorum düzenleme. Yalnızca metin ve fotoğraflar değişir.

    photo_urls VERİLMEZSE (None) mevcut fotoğraflar KORUNUR; boş liste gönderilirse
    silinir. Ayrım önemli: "fotoğrafa dokunmadım" ile "fotoğrafları kaldır" farklı
    niyetler ve ikisini de ifade edebilmek gerekiyor."""

    comment: str = Field(min_length=1, max_length=2000)
    photo_urls: list[str] | None = Field(default=None, max_length=3)


# --- #35: kampanya / duyuru --------------------------------------------------


class CampaignCreate(BaseModel):
    """İşletmenin kısa duyurusu.

    expires_at ZORUNLU: süresiz kampanya, unutulmuş kampanyadır. Akışta aylarca duran
    ölü duyurular hem kullanıcıyı yanıltır hem akışı çöpleştirir."""

    title: str = Field(min_length=3, max_length=120)
    body: str | None = Field(default=None, max_length=500)
    expires_at: datetime


class CampaignOut(BaseModel):
    campaign_id: UUID
    business_id: UUID
    title: str
    body: str | None = None
    starts_at: datetime
    expires_at: datetime
    created_at: datetime
    aktif: bool = True
    # Akışta gösterilirken işletme bilgisi de gelir (kampanya kartı "kim yayınladı"
    # olmadan anlamsız). İkisi de business_db'de → mikroservis sınırı ihlal edilmiyor.
    business_name: str | None = None
    profile_photo: str | None = None
    city: str | None = None
    # #35 genişlemesi (Figma "B — Bilgi yoğun"): kart üzerinde işletmenin puanı da
    # gösteriliyor. #48 deseninin aynısı — iki takım sayaç birlikte döner, hangisinin
    # GÖSTERİLECEĞİNE mobil/istemci karar verir (display_star gibi bir eşik burada YOK,
    # kampanya kartı basit — ikisi de ham döner). Stats satırı yoksa (yeni işletme) None.
    average_star: float | None = None
    average_star_verified: float | None = None
    # mesafe_m yalnızca /campaigns/yakinimda ucunda dolar; /feed'de her zaman None.
    mesafe_m: float | None = None


# --- #19: Soru-Cevap · #21: sahiplik · #20: populer saatler ------------------


class QuestionCreate(BaseModel):
    question: str = Field(min_length=5, max_length=500)


class AnswerCreate(BaseModel):
    answer: str = Field(min_length=1, max_length=1000)


class AnswerOut(BaseModel):
    answer_id: UUID
    question_id: UUID | None = None
    answerer_id: UUID
    # is_owner: cevaplayan isletmenin KENDISI mi (rozet icin). Yazma aninda
    # donduruluyor — isletme el degistirse bile gecmis cevap dogru kalsin.
    is_owner: bool = False
    answer: str
    created_at: datetime


class QuestionOut(BaseModel):
    question_id: UUID
    business_id: UUID
    asker_id: UUID
    question: str
    created_at: datetime
    answers: list[AnswerOut] = []


# --- #51: İşletme Çekilişi (hafiza/cekilis.md) -------------------------------


class CekilisCreate(BaseModel):
    """Çekiliş aç — POST /business-api/cekilisler. Kimlik gövdede DEĞİL (sub'tan).

    menu_id Menu servisinde doğrulanır (bu işletmeye ait + aktif mi); burada yalnızca
    biçim kontrolü var. katilim_yaricap_m ve kupon_gecerlilik_gun DONMUŞ değerlerdir —
    satıra yazıldıktan sonra ayar değişse bile bu çekiliş için sabit kalır."""

    menu_id: UUID
    odul_adet: int = Field(default=1, ge=1, le=100)
    # Kaç SAAT sonra katılım kapanacak. 48 saat: cekilis.md §6.2'deki tipik değer —
    # ne kazananın haberi olmayacak kadar kısa ne çekilişin unutulacağı kadar uzun.
    katilim_saat: int = Field(default=48, ge=1, le=24 * 30)
    kupon_gecerlilik_gun: int = Field(default=7, ge=1, le=90)
    # Katılım yarıçapı METRE. Varsayılan ~10 km: "bölgedesin" demek için yeterli geniş —
    # kupon kullanımındaki 150 m'lik (CHECKIN_RADIUS_M) yarıçapla KARIŞTIRILMASIN,
    # o ayrı ve sabit (cekilis.md §6.1).
    katilim_yaricap_m: int = Field(default=10_000, ge=100, le=100_000)


class CekilisOut(BaseModel):
    """Çekiliş yanıtı. seed hiçbir zaman dönmez — yalnızca taahhüt (hash) görünür."""

    cekilis_id: UUID
    business_id: UUID
    menu_id: UUID
    odul_adi: str
    # Ödülün görseli — çekiliş AÇILDIĞI ANDA menüden kopyalanır (snapshot). İşletme
    # ürünü sonradan değiştirse/silse bile geçmiş çekilişin ödülü olduğu gibi kalır.
    odul_foto: str | None = None
    odul_adet: int
    durum: str
    taahhut: str
    seed_aciklandi: str | None = None
    katilim_baslangic: datetime
    katilim_bitis: datetime
    kupon_gecerlilik_gun: int
    katilim_yaricap_m: int
    created_at: datetime
    # Akış/yakınımdaki kartı için — campaigns.feed deseninin aynısı (ikisi de business_db'de).
    business_name: str | None = None
    profile_photo: str | None = None
    business_lat: float | None = None
    business_lng: float | None = None
    # --- drand katmanı (cekilis.md §5.3, shared/drand.py) — OPSİYONEL, best-effort ---
    # drand_round: taahhüt anında rezerve edilen round (erişilemediyse None, çekiliş
    # yine de açılır). drand_kullanildi: ÇEKİLİŞ ANINDA gerçekten kullanıldı mı —
    # round taahhüt edilmiş olsa bile draw anında drand'a erişilemezse False kalır.
    drand_round: int | None = None
    drand_kullanildi: bool = False
    # İsteği yapan kullanıcı bu çekilişe katıldı mı — yalnız detay ucunda dolar. Mobil
    # buna bakıp "Katıl" düğmesi yerine "Zaten katıldın" gösterir (önceden ekrana her
    # girişte düğme aktif geliyor, basınca 409 "zaten katıldın" dönüyordu).
    katildim: bool = False
    # Kaç kişi katıldı — akış, yakınımdaki, işletme ve detay uçlarında dolar (oluşturma
    # yanıtında 0). Yalnız SAYI; katılanların kimliği bu yanıtta yok.
    katilimci_sayisi: int = 0
    # --- İptal / erken çekiliş kaydı ------------------------------------------
    # iptal_sebebi yalnızca İŞLETME iptal ettiyse dolu; sistem yolundan iptalde
    # (zamanlayıcı yazılamadı / kimse katılmadı) NULL kalır — ayrım kasıtlı.
    # erken_cekildi: çekiliş planlanan `katilim_bitis`ten önce, işletmenin isteğiyle
    # yapıldı mı. drand_kullanildi'dan AYRI tutulur; ikisi farklı olguyu anlatır.
    iptal_sebebi: str | None = None
    iptal_edildi_at: datetime | None = None
    erken_cekildi: bool = False


class CekilisIptalRequest(BaseModel):
    """Çekilişi iptal et. Gerekçe ZORUNLU: katılan herkese bildirim gidiyor, bildirimin
    açıklaması olmadan kullanıcı ne olduğunu anlayamaz."""

    sebep: str = Field(min_length=3, max_length=500)


class CekilisIptalOut(BaseModel):
    cekilis_id: UUID
    durum: str
    iptal_sebebi: str | None = None
    iptal_edildi_at: datetime | None = None
    # Kaç katılımcıya bildirim yayınlandı — işletme kimin etkilendiğini görsün.
    bildirilen_katilimci: int = 0


class CekilisSimdiCekOut(BaseModel):
    """Erken çekiliş yanıtı — 202: çekiliş HENÜZ yapılmadı, zamanlayıcıya alındı.

    Anında çekmiyoruz çünkü drand kanıt katmanı gelecekteki bir round'un içeriğini
    bekler (cekilis.md §5.3); `cekilis_zamani` o round'un üretileceği andır."""

    cekilis_id: UUID
    cekilis_zamani: datetime
    katilimci_sayisi: int
    odul_adet: int
    # Katılımcı sayısı ödül adedinden azsa herkes kazanır — engellemiyoruz (işletmenin
    # kararı) ama sessiz de geçmiyoruz.
    uyari: str | None = None


class KatildigimCekilisOut(BaseModel):
    """Kullanıcının katıldığı bir çekiliş — "Katıldıklarım" ekranı.

    `CekilisOut`tan TÜRETİLMEDİ, ayrı bir şema: bu ekranın sorusu "bu çekiliş nedir"
    değil **"ben ne oldum"**. Taşıdığı alanlar da o soruya göre seçildi (`kazandi`,
    `kupon_durum`, `katilim_at`) ve taşımadıkları kasıtlı (`menu_id`, `katilim_yaricap_m`,
    `kupon_gecerlilik_gun` — kullanıcının katıldıktan sonra işine yaramıyor)."""

    cekilis_id: UUID
    business_id: UUID
    business_name: str | None = None
    profile_photo: str | None = None
    odul_adi: str
    odul_foto: str | None = None
    odul_adet: int
    durum: str
    katilim_bitis: datetime
    katilim_at: datetime
    # Sonuç: çekiliş yapılmadıysa False — ekran bunu "kaybettin" değil "bekliyor"
    # diye gösterir, ayrımı `durum` alanından yapar.
    kazandi: bool = False
    # "N katılımcı arasından seçildin" — kanıt satırının parçası.
    katilimci_sayisi: int = 0
    kupon_id: UUID | None = None
    kupon_durum: str | None = None
    gecerli_bitis: datetime | None = None
    # Adalet kanıtına giden yol — kaybeden kullanıcı için bu ekranın asıl sebebi.
    taahhut: str
    seed_aciklandi: str | None = None
    drand_round: int | None = None
    drand_kullanildi: bool = False
    erken_cekildi: bool = False
    iptal_sebebi: str | None = None


class CekilisNearbyOut(CekilisOut):
    """Yakınımdaki çekilişler — CekilisOut + kullanıcıya UZAKLIK (metre)."""

    mesafe_m: float


class CekilisKatilRequest(BaseModel):
    """Çekilişe katıl. CheckInCreate ile AYNI konum alanları (#46-#49'daki iki ucuz
    fren burada da geçerli) — qr_payload YOK, katılım fiziksel varlık istemez."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    is_mock: bool = False


class KatilResponse(BaseModel):
    cekilis_id: UUID
    mesafe_m: float
    katildi: bool = True


class KazananProfilOut(BaseModel):
    """Kazananin GORUNUR kimligi — dogrulama ekraninda ham UUID yerine gosterilir.

    `kazananlar` (UUID listesi) YERINE GECMEZ, yanina eklenir: skor hesabi
    `HMAC(seed, "cekilis_id:user_id")` oldugu icin bagimsiz dogrulama UUID'lere
    ihtiyac duyar (`scripts/cekilis_dogrula.py`). Insan icin isim, matematik icin
    kimlik — ikisi birlikte durur."""

    user_id: str
    username: str | None = None
    profile_photo: str | None = None


class CekilisDogrulaOut(BaseModel):
    """Bağımsız doğrulanabilirlik — herkes çağırabilir, herkes yeniden hesaplayabilir.

    seed_aciklandi NULL ise çekiliş henüz çekilmemiştir; katilimcilar/kazananlar
    yine de döner (katılımcılar dolu, kazananlar boş olabilir)."""

    cekilis_id: UUID
    taahhut: str
    seed_aciklandi: str | None
    katilimcilar: list[str]
    kazananlar: list[str]
    # Kazananların görünür kimliği — `kazananlar` ile AYNI SIRADA. Bağımsız doğrulayıcı
    # (scripts/cekilis_dogrula.py) bu alanı OKUMAZ, `kazananlar`ı okur: kriptografi
    # UUID ile çalışır, bu alan yalnızca insan içindir.
    kazanan_profilleri: list[KazananProfilOut] = []
    # drand katmanı (cekilis.md §5.3) — bağımsız doğrulayıcı `drand_kullanildi=True`
    # ise `drand_round`un rastgeleliğini kendi başına çekip final_seed'i yeniden üretir.
    drand_round: int | None = None
    drand_kullanildi: bool = False


class KuponKullanRequest(BaseModel):
    """Kupon kullanımı — masadaki QR (#47) okutulur. check-in'in CheckInCreate'inden
    farkı: qr_payload burada OPSİYONEL DEĞİL, kuponun kanıtı QR'ın kendisi."""

    qr_payload: str = Field(max_length=512)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    is_mock: bool = False


class KuponOut(BaseModel):
    kupon_id: UUID
    cekilis_id: UUID
    user_id: UUID
    durum: str
    gecerli_bitis: datetime
    kullanildi_at: datetime | None = None
    kullanim_mesafe_m: float | None = None
    created_at: datetime
    # "Kuponlarım" ekranı işletme adı/ödül olmadan anlamsız — JOIN ile birlikte döner.
    odul_adi: str | None = None
    business_id: UUID | None = None
    business_name: str | None = None


class VerifyStartOut(BaseModel):
    message: str


class VerifyConfirmIn(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern="^[0-9]{6}$")


class PopularHourOut(BaseModel):
    """#20 — ⚠️ ILGI YOGUNLUGU, gercek doluluk DEGIL. Arayuzde de boyle etiketlenir."""

    dow: int
    hour: int
    yogunluk: int      # 0-100 normalize
    kaynak: Literal["ilgi", "gercek"] = "ilgi"     # Faz 10: çalışan kayıtlarından gerçek doluluk


class AppliedFiltersOut(BaseModel):
    """#16 — Hangi filtreler UYGULANDI. Istemcinin gonderdigi degil, SUNUCUNUN
    uyguladigi: ikisi ayrisabilir (gecersiz deger sessizce dusurulur) ve kullanici
    gorunmeyen bir filtreyle karsilasmamali."""

    sort: str
    sort_label: str                     # "F/P'ye gore sirali (en az 1 oy)"
    city: str | None = None
    open_now: bool = False
    price_level: int | None = None
    min_rating: float | None = None
    diet_tags: list[str] = Field(default_factory=list)
    total: int = 0                      # donen sonuc sayisi


class SearchResultOut(BaseModel):
    """#16 — Sonuc + NEYE GORE siralandigi.

    Rakiplerin hicbirinde siralama seffafligi yok; kullanici listeyi neye gore
    gordugunu bilmiyor. Bu, ekleyebilecegimiz ucuz bir durustluk."""

    filters: AppliedFiltersOut
    items: list[BusinessOut]


class InternalCommentsOut(BaseModel):
    """İÇ UÇ — chatbot'un yorum özeti (#15) için ham metinler. Yalnızca GÖRÜNÜR yorumun
    metni döner; yazar/tarih/doğrulama gibi alanlar taşınmaz (özet üretimi metinden
    başka bir şey kullanmıyor, gereksiz alan taşımak PII yüzeyini büyütür)."""

    comments: list[str]


# ---------------------------------------------------------------------------
# Faz 10 — çalışanlar, anlık doluluk, salon
# ---------------------------------------------------------------------------
Yetki = Literal["kayit", "masa_durum", "masa_duzen", "rapor", "rezervasyon"]


class CalisanOlusturIn(BaseModel):
    ad: str = Field(..., min_length=1, max_length=60)
    email: EmailStr
    sifre: str = Field(..., min_length=6, max_length=128)       # geçici; ilk girişte değişir
    yetkiler: list[Yetki] = Field(default_factory=lambda: ["kayit"])


class CalisanGuncelleIn(BaseModel):
    ad: str | None = Field(None, min_length=1, max_length=60)
    yetkiler: list[Yetki] | None = None


class CalisanSifreIn(BaseModel):
    sifre: str = Field(..., min_length=6, max_length=128)


class CalisanOut(BaseModel):
    calisan_id: UUID
    ad: str
    email: str
    yetkiler: list[str]
    created_at: datetime


class BenOut(BaseModel):
    """Oturumdaki işletme sahibi/çalışanın işletme bağlamı (mobil çalışan ana ekranı)."""
    isletme_id: UUID
    isletme_adi: str
    sahip: bool
    ad: str | None = None
    yetkiler: list[str]


class DolulukOlayIn(BaseModel):
    tur: Literal["giris", "cikis", "siparis", "kuyruk_ekle", "kuyruk_cikar"]
    adet: int = Field(1, ge=1, le=50)


class KapasiteIn(BaseModel):
    kapasite: int | None = Field(None, ge=1, le=5000)          # None → elle kapasite kaldırılır


Sekil = Literal["kare", "yuvarlak", "oval", "dikdortgen", "bar"]
Oturma = Literal["sandalye", "berjer", "tabure", "bank", "l_koltuk", "u_koltuk"]
Yon = Literal[0, 90, 180, 270]
Ortam = Literal["ic", "teras", "bahce", "cati", "dis"]
Manzara = Literal["yok", "deniz", "orman", "dag", "gol", "sehir", "bahce"]


class AlanIn(BaseModel):
    """Kat (Zemin, 1. kat, Çatı) ya da bölüm (Bölüm 1, Teras)."""
    ad: str = Field(..., min_length=1, max_length=30)
    tur: Literal["kat", "bolum"] = "kat"
    sira: int = Field(0, ge=0, le=20)
    ortam: Ortam = "ic"
    manzara: Manzara = "yok"
    genislik: int = Field(8, ge=3, le=30)          # ızgara hücresi
    derinlik: int = Field(6, ge=3, le=30)


class AlanGuncelleIn(BaseModel):
    ad: str | None = Field(None, min_length=1, max_length=30)
    tur: Literal["kat", "bolum"] | None = None
    sira: int | None = Field(None, ge=0, le=20)
    ortam: Ortam | None = None
    manzara: Manzara | None = None
    genislik: int | None = Field(None, ge=3, le=30)
    derinlik: int | None = Field(None, ge=3, le=30)


class AlanOut(BaseModel):
    alan_id: UUID
    ad: str
    tur: str
    sira: int
    ortam: str
    manzara: str
    genislik: int
    derinlik: int
    oran: float | None = None
    masa_sayisi: int = 0
    bos_masa: int = 0
    bos_koltuk: int = 0


class MasaIn(BaseModel):
    alan_id: UUID
    ad: str = Field(..., min_length=1, max_length=20)
    koltuk: int = Field(4, ge=1, le=20)
    x: int = Field(..., ge=0, le=29)
    y: int = Field(..., ge=0, le=29)
    genislik: int = Field(1, ge=1, le=4)
    derinlik: int = Field(1, ge=1, le=4)
    yon: Yon = 0
    sekil: Sekil = "kare"
    oturma: Oturma = "sandalye"
    manzarali: bool = False                        # cam kenarı / manzaraya bakan masa


class MasaGuncelleIn(BaseModel):
    alan_id: UUID | None = None                    # masayı başka kata/bölüme taşı
    ad: str | None = Field(None, min_length=1, max_length=20)
    koltuk: int | None = Field(None, ge=1, le=20)
    x: int | None = Field(None, ge=0, le=29)
    y: int | None = Field(None, ge=0, le=29)
    genislik: int | None = Field(None, ge=1, le=4)
    derinlik: int | None = Field(None, ge=1, le=4)
    yon: Yon | None = None
    sekil: Sekil | None = None
    oturma: Oturma | None = None
    manzarali: bool | None = None


class MasaDurumIn(BaseModel):
    durum: Literal["bos", "dolu", "rezerve", "temizleniyor"]
    dolu_koltuk: int = Field(0, ge=0, le=20)                   # dolu için; 0 → tüm koltuklar


class MasaOut(BaseModel):
    masa_id: UUID
    alan_id: UUID
    ad: str
    koltuk: int
    x: int
    y: int
    genislik: int
    derinlik: int
    yon: int
    sekil: str
    oturma: str
    manzarali: bool
    durum: str
    dolu_koltuk: int
    durum_degisti_at: datetime
    rezerve_saat: datetime | None = None      # Faz 11: "rezerve" rezervasyondan geliyorsa başlangıcı


class DolulukOut(BaseModel):
    """Herkese açık anlık durum. oran None → işletme henüz kapasite/salon girmedi."""
    oran: float | None
    iceride: int
    kapasite: int | None
    kuyruk: int
    tahmini_bekleme_dk: int
    tahmin_kaynagi: Literal["gecmis", "varsayilan"]
    masa_sayisi: int
    bos_masa: int
    guncellendi_at: datetime | None
    eski_mi: bool
    kapasite_elle: int | None = None
    alanlar: list[AlanOut] = []
    masalar: list[MasaOut] = []
    manzarali_bos_masa: int = 0
    abone: bool = False                                          # oturumdaki kullanıcı "haber ver" demiş mi


class DolulukRozetOut(BaseModel):
    oran: float | None = None                      # None → doluluk girilmiyor ama manzara var
    kuyruk: int = 0
    eski_mi: bool = True
    manzaralar: list[str] = []


class HaberVerIn(BaseModel):
    esik: float = Field(0.7, gt=0, le=1)


class RaporOut(BaseModel):
    gun: date
    giris: int
    cikis: int
    siparis: int
    kuyruga_giren: int
    masa_acilis: int
    ort_kalma_dk: int | None
    en_yogun_saat: int | None
    saatlik: list[dict]
    kisi_bazinda: list[dict]


# ---------------------------------------------------------------------------
# Faz 11 — masa rezervasyonu
# ---------------------------------------------------------------------------
class RezAyarOut(BaseModel):
    aktif: bool
    otomatik_onay: bool
    slot_dk: int
    sure_dk: int
    min_onceden_dk: int
    max_gun: int
    iptal_son_dk: int
    max_kisi: int
    acilis_saati_var: bool = True       # yoksa uygun saat üretilemez (mobil uyarır)
    masa_sayisi: int = 0                # 0 ise rezervasyon açılamaz


class RezAyarIn(BaseModel):
    aktif: bool | None = None
    otomatik_onay: bool | None = None
    slot_dk: Literal[15, 30, 60] | None = None
    sure_dk: int | None = Field(None, ge=30, le=240)
    min_onceden_dk: int | None = Field(None, ge=0, le=10080)
    max_gun: int | None = Field(None, ge=1, le=90)
    iptal_son_dk: int | None = Field(None, ge=0, le=2880)
    max_kisi: int | None = Field(None, ge=1, le=20)


class RezMasaOut(BaseModel):
    masa_id: UUID
    ad: str
    koltuk: int
    oturma: str
    manzarali: bool
    alan_ad: str
    manzara: str


class RezSlotOut(BaseModel):
    baslangic: datetime
    bitis: datetime
    uygun: bool
    masa_sayisi: int
    oneri: RezMasaOut | None = None


class RezUygunOut(BaseModel):
    aktif: bool
    otomatik_onay: bool
    sure_dk: int
    iptal_son_dk: int
    max_kisi: int
    max_gun: int
    slotlar: list[RezSlotOut]
    en_yakin: datetime | None = None    # seçilen günde yer yoksa sonraki 7 günün ilki
    uygun_masalar: list[RezMasaOut] = []  # `saat` verildiyse o slottaki boş masalar


class RezIn(BaseModel):
    baslangic: datetime
    kisi: int = Field(..., ge=1, le=20)
    ad: str = Field(..., min_length=1, max_length=40)
    masa_id: UUID | None = None
    notu: str | None = Field(None, max_length=200)
    manzara: bool = False


class RezOut(BaseModel):
    rez_id: UUID
    business_id: UUID
    business_name: str
    latitude: float | None = None       # yol tarifi
    longitude: float | None = None
    masa_id: UUID | None
    masa_ad: str | None
    alan_ad: str | None
    manzarali: bool
    manzara: str
    ad: str
    kisi: int
    baslangic: datetime
    bitis: datetime
    durum: str
    notu: str | None
    created_at: datetime
    iptal_son: datetime | None
    gelmeme: int = 0


class RezListeOut(BaseModel):
    gun: date
    toplam: int
    bekliyor: int
    kisi: int
    gelmedi: int
    rezervasyonlar: list[RezOut]


class RezMasaIn(BaseModel):
    masa_id: UUID


# BusinessOut.doluluk ileri başvuru: rozet modeli dosyanın sonunda tanımlı.
for _m in [BusinessOut, *BusinessOut.__subclasses__()]:
    _m.model_rebuild()
