"""
İşletme çekilişi (#51) — ham SQL (asyncpg).

"campaigns_repo.py" deseninin aynısı: `DB` tip alias'ı, saf asyncpg, router'da SQL yok.
Commit-reveal matematiği (taahhüt/seed/skor) burada YOK — bu dosya yalnızca satırları
okur/yazar; hesaplama `routers/cekilis.py`'de (gerekçesi `hafiza/cekilis.md` §5).
"""

from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_COLS = ("cekilis_id, business_id, menu_id, odul_adi, odul_foto, odul_adet, durum, taahhut, "
         "seed_aciklandi, katilim_baslangic, katilim_bitis, kupon_gecerlilik_gun, "
         "katilim_yaricap_m, created_at, drand_round, drand_kullanildi, "
         "iptal_sebebi, iptal_edildi_at, erken_cekildi")

# Katılımcı sayısı — PK (cekilis_id, user_id) sayesinde yalnız index taranır. Kartta/hikâyede
# "48 kişi katıldı" olarak gösterilir; kim katıldığı DEĞİL yalnız sayı döner.
_KATILIMCI = ("(SELECT count(*) FROM cekilis_katilimlar k "
              "WHERE k.cekilis_id = c.cekilis_id)::int AS katilimci_sayisi")

_KUPON_COLS = ("kupon_id, cekilis_id, user_id, durum, gecerli_bitis, kullanildi_at, "
               "kullanim_mesafe_m, created_at")


async def create(
    db: DB, business_id: UUID, menu_id: UUID, odul_adi: str, odul_adet: int,
    taahhut: str, katilim_baslangic: datetime, katilim_bitis: datetime,
    kupon_gecerlilik_gun: int, katilim_yaricap_m: int,
    drand_round: int | None = None, odul_foto: str | None = None,
) -> asyncpg.Record:
    """Çekiliş satırını açar. Tohum BURADA yazılmaz — `save_seed` ile AYNI transaction'da,
    router tarafından ayrıca çağrılır (ikisi tek bütün, ama tohum ayrı tabloda).

    drand_round: taahhüt anında REZERVE edilen (henüz içeriği üretilmemiş) drand round'u
    — BEST-EFFORT, drand erişilemezse None kalır ve çekiliş yine de açılır (cekilis.md
    §5.3, shared/drand.py). drand_kullanildi burada YAZILMAZ — o, ÇEKİLİŞ ANINDA belli
    olur (bkz. `set_drand_kullanildi`), sütun DEFAULT false ile başlar."""
    return await db.fetchrow(
        f"""
        INSERT INTO cekilisler
            (business_id, menu_id, odul_adi, odul_adet, taahhut,
             katilim_baslangic, katilim_bitis, kupon_gecerlilik_gun, katilim_yaricap_m,
             drand_round, odul_foto)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        RETURNING {_COLS}
        """,
        business_id, menu_id, odul_adi, odul_adet, taahhut,
        katilim_baslangic, katilim_bitis, kupon_gecerlilik_gun, katilim_yaricap_m,
        drand_round, odul_foto,
    )


async def save_seed(db: DB, cekilis_id: UUID, seed: bytes) -> None:
    """Tohumu `cekilis_gizli`ye yazar. `create` ile AYNI transaction'da çağrılmalı —
    taahhüt yayınlandıktan sonra tohumsuz bir çekiliş asla var olmamalı."""
    await db.execute(
        "INSERT INTO cekilis_gizli (cekilis_id, seed) VALUES ($1, $2)",
        cekilis_id, seed,
    )


async def get_seed(db: DB, cekilis_id: UUID) -> bytes | None:
    """Tohumu okur — YALNIZCA çekiliş çekilirken (internal `/cek` ucu) çağrılır, hiçbir
    dışa açık yoldan değil. `cekilis_gizli` ayrı tabloda olmasının nedeni tam bu satırın
    var olması: tohuma erişim tek bir fonksiyondan geçer, `SELECT *` ile sızmaz."""
    row = await db.fetchrow("SELECT seed FROM cekilis_gizli WHERE cekilis_id = $1", cekilis_id)
    return None if row is None else bytes(row["seed"])


