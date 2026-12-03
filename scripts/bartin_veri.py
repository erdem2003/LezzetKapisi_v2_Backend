"""Bartın merkezdeki gerçek yeme-içme işletmelerini YEREL yığına ekler.

Kaynaklar:
  - İşletme adı, türü ve konumu: OpenStreetMap (© OpenStreetMap katkıcıları, ODbL).
    scripts/bartin/isletmeler_osm.json — Overpass + Nominatim ile 2026-12-03'te çekildi.
  - Yemek fotoğrafları: serbest lisanslı (CC0 / kamu malı / CC BY / CC BY-SA).
    scripts/bartin/fotograflar.json — her görselin lisansı, yazarı ve kaynak sayfası içinde.
    CC BY / BY-SA görseller atıf ister: scripts/bartin/GORSEL_KAYNAKLARI.md.

BİLEREK YAPILMAYANLAR (kullanıcı kararı, 2026-12-03):
  - Yorum, yıldız, fiyat/performans puanı EKLENMEZ. Gerçek işletmelere sahte değerlendirme
    yazmak tüketiciyi yanıltır; ilk yorumları gerçek ziyaretçiler yazacak.
  - İşletmelerin kendi fotoğrafları kullanılmaz (telif). Görseller yalnız yemek türünü temsil eder.
  - Menü ve fiyatlar örnektir; açıklamada belirtilir. İşletme sahibi sahiplenince düzeltir.

Hesaplar: her işletmeye bir işletme hesabı (bartin.<ad>@example.com). Ortak şifre git DIŞI
yerel-test-hesaplari.txt dosyasındadır; yoksa üretilip oraya eklenir.

Hız sınırı: kayıt 10/saat/IP, giriş 30/15dk/IP. Kullanıcı onayıyla (2026-12-03) bu betik
YEREL Redis'teki rl:auth_* sayaçlarını her 8 hesapta bir siler; sınırın kendisi değişmez.

Çalıştırma:  python scripts/bartin_veri.py            (tekrar çalıştırmak güvenli — var olanı atlar)
"""
import json
import pathlib
import re
import secrets
import subprocess
import sys
import time
import unicodedata

import requests

KOK = pathlib.Path(__file__).resolve().parent.parent
VERI = KOK / "scripts" / "bartin"
HESAP_DOSYASI = KOK / "yerel-test-hesaplari.txt"
GATEWAY = "http://127.0.0.1:8080"
IL_KODU = "74"
BASLIK = "Bartın işletme hesapları (bartin_veri.py)"

NOT = ("Bu profil herkese açık harita verilerinden (OpenStreetMap) oluşturuldu. "
       "Menü ve fiyatlar örnektir, güncel olmayabilir. İşletmenin sahibiyseniz bizimle iletişime geçin.")

