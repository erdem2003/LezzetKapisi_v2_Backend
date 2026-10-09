"""
Chef ölçümü — altın setteki soruları gerçek akış ucuna sorar, süreyi ve araç isabetini yazar.

NEDEN: Chef v2'nin hız ve kalite kararları (hafiza/chef-v2.md §15) ölçüme bağlı:
"ilk kelime p95 < 1,5 sn, araçlı tam yanıt p95 < 4 sn, araç isabeti başlangıcın altına
düşmez, uydurma 0". Bu betik hem başlangıç ölçümünü hem her fazdan sonraki ölçümü alır.

ÖN KOŞUL:
  * auth ve chatbot (ve chatbot'un çağırdığı business + menu) ayakta olmalı.
  * chatbot `CHATBOT_OLCUM=1` ile başlatılırsa düğüm süreleri ve token sayıları da
    kaydedilir (yoksa yalnız istemci tarafı süreler).
  * Demo hesapları (python -m scripts.demo_veri) var olmalı.

KULLANIM (proje kökünden):
    python -m scripts.chef_olcum                       # varsayılan: localhost portları
    python -m scripts.chef_olcum --etiket baslangic    # dosya adına etiket
    python -m scripts.chef_olcum --yalniz G01,P03      # birkaç soru

MALİYET: her soru gerçek bir OpenAI isteğidir (30 soru ≈ birkaç sent).
KOTA: chatbot hesap başına saatte 30 soru kabul eder; sorular demo hesaplarına
dağıtılır (kişisel sorular hep aynı hesaptan).
"""

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

KOK = Path(__file__).resolve().parent.parent
SET = KOK / "tests" / "olcum" / "altin_set.json"
CIKTI = KOK / "tests" / "olcum"
# Yerel test hesapları: git'e girmeyen dosya ("e-posta: …" / "şifre: …" satır çiftleri).
# Şifre ne ekrana ne çıktı dosyasına yazılır.
HESAP_DOSYASI = KOK / "yerel-test-hesaplari.txt"
# Araç çağrılmadığı hâlde somut veri verildiyse "uydurma şüphesi" (elle bakılır).
SOMUT = ("TL", "₺", " km", " puan", "★")


def hesaplari_oku(dosya: Path) -> list[tuple[str, str]]:
    hesaplar, eposta = [], None
    for satir in dosya.read_text(encoding="utf-8").splitlines():
        s = satir.strip()
        if s.lower().startswith("e-posta:"):
            eposta = s.split(":", 1)[1].strip()
        elif s.lower().startswith(("şifre:", "sifre:")) and eposta:
            hesaplar.append((eposta, s.split(":", 1)[1].strip()))
            eposta = None
    return hesaplar


def kota_sifirla(chat_url: str, jetonlar: list[str], redis_url: str) -> int:
    """YALNIZ YEREL: test hesaplarının saatlik soru sayacını (rl:chatbot:{sub}) siler.
    Ölçüm 30 soru soruyor, kota da hesap başına 30/saat; arka arkaya koşularda gerekiyor."""
    if not any(h in chat_url for h in ("localhost", "127.0.0.1")):
        raise SystemExit("--kota-sifirla yalniz yerel ortamda kullanilir.")
    import base64

    import redis

    r = redis.Redis.from_url(redis_url)
    silinen = 0
    for j in jetonlar:
        govde = j.split(".")[1]
        sub = json.loads(base64.urlsafe_b64decode(govde + "=" * (-len(govde) % 4)))["sub"]
        silinen += r.delete(f"rl:chatbot:{sub}")
    return silinen


def giris(auth_url: str, eposta: str, sifre: str) -> "str | None":
    y = httpx.post(f"{auth_url}/auth/login", json={"email": eposta, "password": sifre}, timeout=15)
    return y.json()["access_token"] if y.status_code == 200 else None


