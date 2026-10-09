"""
Chatbot tool'ları — gerçek SQL, gerçek şema, OpenAI YOK.

NEDEN OPENAI YOK: tool'lar LLM'den bağımsızdır; girdi alır, veritabanını okur,
sözlük döner. LLM'i işin içine katmak testi hem paralı hem KARARSIZ yapardı
(aynı soru farklı tool seçebilir). Model davranışı ayrı bir mesele; burada
tool'ların SÖZLEŞMESİ sınanıyor: doğru veri, doğru biçim, hatada doğru davranış.
"""

from services.chatbot.tools import TOOLS_BY_NAME

ASPAVA = "aaaaaaaa-0000-0000-0000-000000000001"
KOFTECI = "aaaaaaaa-0000-0000-0000-000000000002"
UZAK = "aaaaaaaa-0000-0000-0000-000000000003"
ADANA_KEBAP = "bbbbbbbb-0000-0000-0000-000000000001"
CORBA = "bbbbbbbb-0000-0000-0000-000000000002"

# Ankara/Çankaya civarı — chatbot_veri'deki Aspava tam bu noktada.
ANKARA = {"latitude": 39.9200, "longitude": 32.8500}


async def cagir(ad: str, **kwargs) -> dict:
    return await TOOLS_BY_NAME[ad].ainvoke(kwargs)


# ---------------------------------------------------------------------------
# Yemek tool'ları
# ---------------------------------------------------------------------------
async def test_en_ucuz_yemekler_fiyata_gore_sirali(chatbot_veri):
    r = await cagir("get_cheapest_foods", k=5)

    assert r["type"] == "food_list"
    fiyatlar = [f["food_price"] for f in r["data"]]
    assert fiyatlar == sorted(fiyatlar)
    assert r["data"][0]["food_name"] == "Mercimek Çorbası"    # 60 TL


async def test_yemege_isletme_adi_eklenir(chatbot_veri):
    """Yemek menu_db'de, işletme adı business_db'de — tool ikisini birleştirmeli."""
    r = await cagir("get_cheapest_foods", k=5)

    adlar = {f["business_name"] for f in r["data"]}
    assert "Aspava" in adlar
    assert all(f.get("business_name") for f in r["data"])


async def test_fiyat_araligi_filtreler(chatbot_veri):
    r = await cagir("get_foods_by_price_range", min_price=100, max_price=150)

    assert [f["food_name"] for f in r["data"]] == ["Köfte Ekmek"]   # 120 TL


async def test_fiyat_performans_yildizdan_farkli_siralar(chatbot_veri):
    """En yüksek F/P ile en yüksek yıldız AYNI yemek olmamalı (kavramlar farklı)."""
    fp = await cagir("get_best_price_performance_foods", k=1)
    yildiz = await cagir("get_top_rated_foods", k=1)

    assert fp["data"][0]["food_name"] == "Mercimek Çorbası"   # F/P 9.2
    assert yildiz["data"][0]["food_name"] == "Adana Kebap"    # yıldız 4.6


async def test_isletmenin_menusu(chatbot_veri):
    r = await cagir("get_foods_by_business", business_ids=[ASPAVA])

    assert {f["food_name"] for f in r["data"]} == {"Adana Kebap", "Mercimek Çorbası"}


async def test_yemek_karsilastirma(chatbot_veri):
    r = await cagir("compare_foods", menu_ids=[ADANA_KEBAP, CORBA])

    assert r["type"] == "comparison_food"     # mobil bu tipe göre kart çizer
    assert r["count"] == 2


async def test_tek_yemekle_karsilastirma_reddedilir(chatbot_veri):
    r = await cagir("compare_foods", menu_ids=[ADANA_KEBAP])

    assert r["count"] == 0
    assert "en az iki" in r["note"]


# ---------------------------------------------------------------------------
# İşletme tool'ları
# ---------------------------------------------------------------------------
async def test_ada_gore_isletme_bulma_coklu(chatbot_veri):
    """Karşılaştırma akışının ilk adımı: birden çok ad TEK çağrıda."""
    r = await cagir("get_business_id_by_name", names=["Aspava", "Köfteci Yusuf"])

    assert r["count"] == 2


