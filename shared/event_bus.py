"""
Event bus — Redis Streams (kuyruk Redis) yayıncısı.

İki ayrı Redis vardır (docker-compose): cache (allkeys-lru) ve queue (noeviction+AOF).
Bu modül QUEUE Redis'ine bağlanır — mesajlar kaybolmamalı (iş kuyruğu, kalıcı).

Kullanım (yayıncı servis):
  - açılışta:  await init_queue(settings.redis_queue_url)     # FastAPI lifespan
  - iş atmak:  await publish(STREAM_MAIL, {"type": EVENT_MAIL_WELCOME, "sub_id": ...})
  - kapanışta: await close_queue()

Tüketen taraf (Mail Worker) aynı stream'i XREADGROUP + Consumer Group ile okuyacak
(sonraki parça). Her iş türü AYRI stream → her worker yalnızca kendi stream'ini görür.

Not: İlk kez business servisinde kullanılıyor ama birden çok servis (Auth, Mail Worker)
paylaşacağı için shared/ altında — ortak tuğla.

Bağlantı TEMBEL açılır (from_url ilk komutta bağlanır): kuyruk Redis'i o an erişilemezse
bile servis AYAĞA KALKAR. Yayın best-effort olduğu için birincil işi (CRUD) engellemez.
"""

import redis.asyncio as redis

from shared.logging_setup import get_request_id

# --- Stream adları (iş türü başına ayrı stream) ---
STREAM_MAIL = "stream:mail"
STREAM_STAR = "stream:star"       # yıldız değişti → Rating Worker ortalamayı hesaplar
STREAM_PRICE = "stream:price"     # fiyat/performans değişti → Rating Worker hesaplar
STREAM_COMMENT = "stream:comment" # yeni yorum → NLP Worker BERT ile labels'ı doldurur (Faz 4)
# #18 (KVKK) — hesap silindi. Account Worker tüketir ve her servisin internal silme ucunu
# HTTP ile çağırır (worker başka servisin DB'sine DOKUNMAZ). Ayrı stream olmasının sebebi
# §5.1'deki izolasyon kuralı: Rating/NLP/Mail worker'ları bu işi hiç görmez.
STREAM_ACCOUNT_DELETED = "stream:account_deleted"
# #13 — Push bildirimi. Push Worker (cg-push) tüketir, FCM'e iletir.
# AYRI STREAM olmasının sebebi yine §5.1: bildirim gönderimi yavaş ve dış servise
# bağlı (FCM). Aynı stream'de olsaydı bir FCM kesintisi, yıldız hesaplamasını da
# durdururdu. Bu stream, "iş türü başına ayrı stream" kuralının EN GÖRÜNÜR kanıtı:
# yeni bir iş türü eklemek yalnızca yeni bir stream + ~5 satırlık worker demek.
STREAM_PUSH = "stream:push"

# #51 — çekiliş zamanlayıcısının kullandığı Redis ZSET anahtarı (kuyruk Redis'inde,
# stream DEĞİL). Skor = katilim_bitis epoch, üye = cekilis_id. Yazan taraf (router,
# çekiliş açılırken ZADD) ile okuyan taraf (cekilis-worker, periyodik ZRANGEBYSCORE)
# AYNI sabiti buradan alır — anahtar adı iki yerde ayrı ayrı yazılmasın (cekilis.md §6.3).
CEKILIS_ZAMANLAYICI_KEY = "cekilis:zamanlayici"
# Faz 11 — rezervasyon zamanlayıcısı: aynı worker (cekilis-worker) bu ZSET'i de okur.
# Üye "hatirlatma:<rez_id>" ya da "sure:<rez_id>", skor = çalışacağı an (epoch).
REZ_ZAMANLAYICI_KEY = "rezervasyon:zamanlayici"
# Faz 12 — grup kararı zamanlayıcısı: yine cekilis-worker okur, message servisinin iç ucunu
# çağırır. Üye = karar_id, skor = oylamanın bitişi (epoch).
KARAR_ZAMANLAYICI_KEY = "karar:zamanlayici"

# --- Mail iş türleri (job type) ---
# İKİ tür de kuyruğa girer; ikisini de Mail Worker gönderir. Auth servisi SMTP'ye
# hiç dokunmaz (C2): SMTP ~2 sn sürüyordu ve DB transaction'ının içindeydi.
#
#   mail.verification → {"email": ..., "code": ...}  kayıt / yeni kod / resend
#   mail.welcome      → {"sub_id": ...}              kişiselleştirme sonrası
#
# Neden 'code' event'te taşınıyor: DB'de kodun yalnızca SHA-256 HASH'i var
# (email_verifications.code_hash), düz metni geri üretilemez. Kod 10 dk geçerli,
# tek kullanımlık ve tek başına işe yaramaz (e-posta da gerekir).
EVENT_MAIL_VERIFICATION = "mail.verification"
EVENT_MAIL_WELCOME = "mail.welcome"
EVENT_MAIL_SIFRE_SIFIRLAMA = "mail.sifre_sifirlama"   # şifremi unuttum kodu {"email","code"}

