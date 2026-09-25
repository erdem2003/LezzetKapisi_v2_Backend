"""
Faz 8 #70 — message servisi yük testi: N çift kullanıcı, 2N eşzamanlı WebSocket, gateway üzerinden.

HİPOTEZ: `docker compose up -d --scale message=2` ile iki kopyada, 200 eşzamanlı WebSocket
altında mesajın gönderen POST'undan alıcının soketine düşmesine kadar geçen süre (uçtan uca
teslim) p95 < 200 ms, hata 0. Kopyalar arası teslim Redis Pub/Sub'dan geçtiği için yerel
teslimden ölçülebilir ölçüde yavaş OLMAMALI.

NASIL:
  * Kurulum (servislere doğrudan, ağ içinden; gateway'in /auth 1r/s sınırına takılmasın):
    `yuk.ws.<i>@example.com` hesapları → e-posta doğrulaması auth_db'de SQL ile → profil →
    çiftler (2k, 2k+1) arkadaş → DM açık. Tekrar çalıştırılabilir (var olanı atlar).
  * Ölçüm (gerçek yol, gateway 80):
    - 2N soket `ws://gateway/message-api/ws` — nginx her bağlantıda `message` adını
      yeniden çözer, soketler iki kopyaya dağılır.
    - TUR kadar tur: her turda N gönderici AYNI ANDA birer mesaj POST eder; alıcı soketinde
      `message.new` düştüğü an gönderim anından çıkarılır.
  * `/message-api/` gateway'de rate-limit'siz; servis içi sınır kullanıcı başına 300 mesaj/saat
    (TUR ≤ 20 iken takılmaz).

Çalıştırma (compose ağı içinden; asyncpg/httpx/websockets message imajında var):
  docker run --rm --network lezzet-net -v "$PWD:/src" -w /src --entrypoint python \
      lezzet-message -m scripts.load.mesaj_ws --cift 100 --tur 5
"""

import argparse
import asyncio
import json
import statistics
import time

import asyncpg
import httpx
import websockets

AUTH = "http://auth:8000"
USER = "http://user:8000"
MSG = "http://message:8000"          # kurulum: doğrudan servis
KAPI = "http://gateway:80"           # ölçüm: gerçek yol
KAPI_WS = "ws://gateway:80/message-api/ws"
AUTH_DB = "postgresql://lezzet:lezzet@postgres:5432/auth_db"
SIFRE = "YukTest123"


def eposta(i: int) -> str:
    return f"yuk.ws.{i}@example.com"


def yuzdelik(liste: list[float], p: float) -> float:
    if not liste:
        return float("nan")
    s = sorted(liste)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


async def kurulum(n_cift: int, ofset: int = 0) -> list[dict]:
    """Hesap + profil + arkadaşlık + DM. Döner: [{a_tok, b_tok, b_id, cid}, ...]"""
    kisi = 2 * n_cift
    indeksler = range(ofset, ofset + kisi)
    async with httpx.AsyncClient(timeout=60) as c:
        sem = asyncio.Semaphore(20)

        async def kayit(i):
            async with sem:
                await c.post(AUTH + "/auth/register",
                             json={"email": eposta(i), "password": SIFRE, "role": "user"})

        await asyncio.gather(*(kayit(i) for i in indeksler))
        db = await asyncpg.connect(AUTH_DB)
        await db.execute(
            "UPDATE credentials SET email_verified = true, verified_at = now() "
            "WHERE email LIKE 'yuk.ws.%@example.com'")
        await db.close()

        tok, uid = {}, {}

        async def giris(i):
            async with sem:
                r = await c.post(AUTH + "/auth/login", json={"email": eposta(i), "password": SIFRE})
                t = r.json()["access_token"]
                h = {"Authorization": "Bearer " + t}
                await c.post(USER + "/user-api/users", json={"username": f"yuk_ws_{i}"}, headers=h)
                me = (await c.get(USER + "/user-api/users/me", headers=h)).json()
                tok[i], uid[i] = t, me["user_id"]

        await asyncio.gather(*(giris(i) for i in indeksler))

        ciftler = []

        async def eslestir(k):
            async with sem:
                a, b = ofset + 2 * k, ofset + 2 * k + 1
                ha, hb = {"Authorization": "Bearer " + tok[a]}, {"Authorization": "Bearer " + tok[b]}
                r = await c.post(MSG + "/message-api/friends/requests", json={"to_user": uid[b]}, headers=ha)
                if r.status_code == 201:
                    rid = r.json()["request_id"]
                    await c.post(MSG + f"/message-api/friends/requests/{rid}/accept", headers=hb)
                cid = (await c.post(MSG + "/message-api/conversations",
                                    json={"other_user_id": uid[b]}, headers=ha)).json()["conversation_id"]
                ciftler.append({"a_tok": tok[a], "b_tok": tok[b], "b_id": uid[b], "cid": cid})

        await asyncio.gather(*(eslestir(k) for k in range(n_cift)))
    return ciftler


