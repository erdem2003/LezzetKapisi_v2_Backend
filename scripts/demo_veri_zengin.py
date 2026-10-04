"""
Zengin DEMO verisi — `demo_veri.py`'nin üstüne kurar.

NEDEN AYRI BETİK: `demo_veri.py` uygulamanın gezilebilir olması için gereken asgari
veriyi basar (hesap, işletme, menü, yıldız, yorum). Bu betik ise MOBİLDE BOŞ KALAN
ekranları doldurur: menü puanları, kampanyalar, çekiliş + kupon, koleksiyonlar,
favoriler, soru-cevap, moderasyon kuyruğu, doğrulanmış ziyaret.

Hepsi PUBLIC API üzerinden gider — gerçek kullanıcının izlediği yolun aynısı.
İki istisna açıkça işaretlidir ve ikisi de yalnızca DEMO_ONEK ile başlayan hesaplara
dokunur:
  * e-posta doğrulaması  → demo_veri.py'deki gerekçenin aynısı (kod geri üretilemez)
  * admin rolü           → /auth/register yalnız user|business kabul eder (şema Literal)

KULLANIM (proje kökünden):
    python -m scripts.demo_veri                       # önce taban veri
    python -m scripts.demo_veri_zengin                # sonra bu
    python -m scripts.demo_veri_zengin --checkin      # + QR ziyareti (5 dk bekler)
    python -m scripts.demo_veri_zengin --etiket       # + yorum etiketleri (aşağıya bak)

`--etiket` NEDEN VAR: canlıda nlp (BERT) ve nlp-worker YOK (512 MB'a sığmıyorlar,
bkz. DURUM.md). Yani hiçbir yorum sınıflandırılmıyor ve "duygu haritası" / etiket
dağılımı ekranları canlıda her zaman boş kalır. Bayrak verilirse betik, NLP Worker'ın
çağırdığı iç ucun yaptığı işi DEMO YORUMLAR İÇİN veritabanına doğrudan yazar. Bu
GERÇEK bir model çıktısı değildir — yalnız ekranın dolu hâlini görmek içindir.

Betik tekrar çalıştırılabilir: var olan kayıt yeniden yazılmaz.
"""

import argparse
import asyncio
import random
import sys
import time
from datetime import datetime, timedelta, timezone

import asyncpg

from scripts.demo_veri import (
    DEMO_ONEK,
    ISLETMELER,
    KULLANICILAR,
    _dogrula_demo_hesaplari,
    _env,
    _foto,
    _istek,
    giris,
    kayit,
)

# Aynı tohum → aynı demo. Ekran görüntüsü alınırken sayılar oynamasın.
random.seed(2026)

# Taban betikteki 3 kullanıcıya ek 4 kişi: yorum listesi tek ekrana sığmasın,
# "en faydalı yorum" sıralamasının bir anlamı olsun.
EK_KULLANICILAR = [
    (f"{DEMO_ONEK}ayse@gmail.com", "ayse_lezzet"),
    (f"{DEMO_ONEK}burak@gmail.com", "burak_obur"),
    (f"{DEMO_ONEK}deniz@gmail.com", "deniz_gurme"),
    (f"{DEMO_ONEK}selin@gmail.com", "selin_kasik"),
]
ADMIN_EPOSTA = f"{DEMO_ONEK}admin@gmail.com"

# İşletme sırası → menüdeki yemeğe diyet etiketi. İşletme girer (LLM çıkarımı yok).
DIYET = {
    0: {"Izgara Köfte": ["helal"], "İskender": ["helal"], "Lahmacun": ["helal", "aci"]},
    1: {"Levrek Izgara": ["deniz_urunu", "glutensiz"], "Yaprak Sarma": ["vegan", "vejetaryen", "glutensiz"],
        "Pilav Üstü Balık": ["deniz_urunu"]},
    2: {"Künefe": ["vejetaryen", "findik_iceriyor"], "Şekerpare": ["vejetaryen"], "Tulumba": ["vejetaryen"]},
}