async def test_bulunamayan_isletme_aciklama_dondurur(chatbot_veri):
    """Boş liste yerine NOT dönmeli; yoksa model 'veri yok' diye uydurabiliyor."""
    r = await cagir("get_business_id_by_name", names=["Olmayan Yer"])

    assert r["count"] == 0
    assert "Olmayan Yer" in r["note"]


async def test_sehir_adi_plakaya_cevrilir(chatbot_veri):
    """Model plaka bilmez, 'Ankara' der; tool 06'ya çevirmeli."""
    r = await cagir("get_businesses_by_city", city="Ankara")

    adlar = {b["business_name"] for b in r["data"]}
    assert adlar == {"Aspava", "Köfteci Yusuf"}      # Kadıköy'deki gelmemeli


async def test_gecersiz_sehir(chatbot_veri):
    r = await cagir("get_businesses_by_city", city="Atlantis")

    assert r["count"] == 0
    assert "Atlantis" in r["note"]


async def test_etiketler_adlandirilir(chatbot_veri):
    """labels[8] ham dizisi modele anlamsız; ada çevrilmeli, sıfırlar atılmalı."""
    r = await cagir("get_business_labels", business_ids=[ASPAVA])

    etiketler = r["data"][0]["labels"]
    assert etiketler["hijyen"] == 3
    assert etiketler["genel_olumlu"] == 8
    assert "kurye" not in etiketler          # 0 olanlar taşınmaz


async def test_bozuk_id_cokmez(chatbot_veri):
    """Model bazen uydurma id üretir; sorgu patlamamalı."""
    r = await cagir("get_businesses_by_id", business_ids=["uydurma-id"])

    assert r["count"] == 0


# ---------------------------------------------------------------------------
# Konum (PostGIS) — v2'de yeni
# ---------------------------------------------------------------------------
async def test_yakindakiler_mesafeye_gore_sirali(chatbot_veri):
    r = await cagir("get_nearby_businesses", **ANKARA, radius_m=20000, k=10)

    mesafeler = [b["distance_m"] for b in r["data"]]
    assert mesafeler == sorted(mesafeler)
    assert r["data"][0]["business_name"] == "Aspava"      # tam o noktada
    assert r["data"][0]["distance_m"] == 0
    # Mobil ChatBotItem.distance_m Int: ondalıklı sayı Gson'u patlatıp "bağlantı koptu" gösteriyordu.
    assert all(isinstance(m, int) for m in mesafeler)


async def test_yaricap_disi_isletme_gelmez(chatbot_veri):
    """İstanbul'daki işletme Ankara'nın 20 km'sinde çıkmamalı."""
    r = await cagir("get_nearby_businesses", **ANKARA, radius_m=20000, k=10)

    assert "Uzak Lokanta" not in {b["business_name"] for b in r["data"]}


async def test_yaricap_ust_sinira_cekilir(chatbot_veri):
    """Model radius_m=999999 isteyebilir; 50 km'de kapanmalı."""
    r = await cagir("get_nearby_businesses", **ANKARA, radius_m=999999, k=10)

    assert r["radius_m"] == 50000


async def test_ilceye_gore_isletme(chatbot_veri):
    r = await cagir("get_businesses_by_district", city="Ankara", district="Çankaya")

    assert [b["business_name"] for b in r["data"]] == ["Aspava"]


# ---------------------------------------------------------------------------
# v1 PARİTESİ — v1'de ayrı tool olan yetenekler burada parametre
# ---------------------------------------------------------------------------
async def test_en_pahali_yemekler(chatbot_veri):
    r = await cagir("get_most_expensive_foods", k=1)

    assert r["data"][0]["food_name"] == "Adana Kebap"      # 180 TL


async def test_kategori_adindan_id(chatbot_veri):
    """Model 'pide' der; id'yi tool çözmeli (v1'deki get_category_id_by_name)."""
    r = await cagir("get_all_food_categories")
    ilk = r["data"][0]["food_name"]

    bul = await cagir("get_category_id_by_name", name=ilk)

    assert bul["count"] == 1
    assert bul["data"][0]["food_name"] == ilk


