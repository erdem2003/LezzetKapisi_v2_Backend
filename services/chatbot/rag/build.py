"""
Vektör veritabanını kurar (Chroma) — belgeleri embedding'e çevirip diske yazar.

    python -m services.chatbot.rag.build          # kur / güncelle
    python -m services.chatbot.rag.build --sil    # önce sıfırla, sonra kur

NE ZAMAN ÇALIŞTIRILIR: documents.py değiştiğinde. Sık değişen bir şey değil;
belgeler statik proje/kullanım bilgisidir, işletme-yemek verisi DEĞİLDİR
(onlar tool'larla canlı okunur).

MALİYET: 15 kısa belge için embedding maliyeti ihmal edilebilir düzeydedir
(text-embedding-3-small, birkaç bin token). Her çalıştırmada yeniden üretilir.

MESAFE ÖLÇÜSÜ — 'cosine' AÇIKÇA VERİLİR:
Chroma varsayılanı L2'dir. LangChain, alaka skorunu (0-1) mesafeden türetir ve
L2 ile bu skor beklenen aralığın dışına çıkabilir; graph.py'deki 0.55 eşiği
anlamsızlaşır. Koleksiyon cosine ile kurulur — build ve okuma AYNI ayarı
kullanmalı, yoksa Chroma hata verir.
"""

import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from langchain_chroma import Chroma            # noqa: E402
from langchain_core.documents import Document  # noqa: E402
from langchain_openai import OpenAIEmbeddings  # noqa: E402

from services.chatbot.config import settings   # noqa: E402
from services.chatbot.rag.documents import BELGELER  # noqa: E402

COLLECTION_METADATA = {"hnsw:space": "cosine"}


def _belgeler() -> list[Document]:
    return [
        Document(
            page_content=b["metin"],
            metadata={**b["metadata"], "id": b["id"]},
        )
        for b in BELGELER
    ]


def kur(sifirla: bool = False) -> None:
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY tanımlı değil; embedding üretilemez.")

    hedef = Path(settings.chroma_dir)
    if sifirla and hedef.exists():
        shutil.rmtree(hedef)
        print(f"eski depo silindi: {hedef}")

    store = Chroma(
        collection_name=settings.chroma_collection,
        embedding_function=OpenAIEmbeddings(
            model=settings.embedding_model, api_key=settings.openai_api_key
        ),
        persist_directory=str(hedef),
        collection_metadata=COLLECTION_METADATA,
    )

    belgeler = _belgeler()
    # id verilir → aynı belge iki kez eklenmez, değişmişse ÜZERİNE yazılır.
    store.add_documents(belgeler, ids=[b["id"] for b in BELGELER])

    print(f"{len(belgeler)} belge yazildi -> {hedef}")
    print(f"koleksiyon: {settings.chroma_collection} (cosine)")


if __name__ == "__main__":
    kur(sifirla="--sil" in sys.argv)
