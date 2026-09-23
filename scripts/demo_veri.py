"""
Canlı ortama DEMO verisi basar — boş bir vitrin yerine gezilebilir bir uygulama.

NE ÜRETİR: birkaç kullanıcı hesabı, birkaç işletme (profil + menü), yıldız oyları ve
yorumlar. Hepsi PUBLIC API üzerinden, yani gerçek kullanıcının izleyeceği yolun aynısı;
tek istisna e-posta doğrulamasıdır (aşağıya bak).

E-POSTA DOĞRULAMASI NEDEN DOĞRUDAN DB'DE: doğrulama kodu e-postayla gider ve veritabanında
yalnızca SHA-256 hash'i durur — kod geri üretilemez. Render giden SMTP'yi kapattığı için
demo hesaplarına mail de çıkmaz. Bu yüzden betik, YALNIZCA kendi ürettiği demo
hesaplarının (e-postası DEMO_ONEK ile başlayanlar) `email_verified` alanını true yapar.
Başka hiçbir satıra dokunmaz.

KULLANIM (proje kökünden):
    python -m scripts.demo_veri                 # üret
    python -m scripts.demo_veri --sil           # ürettiklerini temizle

Bağlantı bilgileri `.env.render` dosyasından okunur (repoya girmez):
    POSTGRES_EXTERNAL_URL, GATEWAY_URL (opsiyonel; varsayılan canlı Vercel adresi)
"""

import argparse
import asyncio
import pathlib
import sys
import time

import asyncpg
import requests

KOK = pathlib.Path(__file__).resolve().parent.parent
DEMO_ONEK = "erdemk2330+demo-"   # e-posta dogrulayici teslim edilebilir alan adi istiyor;
                                 # hesap sahibinin adresine "+" etiketi ekleniyor
DEMO_SIFRE = "DemoLezzet2026!"
VARSAYILAN_GATEWAY = "https://lezzet-kapisi.vercel.app"
ZAMAN_ASIMI = 60          # ücretsiz planda servis uykudan kalkarken ~50 sn sürebilir


def _env(anahtar: str, varsayilan: str | None = None) -> str | None:
    dosya = KOK / ".env.render"
    if dosya.exists():
        for satir in dosya.read_text(encoding="utf-8").splitlines():
            if satir.startswith(anahtar + "="):
                return satir.split("=", 1)[1].strip()
    return varsayilan


GATEWAY = _env("GATEWAY_URL", VARSAYILAN_GATEWAY)


# --- demo içeriği ----------------------------------------------------------
# Menü öğelerinin kategorileri `food_categories` sözlüğünden seçilir (YOLO cls ile
# hizalı, 22 kayıt). Menu servisi en az bir kategori ZORUNLU tutuyor: normalde bu
# listeyi mobil istemci YOLO çıktısından doldurur; YOLO canlıda olmadığı için demo
# veride elle veriliyor. Bu yüzden menüler sözlükte gerçekten var olan yemeklerden
# seçildi — uydurma kategori eşlemesi yapılmadı.
KATEGORI = {
    "balik": 3, "iskender": 6, "kofte": 9, "kunefe": 11, "lahmacun": 13,
    "manti": 14, "menemen": 15, "pide": 17, "pirinc_pilav": 18,
    "sekerpare": 20, "tulumba_tatlisi": 21, "yaprak_sarma": 22,
}