# (işletme, yemek adı, kullanıcı, yıldız, fiyat/performans, yorum)
MENU_DEGERLENDIRME = [
    (0, "Izgara Köfte", 0, 5.0, 9.0, "Köfte ateşi görmüş, içi sulu kalmış. Pilav da yağlı değil."),
    (0, "Izgara Köfte", 3, 4.5, 8.0, "Porsiyon iki kişiye yeter. Yanındaki biber acı, uyarayım."),
    (0, "Izgara Köfte", 4, 4.0, 7.0, "Lezzet yerinde ama fiyat son üç ayda belirgin arttı."),
    (0, "Lahmacun", 1, 4.5, 9.5, "İnce hamur, bol kıyma. Bu fiyata şehirde eşi yok."),
    (0, "Lahmacun", 5, 5.0, 9.0, "Taş fırın farkı belli. Limon sıkıp dürünce bitiyor."),
    (0, "İskender", 2, 4.0, 7.5, "Tereyağı sosu iyi ama yoğurt biraz ekşiydi."),
    (1, "Levrek Izgara", 1, 5.0, 8.0, "Balık gerçekten günlük, kılçığı temiz ayrılıyor."),
    (1, "Levrek Izgara", 4, 4.5, 7.0, "Manzara fiyata dahil demişler, haklılar. Balık taze."),
    (1, "Yaprak Sarma", 2, 4.5, 8.5, "Zeytinyağı kaliteli, sarma ince. Vegan seçenek olması iyi."),
    (1, "Pilav Üstü Balık", 6, 4.0, 7.5, "Pilav tereyağlı, balık kurumamış. Porsiyon orta."),
    (2, "Künefe", 0, 5.0, 9.0, "Peyniri uzuyor, şerbeti ağır değil. Fıstık cömert."),
    (2, "Künefe", 5, 4.5, 8.5, "Sıcak servis edildi, kaymakla mükemmel. Fındık alerjisi olan dikkat."),
    (2, "Şekerpare", 3, 4.0, 8.0, "Şerbeti kıvamında, ağır gelmiyor. İki adet yeterli."),
    (2, "Tulumba", 6, 3.5, 7.0, "Dışı çıtır ama biraz fazla şerbetliydi bugün."),
]

# Taban betikteki 6 işletme yorumuna ek — yeni kullanıcıların sesi.
EK_ISLETME_YORUM = [
    (0, 3, 4.5, "Akşamüstü gittik, ocak başı boştu. Servis hızlı, çay ikramı var."),
    (0, 4, 3.5, "Yemek iyi ama masa aralıkları dar, kalabalıkta gürültülü oluyor."),
    (0, 6, 5.0, "Otuz yıldır aynı yerdeler, sebebi ilk lokmada anlaşılıyor."),
    (1, 3, 4.0, "Deniz kenarı, akşam serinliğinde güzel. Mezeler taze."),
    (1, 5, 4.5, "Balık tartılarak geldi, dürüst. Limon ve roka bol."),
    (2, 4, 4.5, "Künefe sırası için 10 dk bekledik ama değdi."),
    (2, 6, 4.0, "Tatlılar günlük. Oturma alanı küçük, paket almak daha rahat."),
]

SORULAR = [
    (0, 1, "Akşam saatlerinde rezervasyon alıyor musunuz?",
     "Hafta içi almıyoruz, hafta sonu 19.00 öncesi için telefonla alıyoruz."),
    (1, 2, "Vejetaryen menünüz var mı?",
     "Zeytinyağlı mezelerimiz ve yaprak sarmamız vegan; ayrıca salata çeşitlerimiz var."),
    (2, 0, "Künefe siparişini paket verirken şerbetini ayrı koyuyor musunuz?",
     "İsteyene ayrı koyuyoruz, sipariş sırasında söylemeniz yeterli."),
]

