"""
Tool kayıt defteri — graph bu iki değişkeni kullanır.

  TOOLS_LIST    → modele bind_tools ile verilir (model hangi tool'lar var bilir)
  TOOLS_BY_NAME → model bir tool çağırdığında adından bulunur

Yeni tool eklemek: ilgili dosyaya @tool yaz, o dosyanın listesine ekle. Burası
otomatik toplar.
"""

from services.chatbot.tools.business_tools import BUSINESS_TOOLS
from services.chatbot.tools.food_tools import FOOD_TOOLS
from services.chatbot.tools.geo_tools import GEO_TOOLS
from services.chatbot.tools.kisisel_tools import KISISEL_TOOLS   # #14
from services.chatbot.tools.eylem_tools import EYLEM_TOOLS       # #88 Chef v2 eylemleri
from services.chatbot.tools.plan_tools import PLAN_TOOLS         # Chef v2 akşam planı
from services.chatbot.tools.isletme_tools import ISLETME_TOOLS   # İşletme Chef'i (yalnız business rolü)

TOOLS_LIST = [*FOOD_TOOLS, *BUSINESS_TOOLS, *GEO_TOOLS, *KISISEL_TOOLS, *EYLEM_TOOLS, *PLAN_TOOLS, *ISLETME_TOOLS]
ISLETME_ARACLARI = frozenset(t.name for t in ISLETME_TOOLS)
TOOLS_BY_NAME = {t.name: t for t in TOOLS_LIST}

__all__ = ["TOOLS_LIST", "TOOLS_BY_NAME", "ISLETME_ARACLARI"]
