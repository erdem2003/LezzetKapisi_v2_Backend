"""
Niyet yönlendirici — modele 33 araç yerine sorunun ihtiyacı olan alt kümeyi bağlar.

NEDEN (hafiza/chef-v2.md §16): her model turunda 33 araç şeması (~6k token) gidiyordu;
süre en çok bu turlarda geçiyordu. Kural tabanlı, LLM'siz: ek gecikme ~0.

GÜVENLİK AĞI:
  * Hiçbir niyet eşleşmezse TÜM araçlar bağlanır → en kötü durum bugünkü davranış.
  * Birden çok niyet eşleşirse kümeler birleşir.
  * Kimlik çözen temel araçlar (ad → id, ad ile arama) her kümede vardır.
  * Araç isabeti altın setle ölçülür (scripts/chef_olcum.py); düşerse kural genişletilir.
"""

import re

TEMEL = {"get_business_id_by_name", "search_businesses_by_name", "search_foods_by_name",
         "get_category_id_by_name"}

# 81 il (kök): "izmirde", "ankara'da" — il adı geçen soru konum sorusudur.
_ILLER = r"\b(" + "|".join("""adana adıyaman afyon ağrı amasya ankara antalya artvin aydın balıkesir
    bilecik bingöl bitlis bolu burdur bursa çanakkale çankırı çorum denizli diyarbakır edirne elazığ
    erzincan erzurum eskişehir gaziantep giresun gümüşhane hakkari hatay ısparta mersin istanbul izmir
    kars kastamonu kayseri kırklareli kırşehir kocaeli konya kütahya malatya manisa kahramanmaraş
    mardin muğla muş nevşehir niğde ordu rize sakarya samsun siirt sinop sivas tekirdağ tokat trabzon
    tunceli şanlıurfa urfa uşak van yozgat zonguldak aksaray bayburt karaman kırıkkale batman şırnak
    bartın ardahan ığdır yalova karabük kilis osmaniye düzce""".split()) + r")('?(da|de|ta|te|dan|den|tan|ten|daki|deki|taki|teki))?\b"