KAMPANYALAR = [
    (0, "Hafta içi öğle: çorba ikram", "12.00–15.00 arası her ana yemeğe mercimek çorbası ikram.", 10),
    (0, "Öğrenciye %15", "Öğrenci kimliğiyle tüm menüde %15 indirim.", 21),
    (1, "Salı günü balık günü", "Salı günleri levrek ve çupra porsiyonlarında %20 indirim.", 14),
    (2, "İki künefe bir çay", "İki künefe alana iki çay ikram, akşam 17.00'den sonra.", 7),
]

KOLEKSIYONLAR = [
    (0, "Adana'da bir günlük rota", "Sabah kahvaltısından gece ocakbaşına kadar.", True),
    (1, "Denize yakın akşam yemeği", "Manzarası olan, fiyatı insafını kaybetmemiş yerler.", True),
    (2, "Tatlı krizi listesi", "Şerbetli tatlıda aradığımı bulduğum yerler.", False),
    (3, "Vejetaryen dostu", "Etsiz seçeneği gerçekten olan yerler.", True),
]

# Moderasyon kuyruğu boş kalmasın: iki yorum bildirilir (yorumlar silinmez, kuyruğa düşer).
BILDIRIM_SEBEPLERI = ["Yanlış veya yanıltıcı bilgi", "Alakasız içerik"]

# --etiket için: 8 etiket → hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun,
# fiyat_problemi, genel_olumlu, belirsiz. Yorum metniyle tutarlı seçildi.
ETIKET_KURALI = [
    ("fiyat", [5]),
    ("pahalı", [5]),
    ("arttı", [5]),
    ("porsiyon", [3]),
    ("bekle", [7]),
    ("yavaş", [7]),
    ("ekşi", [2]),
    ("gürültü", [7]),
]
ETIKET_OLUMLU = [6]


def _kullanici_listesi():
    """Taban betikteki 3 kullanıcı + bu betiğin eklediği 4 kişi, tek sırada."""
    return list(KULLANICILAR) + EK_KULLANICILAR


def _menu_listesi(jeton: str, business_id: str) -> dict:
    y = _istek(f"/menu-api/menu?business_id={business_id}", "GET", jeton)
    if y.status_code != 200:
        return {}
    return {m["food_name"]: m for m in y.json()}


def _isletme_idleri(jetonlar: dict) -> dict:
    kimlik = {}
    for sira, isl in enumerate(ISLETMELER):
        y = _istek("/business-api/businesses/me", "GET", jetonlar[sira])
        if y.status_code != 200:
            raise RuntimeError(
                f"{isl['business_name']} bulunamadi ({y.status_code}). "
                "Once `python -m scripts.demo_veri` calistir."
            )
        kimlik[sira] = y.json()["business_id"]
    return kimlik


def _yorumlari_getir(jeton: str, business_id: str) -> list:
    y = _istek(f"/business-api/businesses/{business_id}/comments", "GET", jeton)
    if y.status_code != 200:
        return []
    govde = y.json()
    return govde if isinstance(govde, list) else govde.get("items", [])


# ---------------------------------------------------------------------------
# aşamalar
# ---------------------------------------------------------------------------
def asama_hesaplar(dsn_kok: str, kuyruk: str) -> dict:
    print("1) ek kullanicilar")
    for eposta, _ in EK_KULLANICILAR:
        kayit(eposta, "user")
    kayit(ADMIN_EPOSTA, "user")          # admin rolu asagida DB'de veriliyor
    adet = asyncio.run(_dogrula_demo_hesaplari(dsn_kok, kuyruk))
    print(f"  dogrulanan yeni hesap: {adet}")

    kullanici_jeton = {}
    for sira, (eposta, kullanici_adi) in enumerate(_kullanici_listesi()):
        jeton = giris(eposta)
        kullanici_jeton[sira] = jeton
        y = _istek("/user-api/users", "POST", jeton, {
            "username": kullanici_adi,
            "profile_photo": _foto(f"kullanici{sira}", 300, 300),
        })
        if y.status_code in (200, 201):
            print(f"  profil: {kullanici_adi}")
        elif y.status_code == 409:
            print(f"  profil zaten var: {kullanici_adi}")
        else:
            print(f"  profil HATA ({kullanici_adi}): {y.status_code} {y.text[:120]}")

    isletme_jeton = {sira: giris(isl["eposta"]) for sira, isl in enumerate(ISLETMELER)}
    return {"kullanici": kullanici_jeton, "isletme": isletme_jeton}


