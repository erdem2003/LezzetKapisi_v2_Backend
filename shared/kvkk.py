"""
KVKK / hesap silme (#18) ile ilgili ortak sabitler.

ANONIM_KULLANICI: silinen bir hesabın yorumlarının devredildiği "silinmiş kullanıcı" kimliği.

NEDEN YORUMLAR SİLİNMİYOR (karar — faz1.md #18):
  Bir kullanıcı hesabını silince yorumlarını da silmek, o yorumların katkıda bulunduğu
  işletme ortalamalarını ve etiket sayaçlarını GERİYE DÖNÜK bozar: dün 4.6 olan puan
  bugün 4.1 olur ve kimse sebebini bilemez. KVKK **kişisel veriyi** hedefler, yorum
  METNİNİ değil. Bu yüzden kişisel bağ koparılır (sender_id → bu sabit), içerik kalır.

  Mobil bu id'yi görünce yazar adını "Silinmiş kullanıcı" olarak gösterir; User
  servisinde böyle bir profil YOKTUR (404) — zaten olmamalı.

Sabit ve TEK: tüm servisler aynı değeri kullanır, yoksa "silinmiş kullanıcı" her
serviste başka bir kimlik olurdu.
"""

from uuid import UUID

ANONIM_KULLANICI = UUID("00000000-0000-0000-0000-000000000000")