ISLETMELER = [
    {
        "eposta": f"{DEMO_ONEK}kebapci@gmail.com",
        "business_name": "Ustanın Yeri Ocakbaşı",
        "description": "Odun ateşinde köfte ve lahmacun. 1994'ten beri aynı ocak.",
        "city": "01", "district": "Seyhan",
        "latitude": 36.9914, "longitude": 35.3308,
        "price_level": 2,
        "menu": [
            ("Izgara Köfte", "Yanında közlenmiş biber ve pilav", 320.0, ["kofte"]),
            ("İskender", "Tereyağı sosu, yoğurt", 380.0, ["iskender"]),
            ("Lahmacun", "İnce hamur, taş fırın", 90.0, ["lahmacun"]),
        ],
    },
    {
        "eposta": f"{DEMO_ONEK}balikci@gmail.com",
        "business_name": "Mavi Liman Balık",
        "description": "Günlük balık, deniz manzarası, meze tezgâhı.",
        "city": "35", "district": "Konak",
        "latitude": 38.4237, "longitude": 27.1428,
        "price_level": 3,
        "menu": [
            ("Levrek Izgara", "Günlük, porsiyon 250 gr", 480.0, ["balik"]),
            ("Yaprak Sarma", "Zeytinyağlı, limonlu", 240.0, ["yaprak_sarma"]),
            ("Pilav Üstü Balık", "Tereyağlı pirinç pilavı ile", 420.0, ["balik", "pirinc_pilav"]),
        ],
    },
    {
        "eposta": f"{DEMO_ONEK}tatlici@gmail.com",
        "business_name": "Şerbetli Tatlı Evi",
        "description": "Günlük şerbetli tatlılar, açık kaymak, taş fırın künefe.",
        "city": "06", "district": "Çankaya",
        "latitude": 39.9078, "longitude": 32.8543,
        "price_level": 2,
        "menu": [
            ("Künefe", "Antep fıstıklı, tek kişilik", 210.0, ["kunefe"]),
            ("Şekerpare", "İki adet, şerbeti kıvamında", 130.0, ["sekerpare"]),
            ("Tulumba", "Porsiyon, sıcak servis", 120.0, ["tulumba_tatlisi"]),
        ],
    },
]

KULLANICILAR = [
    (f"{DEMO_ONEK}elif@gmail.com", "elif_gezgin"),
    (f"{DEMO_ONEK}mert@gmail.com", "mert_tadimci"),
    (f"{DEMO_ONEK}zeynep@gmail.com", "zeynep_mutfakta"),
]

# (işletme sırası, kullanıcı sırası, yıldız, yorum)
DEGERLENDIRMELER = [
    (0, 0, 5.0, "Adana'yı burada yemeyi öğrendim. Ateş doğru, et taze, porsiyon dürüst."),
    (0, 1, 4.0, "Lezzet iyi ama akşam saatinde bekleme uzun. Ciğer şişe bayıldım."),
    (1, 1, 4.5, "Levrek gerçekten günlüktü. Meze tezgâhı zengin, fiyat manzaraya göre normal."),
    (1, 2, 4.0, "Karides güveç sıcacık geldi. Servis biraz yavaştı ama personel ilgili."),
    (2, 0, 4.5, "Filtre kahve dengeli, ekşilik abartısız. Çalışmak için priz bulmak kolay."),
    (2, 2, 5.0, "Cheesecake ev yapımı olduğunu hissettiriyor. Flat white tam kıvamında."),
]


def _foto(tohum: str, w: int = 800, h: int = 600) -> str:
    """Sabit, tekrarlanabilir demo görseli. Media/GCS gerekmez — alan yalnızca URL ister."""
    return f"https://picsum.photos/seed/{tohum}/{w}/{h}"


# --- HTTP yardımcıları -----------------------------------------------------
def _istek(yol: str, yontem: str = "GET", jeton: str | None = None, govde=None):
    """Tek istek — zaman asiminda iki kez daha dener.

    NEDEN: ucretsiz planda servis 15 dk sessizlikten sonra uyur ve ilk istek uyandirma
    suresini bekler; Vercel de 30 sn'de kapatabilir. Ilk deneme bosa gitse bile ikincisi
    uyanmis servise duser. Betigin yarida kalmasindansa birkac saniye beklemek yeglenir.
    """
    basliklar = {"Content-Type": "application/json"}
    if jeton:
        basliklar["Authorization"] = f"Bearer {jeton}"

    son_hata = None
    for deneme in range(3):
        try:
            return requests.request(
                yontem, GATEWAY + yol, headers=basliklar, json=govde, timeout=ZAMAN_ASIMI
            )
        except requests.exceptions.RequestException as e:
            son_hata = e
            print(f"  (tekrar deneniyor: {yol} — {type(e).__name__})")
            time.sleep(5)
    raise RuntimeError(f"{yol} icin 3 deneme de basarisiz: {son_hata}")