# --- Rating event kaynağı (source) ---
# stream:star / stream:price ORTAK altyapıdır: hem menü hem işletme yıldızları buraya düşer.
# Rating Worker paylaşımlıdır → hangi servisin verisi olduğunu 'source' söyler, worker o
# servisin internal ucuna "yeniden hesapla" dedirtir (DB'ye DOĞRUDAN yazmaz — database-per-service).
# Event yalnızca HEDEFİ taşır: {"source": ..., "target_id": ...}. Yıldız DEĞERİ taşınmaz;
# worker sahibinden tüm oyları okuyup yeniden hesaplar (senkron AVG değil; idempotent).
SOURCE_MENU = "menu"
SOURCE_BUSINESS = "business"

# --- #13 Push bildirim türleri ---
# ⚠️ Rating event'lerinin aksine push event'i İÇERİĞİ TAŞIR (başlık + metin).
# Çelişki değil: rating'de değeri taşımamak İDEMPOTENTLİK içindi (worker sıfırdan
# hesaplıyor). Bildirimde yeniden hesaplanacak bir şey yok — mesajın kendisi VERİ.
# Yayınlayan servis bağlamı bilir ("Ahmet işletmenize yorum yazdı"); worker yalnız iletir.
EVENT_PUSH_NEW_COMMENT = "push.new_comment"        # işletmeye: yeni yorum geldi
EVENT_PUSH_COMMENT_REPLY = "push.comment_reply"    # yorum sahibine: işletme cevap verdi
EVENT_PUSH_LABELS_READY = "push.labels_ready"      # işletmeye: yorum etiketleri hazır
EVENT_PUSH_CAMPAIGN = "push.campaign"              # #35 — ilgili kullanıcıya: yeni kampanya
# #51 — çekiliş bildirimleri. AYRI bir STREAM_CEKILIS AÇILMADI: kampanyanın (#35) kanıtladığı
# gibi bildirim teslimatı özellikten bağımsız, hep STREAM_PUSH + push-worker'dan geçer —
# yeni bir feature için yeni bir bildirim-worker'ı açmak gereksiz servis çoğaltması olurdu
# (RAKIP_ANALIZI.md §5'teki "Notification Service gereksiz" kararıyla aynı ruhta).
EVENT_PUSH_CEKILIS_YENI = "push.cekilis_yeni"          # ilgili kullanıcıya: yeni çekiliş açıldı
EVENT_PUSH_CEKILIS_KAZANDIN = "push.cekilis_kazandin"  # kazanana: kupon hazır
# Katılana: işletme çekilişi iptal etti. Bu bildirim "iyi haber" taşımadığı için AYRI
# bir tür: kullanıcı katıldığı bir çekilişin sessizce kaybolmasıyla karşılaşmamalı —
# iptal ancak katılım penceresi açıkken mümkün olduğundan alıcı kümesi hep küçüktür.
EVENT_PUSH_CEKILIS_IPTAL = "push.cekilis_iptal"        # katılana: çekiliş iptal edildi
# Kazanamayana: çekiliş sonuçlandı. AYRI bir tür olmasının sebebi ürünsel: bu bildirim
# olmadan kaybeden kullanıcı katıldığı çekilişin ne olduğunu HİÇ öğrenemiyordu (çekilen
# çekiliş akıştan düşüyor). Platformun farklılaştığı iddia "kanıtlanabilir adalet" ise,
# kanıtı görmesi gereken kişi tam da kaybedendir — bildirim onu oraya götürür.
EVENT_PUSH_CEKILIS_SONUC = "push.cekilis_sonuc"        # kazanamayana: çekiliş sonuçlandı
# #53 — admin duyurusu. AYRI stream YOK, aynı gerekçe: STREAM_PUSH + push-worker yeter.
EVENT_PUSH_ADMIN_DUYURU = "push.admin_duyuru"           # admin'den: tüm/user/business hedefli duyuru
# #61 — fiyat değişim bildirimi. AYRI stream YOK, aynı gerekçe. Alıcı kümesi: o menü öğesine
# daha önce yıldız/yorum vermiş kullanıcılar (menu_repo.ilgilenen_kullanicilar).
EVENT_PUSH_PRICE_CHANGE = "push.price_change"           # ilgilenen kullanıcıya: fiyat belirgin değişti
# Faz 10 — "sakinleşince haber ver". AYRI stream YOK: doluluğu düşüren yazma, eşiğin altına
# inildiğini görünce abonelere bırakır (cronjob/polling yok).
EVENT_PUSH_DOLULUK_SAKIN = "push.doluluk_sakin"         # abone kullanıcıya: işletme sakinleşti
# Faz 11 — rezervasyon. AYRI stream YOK: STREAM_PUSH + push-worker.
EVENT_PUSH_REZ_YENI = "push.rez_yeni"                   # işletmeye: yeni istek/rezervasyon
EVENT_PUSH_REZ_KARAR = "push.rez_karar"                 # kullanıcıya: onaylandı/reddedildi/süresi doldu
EVENT_PUSH_REZ_HATIRLATMA = "push.rez_hatirlatma"       # kullanıcıya: 2 saat kaldı
EVENT_PUSH_REZ_IPTAL = "push.rez_iptal"                 # işletmeye: kullanıcı iptal etti
# Faz 12 — grup kararı ("Nerede yesek?"). Yine STREAM_PUSH; message servisi yayınlar.
EVENT_PUSH_KARAR_DAVET = "push.karar_davet"             # davetliye: arkadaşın seni karara çağırdı
EVENT_PUSH_KARAR_SONUC = "push.karar_sonuc"             # tüm üyelere: kazanan belli oldu
# Faz 8 (#63-#64) — mesajlaşma. AYRI stream YOK, aynı gerekçe: STREAM_PUSH + push-worker yeter.
# Yeni mesaj bildirimi YALNIZCA alıcı o sohbette değilken yayınlanır (message servisi karar verir):
# ekranda duran kullanıcıya bildirim göndermek gürültüdür.
EVENT_PUSH_NEW_MESSAGE = "push.new_message"             # alıcıya: yeni mesaj geldi
EVENT_PUSH_FRIEND_REQUEST = "push.friend_request"       # alıcıya: arkadaşlık isteği geldi
EVENT_PUSH_FRIEND_ACCEPTED = "push.friend_accepted"     # gönderene: isteğin kabul edildi

