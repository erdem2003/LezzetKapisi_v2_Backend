---
name: sql-performans
description: Lezzet Kapısı v2'de yavaş bir sorguyu ya da ucu teşhis edip hızlandırma protokolü — EXPLAIN (ANALYZE, BUFFERS) ile ölçme, indeks kararı ve gerekçesi, PostGIS yakınlık sorgusunun GIST indeksini gerçekten kullandığını doğrulama, N+1'i toplu okuma ucuyla kırma, kısmi indeks, sayaç tutarsızlığı teşhisi. "Yavaş", "sorgu optimizasyonu", "indeks ekleyelim mi", "EXPLAIN", "nearby yavaş", "liste geç açılıyor", "N+1", "sayaç tutmuyor", "seq scan" gibi her istekte MUTLAKA bu skill'i kullan. Bu skill önce/sonra sayısı üretmeden bitmez.
---

# SQL Performans Teşhisi

Bu depoda ORM yok — her sorgu elle yazıldı, dolayısıyla her sorgunun maliyeti de
elle bilinebilir. Tek kural:

> **Tahmin etme. `EXPLAIN (ANALYZE, BUFFERS)` çalıştır, sayıyı yaz, sonra değiştir,
> sonra tekrar ölç.**

İndeks eklemek ilk refleks olmasın: seçicilik düşükse indeks okunmaz, yazma maliyeti bedava değil.

---

