"""
RAG belge tabanı — chatbot'un "veritabanında olmayan" soruları cevaplayabilmesi için.

NE İÇİN VAR:
  Tool'lar işletme/yemek verisini getirir. Ama "bu proje nedir", "nasıl yorum
  yaparım", "puanlama nasıl çalışıyor" gibi sorular veritabanında değildir.
  Bu belgeler o boşluğu doldurur.

v1'DEN FARK — İÇERİK DÜZELTİLDİ:
  v1'de iki ayrı belge kaynağı vardı (documents.py + build_vector_db.py) ve
  ikincisi GERÇEK DIŞI bilgiler içeriyordu: "tarif paylaşma", "tarif kaydetme",
  Firebase, Jenkins... Bunların hiçbiri bu projede yok. Chatbot o belgelerle
  kullanıcıya olmayan özellikleri anlatabilirdi. Tek ve doğru bir set yazıldı.

PARÇALAMA (chunking) YOK:
  Her belge zaten TEK bir konuyu anlatıyor ve kısa. Otomatik parçalama cümleleri
  ortadan bölüp bağlamı bozardı; her belge kendi başına anlamlı bir birim.
"""

BELGELER: list[dict] = [
    # ---------------------------------------------------------------- proje
    {
        "id": "proje_tanim",
        "metin": (
            "Lezzet Kapısı, kullanıcıların işletmeleri ve yemekleri değerlendirebildiği "
            "bir yemek ve işletme inceleme platformudur. Sipariş uygulaması DEĞİLDİR; "
            "yemek satmaz, sipariş almaz. Amacı keşif ve objektif değerlendirmedir: "
            "kullanıcılar işletmeleri ve menüdeki yemekleri yıldızla puanlar, yorum yazar "
            "ve yemeklere fiyat/performans puanı verir. Platformda iki tip hesap vardır: "
            "kullanıcı hesabı ve işletme hesabı."
        ),
        "metadata": {"kategori": "proje", "konu": "tanım"},
    },
    {
        "id": "proje_ekip",
        "metin": (
            "Lezzet Kapısı, Bartın Üniversitesi Mühendislik, Mimarlık ve Tasarım Fakültesi "
            "Bilgisayar Mühendisliği Bölümü'nde geliştirilen bir bitirme projesidir. "
            "Projeyi geliştiren öğrenciler Erdem Kılıç ve Kadir Deliceli'dir. "
            "Projenin danışmanı Doç. Dr. Evrim Güler'dir."
        ),
        "metadata": {"kategori": "proje", "konu": "ekip ve danışman"},
    },

    # ------------------------------------------------------------ puanlama
    {
        "id": "puanlama_yildiz",
        "metin": (
            "Yıldız puanlaması 0 ile 5 arasındadır ve hem işletmelere hem yemeklere verilebilir. "
            "Bir kullanıcı bir işletmeye veya yemeğe yalnızca BİR kez oy verebilir, ancak "
            "oyunu sonradan değiştirebilir; yeni oy eskisinin yerine geçer. "
            "Gösterilen puan, o güne kadar verilen tüm oyların ortalamasıdır."
        ),
        "metadata": {"kategori": "puanlama", "konu": "yıldız"},
    },
    {
        "id": "puanlama_fiyat_performans",
        "metin": (
            "Fiyat/performans puanı 0 ile 10 arasındadır ve YALNIZCA yemeklere verilir, "
            "işletmelere verilmez. Yıldız puanından farklıdır: yıldız 'ne kadar lezzetli' "
            "sorusunu, fiyat/performans ise 'ödediğim paraya değdi mi' sorusunu ölçer. "
            "Ucuz bir yemeğin fiyat/performansı yüksek ama yıldızı düşük olabilir; "
            "pahalı bir yemeğin tam tersi olabilir. Her kullanıcı bir yemeğe tek "
            "fiyat/performans puanı verir, sonradan değiştirebilir."
        ),
        "metadata": {"kategori": "puanlama", "konu": "fiyat performans"},
    },
    {
        "id": "puanlama_hesaplama",
        "metin": (
            "Puan ortalamaları anlık olarak güncellenmez, birkaç saniye içinde hesaplanır. "
            "Bir kullanıcı oy verdiğinde sistem arka planda çalışan bir işleme görevi başlatır "
            "ve o işletmenin veya yemeğin ortalaması yeniden hesaplanır. Bu yüzden oy verdikten "
            "hemen sonra ortalamanın değişmemiş görünmesi normaldir; kısa süre sonra güncellenir."
        ),
        "metadata": {"kategori": "puanlama", "konu": "hesaplama gecikmesi"},
    },

    # -------------------------------------------------------------- kullanıcı
    {
        "id": "kullanici_kayit",
        "metin": (
            "Kayıt olurken e-posta adresi ve şifre girilir. Ardından e-posta adresine "
            "6 haneli bir doğrulama kodu gönderilir ve bu kod uygulamaya girilir. "
            "Kod 10 dakika geçerlidir ve tek kullanımlıktır. Üç kez yanlış girilirse "
            "kod geçersiz olur ve yeni bir kod gönderilir. E-posta doğrulanmadan "
            "giriş yapılamaz. Kod gelmediyse yeniden gönderilmesi istenebilir; "
            "spam klasörü de kontrol edilmelidir."
        ),
        "metadata": {"kategori": "kullanıcı", "konu": "kayıt ve doğrulama"},
    },
    {
        "id": "kullanici_yorum",
        "metin": (
            "Kullanıcılar hem işletmelere hem yemeklere yorum yazabilir. Yazılan yorum "
            "yapay zeka tarafından otomatik olarak sınıflandırılır ve işletmenin "
            "değerlendirme etiketlerine katkı yapar. Kullanıcı kendi yorumunu silebilir; "
            "yorum silindiğinde etiket sayaçlarından da düşülür. Başkasının yorumu silinemez."
        ),
        "metadata": {"kategori": "kullanıcı", "konu": "yorum"},
    },
    {
        "id": "kullanici_kesif",
        "metin": (
            "Kullanıcılar işletmeleri üç şekilde bulabilir: isimle arayarak, il ve ilçe "
            "seçerek, ya da konumlarına göre 'yakınımdakiler' özelliğiyle. Yakındakileri "
            "görebilmek için uygulamaya konum izni verilmiş olmalıdır. Konum izni yoksa "
            "il/ilçe seçerek arama yapılabilir."
        ),
        "metadata": {"kategori": "kullanıcı", "konu": "keşif ve arama"},
    },

    # --------------------------------------------------------------- işletme
    {
        "id": "isletme_menu",
        "metin": (
            "İşletme hesabı açan kullanıcılar kendi menülerini yönetir: yemek ekleyebilir, "
            "düzenleyebilir ve yayından kaldırabilir. Her yemeğin adı, açıklaması, fiyatı, "
            "fotoğrafı ve kategorisi vardır. Yemek fotoğrafı yüklenirken yapay zeka fotoğrafa "
            "bakıp kategoriyi otomatik önerir; işletme bu öneriyi kabul edebilir veya "
            "değiştirebilir. Bir işletme yalnızca kendi menüsünü düzenleyebilir."
        ),
        "metadata": {"kategori": "işletme", "konu": "menü yönetimi"},
    },
    {
        "id": "isletme_profil",
        "metin": (
            "İşletmeler profillerinde işletme adı, açıklama, profil fotoğrafı ve adres "
            "bilgisi tutar. Adres iki katmanlıdır: önce il ve ilçe seçilir, sonra harita "
            "üzerinde tam konum işaretlenir. Harita üzerindeki bu nokta sayesinde işletme, "
            "kullanıcıların 'yakınımdakiler' aramalarında çıkar."
        ),
        "metadata": {"kategori": "işletme", "konu": "profil ve konum"},
    },
    {
        "id": "isletme_istatistik",
        "metin": (
            "İşletmeler kendi istatistik ekranından ortalama puanlarını, aldıkları yorum "
            "sayısını ve yorumlardan çıkarılan değerlendirme etiketlerini görebilir. "
            "Bu etiketler yapay zekanın yorumlardan otomatik çıkardığı konu başlıklarıdır "
            "ve işletmeye hangi konuda geri bildirim aldığını gösterir."
        ),
        "metadata": {"kategori": "işletme", "konu": "istatistikler"},
    },

    # ------------------------------------------------------------ yapay zeka
    {
        "id": "ai_yorum_siniflandirma",
        "metin": (
            "Yazılan her yorum, Türkçe için eğitilmiş bir yapay zeka modeli tarafından "
            "otomatik olarak sınıflandırılır. Model bir yorumun hangi konulardan bahsettiğini "
            "belirler. Konu başlıkları şunlardır: hijyen, kurye, kötü lezzet, porsiyon, "
            "eksik ürün, fiyat problemi, genel olumlu ve belirsiz. Bir yorum aynı anda "
            "birden fazla başlığa girebilir. Bu sayede bir işletmenin hangi konuda çok "
            "yorum aldığı görülebilir."
        ),
        "metadata": {"kategori": "yapay zeka", "konu": "yorum sınıflandırma"},
    },
    {
        "id": "ai_yemek_tanima",
        "metin": (
            "İşletme menüsüne yemek eklerken fotoğraf yüklediğinde, görüntü işleme modeli "
            "fotoğraftaki yemeği tanıyıp kategori önerir. Örneğin pide fotoğrafı yüklenirse "
            "kategoriyi pide olarak önerir. Bu yalnızca bir öneridir; işletme isterse "
            "kategoriyi kendisi seçer."
        ),
        "metadata": {"kategori": "yapay zeka", "konu": "görselden yemek tanıma"},
    },
    {
        "id": "ai_asistan",
        "metin": (
            "Uygulamadaki yapay zeka asistanı, işletme ve yemek sorularını cevaplar. "
            "Asistana yazıyla veya sesle soru sorulabilir. Yapabildikleri: yemek ve işletme "
            "önerme, fiyat aralığına göre yemek bulma, en yüksek puanlıları listeleme, "
            "iki işletmeyi veya iki yemeği karşılaştırma, bir işletmenin hangi konularda "
            "yorum aldığını anlatma ve konuma göre yakındaki işletmeleri bulma. "
            "Asistan sipariş veremez, rezervasyon yapamaz ve kullanıcı adına puan veremez."
        ),
        "metadata": {"kategori": "yapay zeka", "konu": "asistan yetenekleri"},
    },

    # --------------------------------------------------------------- teknik
    {
        "id": "teknik_mimari",
        "metin": (
            "Lezzet Kapısı mikroservis mimarisiyle geliştirilmiştir. Her servis kendi "
            "veritabanına sahiptir ve servisler birbirinin veritabanına doğrudan erişmez. "
            "Backend Python ve FastAPI ile yazılmıştır; veritabanı PostgreSQL, konum "
            "sorguları için PostGIS kullanılır. Önbellek ve iş kuyruğu için Redis, "
            "kimlik doğrulama için JWT kullanılır. Puan hesaplama ve yorum sınıflandırma "
            "gibi işler arka planda çalışan işleyicilerle yapılır. Mobil uygulama Android "
            "için Kotlin ve Jetpack Compose ile geliştirilmiştir."
        ),
        "metadata": {"kategori": "teknik", "konu": "mimari ve teknolojiler"},
    },
]