def asama_admin(dsn_kok: str, kuyruk: str) -> None:
    """Demo admin hesabini role=admin yapar.

    /auth/register yalnizca user|business kabul ediyor (sema Literal) — bu bilerek
    boyle. Admin rolu operasyonel bir karar, kayit formundan alinmaz. Bu yuzden rol
    burada DB'de veriliyor ve YALNIZCA demo onekli tek adrese."""
    async def _ver():
        conn = await asyncpg.connect(f"{dsn_kok}/auth_db{kuyruk}")
        try:
            sonuc = await conn.execute(
                "UPDATE credentials SET role = 'admin' WHERE email = $1 AND role <> 'admin'",
                ADMIN_EPOSTA,
            )
            return int(sonuc.split()[-1])
        finally:
            await conn.close()

    print("2) admin hesabi")
    print(f"  rol verildi: {asyncio.run(_ver())} (hesap: {ADMIN_EPOSTA})")


def asama_diyet(jetonlar: dict, isletme_id: dict) -> None:
    print("3) diyet / alerjen etiketleri")
    for sira in range(len(ISLETMELER)):
        jeton = jetonlar["isletme"][sira]
        menu = _menu_listesi(jeton, isletme_id[sira])
        for ad, etiketler in DIYET.get(sira, {}).items():
            oge = menu.get(ad)
            if not oge:
                print(f"    menu bulunamadi: {ad}")
                continue
            if oge.get("diet_tags"):
                print(f"    etiket zaten var: {ad}")
                continue
            y = _istek(f"/menu-api/menu/{oge['menu_id']}", "PATCH", jeton, {"diet_tags": etiketler})
            print(f"    {ad}: {','.join(etiketler)} -> {y.status_code}")


def asama_menu_oylari(jetonlar: dict, isletme_id: dict) -> None:
    print("4) menu yildizi, fiyat/performans ve yorumlari")
    menu_kimlik = {}
    for sira in range(len(ISLETMELER)):
        menu_kimlik[sira] = _menu_listesi(jetonlar["isletme"][sira], isletme_id[sira])

    for isl_sira, yemek, kul_sira, yildiz, fp, yorum in MENU_DEGERLENDIRME:
        oge = menu_kimlik[isl_sira].get(yemek)
        if not oge:
            print(f"    atlandi (menu yok): {yemek}")
            continue
        mid = oge["menu_id"]
        jeton = jetonlar["kullanici"][kul_sira]

        # Yildiz ve F/P kullanici basina TEK oy (upsert) — tekrar calismak guvenli.
        _istek(f"/menu-api/menu/{mid}/star", "POST", jeton, {"star_value": yildiz})
        _istek(f"/menu-api/menu/{mid}/price-performance", "POST", jeton,
               {"price_performance_value": fp})

        # Yorum her cagrida yenisini yazar -> once ayni metin var mi bakilir.
        mevcut = _istek(f"/menu-api/menu/{mid}/comments", "GET", jeton)
        metinler = set()
        if mevcut.status_code == 200:
            govde = mevcut.json()
            kayitlar = govde if isinstance(govde, list) else govde.get("items", [])
            metinler = {k.get("comment") for k in kayitlar}
        if yorum in metinler:
            print(f"    {yemek}: oylar guncel, yorum zaten var")
            continue
        yy = _istek(f"/menu-api/menu/{mid}/comment", "POST", jeton, {"comment": yorum})
        print(f"    {yemek} ({yildiz}* F/P {fp}) yorum -> {yy.status_code}")


