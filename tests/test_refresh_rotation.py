"""
C4 — refresh token rotation + yeniden kullanım (çalıntı) tespiti.

Sınanan davranışlar:
  - her yenilemede YENİ refresh token gelir ve eskisi geçersizleşir
  - harcanmış token, ardılı KULLANILDIKTAN sonra gelirse TÜM oturumlar kapanır
  - #20: harcanmış token kısa pencerede ve ardılı kullanılmadan gelirse (kaybolan yanıt
    tekrarı) AYNI ardıl döner, oturumlar kapanmaz
  - normal çıkış bu alarmı TETİKLEMEZ (kritik ayrım)
  - /auth/logout-all tüm cihazları düşürür
"""

PASSWORD = "gizli123"


async def kayit_ol_ve_giris_yap(client, sent_mails, email: str) -> dict:
    await client.post(
        "/auth/register", json={"email": email, "password": PASSWORD, "role": "user"}
    )
    code = sent_mails[-1][1]
    await client.post("/auth/verify", json={"email": email, "code": code, "password": PASSWORD})
    resp = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return resp.json()


# ---------------------------------------------------------------------------
# rotasyon
# ---------------------------------------------------------------------------
async def test_refresh_yeni_refresh_token_da_doner(auth_client, sent_mails):
    """C4'ün mobili ilgilendiren tek farkı: yanıtta artık refresh_token da var."""
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "rot1@ornek.com")

    resp = await auth_client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )

    assert resp.status_code == 200
    body = resp.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["refresh_token"] != tokens["refresh_token"]   # gerçekten YENİ


async def test_eski_refresh_token_gecersizlesir(auth_client, sent_mails):
    """Ardıl kullanıldıktan sonra öncül artık hiçbir şey açamaz.

    (#20'den önce bu test öncülü HEMEN tekrar gönderiyordu; o artık kaybolan yanıt
    tekrarı sayılıyor ve aynı ardılı döndürüyor — bkz. test_kayip_yanit_* testleri.)
    """
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "rot2@ornek.com")
    eski = tokens["refresh_token"]

    ardil = (await auth_client.post("/auth/refresh", json={"refresh_token": eski})).json()["refresh_token"]
    await auth_client.post("/auth/refresh", json={"refresh_token": ardil})     # ardıl kullanıldı
    tekrar = await auth_client.post("/auth/refresh", json={"refresh_token": eski})

    assert tekrar.status_code == 401


async def test_yeni_refresh_token_calisir_zincirleme(auth_client, sent_mails):
    """Arka arkaya birkaç yenileme kesintisiz sürmeli (uygulama 15 dk'da bir yapacak)."""
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "rot3@ornek.com")
    refresh = tokens["refresh_token"]

    for _ in range(3):
        resp = await auth_client.post("/auth/refresh", json={"refresh_token": refresh})
        assert resp.status_code == 200
        refresh = resp.json()["refresh_token"]      # her turda yenisiyle devam


# ---------------------------------------------------------------------------
# yeniden kullanım = çalıntı sinyali
# ---------------------------------------------------------------------------
async def test_harcanmis_token_tekrar_gelirse_tum_oturumlar_kapanir(auth_client, sent_mails):
    """Senaryo: hırsız refresh token'ın bir kopyasını aldı.

    Meşru uygulama bir kez yeniledi (kopya harcandı). Hırsız aynı kopyayla gelince
    sistem iki sahibi fark eder ve HER İKİSİNİ de dışarı atar — hırsız şifreyi
    bilmediği için geri giremez, kullanıcı girebilir.
    """
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "calinti@ornek.com")
    calinan = tokens["refresh_token"]

    # meşru kullanıcı yeniler → yeni token alır, çalınan kopya harcanır; bir sonraki
    # yenilemede ardılı da kullanır (uygulamanın normal 15 dk'lık döngüsü)
    ara = (await auth_client.post(
        "/auth/refresh", json={"refresh_token": calinan}
    )).json()["refresh_token"]
    mesru = (await auth_client.post(
        "/auth/refresh", json={"refresh_token": ara}
    )).json()["refresh_token"]

    # hırsız harcanmış kopyayla dener
    hirsiz = await auth_client.post("/auth/refresh", json={"refresh_token": calinan})
    assert hirsiz.status_code == 401

    # meşru kullanıcının SAĞLAM token'ı da artık geçersiz (tüm oturumlar kapandı)
    kurban = await auth_client.post("/auth/refresh", json={"refresh_token": mesru})
    assert kurban.status_code == 401

    # ama şifresiyle tekrar girebilir
    yeniden = await auth_client.post(
        "/auth/login", json={"email": "calinti@ornek.com", "password": PASSWORD}
    )
    assert yeniden.status_code == 200