def sor(chat_url: str, jeton: str, soru: dict, sohbet_id: "str | None" = None) -> dict:
    """Tek soru: SSE akışını okur, zaman damgalarını tutar."""
    govde = {"prompt": soru["soru"]}
    if sohbet_id:
        govde["sohbet_id"] = sohbet_id
    if soru.get("konum"):
        govde.update(soru["konum"])
    olc = {"ilk_olay_ms": None, "ilk_kelime_ms": None, "toplam_ms": None, "durum_araclari": [],
           "used_tools": [], "tip": None, "metin": "", "hata": None, "sunucu": None}
    t0 = time.perf_counter()
    ms = lambda: round((time.perf_counter() - t0) * 1000)   # noqa: E731
    try:
        with httpx.stream("POST", f"{chat_url}/chatbot/send_prompt/stream", json=govde,
                          headers={"Authorization": f"Bearer {jeton}"}, timeout=90) as r:
            if r.status_code != 200:
                olc["hata"] = f"HTTP {r.status_code}: {r.read().decode()[:160]}"
                return olc
            olay = None
            for satir in r.iter_lines():
                if satir.startswith("event:"):
                    olay = satir[6:].strip()
                    if olc["ilk_olay_ms"] is None:
                        olc["ilk_olay_ms"] = ms()
                elif satir.startswith("data:") and olay:
                    veri = json.loads(satir[5:].strip() or "{}")
                    if olay == "token" and olc["ilk_kelime_ms"] is None:
                        olc["ilk_kelime_ms"] = ms()
                    elif olay == "durum" and veri.get("tool"):
                        olc["durum_araclari"].append(veri["tool"])
                    elif olay == "sonuc":
                        olc["tip"] = veri.get("type")
                        olc["metin"] = veri.get("text") or ""
                        olc["used_tools"] = veri.get("used_tools") or []
                        olc["sohbet_id"] = veri.get("sohbet_id")
                        olc["data_ozet"] = [x.get("business_name") for x in (veri.get("data") or [])
                                            if isinstance(x, dict)][:5]
                        olc["veri_sayisi"] = len(veri.get("data") or [])
                        olc["fiyatlar"] = [x.get("food_price") for x in (veri.get("data") or [])
                                           if isinstance(x, dict) and x.get("food_price") is not None]
                    elif olay == "olcum":
                        olc["sunucu"] = veri
                    elif olay == "hata":
                        olc["hata"] = veri.get("detail")
                    elif olay == "bitti":
                        olc["toplam_ms"] = ms()
    except httpx.HTTPError as e:
        olc["hata"] = f"{type(e).__name__}: {e}"
    if olc["toplam_ms"] is None:
        olc["toplam_ms"] = ms()
    return olc


def degerlendir(soru: dict, olc: dict) -> dict:
    beklenen = soru.get("beklenen_arac", [])
    arac = olc["used_tools"]
    if olc["hata"]:
        isabet = False
    elif beklenen:
        isabet = any(a in arac for a in beklenen)
    else:
        isabet = not arac
    supheli = (not arac) and any(s in olc["metin"] for s in SOMUT)
    # Veri kontrolü: doğru görünen ama yanlış veriye dayanan cevabı yakalar
    # (ör. "100-200 TL arası" deyip 55 TL'lik yemek listelemek).
    k = soru.get("kontrol") or {}
    veri_hatasi = None
    if "fiyat_araligi" in k:
        alt, ust = k["fiyat_araligi"]
        disari = [f for f in olc.get("fiyatlar", []) if not (alt <= float(f) <= ust)]
        if disari or not olc.get("fiyatlar"):
            veri_hatasi = f"aralik disi fiyat: {disari[:3]}" if disari else "fiyatli veri yok"
    if "tek_isletme" in k:
        disari = [x for x in olc.get("data_ozet", []) if x and x != k["tek_isletme"]]
        if disari or not olc.get("data_ozet"):
            veri_hatasi = f"baska isletme: {disari[:3]}" if disari else "kart yok"
    if k.get("veri_var") and not olc.get("veri_sayisi"):
        veri_hatasi = "veri bos"
    if veri_hatasi:
        isabet = False
    return {"isabet": isabet, "uydurma_suphesi": supheli, "veri_hatasi": veri_hatasi}


