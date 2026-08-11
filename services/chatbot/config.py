"""
Chatbot servisinin ayarları.

Ortak ayarlar (JWT, Redis, internal token) shared/config.py'da.

BURADAKİ ÖZEL DURUM — İKİ VERİTABANI:
Chatbot, diğer servislerden farklı olarak KENDİ veritabanına sahip değildir;
menu_db ve business_db'yi SALT OKUNUR okur. Bağlantılar `chatbot_ro`
kullanıcısıyla kurulur — o kullanıcının INSERT/UPDATE/DELETE yetkisi Postgres
seviyesinde YOKTUR (bkz. deploy/docker/postgres/chatbot_ro.sql).

Yani "chatbot yazmıyor" bir söz değil, veritabanının zorladığı bir kural.
"""

import os

from shared.config import BaseConfig


class ChatbotConfig(BaseConfig):
    # --- Salt okunur veri kaynakları ---
    menu_db_url = os.getenv("CHATBOT_MENU_DB_URL")
    business_db_url = os.getenv("CHATBOT_BUSINESS_DB_URL")

    # --- OpenAI ---
    openai_api_key = os.getenv("OPENAI_API_KEY")
    chat_model = os.getenv("CHATBOT_MODEL", "gpt-4o-mini")
    embedding_model = os.getenv("CHATBOT_EMBEDDING_MODEL", "text-embedding-3-small")
    transcribe_model = os.getenv("CHATBOT_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")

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


settings = ChatbotConfig()
