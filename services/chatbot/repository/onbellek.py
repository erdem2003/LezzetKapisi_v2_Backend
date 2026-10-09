"""
Chef araç sonucu önbelleği (hafiza/chef-v2.md §15 — hız, madde d).

Araçlar business/menu servislerinin iç uçlarını HTTP ile çağırıyor (~0,35 sn/tur). Aynı
soru kısa süre içinde tekrar sorulduğunda (aynı kullanıcı ya da başka kullanıcı) bu
çağrıyı Cache Redis'ten karşılarız.

SÜRELER (karar):
  * genel listeler (en yüksek puanlı, kategori, ilçe, arama)  → 10 dk
  * yakınımdaki                                                → 2 dk (konum ~110 m'ye yuvarlanır)
  * karşılaştırma / id ile işletme-yemek                       → 5 dk
  * kişisel (profil, denediklerim)                             → 60 sn
    Karar "10 dk + kullanıcı puan verince sil" idi; chatbot puan olayını dinlemediği için
    silme yapılamıyor. Bayat kişisel veri göstermemek için süre kısa tutuldu.
  * öneri (/recommendations)                                   → ÖNBELLEĞE GİRMEZ
    "Bana göre değil" denen yemek bir sonraki soruda gelmemeli (§18); geri bildirim menu
    servisine yazıldığı için chatbot'un silebileceği bir anahtar yok.

Önbellek best-effort: Redis yoksa ya da hata verirse doğrudan iç uca gidilir
(shared/cache.get_json hata yutar, miss gibi davranır).
"""

import hashlib
import json

from shared import cache
from services.chatbot.config import settings

_ONEK = "chef:arac:"


# Eylem kartları anlık durumdur: az önce dolan saat, az önce iptal edilen rezervasyon, yeni
# çekilen çekiliş. Bayat göstermek kullanıcıya boşuna 409 ya da yanlış "kazandın" yaşatırdı.
_TAZE = ("/rezervasyon", "/cekilis-ozeti", "/firsatlar/")


def sure(yol: str, params: dict) -> int:
    if "/users/" in yol:
        return 60
    if yol.endswith("/nearby") or "lat" in params:
        return 120
    if params.get("ids") or params.get("names"):
        return 300
    return 600


def anahtar(yol: str, params: dict) -> str:
    """Yol + sıralı parametrelerden kararlı anahtar. Kullanıcı kimliği yalnız
    kişisel uçların YOLUNDA geçer (/users/{id}/...), dolayısıyla anahtar da kişiye özel olur."""
    govde = json.dumps([yol, sorted(params.items())], ensure_ascii=False, default=str)
    return _ONEK + hashlib.sha1(govde.encode("utf-8")).hexdigest()


def rastgele_mi(params: dict) -> bool:
    """"Rastgele öner" araçları her çağrıda farklı sonuç vermeli; önbelleğe girmez."""
    return any(v in ("random", "rastgele") for v in params.values())


async def onbellekli(yol: str, params: dict, cagir):
    """`cagir()` iç uca gider; sonuç süresine göre önbelleğe yazılır."""
    if (not settings.arac_onbellek or rastgele_mi(params) or yol.endswith("/recommendations")
            or any(p in yol for p in _TAZE)):
        return await cagir()
    k = anahtar(yol, params)
    hazir = await cache.get_json(k)
    if hazir is not None:
        return hazir
    sonuc = await cagir()
    await cache.set_json(k, sonuc, sure(yol, params))
    return sonuc
