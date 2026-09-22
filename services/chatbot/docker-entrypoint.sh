#!/bin/sh
# Chatbot konteyner giris noktasi.
#
# NEDEN VAR: Chroma vektor deposu URETILEN veridir, imaja gomulmez
# (.dockerignore'da `chroma`). Compose'da host klasoru mount ediliyor; disk
# mount'i olmayan ucretsiz bulut planinda ise her acilista uretilmesi gerekir.
# 15 kisa belge, birkac bin token → maliyet ihmal edilebilir.
#
# OPENAI_API_KEY yoksa ya da indeksleme basarisiz olursa servis YINE de kalkar:
# RAG bos doner, sohbet calismaya devam eder (graph.py None depoyu tolere eder).

set -e

HEDEF="${CHROMA_DIR:-/app/chroma}"

if [ ! -f "$HEDEF/chroma.sqlite3" ]; then
    echo "chroma deposu yok, kuruluyor: $HEDEF"
    CHROMA_DIR="$HEDEF" python -m services.chatbot.rag.build ||         echo "chroma kurulamadi; RAG bos calisacak"
else
    echo "chroma deposu mevcut: $HEDEF"
fi

exec uvicorn services.chatbot.main:app --host 0.0.0.0 --port "${PORT:-8000}"