def asama_isletme_yorumlari(jetonlar: dict, isletme_id: dict) -> None:
    print("5) ek isletme yildiz + yorumlari")
    for isl_sira, kul_sira, yildiz, yorum in EK_ISLETME_YORUM:
        bid = isletme_id[isl_sira]
        jeton = jetonlar["kullanici"][kul_sira]
        _istek(f"/business-api/businesses/{bid}/star", "POST", jeton, {"star_value": yildiz})
        metinler = {k.get("comment") for k in _yorumlari_getir(jeton, bid)}
        if yorum in metinler:
            print(f"    {ISLETMELER[isl_sira]['business_name']}: yorum zaten var")
            continue
        yy = _istek(f"/business-api/businesses/{bid}/comment", "POST", jeton, {"comment": yorum})
        print(f"    {ISLETMELER[isl_sira]['business_name']}: {yildiz}* yorum -> {yy.status_code}")


def asama_etkilesim(jetonlar: dict, isletme_id: dict) -> None:
    """Faydali oyu, isletme cevabi ve moderasyon kuyrugu."""
    print("6) yorum oylari, isletme cevabi, bildirimler")
    bildirilen = 0
    for isl_sira in range(len(ISLETMELER)):
        bid = isletme_id[isl_sira]
        yorumlar = _yorumlari_getir(jetonlar["kullanici"][0], bid)
        if not yorumlar:
            continue

        # Faydali oyu: her yoruma birkac farkli kullanici +1 verir. Oy upsert,
        # tekrar calistirmak sayiyi sismez.
        for i, yorum in enumerate(yorumlar[:4]):
            for kul_sira in range(min(3 + i % 2, len(jetonlar["kullanici"]))):
                _istek(f"/business-api/comments/{yorum['comment_id']}/vote", "PUT",
                       jetonlar["kullanici"][kul_sira], {"vote": 1})

        # Isletme cevabi: ilk yoruma. reply alani doluysa dokunulmaz.
        ilk = yorumlar[0]
        if not ilk.get("reply"):
            cevap = "Güzel sözleriniz için teşekkürler, ocağın başında sizi yine bekleriz."
            y = _istek(f"/business-api/comments/{ilk['comment_id']}/reply", "POST",
                       jetonlar["isletme"][isl_sira], {"reply": cevap})
            print(f"    cevap ({ISLETMELER[isl_sira]['business_name']}): {y.status_code}")

        # Moderasyon kuyrugu: her isletmeden EN FAZLA bir yorum bildirilir.
        if bildirilen < len(BILDIRIM_SEBEPLERI) and len(yorumlar) > 1:
            hedef = yorumlar[1]
            y = _istek(f"/business-api/comments/{hedef['comment_id']}/report", "POST",
                       jetonlar["kullanici"][2], {"reason": BILDIRIM_SEBEPLERI[bildirilen]})
            print(f"    bildirim -> {y.status_code}")
            bildirilen += 1


def asama_sorular(jetonlar: dict, isletme_id: dict) -> None:
    print("7) soru - cevap")
    for isl_sira, kul_sira, soru, cevap in SORULAR:
        bid = isletme_id[isl_sira]
        mevcut = _istek(f"/business-api/businesses/{bid}/questions", "GET",
                        jetonlar["kullanici"][kul_sira])
        sorular = mevcut.json() if mevcut.status_code == 200 else []
        var = next((s for s in sorular if s.get("question") == soru), None)
        if var and var.get("answers"):
            print(f"    zaten var: {soru[:40]}...")
            continue
        if not var:
            y = _istek(f"/business-api/businesses/{bid}/questions", "POST",
                       jetonlar["kullanici"][kul_sira], {"question": soru})
            if y.status_code != 201:
                print(f"    soru HATA: {y.status_code} {y.text[:120]}")
                continue
            var = y.json()
        ya = _istek(f"/business-api/questions/{var['question_id']}/answers", "POST",
                    jetonlar["isletme"][isl_sira], {"answer": cevap})
        print(f"    {soru[:40]}... -> cevap {ya.status_code}")