# Faz 9 (admin paneli) — denetim kaydı. Admin kararı veren HER servis buraya iş bırakır;
# auth'taki audit worker'ı auth_db.admin_denetim'e yazdırır (tek yazma noktası, cross-DB yok).
STREAM_AUDIT = "stream:audit"
EVENT_ADMIN_KARAR = "admin.karar"

# Stream başına YAKLAŞIK üst sınır — sınırsız büyümeyi önler.
# XADD her eklemede stream'i budar: sınırı aşınca EN ESKİ mesajlar atılır.
# Not: worker'lar tüketimi yetiştirdiği sürece budanan mesajlar zaten işlenmiş olur.
# Sınır, olası backlog'tan bol tutulmalı ki henüz işlenmemiş iş atılmasın.
STREAM_MAXLEN = 10_000


def dlq_name(stream: str) -> str:
    """Bir stream'in ölü mektup kuyruğu (DLQ) adı: stream:mail → stream:mail:dlq.

    Tek yerden türetilir ki yayıncı, tüketici ve inceleme aracı aynı adı kullansın.
    DLQ'ya YALNIZCA worker yazar (C3): bir iş üst üste MAX_DENEME kez başarısız
    olursa ana kuyruktan çıkarılıp buraya konur — silinmez, kenara alınır.
    """
    return f"{stream}:dlq"


_client: "redis.Redis | None" = None


async def init_queue(url: str) -> "redis.Redis":
    """Queue Redis istemcisini kurar (uygulama açılışında, lifespan).

    Ping ATMAZ — bağlantı ilk komutta (publish) kurulur. Amaç: kuyruk düşük olsa bile
    servisin ana işini (business CRUD) startup'ta bloklamamak.
    """
    global _client
    if _client is not None:
        return _client
    _client = redis.from_url(
        url,
        decode_responses=True,
        # ⚠️ TIMEOUT'LAR ŞART — #40 yük testi bunu ORTAYA ÇIKARDI.
        # Timeout'suz kurulunca, Redis düştüğünde bağlantı denemesi TCP zaman aşımına
        # kadar (30+ sn) asılıyordu. Modülün "best-effort, hata yutulur" sözü kâğıt
        # üzerinde doğru ama İŞE YARAMIYORDU: hata gelmiyordu ki yutulsun — istek
        # 30 saniye bekleyip düşüyordu. Ölçümde /geo/cities'in tamamen kilitlendiği
        # (p95 30.086 ms, %100 hata) böyle görüldü.
        socket_connect_timeout=1,     # bağlanamıyorsa 1 sn'de vazgeç
        socket_timeout=2,             # komut yanıtı 2 sn'yi geçmesin
        retry_on_timeout=False,       # tekrar deneme: gecikmeyi katlar, faydası yok
    )
    return _client


