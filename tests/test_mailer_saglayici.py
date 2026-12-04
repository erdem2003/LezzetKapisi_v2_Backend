"""
Mail taşıyıcı seçimi (MAIL_SAGLAYICI) — smtp | brevo.

NEDEN: Render giden SMTP portlarını (25/465/587) kapatıyor; orada `smtplib`
bağlantısı "Network is unreachable" ile ölür. Bu yüzden mail worker'a 443
üzerinden çalışan bir HTTP taşıyıcısı (Brevo) eklendi. Bu testler, taşıyıcı
seçiminin ve Brevo isteğinin biçiminin bozulmadığını koruyor.

Ağa çıkılmaz: requests.post ve smtplib.SMTP yerine sahte nesne konur.
"""

import pytest

from workers.mail_worker import mailer


class _SahteYanit:
    def __init__(self, status_code=201, text="ok"):
        self.status_code = status_code
        self.text = text


def test_brevo_dogru_govdeyi_gonderir(monkeypatch):
    cagrilar = {}

    def sahte_post(url, headers=None, json=None, timeout=None):
        cagrilar.update(url=url, headers=headers, govde=json)
        return _SahteYanit()

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "test-anahtar")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(mailer.requests, "post", sahte_post)

    mailer.send_verification_email("alici@ornek.test", "123456")

    assert cagrilar["url"] == mailer.BREVO_URL
    assert cagrilar["headers"]["api-key"] == "test-anahtar"
    assert cagrilar["govde"]["to"] == [{"email": "alici@ornek.test"}]
    assert cagrilar["govde"]["sender"]["email"] == "gonderen@ornek.test"
    # Kod mail metninde geçmeli — kullanıcı onu okuyacak.
    assert "123456" in cagrilar["govde"]["textContent"]


def test_brevo_hata_kodunda_exception_atar(monkeypatch):
    """4xx/5xx sessizce yutulmaz: iş ACK'lenmemeli ki retry/DLQ devreye girsin."""
    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "test-anahtar")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(
        mailer.requests, "post",
        lambda *a, **k: _SahteYanit(status_code=401, text="unauthorized"),
    )

    with pytest.raises(RuntimeError, match="Brevo gonderim hatasi 401"):
        mailer.send_welcome_email("alici@ornek.test")


def test_brevo_anahtarsiz_calismaz(monkeypatch):
    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    monkeypatch.setattr(mailer.settings, "brevo_api_key", None)

    with pytest.raises(RuntimeError, match="BREVO_API_KEY"):
        mailer.send_verification_email("alici@ornek.test", "123456")


def test_bilinmeyen_saglayici_reddedilir(monkeypatch):
    monkeypatch.setattr(mailer.settings, "mail_saglayici", "guvercin")

    with pytest.raises(RuntimeError, match="Bilinmeyen MAIL_SAGLAYICI"):
        mailer.send_verification_email("alici@ornek.test", "123456")


def test_varsayilan_smtp_kalir(monkeypatch):
    """Env verilmezse davranış eskisi gibi: compose ve K8s etkilenmez."""
    gonderilen = {}

    def sahte_smtp(konu, metin, alici, html=None):
        gonderilen.update(konu=konu, alici=alici)

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "smtp")
    monkeypatch.setitem(mailer.TASIYICILAR, "smtp", sahte_smtp)

    mailer.send_welcome_email("alici@ornek.test")

    assert gonderilen["alici"] == "alici@ornek.test"
    assert "Hoş Geldin" in gonderilen["konu"]


# --- HTML gövde (Tasarım A "Servis Tepsisi") ---------------------------------
def test_brevo_dogrulama_mailine_html_ekler(monkeypatch):
    """Doğrulama maili düz metin + HTML gider; HTML'de kodun her rakamı kutuda."""
    cagrilar = {}

    def sahte_post(url, headers=None, json=None, timeout=None):
        cagrilar.update(govde=json)
        return _SahteYanit()

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "test-anahtar")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(mailer.requests, "post", sahte_post)

    mailer.send_verification_email("alici@ornek.test", "482913")

    html = cagrilar["govde"]["htmlContent"]
    assert "482913" in cagrilar["govde"]["textContent"]   # yedek metin korunur
    assert "{{" not in html                                # yer tutucu kalmadı
    assert html.count('class="rakam"') == 6
    assert "Doğrulama kodu 482913" in html


def test_hos_geldin_maili_html_gondermez(monkeypatch):
    cagrilar = {}

    def sahte_post(url, headers=None, json=None, timeout=None):
        cagrilar.update(govde=json)
        return _SahteYanit()

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "test-anahtar")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(mailer.requests, "post", sahte_post)

    mailer.send_welcome_email("alici@ornek.test")

    assert "htmlContent" not in cagrilar["govde"]


def test_maskot_url_varsa_gorsel_basilir(monkeypatch):
    monkeypatch.setattr(mailer.settings, "mail_maskot_url", "https://cdn.ornek.test/tadim.png")
    html = mailer.dogrulama_html("123456")
    assert '<img src="https://cdn.ornek.test/tadim.png"' in html


def test_brevo_url_yoksa_gorsel_basilmaz(monkeypatch):
    monkeypatch.setattr(mailer.settings, "mail_maskot_url", "")
    monkeypatch.setattr(mailer.settings, "mail_saglayici", "brevo")
    assert "<img" not in mailer.dogrulama_html("123456")


def test_smtp_url_yoksa_maskot_cid_ile_gomulur(monkeypatch):
    gonderilen = {}

    class SahteSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, msg): gonderilen["msg"] = msg

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "smtp")
    monkeypatch.setattr(mailer.settings, "mail_maskot_url", "")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(mailer.smtplib, "SMTP", SahteSMTP)

    mailer.send_verification_email("alici@ornek.test", "482913")

    msg = gonderilen["msg"]
    html_parca = msg.get_payload()[1]
    assert html_parca.get_content_type() == "multipart/related"
    gorsel = [p for p in html_parca.iter_parts() if p.get_content_type() == "image/png"]
    assert len(gorsel) == 1 and gorsel[0]["Content-ID"] == "<tadim>"
    assert 'src="cid:tadim"' in html_parca.get_payload()[0].get_content()


def test_kod_html_kacislanir(monkeypatch):
    monkeypatch.setattr(mailer.settings, "mail_maskot_url", "")
    html = mailer.dogrulama_html("<b>1")
    assert "<b>1" not in html and "&lt;b&gt;1" in html


def test_smtp_multipart_alternative_kurar(monkeypatch):
    gonderilen = {}

    class SahteSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, msg): gonderilen["msg"] = msg

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "smtp")
    monkeypatch.setattr(mailer.settings, "mail_gonderen", "gonderen@ornek.test")
    monkeypatch.setattr(mailer.smtplib, "SMTP", SahteSMTP)

    mailer.send_verification_email("alici@ornek.test", "482913")

    msg = gonderilen["msg"]
    assert msg.get_content_type() == "multipart/alternative"
    turler = [p.get_content_type() for p in msg.iter_parts()]
    assert turler[0] == "text/plain"
    assert turler[1] in ("text/html", "multipart/related")   # maskot gömülüyse related
