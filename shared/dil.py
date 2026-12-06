"""Yanıt dili (Accept-Language) desteği.

Mobil uygulama her isteğe cihaz dilini `Accept-Language` başlığıyla ekler.
Bu modül iki iş yapar:

1. `DilMiddleware` isteğin dilini bir ContextVar'a yazar; servis kodu
   `istek_dili()` ile okuyabilir (ör. Chef'in cevap dili).
2. Dil İngilizceyse, JSON yanıtlardaki `detail` / `message` / `mesaj`
   alanlarında geçen bilinen Türkçe metinleri İngilizce karşılığıyla değiştirir.
   Böylece her `HTTPException` tek tek elden geçirilmeden çevrilir.
   Sözlükte olmayan metin olduğu gibi kalır (Türkçe).

Varsayılan dil Türkçedir; başlık yoksa hiçbir şey değişmez.
"""
from __future__ import annotations

import json
import re
from contextvars import ContextVar

from shared.dil_sozluk import DESENLER, SOZLUK

_dil: ContextVar[str] = ContextVar("istek_dili", default="tr")

DESTEKLENEN = ("tr", "en")
_ALANLAR = ("detail", "message", "mesaj")
_MAKS_GOVDE = 256 * 1024
_DESEN_RE = [(re.compile(d), k) for d, k in DESENLER]


def istek_dili() -> str:
    """Geçerli isteğin dili: "tr" ya da "en"."""
    return _dil.get()


def dil_coz(baslik: str | None) -> str:
    """Accept-Language başlığından desteklenen ilk dili seçer (q değerleri sırasıyla)."""
    if not baslik:
        return "tr"
    adaylar = []
    for i, parca in enumerate(baslik.split(",")):
        parca = parca.strip()
        if not parca:
            continue
        etiket, _, param = parca.partition(";")
        q = 1.0
        if param.strip().startswith("q="):
            try:
                q = float(param.strip()[2:])
            except ValueError:
                q = 0.0
        adaylar.append((-q, i, etiket.strip().lower().split("-")[0]))
    for _, _, d in sorted(adaylar):
        if d in DESTEKLENEN:
            return d
    return "tr"


def cevir(metin: str, dil: str | None = None) -> str:
    """Bilinen Türkçe metni hedef dile çevirir; bilinmiyorsa aynen döner."""
    if (dil or istek_dili()) != "en" or not isinstance(metin, str):
        return metin
    if metin in SOZLUK:
        return SOZLUK[metin]
    for desen, kalip in _DESEN_RE:
        m = desen.fullmatch(metin)
        if m:
            return kalip.format(*m.groups())
    return metin


def _govdeyi_cevir(veri):
    degisti = False
    if isinstance(veri, dict):
        for alan in _ALANLAR:
            v = veri.get(alan)
            if isinstance(v, str):
                yeni = cevir(v, "en")
                if yeni != v:
                    veri[alan] = yeni
                    degisti = True
    return degisti


class DilMiddleware:
    """Saf ASGI middleware: dili ayarlar, İngilizce isteklerde JSON mesajlarını çevirir."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        baslik = None
        for k, v in scope.get("headers") or []:
            if k == b"accept-language":
                baslik = v.decode("latin-1")
                break
        dil = dil_coz(baslik)
        jeton = _dil.set(dil)
        try:
            if dil != "en":
                await self.app(scope, receive, send)
                return
            await self.app(scope, receive, _CeviriGonderici(send))
        finally:
            _dil.reset(jeton)


class _CeviriGonderici:
    """Yanıt JSON ise gövdeyi biriktirip mesaj alanlarını çevirir; değilse olduğu gibi geçirir."""

    def __init__(self, send):
        self.send = send
        self.baslangic = None
        self.parcalar: list[bytes] = []
        self.boyut = 0
        self.gecir = False

    async def __call__(self, mesaj):
        if mesaj["type"] == "http.response.start":
            basliklar = dict((k.lower(), v) for k, v in mesaj.get("headers") or [])
            tur = basliklar.get(b"content-type", b"")
            if not tur.startswith(b"application/json") or basliklar.get(b"content-encoding"):
                self.gecir = True
                await self.send(mesaj)
                return
            self.baslangic = mesaj
            return
        if mesaj["type"] != "http.response.body" or self.gecir:
            await self.send(mesaj)
            return
        self.parcalar.append(mesaj.get("body", b""))
        self.boyut += len(self.parcalar[-1])
        if self.boyut > _MAKS_GOVDE:
            # Büyük gövde: çevirmeden aynen gönder.
            self.gecir = True
            await self.send(self.baslangic)
            await self.send({"type": "http.response.body", "body": b"".join(self.parcalar),
                             "more_body": mesaj.get("more_body", False)})
            return
        if mesaj.get("more_body"):
            return
        govde = b"".join(self.parcalar)
        try:
            veri = json.loads(govde)
            if _govdeyi_cevir(veri):
                govde = json.dumps(veri, ensure_ascii=False).encode("utf-8")
        except (ValueError, UnicodeDecodeError):
            pass
        basliklar = [(k, v) for k, v in self.baslangic.get("headers") or [] if k.lower() != b"content-length"]
        basliklar.append((b"content-length", str(len(govde)).encode()))
        await self.send({**self.baslangic, "headers": basliklar})
        await self.send({"type": "http.response.body", "body": govde})
