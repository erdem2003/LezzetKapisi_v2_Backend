"""
Yıldız hesabının idempotentliği — event mimarisinin temel varsayımı.

Redis Streams teslimi AT-LEAST-ONCE'tır: aynı event worker'a birden fazla kez
gelebilir (ACK öncesi çökme, XAUTOCLAIM ile devralma...). Bu yüzden Rating Worker
DEĞER taşımaz, sahibine "yeniden hesapla" dedirtir ve recompute baştan hesaplar.

Buradaki testler o varsayımı doğrular: recompute kaç kez çağrılırsa çağrılsın
sonuç aynı olmalı. Bozulursa yıldız ortalamaları sessizce şişer — kullanıcının
göreceği ama kimsenin fark etmeyeceği türden bir hata.

C3'te (DLQ + retry) worker döngüsüne dokunacağız; bu dosya o değişikliğin
güvenlik ağıdır.
"""

from uuid import uuid4

ISLETME = uuid4()


def yeni_isletme() -> dict:
    return {
        "business_name": "Idempotent Kebap",
        "city": "34",
        "latitude": 41.0082,
        "longitude": 28.9784,
        "profile_photo": "https://ornek/foto.jpg",
    }


async def kur(client, auth_header):
    await client.post(
        "/business-api/businesses",
        json=yeni_isletme(),
        headers=auth_header(ISLETME, "business"),
    )


async def stats(client, auth_header) -> dict:
    resp = await client.get(
        f"/business-api/businesses/{ISLETME}", headers=auth_header(uuid4(), "user")
    )
    d = resp.json()
    return {
        "average_star": d["average_star"],
        "total_star": d["total_star"],
        "count_star": d["count_star"],
    }


async def test_recompute_tekrarlandiginda_sonuc_degismez(
    business_client, auth_header, internal_headers
):
    await kur(business_client, auth_header)

    # İki farklı kullanıcı puan veriyor: 4 ve 2 → ortalama 3.0
    for puan in (4, 2):
        await business_client.post(
            f"/business-api/businesses/{ISLETME}/star",
            json={"star_value": puan},
            headers=auth_header(uuid4(), "user"),
        )

    url = f"/business-api/internal/businesses/{ISLETME}/recompute-stats"
    await business_client.post(url, headers=internal_headers)
    ilk = await stats(business_client, auth_header)

    # Aynı event üç kez daha teslim edilmiş gibi davran
    for _ in range(3):
        await business_client.post(url, headers=internal_headers)
    son = await stats(business_client, auth_header)

    assert ilk == son, "recompute idempotent değil — tekrar çağrıldığında sayaçlar değişti"
    assert son["count_star"] == 2
    assert son["average_star"] == 3.0


async def test_ayni_kullanici_iki_kez_oy_verirse_tek_sayilir(
    business_client, auth_header, internal_headers
):
    """Kullanıcı başına TEK oy (upsert): oyunu değiştirebilir ama sayaç artmaz."""
    await kur(business_client, auth_header)
    kullanici = uuid4()

    for puan in (1, 5):        # aynı kullanıcı fikrini değiştiriyor
        await business_client.post(
            f"/business-api/businesses/{ISLETME}/star",
            json={"star_value": puan},
            headers=auth_header(kullanici, "user"),
        )

    await business_client.post(
        f"/business-api/internal/businesses/{ISLETME}/recompute-stats",
        headers=internal_headers,
    )
    son = await stats(business_client, auth_header)

    assert son["count_star"] == 1          # iki istek, tek oy
    assert son["average_star"] == 5.0      # son oy geçerli