def kayit(eposta: str, rol: str) -> None:
    y = _istek("/auth/register", "POST", govde={"email": eposta, "password": DEMO_SIFRE, "role": rol})
    if y.status_code == 201:
        print(f"  kayit: {eposta} ({rol})")
    elif y.status_code == 409:
        print(f"  zaten var: {eposta}")
    else:
        raise RuntimeError(f"kayit basarisiz {eposta}: {y.status_code} {y.text[:120]}")


def giris(eposta: str) -> str:
    y = _istek("/auth/login", "POST", govde={"email": eposta, "password": DEMO_SIFRE})
    if y.status_code != 200:
        raise RuntimeError(f"giris basarisiz {eposta}: {y.status_code} {y.text[:120]}")
    return y.json()["access_token"]


# --- veritabanı (yalnızca demo hesaplarının doğrulaması) -------------------
async def _dogrula_demo_hesaplari(dsn_kok: str, kuyruk: str) -> int:
    conn = await asyncpg.connect(f"{dsn_kok}/auth_db{kuyruk}")
    try:
        sonuc = await conn.execute(
            "UPDATE credentials SET email_verified = true "
            "WHERE email LIKE $1 AND email_verified = false",
            DEMO_ONEK + "%",
        )
        return int(sonuc.split()[-1])
    finally:
        await conn.close()


async def _demo_hesaplari_sil(dsn_kok: str, kuyruk: str) -> None:
    """Hesapları DB'den siler. İşletme/menü kayıtları account worker yerine burada
    temizlenmez; onun için `--sil` akışı API'nin kendi silme ucunu kullanır."""
    conn = await asyncpg.connect(f"{dsn_kok}/auth_db{kuyruk}")
    try:
        print("  kalan demo kimlik:", await conn.fetchval(
            "SELECT count(*) FROM credentials WHERE email LIKE $1", DEMO_ONEK + "%"))
    finally:
        await conn.close()