def yuzdelik(degerler: list, p: float) -> "float | None":
    d = sorted(x for x in degerler if x is not None)
    if not d:
        return None
    k = max(0, min(len(d) - 1, round(p / 100 * (len(d) - 1))))
    return d[k]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--auth", default="http://127.0.0.1:8001")
    ap.add_argument("--chat", default="http://127.0.0.1:8008")  # "localhost" Windows'ta IPv6 denemesiyle ~3 sn ekliyordu
    ap.add_argument("--etiket", default="olcum")
    ap.add_argument("--yalniz", default="", help="virgülle ayrılmış soru kimlikleri")
    ap.add_argument("--hesap-dosyasi", default=str(HESAP_DOSYASI))
    ap.add_argument("--kisisel", default="deneme.kesif@gmail.com",
                    help="kişisel soruları soracak hesabın e-postası")
    ap.add_argument("--kota-sifirla", action="store_true", help="YALNIZ YEREL: hesapların saatlik sayacını sil")
    ap.add_argument("--redis", default="redis://localhost:6379/0", help="yerel cache Redis (kota sayacı)")
    a = ap.parse_args()

    sorular = json.loads(SET.read_text(encoding="utf-8"))["sorular"]
    if a.yalniz:
        secim = set(a.yalniz.split(","))
        sorular = [s for s in sorular if s["id"] in secim]

    hesaplar = hesaplari_oku(Path(a.hesap_dosyasi))
    jetonlar = {e: j for e, s in hesaplar if (j := giris(a.auth, e, s))}
    if a.kisisel not in jetonlar:
        print(f"Kisisel hesap ({a.kisisel}) ile giris yapilamadi; hesap dosyasini kontrol et.")
        return 2
    # Kişisel sorular kişisel hesaptan; geri kalanlar tüm hesaplara dağıtılır (saatlik 30 soru kotası).
    genel = list(jetonlar)
    print(f"{len(sorular)} soru, {len(jetonlar)} hesap")
    if a.kota_sifirla:
        print(f"kota sayaci silindi: {kota_sifirla(a.chat, list(jetonlar.values()), a.redis)}")

    sonuclar, onceki = [], {}
    for i, s in enumerate(sorular):
        kim = a.kisisel if s.get("kullanici") == "kisisel" else genel[i % len(genel)]
        sid = None
        if s.get("devam") in onceki:           # takip sorusu: aynı hesap, aynı sohbet
            kim, sid = onceki[s["devam"]]
        olc = sor(a.chat, jetonlar[kim], s, sid)
        onceki[s["id"]] = (kim, olc.get("sohbet_id"))
        sonuc = {"id": s["id"], "kategori": s["kategori"], "soru": s["soru"], "kullanici": kim.split("@")[0],
                 "beklenen_arac": s.get("beklenen_arac", []), **olc, **degerlendir(s, olc)}
        sonuclar.append(sonuc)
        isaret = "OK " if sonuc["isabet"] else "XX "
        print(f"{isaret}{s['id']:4} ilk={olc['ilk_kelime_ms']}ms toplam={olc['toplam_ms']}ms "
              f"arac={','.join(olc['used_tools']) or '-'}{'  HATA: ' + olc['hata'] if olc['hata'] else ''}"
              f"{'  VERI: ' + sonuc['veri_hatasi'] if sonuc['veri_hatasi'] else ''}")

    aracli = [r for r in sonuclar if r["used_tools"]]
    tokenlar = [r["sunucu"]["token"] for r in sonuclar if r.get("sunucu")]
    ozet = {
        "soru": len(sonuclar),
        "hata": sum(1 for r in sonuclar if r["hata"]),
        "isabet_orani": round(sum(r["isabet"] for r in sonuclar) / max(1, len(sonuclar)), 3),
        "uydurma_suphesi": [r["id"] for r in sonuclar if r["uydurma_suphesi"]],
        "ilk_kelime_ms": {"p50": yuzdelik([r["ilk_kelime_ms"] for r in sonuclar], 50),
                          "p95": yuzdelik([r["ilk_kelime_ms"] for r in sonuclar], 95)},
        "aracli_toplam_ms": {"p50": yuzdelik([r["toplam_ms"] for r in aracli], 50),
                             "p95": yuzdelik([r["toplam_ms"] for r in aracli], 95)},
        "aracsiz_toplam_ms": {"p50": yuzdelik([r["toplam_ms"] for r in sonuclar if not r["used_tools"]], 50)},
        "ortalama_llm_cagrisi": (round(statistics.mean(r["sunucu"]["llm_cagrisi"] for r in sonuclar if r.get("sunucu")), 2)
                                 if tokenlar else None),
        "ortalama_token": ({k: round(statistics.mean(t[k] for t in tokenlar)) for k in ("giris", "cikis", "onbellek")}
                           if tokenlar else None),
    }
    CIKTI.mkdir(parents=True, exist_ok=True)
    dosya = CIKTI / f"{datetime.now():%Y%m%d-%H%M}-{a.etiket}.json"
    dosya.write_text(json.dumps({"ozet": ozet, "sonuclar": sonuclar}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    print(json.dumps(ozet, ensure_ascii=False, indent=1))
    print(f"yazildi: {dosya.relative_to(KOK)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