# Menü şablonları: (ad, açıklama, yaklaşık fiyat TL, foto anahtarı, YOLO kategori id'leri)
SABLON = {
    "doner": [("Et Döner Dürüm", "Lavaşta et döner, domates, soğan", 260, "durum", []),
              ("Porsiyon Et Döner", "Pilav ve közlenmiş biber ile", 380, "doner", []),
              ("İskender", "Tereyağı, domates sosu ve yoğurtla", 480, "iskender", [6]),
              ("Tavuk Dürüm", "Lavaşta tavuk döner", 200, "tavukdurum", []),
              ("Patates Kızartması", "Porsiyon", 110, "patates", [1])],
    "ocakbasi": [("Adana Kebap", "Közlenmiş domates ve biberle", 450, "adana", []),
                 ("Izgara Köfte", "Pilav ve salata ile", 400, "kofte", [9]),
                 ("Kuzu Şiş", "Mangalda kuzu şiş", 540, "mangal", []),
                 ("Lahmacun", "İnce hamur, maydanoz ve limonla", 130, "lahmacun", [13]),
                 ("Künefe", "Sıcak servis", 220, "kunefe", [11])],
    "pide": [("Kıymalı Pide", "Taş fırında", 300, "pidekiymali", [17]),
             ("Kaşarlı Pide", "Bol kaşarlı", 280, "pide", [17]),
             ("Pastırmalı Yumurtalı Pide", "Taş fırında", 360, "sucuklupide", [17]),
             ("Lahmacun", "İnce hamur", 130, "lahmacun", [13]),
             ("Mercimek Çorbası", "Limon ve ekmekle", 110, "corba", [])],
    "kofteci": [("Izgara Köfte", "Pilav, közlenmiş biber ve domatesle", 380, "kofte", [9]),
                ("Köfte Tabağı", "Patates ve bulgur pilavıyla", 360, "kofte2", [9, 1, 2]),
                ("Mercimek Çorbası", "Limon ve ekmekle", 110, "corba", []),
                ("Pirinç Pilavı", "Tereyağlı", 90, "pilav", [18]),
                ("Kazandibi", "Tarçınla", 140, "kazandibi", [])],
    "mangal": [("Kuzu Şiş", "Mangalda", 560, "mangal", []),
               ("Izgara Köfte", "Közlenmiş biber ve domatesle", 400, "kofte", [9]),
               ("Adana Kebap", "Lavaş ve salata ile", 450, "adana", []),
               ("Pirinç Pilavı", "Tereyağlı", 90, "pilav", [18])],
    "lokanta": [("Kuru Fasulye", "Günün tenceresi", 200, "fasulye", [12]),
                ("Pirinç Pilavı", "Tereyağlı", 90, "pilav", [18]),
                ("Mercimek Çorbası", "Limon ve ekmekle", 100, "corba", []),
                ("Karnıyarık", "Kıymalı, fırında", 260, "karniyarik", [7]),
                ("Sütlaç", "Fırın sütlaç", 130, "sutlac", [])],
    "pilavci": [("Tavuklu Nohutlu Pilav", "Tereyağlı pilav, didiklenmiş tavuk", 180, "pilav", [18]),
                ("Kuru Fasulye", "Pilav yanına", 190, "fasulye", [12]),
                ("Mercimek Çorbası", "Limon ve ekmekle", 100, "corba", []),
                ("Sütlaç", "Fırın sütlaç", 120, "sutlac", [])],
    "tavuk": [("Tavuk Döner Porsiyon", "Pilav ve turşu ile", 300, "tavuk", []),
              ("Tavuk Dürüm", "Lavaşta tavuk döner", 200, "tavukdurum", []),
              ("Patates Kızartması", "Porsiyon", 110, "patates", [1])],
    "burger": [("Klasik Burger", "Dana köfte, marul, domates, turşu", 330, "hamburger", [5]),
               ("Cheeseburger", "Dana köfte ve cheddar", 360, "hamburger", [5]),
               ("Patates Kızartması", "Orta boy", 110, "patates", [1])],
    "pizza": [("Karışık Pizza", "Sucuk, sosis, mantar, biber, mozzarella", 420, "pizza", [19]),
              ("Margarita Pizza", "Domates sosu ve mozzarella", 340, "pizza", [19]),
              ("Patates Kızartması", "Porsiyon", 110, "patates", [1])],
    "cigkofte": [("Çiğ Köfte Dürüm", "Marul, nar ekşisi, limon", 130, "cigkofte", []),
                 ("Çiğ Köfte Porsiyon", "Lavaş, marul ve limonla", 190, "cigkofte", [])],
    "kahveci": [("Latte", "Espresso ve sıcak süt", 170, "latte", []),
                ("Türk Kahvesi", "Lokum ile", 110, "turkkahvesi", []),
                ("Cheesecake", "Dilim", 230, "cheesecake", []),
                ("Kaşarlı Tost", "Patates cipsi ile", 180, "tost", [])],
    "kafe": [("Çay", "İnce belli bardakta", 30, "cay", []),
             ("Türk Kahvesi", "Lokum ile", 100, "turkkahvesi", []),
             ("Kaşarlı Tost", "Domates ve turşuyla", 170, "tost", []),
             ("Meyveli Waffle", "Mevsim meyveleri ve çikolata", 260, "waffle", []),
             ("Cheesecake", "Dilim", 220, "cheesecake", [])],
    "kafe_dondurma": [("Dondurma", "Külah, iki top", 140, "dondurma", []),
                      ("Latte", "Espresso ve sıcak süt", 160, "latte", []),
                      ("Meyveli Waffle", "Mevsim meyveleri ve çikolata", 260, "waffle", []),
                      ("Türk Kahvesi", "Lokum ile", 100, "turkkahvesi", [])],
    "caybahcesi": [("Çay", "Demlik çay, bardak", 25, "cay", []),
                   ("Peynirli Gözleme", "Sacda", 170, "gozleme", [4]),
                   ("Kaşarlı Tost", "Domates ve turşuyla", 150, "tost", []),
                   ("Türk Kahvesi", "Lokum ile", 90, "turkkahvesi", [])],
    "sosyal_tesis": [("Serpme Kahvaltı", "Kişi başı", 500, "kahvalti", []),
                     ("Menemen", "Sahanda", 170, "menemen", [15]),
                     ("Peynirli Gözleme", "Sacda", 160, "gozleme", [4]),
                     ("Kaşarlı Tost", "Domates ve turşuyla", 140, "tost", []),
                     ("Çay", "Bardak", 20, "cay", [])],
    "pastane": [("Profiterol", "Çikolata soslu", 170, "profiterol", []),
                ("Trileçe", "Karamelli", 160, "trilece", []),
                ("Fıstıklı Baklava", "Porsiyon", 300, "baklava", []),
                ("Peynirli Poğaça", "Adet", 30, "pogaca", []),
                ("Yaş Pasta", "Dilim", 150, "pasta", [])],
    "firin": [("Simit", "Susamlı, adet", 20, "simit", []),
              ("Peynirli Poğaça", "Adet", 30, "pogaca", []),
              ("Ekmek", "Taş fırın, adet", 15, "ekmek", [])],
    "muhallebici": [("Sütlaç", "Fırın sütlaç", 130, "sutlac", []),
                    ("Kazandibi", "Tarçınla", 140, "kazandibi", []),
                    ("Profiterol", "Çikolata soslu", 170, "profiterol", []),
                    ("Trileçe", "Karamelli", 160, "trilece", [])],
    "helvaci": [("Helva", "Porsiyon", 170, "helva", []),
                ("Dondurma", "Külah, iki top", 140, "dondurma", []),
                ("Fıstıklı Baklava", "Porsiyon", 300, "baklava", [])],
    "waffle": [("Meyveli Waffle", "Mevsim meyveleri ve çikolata", 280, "waffle", []),
               ("Kumpir", "Kaşar, mısır, zeytin, sosis", 270, "kumpir", [10]),
               ("Latte", "Espresso ve sıcak süt", 160, "latte", [])],
    "restoran": [("Izgara Köfte", "Pilav ve közlenmiş sebzeyle", 420, "kofte", [9]),
                 ("Kuzu Şiş", "Mangalda", 580, "mangal", []),
                 ("Mantı", "Yoğurt ve tereyağlı sosla", 300, "manti", [14]),
                 ("Hamsi Tava", "Mevsiminde, roka ve soğanla", 340, "hamsi", [3]),
                 ("Izgara Balık", "Günün balığı", 520, "balik", [3]),
                 ("Künefe", "Sıcak servis", 230, "kunefe", [11])],
}

