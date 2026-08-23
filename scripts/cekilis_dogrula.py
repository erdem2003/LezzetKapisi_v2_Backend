"""
Cekilis (#51) bagimsiz dogrulayici -- jüri demosunun kalbi (hafiza/cekilis.md SS10).

BILEREK services/ altindan HICBIR SEY IMPORT ETMEZ: ayni kodu cagirip "kendi kendini
dogruladi" demek hicbir sey kanitlamaz. Bu script yalnizca /cekilisler/{id}/dogrula
ucunun DONDURDUGU acik veriyi (taahhut, seed_aciklandi, katilimcilar, kazananlar,
drand_round, drand_kullanildi) okur ve skorlari sifirdan, bagimsiz olarak hesaplar
(hashlib + hmac).

DRAND KATMANI (SS5.3): drand_kullanildi=True ise final_seed = HMAC(seed, rastgelelik)
ile hesaplanir -- rastgelelik `shared.drand` KULLANILMADAN, drand'in kamusal HTTP
API'sine DOGRUDAN cikilarak cekilir (bu script'in "services/'tan hicbir sey import
etmez" kurali shared/'i de kapsar -- bagimsizligin anlami budur).

NOT (print cikisi): Windows konsolu cp1254 oldugu icin ve turkce karakterler
UnicodeEncodeError verdigi icin ciktilar BILEREK ASCII yazilir (shared/cache.py
ile ayni gerekce).

Kullanim (proje kokunden):
    python -m scripts.cekilis_dogrula --cekilis-id <id> --token <jwt>
    python -m scripts.cekilis_dogrula --cekilis-id <id> --token <jwt> --base-url http://localhost:8080
"""

import argparse
import hashlib
import hmac
import sys

import httpx

# drand'in kamusal HTTP API'si -- shared/drand.py ile AYNI adres, ama BURADA shared/'tan
# import edilmiyor (bagimsizlik kurali, dosya basligina bakiniz).
_DRAND_PUBLIC_URL = "https://api.drand.sh/public/{round_no}"


def _skor(seed: bytes, cekilis_id: str, user_id: str) -> str:
    """Katilimcinin sirasini belirleyen skor -- sunucudaki AYNI formul
    (HMAC-SHA256(key=seed, msg=f'{cekilis_id}:{user_id}')), burada BAGIMSIZ hesaplanir."""
    return hmac.new(seed, f"{cekilis_id}:{user_id}".encode(), hashlib.sha256).hexdigest()


def dogrula(base_url: str, cekilis_id: str, token: str) -> int:
    url = f"{base_url}/business-api/cekilisler/{cekilis_id}/dogrula"
    resp = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    taahhut = data["taahhut"]
    seed_hex = data["seed_aciklandi"]
    katilimcilar = data["katilimcilar"]
    sunucu_kazananlar = data["kazananlar"]
    drand_round = data.get("drand_round")
    drand_kullanildi = data.get("drand_kullanildi", False)

    print(f"cekilis_id         : {cekilis_id}")
    print(f"taahhut (sha256)   : {taahhut}")
    print(f"katilimci sayisi   : {len(katilimcilar)}")

    if not seed_hex:
        print("\nHenuz cekilmedi -- seed_aciklandi bos. Katilim penceresi kapanmadan")
        print("dogrulama yapilamaz (worker cekilisi cektikten sonra tekrar dene).")
        return 1

    seed = bytes.fromhex(seed_hex)

    # 1) taahhut dogrulamasi -- tohum sonradan degistirilmemis mi
    hesaplanan_taahhut = hashlib.sha256(seed).hexdigest()
    taahhut_ok = hesaplanan_taahhut == taahhut
    print(f"taahhut dogrulandi : sha256(tohum) == taahhut  -> {'OK' if taahhut_ok else 'HATA'}")

    # 1.5) drand katmani (SS5.3) -- OPSIYONEL ikinci kanit. drand_kullanildi=True ise
    # final_seed = HMAC(seed, rastgelelik) ile skorlar hesaplanmis demektir; rastgeleligi
    # BAGIMSIZ olarak biz de drand'in kamusal API'sinden cekip ayni final_seed'i uretiriz.
    final_seed = seed
    if drand_kullanildi and drand_round is not None:
        try:
            dr_resp = httpx.get(_DRAND_PUBLIC_URL.format(round_no=drand_round), timeout=5)
            dr_resp.raise_for_status()
            rastgelelik = bytes.fromhex(dr_resp.json()["randomness"])
            final_seed = hmac.new(seed, rastgelelik, hashlib.sha256).digest()
            print(f"drand katmani      : KULLANILDI (round {drand_round})")
        except Exception as e:
            print(f"drand katmani      : HATA -- round {drand_round} alinamadi ({e}); "
                  f"tohum-tek mod ile devam ediliyor (SONUC guvenilmez olabilir)")
    else:
        print("drand katmani      : kullanilmadi (tohum-tek mod)")

    # 2) skorlari BAGIMSIZ yeniden hesapla, sirala, ilk N'i al
    n = len(sunucu_kazananlar)
    bagimsiz_kazananlar = sorted(katilimcilar, key=lambda uid: _skor(final_seed, cekilis_id, uid))[:n]

    print(f"\nbagimsiz hesaplanan kazanan(lar) : {bagimsiz_kazananlar}")
    print(f"sunucunun bildirdigi kazanan(lar): {sunucu_kazananlar}")

    eslesti = taahhut_ok and bagimsiz_kazananlar == sunucu_kazananlar

    print()
    if eslesti:
        print("SONUC: ESLESTI -- cekilis dogrulanabilir.")
        return 0
    print("SONUC: UYUSMUYOR -- cekilis dogrulanamadi.")
    return 1


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description="Cekilis (#51) bagimsiz dogrulayici")
    parser.add_argument("--cekilis-id", required=True, help="dogrulanacak cekilisin id'si")
    parser.add_argument("--base-url", default="http://localhost:8080",
                        help="gateway adresi (varsayilan: http://localhost:8080)")
    parser.add_argument("--token", required=True, help="kullanici JWT'si (Bearer)")
    args = parser.parse_args(argv)

    return dogrula(args.base_url, args.cekilis_id, args.token)


if __name__ == "__main__":
    sys.exit(main())