def asama_kampanyalar(jetonlar: dict, isletme_id: dict) -> None:
    print("8) kampanyalar")
    for isl_sira, baslik, govde, gun in KAMPANYALAR:
        jeton = jetonlar["isletme"][isl_sira]
        mevcut = _istek(f"/business-api/businesses/{isletme_id[isl_sira]}/campaigns", "GET", jeton)
        basliklar = {k.get("title") for k in mevcut.json()} if mevcut.status_code == 200 else set()
        if baslik in basliklar:
            print(f"    zaten var: {baslik}")
            continue
        bitis = (datetime.now(timezone.utc) + timedelta(days=gun)).isoformat()
        y = _istek("/business-api/campaigns", "POST", jeton,
                   {"title": baslik, "body": govde, "expires_at": bitis})
        print(f"    {baslik} -> {y.status_code}")


def asama_koleksiyon_favori(jetonlar: dict, isletme_id: dict) -> None:
    print("9) koleksiyonlar ve favoriler")
    menu_ornek = {}
    for sira in range(len(ISLETMELER)):
        menu = _menu_listesi(jetonlar["isletme"][sira], isletme_id[sira])
        if menu:
            menu_ornek[sira] = list(menu.values())[0]["menu_id"]

    for kul_sira, baslik, aciklama, acik in KOLEKSIYONLAR:
        jeton = jetonlar["kullanici"][kul_sira]
        mevcut = _istek("/user-api/collections", "GET", jeton)
        listeler = mevcut.json() if mevcut.status_code == 200 else []
        var = next((k for k in listeler if k.get("title") == baslik), None)
        if var is None:
            y = _istek("/user-api/collections", "POST", jeton,
                       {"title": baslik, "description": aciklama, "is_public": acik})
            if y.status_code != 201:
                print(f"    koleksiyon HATA ({baslik}): {y.status_code} {y.text[:120]}")
                continue
            var = y.json()
            print(f"    koleksiyon: {baslik} ({'herkese acik' if acik else 'gizli'})")
        else:
            print(f"    koleksiyon zaten var: {baslik}")

        # Icerik: iki isletme + bir yemek. Ekleme idempotent degilse 204/409 ikisi de sorunsuz.
        hedefler = [("business", isletme_id[i]) for i in range(min(2, len(ISLETMELER)))]
        if menu_ornek:
            hedefler.append(("menu", list(menu_ornek.values())[kul_sira % len(menu_ornek)]))
        for tip, hedef in hedefler:
            _istek(f"/user-api/collections/{var['collection_id']}/items", "POST", jeton,
                   {"target_type": tip, "target_id": hedef})

    for kul_sira in range(len(_kullanici_listesi())):
        jeton = jetonlar["kullanici"][kul_sira]
        _istek("/user-api/favorites", "POST", jeton,
               {"target_type": "business", "target_id": isletme_id[kul_sira % len(ISLETMELER)]})
        if menu_ornek:
            _istek("/user-api/favorites", "POST", jeton,
                   {"target_type": "menu", "target_id": list(menu_ornek.values())[kul_sira % len(menu_ornek)]})
    print(f"    favori eklendi: {len(_kullanici_listesi())} kullanici")