# --- akışlar ---------------------------------------------------------------
def uret(dsn_kok: str, kuyruk: str) -> None:
    print("1) hesaplar olusturuluyor")
    for isl in ISLETMELER:
        kayit(isl["eposta"], "business")
    for eposta, _ in KULLANICILAR:
        kayit(eposta, "user")

    print("2) demo hesaplari dogrulanmis isaretleniyor (yalnizca " + DEMO_ONEK + "*)")
    adet = asyncio.run(_dogrula_demo_hesaplari(dsn_kok, kuyruk))
    print(f"  dogrulandi: {adet}")

    print("3) isletme profilleri + menuler")
    isletme_id = {}
    for sira, isl in enumerate(ISLETMELER):
        jeton = giris(isl["eposta"])
        y = _istek("/business-api/businesses", "POST", jeton, {
            "business_name": isl["business_name"],
            "description": isl["description"],
            "city": isl["city"],
            "district": isl["district"],
            "latitude": isl["latitude"],
            "longitude": isl["longitude"],
            "profile_photo": _foto(f"isletme{sira}"),
            "price_level": isl["price_level"],
        })
        if y.status_code == 201:
            isletme_id[sira] = y.json()["business_id"]
            print(f"  isletme: {isl['business_name']}")
        elif y.status_code == 409:
            kendi = _istek("/business-api/businesses/me", "GET", jeton)
            isletme_id[sira] = kendi.json()["business_id"]
            print(f"  isletme zaten var: {isl['business_name']}")
        else:
            raise RuntimeError(f"isletme olusturulamadi: {y.status_code} {y.text[:160]}")

        # Betik birden fazla kez calistirilabilsin: zaten duran menu ogeleri tekrar
        # eklenmez (menu ucu idempotent degil, ayni adi ikinci kez kabul eder).
        mevcut_menu = _istek(f"/menu-api/menu?business_id={isletme_id[sira]}", "GET", jeton)
        mevcut_adlar = {m["food_name"] for m in mevcut_menu.json()} if mevcut_menu.status_code == 200 else set()

        for m_sira, (ad, aciklama, fiyat, kategoriler) in enumerate(isl["menu"]):
            if ad in mevcut_adlar:
                print(f"    menu zaten var: {ad}")
                continue
            ym = _istek("/menu-api/menu", "POST", jeton, {
                "food_name": ad,
                "food_description": aciklama,
                "food_price": fiyat,
                "food_photo_url": _foto(f"yemek{sira}{m_sira}", 600, 400),
                "category_ids": [KATEGORI[k] for k in kategoriler],
            })
            if ym.status_code == 201:
                print(f"    menu: {ad}")
            else:
                print(f"    menu EKLENEMEDI ({ad}): {ym.status_code} {ym.text[:120]}")

    print("4) kullanici profilleri")
    kullanici_jeton = {}
    for sira, (eposta, kullanici_adi) in enumerate(KULLANICILAR):
        jeton = giris(eposta)
        kullanici_jeton[sira] = jeton
        y = _istek("/user-api/users", "POST", jeton, {
            "username": kullanici_adi,
            "profile_photo": _foto(f"kullanici{sira}", 300, 300),
        })
        print(f"  profil: {kullanici_adi} -> {y.status_code}")

    print("5) yildizlar ve yorumlar")
    for isl_sira, kul_sira, yildiz, yorum in DEGERLENDIRMELER:
        bid = isletme_id[isl_sira]
        jeton = kullanici_jeton[kul_sira]
        # Yildiz upsert: kullanici basina tek oy, tekrar calistirmak guvenli.
        ys = _istek(f"/business-api/businesses/{bid}/star", "POST", jeton, {"star_value": yildiz})

        # Yorum ise her cagrida yenisini yazar -> once ayni metin var mi bakilir.
        mevcut = _istek(f"/business-api/businesses/{bid}/comments", "GET", jeton)
        metinler = set()
        if mevcut.status_code == 200:
            govde = mevcut.json()
            kayitlar = govde if isinstance(govde, list) else govde.get("items", [])
            metinler = {k.get("comment") for k in kayitlar}

        if yorum in metinler:
            print(f"  {ISLETMELER[isl_sira]['business_name']}: yildiz {ys.status_code}, yorum zaten var")
            continue

        yy = _istek(f"/business-api/businesses/{bid}/comment", "POST", jeton, {"comment": yorum})
        print(f"  {ISLETMELER[isl_sira]['business_name']}: yildiz {ys.status_code}, yorum {yy.status_code}")

    print("\nbitti. Rating worker ortalamalari birkac saniye icinde gunceller.")


def sil() -> None:
    """Demo hesaplarını kendi silme uçlarıyla kaldırır (account worker kalanı temizler)."""
    print("demo hesaplari siliniyor")
    for isl in ISLETMELER:
        _sil_hesap(isl["eposta"])
    for eposta, _ in KULLANICILAR:
        _sil_hesap(eposta)
    print("bitti.")


def _sil_hesap(eposta: str) -> None:
    try:
        jeton = giris(eposta)
    except RuntimeError as e:
        print(f"  atlandi ({eposta}): {e}")
        return
    y = _istek("/auth/account", "DELETE", jeton, {"password": DEMO_SIFRE})
    print(f"  {eposta} -> {y.status_code}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Canli ortama demo verisi basar")
    ap.add_argument("--sil", action="store_true", help="uretilen demo verisini temizler")
    a = ap.parse_args()

    if a.sil:
        sil()
        return 0

    dsn = _env("POSTGRES_EXTERNAL_URL")
    if not dsn:
        print("POSTGRES_EXTERNAL_URL bulunamadi (.env.render)", file=sys.stderr)
        return 1
    kok, son = dsn.rsplit("/", 1)
    kuyruk = "?" + son.split("?", 1)[1] if "?" in son else ""
    uret(kok, kuyruk)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