async def feed(db: DB, limit: int, offset: int) -> list[asyncpg.Record]:
    """Ana akış: katılıma açık ve süresi dolmamış tüm çekilişler, en yeni önce.

    İşletme adı/foto/konum JOIN ile geliyor — kart bunlar olmadan anlamsız ve
    ikisi de business_db'de, yani mikroservis sınırı ihlal edilmiyor (campaigns.feed deseni)."""
    return await db.fetch(
        f"""
        SELECT c.{', c.'.join(_COLS.split(', '))},
               b.business_name, b.profile_photo, b.latitude AS business_lat,
               b.longitude AS business_lng, {_KATILIMCI}
          FROM cekilisler c JOIN businesses b USING (business_id)
         WHERE c.durum = 'katilima_acik' AND c.katilim_bitis > now()
         ORDER BY c.created_at DESC
         LIMIT $1 OFFSET $2
        """,
        limit, offset,
    )


async def nearby(db: DB, lat: float, lng: float, radius_m: int, limit: int) -> list[asyncpg.Record]:
    """Yakınımdaki çekilişler — yalnızca katılıma açık olanlar.

    PostGIS deseni `list_nearby` ile birebir aynı: ST_DWithin filtreler (GIST index),
    ST_Distance mesafeyi ölçer. ST_MakePoint(lng, lat) — ÖNCE BOYLAM."""
    return await db.fetch(
        f"""
        SELECT c.{', c.'.join(_COLS.split(', '))},
               b.business_name, b.profile_photo,
               ST_Distance(b.location, ST_MakePoint($2, $1)::geography) AS mesafe_m,
               {_KATILIMCI}
          FROM cekilisler c JOIN businesses b USING (business_id)
         WHERE c.durum = 'katilima_acik' AND c.katilim_bitis > now()
           AND b.location IS NOT NULL
           AND ST_DWithin(b.location, ST_MakePoint($2, $1)::geography, $3)
         ORDER BY mesafe_m
         LIMIT $4
        """,
        lat, lng, radius_m, limit,
    )