async def test_olmayan_kategori(chatbot_veri):
    r = await cagir("get_category_id_by_name", name="uzay yemegi")

    assert r["count"] == 0
    assert "uzay yemegi" in r["note"]
    assert "UYDURMA" in r["note"]


async def test_kategori_degilse_yemek_adinda_arar(chatbot_veri):
    """'kebap' kategori değil: araç boş dönünce model işletme/yemek uyduruyordu
    (telefonda yakalandı). Artık adında 'kebap' geçen gerçek yemekler döner."""
    r = await cagir("get_category_id_by_name", name="kebap")

    assert r["type"] == "food_list" and r["data"]
    assert all("kebap" in y["food_name"].casefold() for y in r["data"])
    assert "kategori değil" in r["note"]


async def test_en_yuksek_puanli_isletmeye_gore_filtrelenir(chatbot_veri):
    """v1'de get_top_rated_foods_by_business ayrı tool'du; artık parametre."""
    r = await cagir("get_top_rated_foods", business_ids=[ASPAVA], k=5)

    assert {f["food_name"] for f in r["data"]} == {"Adana Kebap", "Mercimek Çorbası"}
    assert r["data"][0]["food_name"] == "Adana Kebap"      # 4.6 > 4.0


async def test_en_cok_yorumlanan_kategoriye_gore_filtrelenir(chatbot_veri):
    """Kategori 1: Adana Kebap (12 yorum) ve Köfte Ekmek (6). Çorba (kat. 2) gelmemeli."""
    r = await cagir("get_most_commented_foods", category_id=1, k=5)

    adlar = [f["food_name"] for f in r["data"]]
    assert adlar == ["Adana Kebap", "Köfte Ekmek"]


async def test_fiyat_araligi_isletmeye_gore_filtrelenir(chatbot_veri):
    r = await cagir("get_foods_by_price_range", min_price=0, max_price=200,
                    business_ids=[KOFTECI])

    assert [f["food_name"] for f in r["data"]] == ["Köfte Ekmek"]


async def test_isletme_menusu_kategoriye_gore_filtrelenir(chatbot_veri):
    r = await cagir("get_foods_by_business", business_ids=[ASPAVA], category_id=2)

    assert [f["food_name"] for f in r["data"]] == ["Mercimek Çorbası"]


async def test_yeni_eklenen_yemekler(chatbot_veri):
    """created_at'e göre ters sıralı — veri zaten vardı, tool yoktu."""
    r = await cagir("get_new_foods", k=3)

    assert r["count"] == 3


async def test_rastgele_yemek_gecerli_kayit_doner(chatbot_veri):
    """Sonuç rastgele; sınanabilecek şey SAYI ve BİÇİM."""
    r = await cagir("get_random_foods", k=2)

    assert r["count"] == 2
    assert all(f.get("food_name") for f in r["data"])


async def test_en_cok_oy_alan_isletme_puandan_farkli(chatbot_veri):
    """get_most_starred (oy SAYISI) ile get_top_rated (ORTALAMA) farklı şeyler.

    Veride üç işletmenin de count_star'ı 5; ortalamada Uzak Lokanta (4.9) önde.
    Bu test ikisinin AYNI sorguyu çalıştırmadığını doğrular.
    """
    oy = await cagir("get_most_starred_businesses", k=3)
    puan = await cagir("get_top_rated_businesses", k=3)

    assert oy["count"] == 3
    assert puan["data"][0]["business_name"] == "Uzak Lokanta"     # 4.9


async def test_yeni_isletmeler_sehre_gore(chatbot_veri):
    r = await cagir("get_new_businesses", city="Ankara", k=5)

    adlar = {b["business_name"] for b in r["data"]}
    assert adlar == {"Aspava", "Köfteci Yusuf"}       # Kadıköy'deki yok


async def test_rastgele_isletme(chatbot_veri):
    r = await cagir("get_random_businesses", k=2)

    assert r["count"] == 2


async def test_kategoriye_gore_isletme_iki_veritabani_birlestirir(chatbot_veri):
    """'Ankara'da pizzacılar' — işletmenin kategorisi YOK, menüdeki yemekte.

    Bu tool önce menu_db'den o kategoride yemeği olan işletme id'lerini bulur,
    sonra business_db'den detayları çeker. İki veritabanına dokunan tek akış.
    """
    r = await cagir("get_businesses_by_category", category_id=2, k=5)   # çorba

    assert [b["business_name"] for b in r["data"]] == ["Aspava"]