async def olc(ciftler: list[dict], tur: int, ara_s: float, kapi: str = KAPI) -> dict:
    gonderim: dict[str, float] = {}     # mesaj etiketi → gönderim anı
    teslim: list[float] = []
    post_ms: list[float] = []
    hatalar = {"ws_baglanti": 0, "post": 0, "teslim_yok": 0}
    alinan: set[str] = set()

    async def dinle(ws):
        try:
            async for ham in ws:
                m = json.loads(ham)
                if m.get("type") != "message.new":
                    continue
                etiket = m["message"]["body"]
                if etiket in gonderim and etiket not in alinan:
                    alinan.add(etiket)
                    teslim.append((time.perf_counter() - gonderim[etiket]) * 1000)
        except websockets.ConnectionClosed:
            pass

    # Alıcı soketleri (gönderenlerin de soketi açık: 2N eşzamanlı bağlantı gerçekçi olsun).
    soketler, dinleyiciler = [], []
    for cift in ciftler:
        for anahtar in ("b_tok", "a_tok"):
            try:
                ws = await websockets.connect(KAPI_WS, subprotocols=["bearer", cift[anahtar]],
                                              open_timeout=20, ping_interval=None)
                soketler.append(ws)
                if anahtar == "b_tok":
                    dinleyiciler.append(asyncio.create_task(dinle(ws)))
            except Exception:
                hatalar["ws_baglanti"] += 1
    await asyncio.sleep(1.0)

    async with httpx.AsyncClient(base_url=kapi, timeout=30,
                                 limits=httpx.Limits(max_connections=len(ciftler))) as c:
        async def gonder(k, cift, t):
            etiket = f"yuk:{t}:{k}:{time.time_ns()}"
            gonderim[etiket] = time.perf_counter()
            t0 = time.perf_counter()
            try:
                r = await c.post(f"/message-api/conversations/{cift['cid']}/messages",
                                 json={"body": etiket},
                                 headers={"Authorization": "Bearer " + cift["a_tok"]})
                post_ms.append((time.perf_counter() - t0) * 1000)
                if r.status_code != 201:
                    hatalar["post"] += 1
                    gonderim.pop(etiket, None)
            except Exception:
                hatalar["post"] += 1
                gonderim.pop(etiket, None)

        baslangic = time.perf_counter()
        for t in range(tur):
            await asyncio.gather(*(gonder(k, cift, t) for k, cift in enumerate(ciftler)))
            await asyncio.sleep(ara_s)
        sure = time.perf_counter() - baslangic

    await asyncio.sleep(3.0)                       # geç teslimleri bekle
    hatalar["teslim_yok"] = len(set(gonderim) - alinan)
    for ws in soketler:
        await ws.close()
    for g in dinleyiciler:
        g.cancel()

    return {
        "soket": len(soketler), "mesaj": len(gonderim), "teslim_edilen": len(teslim),
        "mesaj_sn": round(len(gonderim) / sure, 1),
        "post_p50": yuzdelik(post_ms, 50), "post_p95": yuzdelik(post_ms, 95), "post_p99": yuzdelik(post_ms, 99),
        "teslim_p50": yuzdelik(teslim, 50), "teslim_p95": yuzdelik(teslim, 95),
        "teslim_p99": yuzdelik(teslim, 99), "teslim_max": max(teslim) if teslim else float("nan"),
        "teslim_ort": statistics.mean(teslim) if teslim else float("nan"),
        "hatalar": hatalar,
    }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cift", type=int, default=100)
    ap.add_argument("--tur", type=int, default=5)
    ap.add_argument("--ara", type=float, default=1.0, help="turlar arası bekleme (sn)")
    ap.add_argument("--kapi", default=KAPI,
                    help="POST hedefi; darboğaz ayırmak için http://message:8000 (gateway'siz)")
    ap.add_argument("--ofset", type=int, default=0,
                    help="kullanıcı indeksi başlangıcı; yükü birden çok sürece bölmek için")
    arg = ap.parse_args()

    t0 = time.perf_counter()
    ciftler = await kurulum(arg.cift, arg.ofset)
    print(f"kurulum: {len(ciftler)} çift hazır ({time.perf_counter() - t0:.1f} sn)")
    sonuc = await olc(ciftler, arg.tur, arg.ara, arg.kapi)
    print(json.dumps(sonuc, ensure_ascii=False, indent=2, default=lambda x: round(x, 1)))


if __name__ == "__main__":
    asyncio.run(main())