async def active_for_business(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    """Bir işletmenin ŞU AN katılıma açık çekilişleri — işletme sayfasında gösterilir."""
    return await db.fetch(
        f"""
        SELECT {_COLS}, {_KATILIMCI} FROM cekilisler c
         WHERE business_id = $1 AND durum = 'katilima_acik' AND katilim_bitis > now()
         ORDER BY created_at DESC
        """,
        business_id,
    )


async def list_own(db: DB, business_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """İşletmenin TÜM çekilişleri (süresi dolmuş/çekilmiş dâhil) — kendi panelinde görsün."""
    return await db.fetch(
        f"""
        SELECT {_COLS}, {_KATILIMCI} FROM cekilisler c
         WHERE business_id = $1
         ORDER BY created_at DESC
         LIMIT $2 OFFSET $3
        """,
        business_id, limit, offset,
    )


async def get(db: DB, cekilis_id: UUID) -> asyncpg.Record | None:
    """Tek çekiliş detayı. `feed()` ile AYNI JOIN — Detay+Katılım ekranı işletme adı/foto
    olmadan anlamsız, `_COLS` tek başına bunları taşımıyor (business_db'de, campaigns.feed
    deseni)."""
    return await db.fetchrow(
        f"""
        SELECT c.{', c.'.join(_COLS.split(', '))},
               b.business_name, b.profile_photo, b.latitude AS business_lat,
               b.longitude AS business_lng, {_KATILIMCI}
          FROM cekilisler c JOIN businesses b USING (business_id)
         WHERE c.cekilis_id = $1
        """,
        cekilis_id,
    )


async def join(db: DB, cekilis_id: UUID, user_id: UUID, mesafe_m: float) -> bool:
    """Katılım kaydı açar. `PRIMARY KEY (cekilis_id, user_id)` zaten tek katılımı garantiler;
    `ON CONFLICT DO NOTHING` ile bunu 500 yerine sessizce no-op'a çeviriyoruz — router
    `RETURNING` boş dönerse (False) "zaten katılmışsın" der.

    Pencere kontrolü SQL'de (güvenlik denetimi 2026-09-25): router'daki kontrol önceden
    okunmuş satıra bakıyordu. Çekim anında gelen bir katılım, çekim katılımcı listesini
    okuduktan SONRA yazılabiliyor; kişi doğrulama listesinde görünüp hesaplamaya
    girmemiş oluyordu (kanıt tutarsız). `FOR SHARE`, çekimin `FOR UPDATE` kilidini bekler;
    çekim bitince durum 'cekildi' olduğu için katılım reddedilir."""
    row = await db.fetchrow(
        """
        INSERT INTO cekilis_katilimlar (cekilis_id, user_id, mesafe_m)
        SELECT $1, $2, $3
         WHERE EXISTS (
               SELECT 1 FROM cekilisler
                WHERE cekilis_id = $1 AND durum = 'katilima_acik' AND katilim_bitis > now()
                  FOR SHARE)
        ON CONFLICT (cekilis_id, user_id) DO NOTHING
        RETURNING cekilis_id
        """,
        cekilis_id, user_id, mesafe_m,
    )
    return row is not None


async def katildiklari(db: DB, cekilis_ids: list[UUID], user_id: UUID) -> set[str]:
    """Verilen çekilişlerden kullanıcının katıldıkları (liste kartlarında "Katıldın" için,
    kart başına sorgu yerine tek sorgu)."""
    if not cekilis_ids:
        return set()
    rows = await db.fetch(
        "SELECT cekilis_id::text AS id FROM cekilis_katilimlar "
        "WHERE user_id = $2 AND cekilis_id = ANY($1::uuid[])",
        cekilis_ids, user_id,
    )
    return {r["id"] for r in rows}


async def katildi_mi(db: DB, cekilis_id: UUID, user_id: UUID) -> bool:
    """Kullanıcı bu çekilişe katılmış mı (detay ekranının düğme durumu için)."""
    return await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM cekilis_katilimlar WHERE cekilis_id = $1 AND user_id = $2)",
        cekilis_id, user_id,
    )


async def acik_mi(db: DB, cekilis_id: UUID) -> bool:
    """Katılım hâlâ açık mı — `join` False döndüğünde sebebi ayırmak için
    (zaten katılmış mı, pencere mi kapandı)."""
    return bool(await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM cekilisler WHERE cekilis_id = $1 "
        "AND durum = 'katilima_acik' AND katilim_bitis > now())",
        cekilis_id,
    ))


async def kilitle(db: DB, cekilis_id: UUID) -> "asyncpg.Record | None":
    """Çekim transaction'ı: çekiliş satırını kilitler (eşzamanlı çekim ve geç katılım
    bu kilidi bekler)."""
    return await db.fetchrow(
        "SELECT durum, odul_adet, kupon_gecerlilik_gun FROM cekilisler "
        "WHERE cekilis_id = $1 FOR UPDATE",
        cekilis_id,
    )


async def participant_ids(db: DB, cekilis_id: UUID) -> list[str]:
    """Katılımcı listesi, ALFABETİK sıralı — deterministik dönüş (aynı çekiliş için
    her çağrıda aynı sıra; `dogrula` ucunun ve script'in bağımsız hesabıyla uyuşsun)."""
    rows = await db.fetch(
        "SELECT user_id::text AS uid FROM cekilis_katilimlar WHERE cekilis_id = $1 ORDER BY uid",
        cekilis_id,
    )
    return [r["uid"] for r in rows]


