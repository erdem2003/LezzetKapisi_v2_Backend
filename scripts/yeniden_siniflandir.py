"""
Tek seferlik bakım — sınıflandırılmış TÜM yorumları güncel NLP ile yeniden etiketler ve
işletme/menü etiket sayaçlarını KAYNAKTAN yeniden hesaplar (test raporu 2026-11-24 #5).

Neden: NLP servisi aylarca eski imajla (eşik 0.5) çalıştı; ayrıca çok-konulu yorumlar için
cümlecik birleştirmesi eklendi ve menü dağılımı (yorum başına en fazla 1 kötü/1 iyi) düzeltildi.
Bu değişiklikler yalnız YENİ yorumlara uygulanıyordu; eski yorumlar eski etiketleriyle kaldı.

Sayaç anlamı uygulamadakiyle aynıdır (artımlı akışın baştan-hesabı):
  business_stats.labels[i] = sınıflandırılmış yorumlarda i etiketinin geçme sayısı
                             (moderasyonla gizlenen yorum artımlı akışta düşülmediği için dahil)
  menu_stats.menu_statistic = Σ _menu_dagilim(labels)  → [kötü, iyi, belirsiz]
Sınıflandırılmamış yorumlara dokunulmaz (NLP Worker işler).

Çalıştırma (business konteynerinde: iki DB'nin adresi, NLP'nin iç adresi ve asyncpg/httpx orada):
    docker compose cp scripts/yeniden_siniflandir.py business:/tmp/yeniden_siniflandir.py
    docker compose exec business python /tmp/yeniden_siniflandir.py           # kuru çalıştırma
    docker compose exec business python /tmp/yeniden_siniflandir.py --uygula  # yaz
"""

import asyncio
import os
import sys

import asyncpg
import httpx

NLP = os.environ["NLP_SERVICE_URL"].rstrip("/") + "/nlp-api/internal/classify"
TOKEN = os.environ["INTERNAL_TOKEN"]
UYGULA = "--uygula" in sys.argv


def menu_dagilim(labels: list[int]) -> list[int]:
    """services/menu/repository/menu_repo.py::_menu_dagilim ile BİREBİR aynı kural."""
    sorun = any(0 <= l <= 5 for l in labels)
    olumlu = 6 in labels
    belirsiz = not sorun and not olumlu and 7 in labels
    return [int(sorun), int(olumlu), int(belirsiz)]


async def siniflandir(istemci: httpx.AsyncClient, metin: str) -> list[int]:
    r = await istemci.post(NLP, json={"text": metin}, headers={"X-Internal-Token": TOKEN})
    r.raise_for_status()
    return list(r.json()["labels"])


async def yeniden_etiketle(istemci, conn, tablo: str, sahip: str) -> tuple[list, dict]:
    satirlar = await conn.fetch(
        f"SELECT comment_id, {sahip} AS sahip, comment, labels FROM {tablo} WHERE classified")
    degisen, yeni_etiket = [], {}
    for s in satirlar:
        yeni = await siniflandir(istemci, s["comment"])
        yeni_etiket[s["comment_id"]] = (s["sahip"], yeni)
        if sorted(s["labels"] or []) != sorted(yeni):
            degisen.append((s["comment_id"], s["labels"], yeni, s["comment"]))
    return degisen, yeni_etiket


async def main() -> None:
    biz = await asyncpg.connect(os.environ["BUSINESS_DB_URL"])
    menu = await asyncpg.connect(os.environ["MENU_DB_URL"])
    async with httpx.AsyncClient(timeout=60) as istemci:
        b_degisen, b_etiket = await yeniden_etiketle(istemci, biz, "business_comments", "business_id")
        m_degisen, m_etiket = await yeniden_etiketle(istemci, menu, "menu_comments", "menu_id")

    print(f"isletme yorumu: {len(b_etiket)} sınıflandırılmış, {len(b_degisen)} etiketi değişiyor")
    for cid, eski, yeni, metin in b_degisen:
        print(f"  {eski} -> {yeni} :: {metin[:70]}")
    print(f"menu yorumu: {len(m_etiket)} sınıflandırılmış, {len(m_degisen)} etiketi değişiyor")
    for cid, eski, yeni, metin in m_degisen:
        print(f"  {eski} -> {yeni} :: {metin[:70]}")

    # Sayaçlar kaynaktan
    b_sayac: dict = {}
    for sahip, etiket in b_etiket.values():
        dizi = b_sayac.setdefault(sahip, [0] * 8)
        for i in etiket:
            if 0 <= i < 8:
                dizi[i] += 1
    m_sayac: dict = {}
    for sahip, etiket in m_etiket.values():
        dizi = m_sayac.setdefault(sahip, [0, 0, 0])
        for i, v in enumerate(menu_dagilim(etiket)):
            dizi[i] += v

    b_fark = [(r["business_id"], list(r["labels"] or []), b_sayac.get(r["business_id"], [0] * 8))
              for r in await biz.fetch("SELECT business_id, labels FROM business_stats")]
    b_fark = [x for x in b_fark if x[1] != x[2]]
    m_fark = [(r["menu_id"], list(r["menu_statistic"] or []), m_sayac.get(r["menu_id"], [0, 0, 0]))
              for r in await menu.fetch("SELECT menu_id, menu_statistic FROM menu_stats")]
    m_fark = [x for x in m_fark if x[1] != x[2]]
    print(f"business_stats.labels değişen işletme: {len(b_fark)}")
    for bid, eski, yeni in b_fark:
        print(f"  {bid}: {eski} -> {yeni}")
    print(f"menu_stats.menu_statistic değişen yemek: {len(m_fark)}")
    for mid, eski, yeni in m_fark:
        print(f"  {mid}: {eski} -> {yeni}")

    if not UYGULA:
        print("KURU ÇALIŞTIRMA — hiçbir şey yazılmadı. Yazmak için: --uygula")
        return

    async with biz.transaction():
        for cid, _, yeni, _ in b_degisen:
            await biz.execute("UPDATE business_comments SET labels = $2 WHERE comment_id = $1", cid, yeni)
        for bid, _, yeni in b_fark:
            await biz.execute("UPDATE business_stats SET labels = $2, updated_at = now() WHERE business_id = $1",
                              bid, yeni)
    async with menu.transaction():
        for cid, _, yeni, _ in m_degisen:
            await menu.execute("UPDATE menu_comments SET labels = $2 WHERE comment_id = $1", cid, yeni)
        for mid, _, yeni in m_fark:
            await menu.execute("UPDATE menu_stats SET menu_statistic = $2, updated_at = now() WHERE menu_id = $1",
                               mid, yeni)
    print("UYGULANDI.")
    await biz.close()
    await menu.close()


if __name__ == "__main__":
    asyncio.run(main())
