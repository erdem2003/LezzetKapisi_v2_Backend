"""
Chatbot — İKİ salt okunur veritabanı bağlantısı (menu_db + business_db).

Diğer servisler tek `Database` örneği kurar; chatbot iki tane kurar çünkü
kendi verisi yoktur, iki servisin verisini OKUR.

Tool'lar buradaki `menu_pool()` / `business_pool()` ile sorgu atar. Yazma
denemesi Postgres tarafından reddedilir (chatbot_ro kullanıcısının yetkisi yok),
yani buradaki bir hata en kötü ihtimalle "permission denied" olur — veri bozulmaz.
"""

from shared.db import Database
from services.chatbot.config import settings

_menu = Database(settings.menu_db_url, settings, name="chatbot/menu")
_business = Database(settings.business_db_url, settings, name="chatbot/business")


async def init_pools() -> None:
    """Uygulama açılışında (lifespan) iki havuzu birden açar."""
    await _menu.init_pool()
    await _business.init_pool()


async def close_pools() -> None:
    await _menu.close_pool()
    await _business.close_pool()


def menu_pool():
    return _menu.get_pool()


def business_pool():
    return _business.get_pool()


async def ping() -> bool:
    """/ready için: İKİ veritabanı da cevap veriyor mu?"""
    return await _menu.ping() and await _business.ping()