async def test_kategoriye_gore_isletme_sehirle_daraltilir(chatbot_veri):
    kat1_hepsi = await cagir("get_businesses_by_category", category_id=1, k=5)
    kat1_ankara = await cagir("get_businesses_by_category", category_id=1,
                              city="Ankara", k=5)

    assert kat1_hepsi["count"] == 2          # Aspava + Köfteci
    assert kat1_ankara["count"] == 2         # ikisi de Ankara'da


async def test_bos_kategoride_isletme_bulunamaz(chatbot_veri):
    r = await cagir("get_businesses_by_category", category_id=999)

    assert r["count"] == 0
    assert "bulunamadı" in r["note"]


# ---------------------------------------------------------------------------
# Ortak sözleşme
# ---------------------------------------------------------------------------
async def test_kayit_sayisi_ust_sinira_cekilir(chatbot_veri):
    """k çok büyük istenirse üst sınır uygulanır (maliyet + bağlam koruması)."""
    r = await cagir("get_cheapest_foods", k=1000)

    assert r["count"] <= 20


async def test_tum_toollar_ayni_bicimi_doner(chatbot_veri):
    """type/data/count üçlüsü sabit olmalı — mobil buna göre kart çiziyor."""
    for ad, arg in [
        ("get_all_food_categories", {}),
        ("get_cheapest_foods", {"k": 1}),
        ("get_businesses_by_city", {"city": "Ankara"}),
        ("get_all_cities", {}),
    ]:
        r = await cagir(ad, **arg)
        assert {"type", "data", "count"} <= set(r), ad
        assert isinstance(r["data"], list), ad


# ---------------------------------------------------------------------------
# #14 — Kişiselleştirme tool'ları
#
# GİZLİLİK: hiçbiri `user_id` PARAMETRESİ almıyor. Kimlik istek bağlamından
# (contextvar, JWT'den) okunuyor; model onu etkileyemez. Parametre olsaydı
# kullanıcı "şu id'nin geçmişini göster" yazarak başkasının verisini isteyebilirdi.
# ---------------------------------------------------------------------------
KISI = "cccccccc-0000-0000-0000-000000000001"


async def _puan_ver(menu_id: str, user_id: str, deger: float):
    from uuid import UUID
    from services.menu import db as menu_db

    await menu_db.get_pool().execute(
        """INSERT INTO menu_stars (sender_id, menu_id, star_value)
           VALUES ($1, $2, $3)
           ON CONFLICT (sender_id, menu_id) DO UPDATE SET star_value = EXCLUDED.star_value""",
        UUID(user_id), UUID(menu_id), deger,
    )


async def test_kimliksiz_cagri_kisisel_veri_sizdirmaz(chatbot_veri):
    """Bağlam kurulmamışsa kişiselleştirme ATLANIR ve modele sebebi söylenir.

    Sessizce başka birinin verisini göstermektense hiçbir şey göstermemek doğru."""
    from services.chatbot import kimlik

    kimlik.ayarla(None)
    r = await cagir("get_my_taste_profile")
    assert r["count"] == 0
    assert "note" in r, "modele sebep söylenmedi (uydurmaya iter)"


async def test_damak_profili_begenilen_kategorileri_doner(chatbot_veri):
    from services.chatbot import kimlik

    kimlik.ayarla(KISI)
    await _puan_ver(ADANA_KEBAP, KISI, 5)      # kategori 1
    r = await cagir("get_my_taste_profile")

    assert r["type"] == "taste_profile"
    assert r["toplam_oy"] == 1
    assert r["ortalama_verilen_puan"] == 5.0
    assert r["data"], "beğendiği kategori listelenmedi"


async def test_hic_oy_vermemis_kullanicida_profil_bos(chatbot_veri):
    """Soğuk başlangıç: profil YOK demek, uydurmaktan iyidir."""
    from services.chatbot import kimlik

    kimlik.ayarla("dddddddd-0000-0000-0000-000000000009")
    r = await cagir("get_my_taste_profile")
    assert r["count"] == 0
    assert "puan vermemiş" in r["note"]


