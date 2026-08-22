"""
Rozet hesabı (#10) — TAMAMEN TÜRETİLMİŞ veri.

NEDEN TABLO YOK: rozet, var olan sayaçların bir yorumundan ibaret. Tablo tutulsaydı
(a) her oy/yorumda güncellenmesi gerekirdi (yeni bir tutarsızlık kaynağı),
(b) eşik değiştiğinde geçmiş rozetler yanlış kalırdı,
(c) silinen bir yorumdan sonra rozetin geri alınması ayrı bir iş olurdu.
Sayaçtan hesaplamak bunların üçünü birden ortadan kaldırıyor: kaynak veri ne diyorsa
rozet o, her zaman.

ÖLÇÜTLER KODDA SABİT — env'de değil. Rozet bir ÜRÜN kararıdır, saha ayarı değil:
"10 yorumda Gurme olunur" cümlesi kullanıcıya söylenen bir sözdür; ortama göre
değişmesi o sözü anlamsız kılardı.

DÜRÜSTLÜK NOTU: rozetler tek başına süstür. Gerçek kullanıcı kitlesi olmadan
"işe yaradı" denemez; bunu raporda da böyle yazmak gerekir.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rozet:
    kod: str
    ad: str
    aciklama: str
    kazanildi: bool
    ilerleme: int      # şu anki değer
    hedef: int         # rozet için gereken


def hesapla(istatistik: dict) -> list[Rozet]:
    """Sayaçlardan rozet listesi. KAZANILMAYANLAR DA döner — ilerlemesiyle birlikte.

    Neden kazanılmayanlar da: "3 yorum daha yaz, Gurme ol" bir hedef; yalnızca
    kazanılanları göstermek, rozeti bir ödül olmaktan çıkarıp bir süse çevirirdi.
    """
    yorum = istatistik.get("toplam_yorum", 0)
    oy = istatistik.get("toplam_oy", 0)
    ilce = istatistik.get("farkli_ilce", 0)
    dogrulanmis = istatistik.get("dogrulanmis_oy", 0)
    fotograf = istatistik.get("fotografli_yorum", 0)

    tanimlar = [
        ("gurme", "Gurme", "10 yorum yaz", yorum, 10),
        ("kasif", "Kâşif", "50 puan ver", oy, 50),
        ("gezgin", "Gezgin", "5 farklı ilçede değerlendirme yap", ilce, 5),
        # #46-#49 ile gelen güven katmanının kullanıcı tarafındaki karşılığı:
        # "gerçekten gittiğin yerleri değerlendiriyorsun" demenin bir yolu.
        ("guvenilir", "Güvenilir Tadımcı", "10 doğrulanmış değerlendirme yap",
         dogrulanmis, 10),
        # #7 ile gelen fotoğraf özelliğini teşvik eder.
        ("fotografci", "Fotoğrafçı", "5 yorumuna fotoğraf ekle", fotograf, 5),
    ]
    return [
        Rozet(kod=k, ad=a, aciklama=ac, kazanildi=deger >= hedef,
              ilerleme=min(deger, hedef), hedef=hedef)
        for k, a, ac, deger, hedef in tanimlar
    ]


def seviye(istatistik: dict) -> tuple[int, str]:
    """Toplam katkıdan basit bir seviye. (seviye_no, ad)

    Formül bilinçli olarak BASİT: yorum ve oy eşit ağırlıkta. Ağırlıklı bir formül
    (yorum 3 puan, oy 1 puan) daha "doğru" görünürdü ama kullanıcıya açıklanamazdı —
    "neden 2 seviye atladım?" sorusunun cevabı olmayan bir sistem, oyunlaştırma değil
    kafa karışıklığı üretir.
    """
    toplam = istatistik.get("toplam_yorum", 0) + istatistik.get("toplam_oy", 0)
    esikler = [(0, "Yeni"), (10, "Meraklı"), (50, "Düzenli"), (150, "Uzman"), (400, "Usta")]
    sonuc = (1, "Yeni")
    for i, (esik, ad) in enumerate(esikler, start=1):
        if toplam >= esik:
            sonuc = (i, ad)
    return sonuc