async def my_participations(db: DB, user_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """Kullanıcının KATILDIĞI çekilişler — biten/devam eden hepsi, en yeni önce.

    Bu uç olmadan kaybeden kullanıcının deneyimi şuydu: katıldığı çekiliş çekilir
    çekilmez `feed`ten düşüyordu (`durum='katilima_acik'` filtresi) ve geriye hiçbir iz
    kalmıyordu — sonucu göremiyor, `dogrula` ekranına ulaşamıyordu. Kanıtlanabilir
    adaleti en çok görmek isteyecek kişi (kaybeden) kanıta erişemiyordu.

    `kazandi` kupon satırının VARLIĞINDAN türetiliyor, ayrı bir bayrak tutulmuyor:
    kupon zaten yalnızca kazananlara açılıyor (`create_coupons`), tek doğruluk kaynağı o.
    Kupon silinirse (KVKK) satır da düşer — tutarlı.

    Üç tablo da `business_db`'de, cross-DB JOIN yok."""
    return await db.fetch(
        """
        SELECT c.cekilis_id, c.business_id, c.odul_adi, c.odul_foto, c.odul_adet, c.durum,
               c.taahhut, c.seed_aciklandi, c.katilim_bitis, c.erken_cekildi,
               c.iptal_sebebi, c.drand_round, c.drand_kullanildi,
               b.business_name, b.profile_photo,
               k.created_at AS katilim_at,
               (kup.kupon_id IS NOT NULL) AS kazandi,
               kup.kupon_id, kup.durum AS kupon_durum, kup.gecerli_bitis,
               -- "N katılımcı arasından" — kanıt satırının parçası: kullanıcı kaç
               -- kişiyle yarıştığını görmeden "adil seçildi" cümlesi soyut kalıyor.
               -- Alt sorgu, katılımcı listesini taşımadan yalnız sayıyı getirir.
               (SELECT count(*) FROM cekilis_katilimlar kk
                 WHERE kk.cekilis_id = c.cekilis_id) AS katilimci_sayisi
          FROM cekilis_katilimlar k
          JOIN cekilisler c USING (cekilis_id)
          JOIN businesses b ON b.business_id = c.business_id
          LEFT JOIN cekilis_kuponlar kup
                 ON kup.cekilis_id = c.cekilis_id AND kup.user_id = k.user_id
         WHERE k.user_id = $1
         ORDER BY k.created_at DESC
         LIMIT $2 OFFSET $3
        """,
        user_id, limit, offset,
    )


async def mark_drawn(db: DB, cekilis_id: UUID, seed_hex: str) -> bool:
    """Çekilişi 'cekildi' işaretler + tohumu açıklar. Yalnızca HÂLÂ 'katilima_acik' olan
    satırı günceller — tekrar çekilmeyi SQL seviyesinde engeller (yarış durumuna karşı
    ikinci katman). Satır dönmezse (False) çekiliş zaten çekilmiş/iptal demektir."""
    row = await db.fetchrow(
        """
        UPDATE cekilisler SET durum = 'cekildi', seed_aciklandi = $2
         WHERE cekilis_id = $1 AND durum = 'katilima_acik'
        RETURNING cekilis_id
        """,
        cekilis_id, seed_hex,
    )
    return row is not None


async def set_drand_kullanildi(db: DB, cekilis_id: UUID, kullanildi: bool) -> None:
    """Çekiliş ANINDA drand katmanının GERÇEKTEN kullanılıp kullanılmadığını işaretler
    (cekilis.md §5.3). `mark_drawn` ile AYNI transaction'da ya da hemen ardından
    çağrılabilecek şekilde ayrı bir fonksiyon: round taahhüt edilmiş olsa bile
    (`drand_round` dolu) draw anında drand'a erişilemezse burası false kalır — bu,
    tohum-tek moduna SESSİZCE değil GÖRÜNÜR biçimde düşüldüğünün kaydıdır."""
    await db.execute(
        "UPDATE cekilisler SET drand_kullanildi = $2 WHERE cekilis_id = $1",
        cekilis_id, kullanildi,
    )


async def mark_cancelled(db: DB, cekilis_id: UUID) -> None:
    """SİSTEM yolundan iptal: zamanlayıcıya yazılamadı ya da katılımcı yok — çekilecek
    kimse/imkân yok, iptal edilir (tohum açıklanmaz).

    `iptal_sebebi` BİLEREK NULL bırakılır: sebep alanı işletmenin kullanıcıya vereceği
    gerekçe içindir (bkz. `cancel_by_owner`), sistemin kendi kararı değil. NULL sebep,
    "bunu işletme iptal etmedi" demenin kaydıdır."""
    await db.execute(
        "UPDATE cekilisler SET durum = 'iptal', iptal_edildi_at = now() "
        " WHERE cekilis_id = $1 AND durum = 'katilima_acik'",
        cekilis_id,
    )


async def cancel_by_owner(db: DB, cekilis_id: UUID, business_id: UUID, sebep: str) -> bool:
    """İŞLETME kendi çekilişini iptal eder. `mark_cancelled`'dan üç farkı var ve üçü de
    kasıtlı: (1) `business_id` koşulu — sahiplik SQL'de ikinci kez doğrulanır
    (`campaigns_repo.delete` deseni), router'daki kontrolün yarış durumuna karşı
    ikinci katmanı; (2) `sebep` zorunlu olarak yazılır — katılana bildirim gidiyorsa
    gerekçe saklanmalı; (3) `katilim_bitis > now()` koşulu — katılım penceresi
    kapandıktan sonra iptal YASAK, çünkü o noktada kullanıcılar sonucu bekliyor.

    Satır dönmezse (False) çekiliş başkasına ait, zaten çekilmiş/iptal edilmiş ya da
    katılım penceresi kapanmıştır — router 403/409 ayrımını kendi okuduğu satıra göre
    yapar, buradaki False yalnızca yarış durumunu yakalar."""
    row = await db.fetchrow(
        """
        UPDATE cekilisler
           SET durum = 'iptal', iptal_sebebi = $3, iptal_edildi_at = now()
         WHERE cekilis_id = $1 AND business_id = $2
           AND durum = 'katilima_acik' AND katilim_bitis > now()
        RETURNING cekilis_id
        """,
        cekilis_id, business_id, sebep,
    )
    return row is not None


async def schedule_early(
    db: DB, cekilis_id: UUID, business_id: UUID,
    yeni_bitis: datetime, drand_round: int | None,
) -> bool:
    """Çekilişi ERKENE alır: katılım penceresini `yeni_bitis`e çeker ve drand round'unu
    o ana denk gelen GELECEKTEKİ round'a yeniden taahhüt eder.

    `katilim_bitis`in de güncellenmesi şart: aksi hâlde çekiliş çekildikten sonra
    `/katil` ucu hâlâ "pencere açık" görür ve kimse kazanamayacağı bir çekilişe
    katılım kabul ederdi.

    drand_round'u yeniden yazmak KANITI BOZMAZ — çünkü `yeni_bitis` GELECEKTE ve o
    round'un içeriği henüz üretilmemiştir (cekilis.md §5.3). Round'u GEÇMİŞTEKİ bir
    değere çekmek kanıtı sahte hâle getirirdi; router bu yüzden `yeni_bitis`i
    her zaman now()'ın ilerisine koyar.

    `taahhut` (sha256(seed)) katmanına HİÇ dokunulmaz — o, açılışta yayınlandı ve
    erken çekilişten etkilenmez."""
    row = await db.fetchrow(
        """
        UPDATE cekilisler
           SET katilim_bitis = $3, drand_round = $4, erken_cekildi = true
         WHERE cekilis_id = $1 AND business_id = $2
           AND durum = 'katilima_acik' AND katilim_bitis > now()
        RETURNING cekilis_id
        """,
        cekilis_id, business_id, yeni_bitis, drand_round,
    )
    return row is not None


async def restore_schedule(
    db: DB, cekilis_id: UUID, katilim_bitis: datetime, drand_round: int | None,
) -> None:
    """`schedule_early`'nin TELAFİ EYLEMİ: zamanlayıcıya (Redis ZSET) yazılamazsa
    DB'deki değişiklik geri alınır.

    Gerekçe `create_cekilis`'teki `mark_cancelled` telafisiyle aynı: DB "erkene alındı"
    derken ZSET eski zamanı taşırsa, katılım penceresi erken kapanır ama çekiliş geç
    yapılır — kullanıcıya açıklanamayan bir tutarsızlık. Yarım kalmış durum bırakmaktansa
    işlemi hiç yapmamış sayarız; işletme 503 alır ve tekrar dener."""
    await db.execute(
        """
        UPDATE cekilisler
           SET katilim_bitis = $2, drand_round = $3, erken_cekildi = false
         WHERE cekilis_id = $1 AND durum = 'katilima_acik'
        """,
        cekilis_id, katilim_bitis, drand_round,
    )


async def create_coupons(
    db: DB, cekilis_id: UUID, winner_user_ids: list[str], gecerli_bitis: datetime,
) -> None:
    """Kazananlara toplu kupon açar. `executemany`: kazanan sayısı (`odul_adet`) küçük
    (tipik olarak tek haneli), tek tek INSERT burada `unnest`ten daha okunur."""
    if not winner_user_ids:
        return
    await db.executemany(
        """
        INSERT INTO cekilis_kuponlar (cekilis_id, user_id, gecerli_bitis)
        VALUES ($1, $2, $3)
        """,
        [(cekilis_id, UUID(uid), gecerli_bitis) for uid in winner_user_ids],
    )


async def winner_ids(db: DB, cekilis_id: UUID) -> list[str]:
    """Bu çekilişte kupon kazanmış kullanıcılar — `dogrula` ucu için."""
    rows = await db.fetch(
        "SELECT user_id::text AS uid FROM cekilis_kuponlar WHERE cekilis_id = $1 ORDER BY uid",
        cekilis_id,
    )
    return [r["uid"] for r in rows]


async def get_coupon(db: DB, cekilis_id: UUID, user_id: UUID) -> asyncpg.Record | None:
    """`my_coupons` ile aynı JOIN'i taşır — kupon/kullan yanıtı (KuponOut) ödül adını
    ve işletme adını QR okutulduğu anda göstermek için bunlara ihtiyaç duyar."""
    return await db.fetchrow(
        f"""
        SELECT k.{', k.'.join(_KUPON_COLS.split(', '))},
               c.odul_adi, c.business_id, b.business_name
          FROM cekilis_kuponlar k
          JOIN cekilisler c USING (cekilis_id)
          JOIN businesses b USING (business_id)
         WHERE k.cekilis_id = $1 AND k.user_id = $2
        """,
        cekilis_id, user_id,
    )


async def my_coupons(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    """Kullanıcının TÜM kuponları (hangi çekilişten, hangi işletmeden) — mobil "kuponlarım" ekranı."""
    return await db.fetch(
        f"""
        SELECT k.{', k.'.join(_KUPON_COLS.split(', '))},
               c.odul_adi, c.business_id, b.business_name
          FROM cekilis_kuponlar k
          JOIN cekilisler c USING (cekilis_id)
          JOIN businesses b USING (business_id)
         WHERE k.user_id = $1
         ORDER BY k.created_at DESC
        """,
        user_id,
    )


async def redeem_coupon(db: DB, kupon_id: UUID, mesafe_m: float) -> bool:
    """Kuponu ATOMİK olarak kullanılmış işaretler. `WHERE durum='olusturuldu' AND
    gecerli_bitis > now()` koşulu router'daki kontrolün SQL'deki ikinci katmanıdır —
    yarış durumunda (aynı kupon iki isteğe aynı anda) yalnızca biri satırı bulur."""
    row = await db.fetchrow(
        """
        UPDATE cekilis_kuponlar
           SET durum = 'kullanildi', kullanildi_at = now(), kullanim_mesafe_m = $2
         WHERE kupon_id = $1 AND durum = 'olusturuldu' AND gecerli_bitis > now()
        RETURNING kupon_id
        """,
        kupon_id, mesafe_m,
    )
    return row is not None
