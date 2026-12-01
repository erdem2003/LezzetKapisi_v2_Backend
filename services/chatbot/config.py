"""
Chatbot servisinin ayarları.

Ortak ayarlar (JWT, Redis, internal token) shared/config.py'da.

BURADAKİ ÖZEL DURUM — KENDİ VERİTABANI YOK:
Chatbot, diğer servislerden farklı olarak kendi veritabanına sahip değildir;
menu_db ve business_db'ye DOĞRUDAN de bağlanmaz. F3'te (mimari denetim) doğrudan
SQL erişimi kaldırıldı, F4'te de eski `chatbot_ro` salt-okunur Postgres rolü
veritabanından silindi (bkz. hafiza/backend.md). Veri artık YALNIZCA business/menu
servislerinin internal HTTP uçlarından okunuyor.

Yani "chatbot yazmıyor" bir söz değil, HTTP ucunun yalnızca okuma sunmasının
zorladığı bir kural.
"""

import os

from shared.config import BaseConfig


class ChatbotConfig(BaseConfig):
    # --- F3: mimari denetim — chatbot_ro'nun DOĞRUDAN DB bağlantısı yerine
    # business/menu servislerinin internal uçları (diğer servislerdeki
    # *_SERVICE_URL deseninin aynısı; varsayılan yerel geliştirme portu). ---
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    # Chef v2 kalıcı hafıza (Defter + sohbet geçmişi) user servisinde (chef-v2.md §23).
    user_service_url = os.getenv("USER_SERVICE_URL", "http://localhost:8006")

    # --- OpenAI ---
    openai_api_key = os.getenv("OPENAI_API_KEY")
    chat_model = os.getenv("CHATBOT_MODEL", "gpt-4o-mini")

    # --- Ücretsiz sohbet sağlayıcıları (2026-12-01; services/chatbot/saglayici.py) ---
    # Sıra: Gemini → Groq → GPT. Anahtarı boş olan sıraya girmez. Model adları sağlayıcıların
    # ücretsiz kataloğu sık değiştiği için ortamdan ayarlanır.
    gemini_api_key = os.getenv("GEMINI_API_KEY") or None
    groq_api_key = os.getenv("GROQ_API_KEY") or None
    gemini_model = os.getenv("CHATBOT_GEMINI_MODEL", "gemini-flash-lite-latest")
    groq_model = os.getenv("CHATBOT_GROQ_MODEL", "openai/gpt-oss-120b")
    embedding_model = os.getenv("CHATBOT_EMBEDDING_MODEL", "text-embedding-3-small")
    transcribe_model = os.getenv("CHATBOT_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")
    tts_model = os.getenv("CHATBOT_TTS_MODEL", "gpt-4o-mini-tts")   # #62 — Whisper'ın (STT) tersi
    tts_voice = os.getenv("CHATBOT_TTS_VOICE", "alloy")

    # --- RAG (Chroma) ---
    chroma_dir = os.getenv("CHROMA_DIR", "./services/chatbot/chroma")
    chroma_collection = os.getenv("CHROMA_COLLECTION", "lezzet_kapisi")
    # similarity_search_with_relevance_scores: 0 = alakasız, 1 = çok alakalı.
    # Bu eşiğin ÜSTÜNDEKİ parçalar bağlam olarak kullanılır (v1'den taşındı).
    rag_threshold = float(os.getenv("RAG_THRESHOLD", "0.55"))

    # Tool'ların döndüreceği varsayılan kayıt sayısı. LLM'e giden bağlamı küçük
    # tutmak hem maliyeti hem de "çok veri → kötü cevap" riskini düşürür.
    default_limit = int(os.getenv("CHATBOT_DEFAULT_LIMIT", "5"))
    max_limit = int(os.getenv("CHATBOT_MAX_LIMIT", "20"))

    # Chef v2 ölçümü (hafiza/chef-v2.md §15): açıkken akış sonunda düğüm süreleri ve
    # token sayıları "olcum" SSE olayıyla gönderilir. Canlıda KAPALI; yalnız
    # scripts/chef_olcum.py koşarken açılır. Davranışı değiştirmez.
    olcum = os.getenv("CHATBOT_OLCUM", "0") == "1"
    # Araç sonucu önbelleği (repository/onbellek.py). Testlerde kapalı: her test kendi
    # verisini kurar, önceki testin önbelleklenmiş sonucunu görmemeli.
    arac_onbellek = os.getenv("CHATBOT_ARAC_ONBELLEK", "1") == "1"


settings = ChatbotConfig()