## 1. Ölç

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT ... ;
```

Rapora şunları çıkar:

- **Seq Scan mı Index Scan mı** — ve beklenen buysa öyle olduğunu söyle.
- **Satır tahmini sapması** — `rows=100` deyip `actual rows=48000` görüyorsan planlayıcı
  yanılıyor demektir; `ANALYZE <tablo>` gerekebilir.
- **Hangi düğüm zamanı yiyor** — en içteki değil, en pahalı olan.
- **Buffers** — disk mi okunuyor, cache'ten mi geliyor.

Uç yavaşsa sorgu mu, uygulama mı? Uç 400 ms sürüp sorgu 6 ms sürüyorsa problem SQL'de değil:
muhtemelen **N+1** ya da sıralı `await` zinciri var. O zaman §4'e geç.

---

## 2. Karar ver

| Bulgu | Muhtemel çare |
|-------|---------------|
| Seçici `WHERE` üstünde Seq Scan | B-tree indeks |
| Sürekli aynı kısmı taranan tablo | **Kısmi indeks** (`WHERE classified = false` deseni bu depoda zaten var) |
| Sıralama + limit (leaderboard) | Sıralama kolonunda indeks; `curated` deseni |
| `lower(x) = ...` araması | Üretilmiş `*_lower` kolonu + indeks (`business_name_lower`, `username_lower` böyle) |
| Coğrafi filtre | GIST + `ST_DWithin` (bkz. §3) |
| Küçük ama çok okunan sabit tablo | İndeks değil **cache** (`geo:cities` 7 gün TTL) |

**İndeksi eklerken hangi sorgu için olduğunu migration yorumuna yaz.** Bu depoda her
migration'ın başında "neden bu tasarım" yorumu var; kırma.

Migration `backend-dilim` skill'inin formatında yazılır: `-- migrate:up` **ve**
`-- migrate:down`, ikisi de zorunlu.

⚠️ Büyük tabloda `ALTER TABLE` kilitler. `CREATE INDEX CONCURRENTLY` transaction dışında
çalışır — dbmate migration'ında bunu kullanacaksan davranışını bilerek seç ve yorumda yaz.

---

## 3. PostGIS'e özel

```sql
WHERE ST_DWithin(location, ST_MakePoint($1, $2)::geography, $3)   -- ONCE BOYLAM
ORDER BY ST_Distance(location, ST_MakePoint($1, $2)::geography)
```

- **Filtre `ST_DWithin`, sıralama `ST_Distance`.** `ST_Distance`'ı `WHERE`'de kullanırsan
  GIST indeksi devreye girmez, tüm tablo taranır.
- `ST_MakePoint(lng, lat)` — **önce boylam**. Ters yazarsan sorgu hata vermez, **yanlış
  işletmeler döner**. Bu depodaki en sinsi hata.
- `location` üzerinde GIST indeksi var; `EXPLAIN` çıktısında gerçekten kullanıldığını doğrula.
- Konuma özel sorgular düz cache'lenmez. Gerekirse **geohash hücresi** başına cache — ama
  önce ölç, gerekiyor mu bak.

---

## 4. N+1 avı

Belirti: uç hızlı, ekran yavaş. Mobil liste ucundan id alıp her id için ayrı istek atıyordur.

Çare **toplu okuma ucu**:

```sql
SELECT ... FROM businesses WHERE business_id = ANY($1)
```

- Uç biçimi: `GET /business-api/businesses/batch?ids=a,b,c` — `/{id}` rotasından **önce** tanımlanır.
- **En fazla 50 id** (sınırı şemada `Field(max_length=50)` ile zorla), fazlası 400 döner.
- Dönen sıra istenen sıra değildir; sıralamayı mobil yapar ya da uç `array_position` ile korur.

Aynı desen favori listesi, çoklu menü okuma ve karşılaştırma ekranlarında da geçerli.

---

## 5. Sayaç tutarsızlığı teşhisi

"Ortalama yanlış" şikâyeti geldiğinde sırayla bak:

1. **Cache mi eski?** `*_stats` tabloları **cache'lenmez**; cache'lenmişse hata orada.
   Sabit veri (`business:profile:{id}`) cache'lenir ve yazma sonrası `cache.delete` ile düşer.
2. **Event işlendi mi?** `XLEN stream:star`, consumer group pending, `python -m scripts.dlq`.
3. **Sıfırdan hesap doğru mu?** `recompute_stats` tüm oyları okuyup yeniden hesaplar
   (idempotent). Elle çalıştır, sonuç düzeliyorsa problem event akışında.
4. **`classified = false` kalmış yorum var mı?**
   ```sql
   SELECT count(*) FROM business_comments
   WHERE classified = false AND created_at < now() - interval '10 minutes';
   ```
   Varsa NLP event'i kaybolmuş demektir (mutabakat taraması bu iş için planlanmış çözüm).

**Event'e değer koyma.** Event yalnız `{source, target_id}` taşır; idempotentliğin kaynağı budur.

---

## 6. Bitirme kontrolü

- [ ] Önce/sonra süre tablosu var (tahmin değil, `EXPLAIN ANALYZE` çıktısı).
- [ ] Kaç satırlık veriyle ölçüldüğü yazıldı.
- [ ] Eklenen indeksin **hangi sorgu için** olduğu migration yorumunda.
- [ ] `-- migrate:down` yazıldı.
- [ ] PostGIS sorgusunda argüman sırası ve `ST_DWithin`/`ST_Distance` ayrımı doğru.
- [ ] Dinamik sıralama/filtre hâlâ whitelist sözlüğünden çözülüyor (`_SEARCH_SORT`).
- [ ] Parametreler `$1, $2` — string birleştirme yok.
- [ ] `python -m pytest` yeşil.
- [ ] Şema değiştiyse `hafiza-senkron` ile `veri_modeli.md` güncellendi.

---

## Sık yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Ölçmeden indeks eklemek | Yazma yavaşlar, okuma hızlanmaz |
| `ST_MakePoint(lat, lng)` | Sessizce yanlış işletmeler döner |
| `ST_Distance`'ı `WHERE`'de kullanmak | GIST indeksi devre dışı, tam tarama |
| Sayaç tablosunu cache'lemek | Oy verildiği hâlde eski ortalama görünür |
| N+1'i indeksle çözmeye çalışmak | Sorgu hızlı, ekran hâlâ yavaş |
| Toplu uca sınırsız id kabul etmek | Tek istekle DB'yi yorabilirsin — 50 sınırı |
| `/{id}` rotasını `/batch`'ten önce tanımlamak | `batch` bir UUID sanılır, 422 |
| Cross-DB JOIN denemek | Mimari ihlali; iki uç ya da `internal/` HTTP |
| Seed'i normal migration'a karıştırmak | Test TRUNCATE'i seed'i siler |
| Boş tabloda ölçüp "hızlı" demek | Üretimde ilk gün patlar |