# OSM adı → (görünen ad, şablon, fiyat seviyesi 1-4). Aynı adlı şubeler mahalleyle ayrılır.
TUR = {
    "Bizim Kasap Köfteci": ("kofteci", 2), "Recebin Yeri Et Mangal": ("mangal", 2),
    "FIRINIM PASTANE": ("pastane", 1), "BALKAYA PASTANESİ": ("pastane", 1), "SweetArts": ("waffle", 2),
    "Burger King": ("burger", 2), "Asma Fırını": ("firin", 1), "Çadir Aile Çay Bahcesi": ("caybahcesi", 1),
    "Maya": ("kafe", 2), "Richie Rich": ("kafe", 2), "Henry Jones Coffee": ("kahveci", 2),
    "Osmanli Kahvecisi": ("kafe", 1), "Umut Cafe": ("kafe", 1), "Villapark": ("restoran", 3),
    "Domino's": ("pizza", 2), "Helvacı Ali": ("helvaci", 2), "Partheneus Restorant": ("restoran", 3),
    "Kozmos Pizza": ("pizza", 1), "Urfa Ocakbaşı": ("ocakbasi", 2), "Komagene": ("cigkofte", 1),
    "Koza Pide": ("pide", 2), "Popeyes": ("tavuk", 2), "Sıla Kebap & Gece Dönercisi": ("doner", 1),
    "Alaçatı Muallebicisi": ("muhallebici", 1), "Pasaport Pizza": ("pizza", 2),
    "Bartın Kent Lokantası": ("lokanta", 1), "Adıyaman Ocakbaşı": ("ocakbasi", 2), "Cızzgara": ("doner", 1),
    "Nira Cafe": ("kafe", 1), "Bugiller Pilavcısı": ("pilavci", 1), "Gece Dönercisi": ("doner", 1),
    "Mackbear": ("kahveci", 2), "Arabica": ("kahveci", 2), "MS Döner": ("doner", 1),
    "Bartın Kent Kafe": ("kafe_dondurma", 1), "ASG Döner": ("doner", 1), "Tavuk Dünyası": ("tavuk", 2),
    "Bartın Belediyesi Sosyal Tesisleri": ("sosyal_tesis", 1), "Goldbeans": ("kahveci", 2),
    "Maydanoz Döner": ("doner", 1), "Öncü Döner": ("doner", 1), "Çatı Kafe": ("kafe", 1),
}
# OSM'de büyük harfle / yazım hatasıyla girilmiş adların okunur hali.
GORUNEN = {"FIRINIM PASTANE": "Fırınım Pastane", "BALKAYA PASTANESİ": "Balkaya Pastanesi",
           "Çadir Aile Çay Bahcesi": "Çadır Aile Çay Bahçesi", "Osmanli Kahvecisi": "Osmanlı Kahvecisi",
           "Alaçatı Muallebicisi": "Alaçatı Muhallebicisi"}
