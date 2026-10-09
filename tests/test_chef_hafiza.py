"""
Chef v2 kalıcı hafıza (hafiza/chef-v2.md §23) — Defter + sohbet geçmişi user_db'de.

Sınanan sözleşme:
  * AÇIK RIZA: rıza yoksa Chef'in yazmaları (tur, tercih) no-op; rıza "hiç sorulmadı" ayrıca görünür
  * HASSASİYET yalnız kullanıcı elle girer; Tadım çıkaramaz (şema + DB CHECK)
  * aynı bilgi iki kez yazılmaz (idempotent)
  * başkasının sohbeti okunamaz / üzerine yazılamaz / silinemez
  * "tüm hafızayı sil" ve KVKK hesap silme her şeyi temizler
  * iç uçlar internal token ister; rıza yokken bile elle girilen hassasiyet Chef bağlamına girer
"""

from uuid import uuid4

SID = "a" * 32
SID2 = "b" * 32


def _ic(uid) -> str:
    return f"/user-api/internal/users/{uid}"


async def _tur(user_client, internal_headers, uid, sid=SID, soru="ne yesem", cevap="köfte dene"):
    return await user_client.post(f"{_ic(uid)}/chef-sohbet/{sid}/tur", headers=internal_headers,
                                  json={"soru": soru, "cevap": cevap, "kartlar": "1) Köfte"})


async def test_riza_yokken_hicbir_sey_yazilmaz(user_client, auth_header, internal_headers):
    uid = uuid4()
    baglam = (await user_client.get(f"{_ic(uid)}/chef-baglam", headers=internal_headers)).json()
    assert baglam == {"acik": False, "soruldu": False, "bilgiler": [], "butce": None}

    assert (await _tur(user_client, internal_headers, uid)).status_code == 204
    await user_client.post(f"{_ic(uid)}/chef-defter", headers=internal_headers,
                           json={"tur": "tercih", "metin": "acı sever"})
    h = auth_header(uid)
    assert (await user_client.get("/user-api/chef/sohbetler", headers=h)).json() == []
    assert (await user_client.get("/user-api/chef/defter", headers=h)).json()["bilgiler"] == []

    # "Hayır" dedi: artık soruldu=true ama yine yazılmaz
    await user_client.put("/user-api/chef/hafiza", headers=h, json={"acik": False})
    baglam = (await user_client.get(f"{_ic(uid)}/chef-baglam", headers=internal_headers)).json()
    assert baglam["soruldu"] is True and baglam["acik"] is False


async def test_riza_varken_gecmis_ve_defter_yazilir(user_client, auth_header, internal_headers):
    uid = uuid4(); h = auth_header(uid)
    await user_client.put("/user-api/chef/hafiza", headers=h, json={"acik": True})
    await _tur(user_client, internal_headers, uid, soru="Kordon'da akşam ne yesem")
    await _tur(user_client, internal_headers, uid, soru="ikincisinin menüsü", cevap="mantı var")
    for _ in range(2):                                     # idempotent
        await user_client.post(f"{_ic(uid)}/chef-defter", headers=internal_headers,
                               json={"tur": "tercih", "metin": "Acı sever"})

    sohbetler = (await user_client.get("/user-api/chef/sohbetler", headers=h)).json()
    assert len(sohbetler) == 1 and sohbetler[0]["baslik"].startswith("Kordon")
    assert sohbetler[0]["mesaj_sayisi"] == 4
    mesajlar = (await user_client.get(f"/user-api/chef/sohbetler/{SID}", headers=h)).json()
    assert [m["rol"] for m in mesajlar] == ["kullanici", "asistan", "kullanici", "asistan"]
    assert (await user_client.get("/user-api/chef/sohbetler?q=mantı", headers=h)).json()
    assert (await user_client.get("/user-api/chef/sohbetler?q=lahmacun", headers=h)).json() == []

    defter = (await user_client.get("/user-api/chef/defter", headers=h)).json()
    assert defter["acik"] is True and [b["metin"] for b in defter["bilgiler"]] == ["Acı sever"]
    assert defter["bilgiler"][0]["kaynak"] == "tadim"


async def test_hassasiyeti_yalniz_kullanici_girer(user_client, auth_header, internal_headers):
    """KVKK: alerji gibi bilgiyi Tadım sohbetten çıkaramaz; elle girilen hassasiyet ise rıza
    olmasa bile Chef bağlamına girer (alerjiyi bilip yok saymak tehlikeli olurdu)."""
    uid = uuid4(); h = auth_header(uid)
    r = await user_client.post(f"{_ic(uid)}/chef-defter", headers=internal_headers,
                               json={"tur": "hassasiyet", "metin": "fıstık alerjisi"})
    assert r.status_code == 422
    r = await user_client.post("/user-api/chef/defter", headers=h, json={"tur": "hassasiyet", "metin": "Fıstık alerjim var"})
    assert r.status_code == 201 and r.json()["kaynak"] == "kullanici"
    baglam = (await user_client.get(f"{_ic(uid)}/chef-baglam", headers=internal_headers)).json()
    assert baglam["acik"] is False
    assert baglam["bilgiler"] == [{"tur": "hassasiyet", "metin": "Fıstık alerjim var"}]


async def test_baskasinin_sohbeti_korunur(user_client, auth_header, internal_headers):
    a, b = uuid4(), uuid4()
    for u in (a, b):
        await user_client.put("/user-api/chef/hafiza", headers=auth_header(u), json={"acik": True})
    await _tur(user_client, internal_headers, a, soru="A'nın sorusu")
    # B aynı sohbet_id'ye yazamaz, okuyamaz, silemez
    await _tur(user_client, internal_headers, b, soru="B'nin sızma denemesi")
    assert (await user_client.get(f"/user-api/chef/sohbetler/{SID}", headers=auth_header(b))).status_code == 404
    assert (await user_client.delete(f"/user-api/chef/sohbetler/{SID}", headers=auth_header(b))).status_code == 404
    mesajlar = (await user_client.get(f"/user-api/chef/sohbetler/{SID}", headers=auth_header(a))).json()
    assert all("sızma" not in m["metin"] for m in mesajlar)


