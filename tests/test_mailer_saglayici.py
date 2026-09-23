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

    def sahte_smtp(konu, metin, alici):
        gonderilen.update(konu=konu, alici=alici)

    monkeypatch.setattr(mailer.settings, "mail_saglayici", "smtp")
    monkeypatch.setitem(mailer.TASIYICILAR, "smtp", sahte_smtp)

    mailer.send_welcome_email("alici@ornek.test")

    assert gonderilen["alici"] == "alici@ornek.test"
    assert "Hoş Geldin" in gonderilen["konu"]