async def test_normal_cikis_calinti_alarmini_tetiklemez(auth_client, sent_mails):
    """KRİTİK AYRIM: logout edilen token'ın tekrar gelmesi hırsızlık DEĞİLDİR.

    Bu yüzden logout satırı siler, 'harcandı' diye işaretlemez. Aksi halde iki
    cihazdan birinde çıkış yapan kullanıcı, diğer cihazını da kaybederdi.
    """
    ilk = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "cikis@ornek.com")
    ikinci = (await auth_client.post(
        "/auth/login", json={"email": "cikis@ornek.com", "password": PASSWORD}
    )).json()

    # 1. cihaz çıkış yapar, sonra eski token'ıyla tekrar dener
    await auth_client.post("/auth/logout", json={"refresh_token": ilk["refresh_token"]})
    tekrar = await auth_client.post(
        "/auth/refresh", json={"refresh_token": ilk["refresh_token"]}
    )
    assert tekrar.status_code == 401          # kendisi geçersiz

    # 2. cihaz ETKİLENMEMELİ
    diger = await auth_client.post(
        "/auth/refresh", json={"refresh_token": ikinci["refresh_token"]}
    )
    assert diger.status_code == 200


# ---------------------------------------------------------------------------
# logout-all
# ---------------------------------------------------------------------------
async def test_logout_all_tum_cihazlari_dusurur(auth_client, sent_mails):
    """'Telefonumu kaybettim' düğmesi: bir cihazdan çağır, hepsi kapansın."""
    cihaz1 = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "hepsi@ornek.com")
    cihaz2 = (await auth_client.post(
        "/auth/login", json={"email": "hepsi@ornek.com", "password": PASSWORD}
    )).json()

    resp = await auth_client.post(
        "/auth/logout-all",
        headers={"Authorization": f"Bearer {cihaz1['access_token']}"},
    )
    assert resp.status_code == 200

    for cihaz in (cihaz1, cihaz2):
        r = await auth_client.post(
            "/auth/refresh", json={"refresh_token": cihaz["refresh_token"]}
        )
        assert r.status_code == 401


async def test_logout_all_token_ister(auth_client):
    """Kimliksiz çağrılamaz — başkasının oturumlarını kapatmak mümkün olmamalı."""
    resp = await auth_client.post("/auth/logout-all")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# #20 — kaybolan yanıt tekrarı (test raporu 2026-11-24)
# ---------------------------------------------------------------------------
async def test_kayip_yanit_tekrari_ayni_ardili_doner(auth_client, sent_mails):
    """Rotasyon sunucuda oldu ama yanıt istemciye ulaşmadı; istemci aynı öncülü tekrarlar.
    Oturumlar KAPANMAZ ve dönen token ilk denemedekiyle AYNIDIR (yeni zincir açılmaz)."""
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "kayip1@ornek.com")
    oncul = tokens["refresh_token"]

    ilk = await auth_client.post("/auth/refresh", json={"refresh_token": oncul})   # yanıt "kayboldu"
    tekrar = await auth_client.post("/auth/refresh", json={"refresh_token": oncul})

    assert ilk.status_code == 200 and tekrar.status_code == 200
    assert tekrar.json()["refresh_token"] == ilk.json()["refresh_token"]

    # istemci dönen ardılla normal devam edebilir
    devam = await auth_client.post("/auth/refresh", json={"refresh_token": tekrar.json()["refresh_token"]})
    assert devam.status_code == 200


async def test_kayip_yanit_tekrari_pencere_disinda_calinti_sayilir(auth_client, sent_mails):
    from services.auth import db
    from services.auth.security import hash_token

    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "kayip2@ornek.com")
    oncul = tokens["refresh_token"]
    ardil = (await auth_client.post("/auth/refresh", json={"refresh_token": oncul})).json()["refresh_token"]

    # rotasyon 10 dk önce olmuş gibi
    await db.get_pool().execute(
        "UPDATE refresh_tokens SET rotated_at = now() - interval '10 minutes' WHERE token_hash = $1",
        hash_token(oncul),
    )
    tekrar = await auth_client.post("/auth/refresh", json={"refresh_token": oncul})
    assert tekrar.status_code == 401
    # tüm oturumlar kapandı → ardıl da geçersiz
    assert (await auth_client.post("/auth/refresh", json={"refresh_token": ardil})).status_code == 401


async def test_kayip_yanit_tekrari_logout_sonrasi_calismaz(auth_client, sent_mails):
    """Ardıl çıkışla silindiyse öncülün tekrarı yeni oturum açamaz."""
    tokens = await kayit_ol_ve_giris_yap(auth_client, sent_mails, "kayip3@ornek.com")
    oncul = tokens["refresh_token"]
    ardil = (await auth_client.post("/auth/refresh", json={"refresh_token": oncul})).json()["refresh_token"]
    await auth_client.post("/auth/logout", json={"refresh_token": ardil})

    tekrar = await auth_client.post("/auth/refresh", json={"refresh_token": oncul})
    assert tekrar.status_code == 401
