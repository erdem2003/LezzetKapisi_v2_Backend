#!/usr/bin/env bash
# ngrok dalı — yerel yığını (nginx gateway, 8080) internete açar; telefon bu adrese bağlanır.
#
# Akış (hafiza/ngrok.md):
#   1) docker compose up -d --build          # yerel yığın + nginx gateway
#   2) bash scripts/ngrok_baslat.sh          # tünel + adres
#   3) mobil: ./gradlew assembleDebug -PapiBaseUrl=<adres>/   → telefona kur
#
# Tünel bu betik açık kaldıkça yaşar (Ctrl+C kapatır). Ücretsiz ngrok hesabında adres
# sabittir (hesabın "dev domain"i); değişirse APK'yı yeni adresle yeniden derle.
set -euo pipefail

PORT="${PORT:-8080}"

if ! curl -s -o /dev/null -w "%{http_code}" "http://localhost:${PORT}/geo/cities" | grep -qE "^(200|401)$"; then
  echo "Gateway localhost:${PORT} yanit vermiyor. Once: docker compose up -d --build" >&2
  exit 1
fi

ngrok http "${PORT}" --log=stdout --log-level=warn > /tmp/ngrok.log 2>&1 &
NGROK_PID=$!
trap 'kill ${NGROK_PID} 2>/dev/null || true' EXIT

URL=""
for _ in $(seq 1 20); do
  URL=$(curl -s http://127.0.0.1:4040/api/tunnels | python -c \
    "import sys,json; t=json.load(sys.stdin).get('tunnels',[]); print(next((x['public_url'] for x in t if x['public_url'].startswith('https')), ''))" 2>/dev/null || true)
  [ -n "${URL}" ] && break
  sleep 1
done

if [ -z "${URL}" ]; then
  echo "ngrok adresi alinamadi. Log: /tmp/ngrok.log (authtoken tanimli mi? ngrok config check)" >&2
  exit 1
fi

echo "Tunel acik: ${URL}  ->  localhost:${PORT}"
echo "Kontrol:    curl ${URL}/geo/cities"
echo "Mobil APK:  (LezzetKapisiv2 klasorunde) ./gradlew assembleDebug -PapiBaseUrl=${URL}/"
echo "Kapatmak icin Ctrl+C."
wait "${NGROK_PID}"
