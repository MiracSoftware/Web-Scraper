# -*- coding: utf-8 -*-
"""Daha önce taranan alan adları (loglar/gecmis_kayitlar.json). Yalnızca alan adı ve tarih tutulur."""

import json
import logging
import os
import re
from datetime import date
from urllib.parse import urlparse

import kisiler
from ayarlar import KLASOR

DOSYA = os.path.join(KLASOR, "loglar", "gecmis_kayitlar.json")
# Bu adreslerde firma, alan adında değil yolda ayrışır
PAYLASIMLI = {"sites.google.com", "facebook.com", "instagram.com", "linkedin.com", "linktr.ee"}
_WEB_BASLIKLARI = {"websitesi", "web", "url", "website", "webadresi", "siteadresi"}
gunluk = logging.getLogger("referans")


def anahtar(url: str) -> str:
    """'https://www.Alfa.com.tr/iletisim?x=1' -> 'alfa.com.tr'. Adres değilse boş."""
    url = (url or "").strip()
    if not url or " " in url:
        return ""
    try:
        parca = urlparse(url if "://" in url else "http://" + url)
        alan = (parca.hostname or "").rstrip(".")
        alan = alan.encode("idna").decode("ascii")  # örnek.com == xn--...
    except (ValueError, UnicodeError):
        return ""
    alan = re.sub(r"^www\d?\.", "", alan.lower())
    if "." not in alan:
        return ""
    if alan in PAYLASIMLI:
        alan += parca.path.rstrip("/").lower()
    return alan


def oku() -> dict:
    """{alan adı: tarih}. Bozuk dosya silinmez, .bozuk adıyla saklanır."""
    try:
        with open(DOSYA, encoding="utf-8") as f:
            return dict(json.load(f)["alanlar"])
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError):
        os.replace(DOSYA, DOSYA[:-5] + ".bozuk.json")
        gunluk.warning("gecmis_kayitlar.json okunamadı, .bozuk.json olarak saklandı")
        return {}


def ekle(urller) -> int:
    """Yeni alan adlarını yazar; kaç tanesinin yeni olduğunu döndürür."""
    veri = oku()
    yeni = {a for a in map(anahtar, urller) if a and a not in veri}
    if yeni:
        veri.update(dict.fromkeys(sorted(yeni), date.today().isoformat()))
        os.makedirs(os.path.dirname(DOSYA), exist_ok=True)
        gecici = DOSYA + ".tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump({"surum": 1, "alanlar": veri}, f, ensure_ascii=False, indent=1)
        os.replace(gecici, DOSYA)  # yarım yazılmış dosya kalmaz
    return len(yeni)


def dosyadan(yol: str, gecerli_durumlar) -> list:
    """XLSX/CSV'deki web adresi sütununu döndürür. Durum sütunu varsa yalnızca taranmış satırlar."""
    tablo = kisiler._tablo(yol)
    basliklar = [re.sub(r"[^a-z]", "", kisiler.sade(str(b or ""))) for b in (tablo[0] if tablo else [])]
    web = next((i for i, b in enumerate(basliklar) if b in _WEB_BASLIKLARI), None)
    if web is None:
        raise ValueError("Dosyanın ilk satırında 'Web sitesi' sütunu olmalı.")
    durum = basliklar.index("durum") if "durum" in basliklar else None
    urller = []
    for satir in tablo[1:]:
        deger = str(satir[web] or "").strip() if web < len(satir) else ""
        d = str(satir[durum] or "").strip() if durum is not None and durum < len(satir) else ""
        if deger and (not d or d in gecerli_durumlar):
            urller.append(deger)
    return urller