async def test_tumunu_sil_ve_kvkk(user_client, auth_header, internal_headers):
    uid = uuid4(); h = auth_header(uid)
    await user_client.put("/user-api/chef/hafiza", headers=h, json={"acik": True})
    await _tur(user_client, internal_headers, uid)
    await _tur(user_client, internal_headers, uid, sid=SID2)
    await user_client.post("/user-api/chef/defter", headers=h, json={"tur": "not", "metin": "öğrenci"})

    assert (await user_client.delete(f"/user-api/chef/sohbetler/{SID2}", headers=h)).status_code == 204
    assert len((await user_client.get("/user-api/chef/sohbetler", headers=h)).json()) == 1

    assert (await user_client.delete("/user-api/chef/hafiza", headers=h)).status_code == 204
    defter = (await user_client.get("/user-api/chef/defter", headers=h)).json()
    assert defter == {"acik": False, "bilgiler": []}
    assert (await user_client.get("/user-api/chef/sohbetler", headers=h)).json() == []

    # KVKK hesap silme yolu da temizler
    await user_client.put("/user-api/chef/hafiza", headers=h, json={"acik": True})
    await _tur(user_client, internal_headers, uid)
    assert (await user_client.delete(f"/user-api/internal/users/{uid}", headers=internal_headers)).status_code == 204
    baglam = (await user_client.get(f"{_ic(uid)}/chef-baglam", headers=internal_headers)).json()
    assert baglam == {"acik": False, "soruldu": False, "bilgiler": [], "butce": None}


async def test_ic_uclar_token_ister(user_client):
    uid = uuid4()
    assert (await user_client.get(f"{_ic(uid)}/chef-baglam")).status_code in (401, 403)
    assert (await _tur(user_client, {}, uid)).status_code in (401, 403)


async def test_yetkisiz_kullanici_ucu_401(user_client):
    assert (await user_client.get("/user-api/chef/defter")).status_code == 401


def test_chef_defter_baglam_metni_hassasiyeti_ayri_ve_kesin():
    from services.chatbot.hafiza import baglam_metni

    m = baglam_metni([{"tur": "tercih", "metin": "acı sever"}, {"tur": "hassasiyet", "metin": "fıstık alerjisi"}])
    assert "acı sever" in m and "KESİNLİKLE" in m and "fıstık" in m.split("HASSASİYETLER")[1]
    assert baglam_metni([]) == ""


async def test_chatbot_hafiza_servisi_yoksa_calisir(chatbot_client, auth_header, monkeypatch):
    """User servisi erişilemezse Chef cevap vermeye devam eder (hafıza best-effort)."""
    from services.chatbot import graph as agent

    async def sahte(soru, konum=None, gecmis=None):
        return {"type": "text", "text": "Merhaba!"}

    monkeypatch.setattr(agent, "sor", sahte)
    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "selam"}, headers=auth_header(uuid4()))
    assert r.status_code == 200 and r.json()["text"] == "Merhaba!"


async def test_butce_modu(user_client, auth_header, internal_headers):
    """#33: varsayılan kapalı/150; açılınca Chef bağlamına üst fiyat girer; aralık dışı 422."""
    uid = uuid4(); h = auth_header(uid)
    assert (await user_client.get("/user-api/users/me/butce", headers=h)).json() == {"acik": False, "ust_fiyat": 150}
    assert (await user_client.put("/user-api/users/me/butce", headers=h, json={"acik": True, "ust_fiyat": 10})).status_code == 422
    r = await user_client.put("/user-api/users/me/butce", headers=h, json={"acik": True, "ust_fiyat": 120})
    assert r.json() == {"acik": True, "ust_fiyat": 120}
    baglam = (await user_client.get(f"{_ic(uid)}/chef-baglam", headers=internal_headers)).json()
    assert baglam["butce"] == 120

    from services.chatbot.hafiza import baglam_metni
    assert "120 TL" in baglam_metni([], 120) and "max_price=120" in baglam_metni([], 120)
    assert baglam_metni([], None) == ""


async def test_butce_veri_katmaninda_zorunlu(monkeypatch):
    """Telefon testi: ≤150 bütçede 260 TL önerildi. list_foods üst fiyatı zorunlu uygular."""
    from services.chatbot import kimlik
    from services.chatbot.repository import menu_repo
    giden = {}

    async def _get(client, yol, params=None):
        giden.update(params or {})
        return [{"food_name": "x"}]
    monkeypatch.setattr(menu_repo, "_get", _get)
    kimlik.butce_ayarla(150)
    try:
        await menu_repo.list_foods(None, siralama="puan", text="balık")
        assert giden["max_price"] == 150
        await menu_repo.list_foods(None, max_price=100)
        assert giden["max_price"] == 100
        assert await menu_repo.list_foods(None, min_price=200) == []
    finally:
        kimlik.butce_ayarla(None)
    giden.clear()
    await menu_repo.list_foods(None, siralama="puan")
    assert giden.get("max_price") is None


async def test_bos_sonuc_butceyi_soyler():
    from services.chatbot import kimlik
    from services.chatbot.tools.common import bos
    assert "bütçe" not in bos("food_list", "Yok.")["note"]
    kimlik.butce_ayarla(150)
    try:
        assert "150 TL" in bos("food_list", "Yok.")["note"]
    finally:
        kimlik.butce_ayarla(None)