async def test_denenen_yemekler_puana_gore_sirali(chatbot_veri):
    from services.chatbot import kimlik

    kimlik.ayarla(KISI)
    await _puan_ver(ADANA_KEBAP, KISI, 5)
    await _puan_ver(CORBA, KISI, 3)

    r = await cagir("get_my_tried_foods")
    puanlar = [f["verdigi_puan"] for f in r["data"]]
    assert puanlar == sorted(puanlar, reverse=True), "en yüksek puan başta değil"
    assert all(f.get("business_name") for f in r["data"]), "işletme adı eklenmemiş"


async def test_oneri_denenmemis_yemek_getirir(chatbot_veri):
    """Bilinen bir şeyi önermek öneri değil tekrardır."""
    from services.chatbot import kimlik

    kimlik.ayarla(KISI)
    # Kategori 1'e 5 verdi (Adana Kebap). Aynı kategoride Köfte Ekmek var, denenmedi.
    await _puan_ver(ADANA_KEBAP, KISI, 5)

    r = await cagir("recommend_for_me")
    adlar = [f["food_name"] for f in r["data"]]
    assert "Köfte Ekmek" in adlar, "aynı kategoride denenmemiş yemek önerilmedi"
    assert "Adana Kebap" not in adlar, "zaten denediği yemek önerildi"


async def test_oneri_soguk_baslangicta_sebep_soyler(chatbot_veri):
    from services.chatbot import kimlik

    kimlik.ayarla("dddddddd-0000-0000-0000-00000000000a")
    r = await cagir("recommend_for_me")
    assert r["count"] == 0
    assert "puanlamamış" in r["note"]


def test_kisisel_toollar_kayit_defterinde():
    """Bu depoda en sık yapılan hata: tool yazılıp listeye eklenmemesi.
    Kod çalışır, test geçer, MODEL TOOL'U HİÇ GÖRMEZ."""
    from services.chatbot.tools import TOOLS_BY_NAME

    for ad in ("get_my_taste_profile", "get_my_tried_foods", "recommend_for_me"):
        assert ad in TOOLS_BY_NAME, f"{ad} kayıt defterinde yok — model göremez"


def test_kisisel_toollar_user_id_parametresi_almaz():
    """GİZLİLİK KİLİDİ: kimlik parametre olsaydı DEĞERİ MODEL üretirdi ve kullanıcı
    başkasının verisini isteyebilirdi."""
    from services.chatbot.tools import TOOLS_BY_NAME

    for ad in ("get_my_taste_profile", "get_my_tried_foods", "recommend_for_me"):
        alanlar = TOOLS_BY_NAME[ad].args_schema.model_fields
        assert "user_id" not in alanlar, f"{ad} user_id parametresi alıyor — gizlilik açığı"
        assert "sender_id" not in alanlar


# --- Chef v2: işletme ADI doğrudan (ad → kimlik turu kalktı, hafiza/chef-v2.md §17) ---
async def test_menu_isletme_adiyla_id_gerekmeden(chatbot_veri):
    r = await cagir("get_foods_by_business", business_names=["Aspava"])
    assert {f["food_name"] for f in r["data"]} == {"Adana Kebap", "Mercimek Çorbası"}


async def test_karsilastirma_adlarla_tek_adim(chatbot_veri):
    r = await cagir("compare_businesses", business_names=["Aspava", "Köfteci Yusuf"])
    assert r["type"] == "comparison_business"
    assert {b["business_name"] for b in r["data"]} == {"Aspava", "Köfteci Yusuf"}


async def test_kismi_ad_aramayla_cozulur_uydurma_ad_bos_doner(chatbot_veri):
    r = await cagir("get_foods_by_business", business_names=["aspa"])
    assert r["data"], "tam eşleşme yoksa ad aramasıyla bulunmalı"
    r = await cagir("get_foods_by_business", business_names=["Böyle Bir Yer Yok 123"])
    assert not r["data"]


async def test_en_ucuz_isletme_adiyla_filtrelenir(chatbot_veri):
    r = await cagir("get_cheapest_foods", business_names=["Aspava"], k=5)
    assert r["data"] and all(f["business_name"] == "Aspava" for f in r["data"])