def asama_cekilis(jetonlar: dict, isletme_id: dict, erken: bool) -> None:
    """Iki cekilis acar, kullanicilari katar; istenirse birini erken ceker.

    Erken cekim 202 doner: cekilis ~90 sn sonra cekilis-worker tarafindan yapilir
    (drand round'u gelecege yeniden taahhut edilir). Kupon o andan sonra gorunur."""
    print("10) cekilisler")
    acilan = []
    for isl_sira in (0, 1):
        jeton = jetonlar["isletme"][isl_sira]
        mevcut = _istek("/business-api/cekilisler/mine", "GET", jeton)
        aktif = [c for c in (mevcut.json() if mevcut.status_code == 200 else [])
                 if c.get("durum") == "katilima_acik"]
        if aktif:
            print(f"    zaten acik cekilis var: {ISLETMELER[isl_sira]['business_name']}")
            acilan.append((isl_sira, aktif[0]["cekilis_id"]))
            continue

        menu = _menu_listesi(jeton, isletme_id[isl_sira])
        if not menu:
            continue
        secilen = list(menu.values())[0]
        y = _istek("/business-api/cekilisler", "POST", jeton, {
            "menu_id": secilen["menu_id"],
            "odul_adet": 2,
            "katilim_saat": 24,
            "kupon_gecerlilik_gun": 7,
            "katilim_yaricap_m": 20000,
        })
        if y.status_code != 201:
            print(f"    cekilis HATA: {y.status_code} {y.text[:160]}")
            continue
        acilan.append((isl_sira, y.json()["cekilis_id"]))
        print(f"    cekilis acildi: {secilen['food_name']} ({ISLETMELER[isl_sira]['business_name']})")

    for isl_sira, cekilis_id in acilan:
        isl = ISLETMELER[isl_sira]
        for kul_sira in range(len(_kullanici_listesi())):
            y = _istek(f"/business-api/cekilisler/{cekilis_id}/katil", "POST",
                       jetonlar["kullanici"][kul_sira], {
                           # Isletmenin birkac yuz metre yakini: yaricap kontrolu gercekten calissin.
                           "latitude": isl["latitude"] + random.uniform(-0.004, 0.004),
                           "longitude": isl["longitude"] + random.uniform(-0.004, 0.004),
                           "accuracy_m": 25.0,
                           "is_mock": False,
                       })
            if y.status_code not in (200, 409):
                print(f"      katilim {kul_sira}: {y.status_code} {y.text[:100]}")
        print(f"    katilim tamam: {isl['business_name']}")

    if erken and acilan:
        isl_sira, cekilis_id = acilan[0]
        y = _istek(f"/business-api/cekilisler/{cekilis_id}/simdi-cek", "POST",
                   jetonlar["isletme"][isl_sira])
        print(f"    erken cekim -> {y.status_code} (kupon ~90 sn sonra)")


def asama_checkin(jetonlar: dict, isletme_id: dict) -> None:
    """QR + konum ile ziyaret; bekleme suresi dolunca oy DOGRULANMIS sayilir.

    CHECKIN_DWELL_MINUTES (varsayilan 5 dk) beklemeden verilen oy kademe atlamaz —
    o yuzden burada gercekten bekliyoruz. Yoksa ekranda 'dogrulanmamis' rozeti kalir."""
    print("11) QR ziyareti (dogrulanmis oy)")
    bekleyen = []
    for isl_sira in range(len(ISLETMELER)):
        isl = ISLETMELER[isl_sira]
        qr = _istek("/business-api/businesses/me/qr", "GET", jetonlar["isletme"][isl_sira])
        if qr.status_code != 200:
            print(f"    QR alinamadi ({isl['business_name']}): {qr.status_code}")
            continue
        payload = qr.json()["payload"]
        for kul_sira in (isl_sira, isl_sira + 3):
            if kul_sira >= len(_kullanici_listesi()):
                continue
            y = _istek(f"/business-api/businesses/{isletme_id[isl_sira]}/check-in", "POST",
                       jetonlar["kullanici"][kul_sira], {
                           "latitude": isl["latitude"] + random.uniform(-0.0004, 0.0004),
                           "longitude": isl["longitude"] + random.uniform(-0.0004, 0.0004),
                           "accuracy_m": 12.0,
                           "is_mock": False,
                           "qr_payload": payload,
                       })
            if y.status_code == 200:
                g = y.json()
                print(f"    ziyaret: {isl['business_name']} kademe {g['level']}")
                bekleyen.append((isl_sira, kul_sira))
            else:
                print(f"    ziyaret HATA: {y.status_code} {y.text[:120]}")

    if not bekleyen:
        return
    print("    bekleme suresi doluyor (5 dk + 20 sn pay)...")
    time.sleep(5 * 60 + 20)

    for isl_sira, kul_sira in bekleyen:
        bid = isletme_id[isl_sira]
        jeton = jetonlar["kullanici"][kul_sira]
        # Ayni oyu yeniden vermek kademeyi tazeler: artik aktif bir ziyaret var.
        ys = _istek(f"/business-api/businesses/{bid}/star", "POST", jeton, {"star_value": 5.0})
        print(f"    dogrulanmis oy: {ISLETMELER[isl_sira]['business_name']} -> {ys.status_code}")