def get_queue() -> "redis.Redis":
    """Açık istemciyi döner. Kurulmadan çağrılırsa hata (kurulum hatası göstergesi)."""
    if _client is None:
        raise RuntimeError(
            "Queue Redis istemcisi kurulmadı. Uygulama lifespan'inde init_queue() çağrılmalı."
        )
    return _client


async def close_queue() -> None:
    """Uygulama kapanırken bağlantıyı bırakır."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def publish(stream: str, fields: dict, maxlen: int = STREAM_MAXLEN) -> str:
    """Bir stream'e iş bırakır (XADD) + stream'i maxlen ile budar. Döner: mesaj id'si.

    fields düz bir sözlük olmalı (değerler str/int/float); Redis stream alanları
    iç içe yapı kabul etmez.

    approximate=True → Redis tam olarak maxlen'e değil, VERİMLİ biçimde budar (yalnızca
    dolu makro-node'ları — ~100'lük blokları — atar). Bu yüzden uzunluk kısa süreliğine
    maxlen'i biraz aşabilir; karşılığında budama neredeyse bedavadır. Sınırsız büyüme
    (RAM şişmesi + noeviction Redis'in XADD'i reddetmesi) böylece önlenir.

    F4 — İZ SÜRME: isteğin request_id'si event'e alan olarak eklenir. HTTP tarafında
    başlık taşıyordu; kuyruk sınırında başlık yok, o yüzden alan olur. Worker bu alanı
    okuyup kendi loglarına basar → bir istek gateway'den worker'a kadar tek kimlikle izlenir.
    """
    if "request_id" not in fields:
        rid = get_request_id()
        if rid and rid != "-":
            fields = {**fields, "request_id": rid}
    return await get_queue().xadd(stream, fields, maxlen=maxlen, approximate=True)


async def denetim_kaydi(admin_id: str, islem: str, hedef_tur: str, hedef_id: str,
                        ayrinti: dict | None = None) -> None:
    """Admin kararını denetim kuyruğuna bırakır — BEST-EFFORT.

    Kuyruk yazılamazsa kararın kendisi geri alınmaz (kullanıcıyı askıya almak, yorumu
    kaldırmak asıl iştir); yalnız uyarı loglanır. `kayit_id` istemcide üretilir: worker
    aynı işi iki kez işlerse (at-least-once) auth tarafı ON CONFLICT ile tek satır tutar.
    """
    import json
    import logging
    import uuid
    try:
        await publish(STREAM_AUDIT, {
            "type": EVENT_ADMIN_KARAR,
            "kayit_id": str(uuid.uuid4()),
            "admin_id": str(admin_id),
            "islem": islem,
            "hedef_tur": hedef_tur,
            "hedef_id": str(hedef_id),
            "ayrinti": json.dumps(ayrinti or {}, ensure_ascii=False, default=str),
        })
    except Exception as e:
        logging.getLogger("denetim").warning("Denetim kaydi kuyruga birakilamadi: %s %s: %s",
                                             islem, hedef_id, e)


# ---------------------------------------------------------------------------
# Faz 9 — hesap askısı işareti (KUYRUK Redis'inde, bilerek)
# ---------------------------------------------------------------------------
# NEDEN KUYRUK REDIS'İ: cache Redis `allkeys-lru`; bellek dolunca anahtar siler. Güvenlik
# durumu sessizce silinmemeli — kuyruk Redis'i `noeviction`. Servisler zaten bağlı.
# NEDEN GEREKLİ: access token durumsuz ve 15 dk yaşıyor; askıya alınanın refresh'i silinse
# bile eldeki access token 15 dk daha geçerli kalırdı. get_current_user bu işarete bakar.
ASKI_ANAHTARI = "askida:{}"


async def aski_isaretle(kimlik: str, ttl_sn: int | None) -> None:
    """ttl_sn None → kalıcı askı (anahtar süresiz)."""
    if ttl_sn is None:
        await get_queue().set(ASKI_ANAHTARI.format(kimlik), "1")
    else:
        await get_queue().set(ASKI_ANAHTARI.format(kimlik), "1", ex=max(1, int(ttl_sn)))


async def aski_kaldir(kimlik: str) -> None:
    await get_queue().delete(ASKI_ANAHTARI.format(kimlik))


async def askida_mi(kimlik: str) -> bool:
    """FAIL-OPEN: istemci yoksa/Redis düşükse False. O durumda da refresh reddedildiği için
    askı en geç access token ömrü (15 dk) içinde etkili olur."""
    if _client is None:
        return False
    try:
        return bool(await _client.exists(ASKI_ANAHTARI.format(kimlik)))
    except Exception:
        return False