NIYETLER: list[tuple[str, re.Pattern, set]] = [
    ("kisisel", re.compile(r"bana (özel|göre|uygun)|benim|damak|zevk|dene(di|me)|seveceğ|profil|tarzım|alışkanlı|neden (bunlar|bunu|onu)|önerdi"),
     {"get_my_taste_profile", "get_my_tried_foods", "recommend_for_me", "get_best_price_performance_foods"}),
    ("rastgele", re.compile(r"rastgele|kararsız|şaşırt|sürpriz|fark etmez"),
     {"get_random_foods", "get_random_businesses"}),
    ("yemek_fiyat", re.compile(r"ucuz|pahalı|fiyat|\btl\b|₺|lira|arası|bütçe|hesaplı|f/p|performans"),
     {"get_cheapest_foods", "get_most_expensive_foods", "get_foods_by_price_range",
      "get_best_price_performance_foods", "get_foods_by_business"}),
    ("yemek_liste", re.compile(r"yemek|tabak|tatlı|kebap|pide|lahmacun|köfte|çorba|döner|balık|neler var|ne yesem"),
     {"get_top_rated_foods", "get_most_commented_foods", "get_new_foods", "get_foods_by_category",
      "get_businesses_by_category", "get_all_food_categories"}),
    ("kategori", re.compile(r"kategori|tür|çeşit"),
     {"get_all_food_categories", "get_foods_by_category", "get_businesses_by_category"}),
    ("isletme_liste", re.compile(r"puanlı|yorum alan|yeni (katılan|açılan)|popüler|en iyi|işletme|mekan|mekân|restoran|lokanta|yerler|yer var|bir yer"),
     {"get_top_rated_businesses", "get_most_starred_businesses", "get_most_commented_businesses",
      "get_new_businesses", "get_businesses_by_city", "get_businesses_by_category", "get_businesses_by_id"}),
    # Kesmesiz yer eki ("konakta", "Konak ta") ve il adı da konumdur. Telefon testi: "Izmir Konak ta"
    # konum sayılmadı, ilçe aracı bağlanmadı, model başka illerdeki yerleri "Konak'ta" diye sundu.
    ("konum", re.compile(r"yakın|ilçe|şehir|\bil\b|semt|nerede|konum|\w+'(da|de|ta|te)(ki)?\b|\w+(da|de)ki\b"
                         r"|\b\w{3,} (da|de|ta|te)\b|\b\w{3,}(kta|rda|rde|lda|zda|zde)\b|"
                         + _ILLER),
     {"get_nearby_businesses", "get_businesses_by_district", "get_districts_by_city", "get_all_cities",
      "get_businesses_by_city", "get_businesses_by_id"}),
    ("karsilastirma", re.compile(r"karşılaştır|kıyasla| mı yoksa |hangisi daha|farkı ne| vs "),
     {"compare_businesses", "compare_foods", "get_foods_by_business"}),
    ("yorum", re.compile(r"yorum|şikayet|şikâyet|övgü|ne diyor|nasıl bir yer|memnun"),
     {"get_business_labels", "get_businesses_by_id"}),
    # Chef v2 eylemleri (#88): taslak/özet kartları — yazma mobilde, kullanıcı onayıyla.
    ("rezervasyon", re.compile(r"rezerv|masa ayır|masa ayırt|yer ayırt|yer var mı|yer ayır|iptal et|saatini değiştir"),
     {"propose_reservation", "get_my_reservations"}),
    ("cekilis", re.compile(r"çekiliş|kupon|kazandım|kazanan"),
     {"get_my_raffles", "get_deals_nearby"}),
    ("grup", re.compile(r"arkadaş|grupça|grup oyla|oylama|birlikte karar|karar verelim|nerede yesek"),
     {"propose_group_decision"}),
    ("plan", re.compile(r"akşam planı|aksam plani|plan(ı)? yap|planla|rota|yemekten sonra|sonra tatlı|ve tatlı|nereye gidelim"),
     {"get_evening_plan", "get_nearby_businesses"}),
    ("firsat", re.compile(r"fırsat|kampanya|indirim|promosyon"),
     {"get_deals_nearby"}),
    ("menu", re.compile(r"menü|menüsünde|menüsü"),
     {"get_foods_by_business", "get_cheapest_foods", "get_most_expensive_foods"}),
]


# Türkçe harfsiz yazım ("yakinimda", "sikayet"): telefonda klavye/alışkanlık yüzünden sık.
# Hem soru hem desen sadeleştirilip ikinci kez denenir; eşleşmezse tüm araçlara düşülüyordu.
_SADE = str.maketrans("ıİşŞğĞüÜöÖçÇâÂ", "iissgguuooccaa")


def _sadelestir(metin: str) -> str:
    return metin.casefold().replace("i̇", "i").translate(_SADE)


_SADE_DESENLER = [re.compile(_sadelestir(desen.pattern)) for _, desen, _ in NIYETLER]


def niyetler(soru: str) -> list[str]:
    s = soru.casefold().replace("i̇", "i")
    sade = _sadelestir(soru)
    return [ad for (ad, desen, _), sade_desen in zip(NIYETLER, _SADE_DESENLER)
            if desen.search(s) or sade_desen.search(sade)]


def arac_kumesi(soru: str, tum: set[str]) -> "set[str] | None":
    """Sorunun araç alt kümesi; hiçbir niyet tanınmazsa None (= tüm araçlar)."""
    bulunan = niyetler(soru)
    if not bulunan:
        return None
    kume = set(TEMEL)
    for ad, _, araclar in NIYETLER:
        if ad in bulunan:
            kume |= araclar
    # Yorum sorusunda get_business_labels işletme ADINI kendisi çözer (business_names);
    # kimlik aracı kümede kalınca model önce onu çağırıp bir tur kaybediyordu (altın set I02).
    if "yorum" in bulunan and not ({"konum", "isletme_liste"} & set(bulunan)):
        kume.discard("get_business_id_by_name")
    return kume & tum