async def _etiketle(dsn_kok: str, kuyruk: str) -> int:
    """NLP Worker'in yaptigi isi DEMO yorumlar icin taklit eder.

    Canlida nlp/nlp-worker yok; bu olmadan duygu haritasi ve etiket dagilimi ekranlari
    HER ZAMAN bos kalir. Yazilan etiketler GERCEK bir BERT ciktisi DEGILDIR — yalnizca
    yorum metnindeki anahtar kelimeye bakan kaba bir eslestirmedir."""
    conn = await asyncpg.connect(f"{dsn_kok}/business_db{kuyruk}")
    try:
        satirlar = await conn.fetch(
            "SELECT comment_id, business_id, comment FROM business_comments "
            "WHERE labels IS NULL AND status = 'visible'"
        )
        sayac = 0
        for r in satirlar:
            metin = (r["comment"] or "").lower()
            indeksler = sorted({
                i for anahtar, idx in ETIKET_KURALI if anahtar in metin for i in idx
            }) or ETIKET_OLUMLU
            vektor = [0] * 8
            for i in indeksler:
                vektor[i] = 1
            async with conn.transaction():
                await conn.execute(
                    "UPDATE business_comments SET labels = $2, classified = true "
                    "WHERE comment_id = $1",
                    r["comment_id"], indeksler,
                )
                await conn.execute(
                    "UPDATE business_stats SET labels = ARRAY("
                    "  SELECT COALESCE(labels[i], 0) + $2[i] FROM generate_subscripts($2, 1) AS i"
                    ") WHERE business_id = $1",
                    r["business_id"], vektor,
                )
            sayac += 1
        return sayac
    finally:
        await conn.close()


def asama_etiket(dsn_kok: str, kuyruk: str) -> None:
    print("12) yorum etiketleri (NLP canlida yok — demo etiket)")
    print(f"    etiketlenen yorum: {asyncio.run(_etiketle(dsn_kok, kuyruk))}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Canli ortama zengin demo verisi basar")
    ap.add_argument("--checkin", action="store_true",
                    help="QR ziyareti de yapar (5 dk bekleme suresi vardir)")
    ap.add_argument("--etiket", action="store_true",
                    help="yorum etiketlerini DB'ye yazar (canlida NLP yok)")
    ap.add_argument("--erken-cekilis", action="store_true", default=True,
                    help="bir cekilisi hemen ceker, kupon uretilsin (varsayilan acik)")
    a = ap.parse_args()

    dsn = _env("POSTGRES_EXTERNAL_URL")
    if not dsn:
        print("POSTGRES_EXTERNAL_URL bulunamadi (.env.render)", file=sys.stderr)
        return 1
    kok, son = dsn.rsplit("/", 1)
    kuyruk = "?" + son.split("?", 1)[1] if "?" in son else ""

    jetonlar = asama_hesaplar(kok, kuyruk)
    asama_admin(kok, kuyruk)
    isletme_id = _isletme_idleri(jetonlar["isletme"])

    asama_diyet(jetonlar, isletme_id)
    asama_menu_oylari(jetonlar, isletme_id)
    asama_isletme_yorumlari(jetonlar, isletme_id)
    asama_etkilesim(jetonlar, isletme_id)
    asama_sorular(jetonlar, isletme_id)
    asama_kampanyalar(jetonlar, isletme_id)
    asama_koleksiyon_favori(jetonlar, isletme_id)
    asama_cekilis(jetonlar, isletme_id, a.erken_cekilis)
    if a.checkin:
        asama_checkin(jetonlar, isletme_id)
    if a.etiket:
        asama_etiket(kok, kuyruk)

    print("\nbitti. Rating worker ortalamalari birkac saniye icinde gunceller.")
    print(f"admin girisi: {ADMIN_EPOSTA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