ACIKLAMA = {"doner": "döner ve dürüm", "ocakbasi": "ocakbaşı ve kebap", "pide": "pide ve lahmacun",
            "kofteci": "köfte", "mangal": "et ve mangal", "lokanta": "ev yemekleri", "pilavci": "pilav ve kuru fasulye",
            "tavuk": "tavuk", "burger": "burger", "pizza": "pizza", "cigkofte": "çiğ köfte",
            "kahveci": "kahve ve tatlı", "kafe": "kafe", "kafe_dondurma": "kahve ve dondurma",
            "caybahcesi": "çay bahçesi", "sosyal_tesis": "kahvaltı ve çay", "pastane": "pastane",
            "firin": "fırın", "muhallebici": "sütlü tatlılar", "helvaci": "helva ve tatlı",
            "waffle": "waffle ve kumpir", "restoran": "restoran"}


def _slug(s: str) -> str:
    s = s.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU"))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", ".", s).strip(".")


def _mahalle(m: str) -> str:
    m = (m or "").strip()
    return m if not m or m.endswith(("Mahalle", "Mahallesi")) else f"{m} Mah."


def sifre() -> str:
    metin = HESAP_DOSYASI.read_text(encoding="utf-8") if HESAP_DOSYASI.exists() else ""
    m = re.search(re.escape(BASLIK) + r".*?şifre: *(\S+)", metin, re.S)
    if m:
        return m.group(1)
    yeni = "Bt" + secrets.token_hex(6) + "!"
    with HESAP_DOSYASI.open("a", encoding="utf-8") as f:
        f.write(f"\n{BASLIK} — hepsi bartin.*@example.com, ortak şifre\n  şifre: {yeni}\n")
    return yeni


def sayaclari_sifirla() -> None:
    """Yalnız YEREL Redis'teki auth hız sınırı sayaçları (kullanıcı onayı 2026-12-03)."""
    subprocess.run(["docker", "exec", "lezzet-redis-cache", "sh", "-c",
                    "redis-cli --scan --pattern 'rl:auth_*' | xargs -r redis-cli del"],
                   check=False, capture_output=True)


def istek(yontem, yol, jeton=None, govde=None):
    b = {"Authorization": f"Bearer {jeton}"} if jeton else {}
    if yol.startswith("/auth/"):
        time.sleep(1.2)        # gateway: auth bölgesi 1 istek/sn (nginx limit_req) — sınıra uyulur
    for _ in range(3):
        try:
            return requests.request(yontem, GATEWAY + yol, json=govde, headers=b, timeout=90)
        except requests.RequestException:
            time.sleep(3)
    raise RuntimeError(f"istek basarisiz: {yontem} {yol}")


