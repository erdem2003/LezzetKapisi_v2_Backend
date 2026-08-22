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

TOOLS_LIST = [*FOOD_TOOLS, *BUSINESS_TOOLS, *GEO_TOOLS, *KISISEL_TOOLS]
TOOLS_BY_NAME = {t.name: t for t in TOOLS_LIST}

__all__ = ["TOOLS_LIST", "TOOLS_BY_NAME"]