def isletme_listesi() -> list[dict]:
    ham = json.loads((VERI / "isletmeler_osm.json").read_text(encoding="utf-8"))
    sayi = {}
    for k in ham:
        sayi[k["ad"]] = sayi.get(k["ad"], 0) + 1
    liste = []
    for k in ham:
        if k["ad"] not in TUR:
            continue
        sablon, seviye = TUR[k["ad"]]
        ad = GORUNEN.get(k["ad"], k["ad"])
        if sayi[k["ad"]] > 1:                       # şube: mahalle adıyla ayır
            ad = f"{ad} - {re.sub(r' Mahalle(si)?$', '', k['mahalle'])}"
        adres = ", ".join(x for x in [_mahalle(k["mahalle"]),
                                      (k["sokak"] + (f" No:{k['no']}" if k.get("no") else "")) if k["sokak"] else "",
                                      "Bartın Merkez"] if x)
        liste.append({**k, "gorunen": ad, "sablon": sablon, "seviye": seviye, "adres": adres,
                      "eposta": f"bartin.{_slug(ad)}@example.com"})
    return liste


def main() -> int:
    foto = json.loads((VERI / "fotograflar.json").read_text(encoding="utf-8"))
    parola = sifre()
    liste = isletme_listesi()
    print(f"{len(liste)} isletme")

    # 1) hesaplar
    for i, k in enumerate(liste):
        if i % 8 == 0:
            sayaclari_sifirla()
        y = istek("POST", "/auth/register", govde={"email": k["eposta"], "password": parola, "role": "business"})
        if y.status_code not in (201, 409):
            raise RuntimeError(f"kayit {k['eposta']}: {y.status_code} {y.text[:150]}")
    epostalar = ",".join(f"'{k['eposta']}'" for k in liste)
    subprocess.run(["docker", "exec", "lezzet-postgres", "psql", "-U", "lezzet", "-d", "auth_db", "-tAc",
                    f"update credentials set email_verified=true where email in ({epostalar})"], check=True)

    # 2) profil + menü
    for i, k in enumerate(liste):
        if i % 8 == 0:
            sayaclari_sifirla()
        y = istek("POST", "/auth/login", govde={"email": k["eposta"], "password": parola})
        if y.status_code != 200:
            raise RuntimeError(f"giris {k['eposta']}: {y.status_code} {y.text[:150]}")
        jeton = y.json()["access_token"]
        menu = SABLON[k["sablon"]]
        govde = {"business_name": k["gorunen"],
                 "description": f"{ACIKLAMA[k['sablon']].capitalize()} · {k['mahalle'] or 'Merkez'}, Bartın. {NOT}",
                 "city": IL_KODU, "district": "Merkez", "address": k["adres"],
                 "latitude": k["lat"], "longitude": k["lon"],
                 "profile_photo": foto[menu[0][3]]["url"], "price_level": k["seviye"]}
        y = istek("POST", "/business-api/businesses", jeton, govde)
        if y.status_code == 201:
            bid = y.json()["business_id"]
        elif y.status_code == 409:
            bid = istek("GET", "/business-api/businesses/me", jeton).json()["business_id"]
        else:
            raise RuntimeError(f"isletme {k['gorunen']}: {y.status_code} {y.text[:200]}")
        var = {m["food_name"] for m in istek("GET", f"/menu-api/menu?business_id={bid}", jeton).json()}
        eklenen = 0
        for ad, aciklama, fiyat, fk, kategoriler in menu:
            if ad in var:
                continue
            ym = istek("POST", "/menu-api/menu", jeton, {"food_name": ad, "food_description": aciklama,
                                                          "food_price": float(fiyat), "food_photo_url": foto[fk]["url"],
                                                          "category_ids": kategoriler})
            if ym.status_code == 201:
                eklenen += 1
            else:
                print(f"    menu EKLENEMEDI {k['gorunen']} / {ad}: {ym.status_code} {ym.text[:120]}")
        print(f"  {k['gorunen']:40} +{eklenen} yemek")
    sayaclari_sifirla()
    return 0


if __name__ == "__main__":
    sys.exit(main())
