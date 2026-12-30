# -*- coding: utf-8 -*-
"""Arayüz ve komut satırının ortak ayarları (ayarlar.json) ve hata günlüğü."""

import json
import logging
import os
import re
from logging.handlers import RotatingFileHandler

KLASOR = os.path.dirname(os.path.abspath(__file__))
DOSYA = os.path.join(KLASOR, "ayarlar.json")
GUNLUK_DOSYASI = os.path.join(KLASOR, "loglar", "uygulama.log")
PRESET_DOSYASI = os.path.join(KLASOR, "presetler.json")

# Silinemeyen hazır profiller. Profilde olmayan alan ekrandaki haliyle kalır.
HAZIR_PRESETLER = {
    "İcra Büroları - Tam Tarama": {
        "kategori": "İcra / tahsilat hukuk bürosu", "kelimeler": "", "departman": "", "icra_filtre": True,
        "moduller": ["web", "eposta", "departman", "sabit", "cep", "sosyal"]},
    "Sadece Web Sitesi": {"moduller": ["web"]},
}


def _ham() -> dict:
    try:
        with open(DOSYA, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _yaz_ham(veri: dict) -> None:
    with open(DOSYA, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=2)


def yol_coz(yol: str) -> str:
    """Kayıtlı yolu bulur; klasör taşındıysa yeni konumdaki dosyayı döndürür. Bulamazsa boş."""
    if not yol:
        return ""
    tam = yol if os.path.isabs(yol) else os.path.join(KLASOR, yol)
    if os.path.exists(tam):
        return os.path.normpath(tam)
    parcalar = [p for p in re.split(r"[\\/]", yol) if p]
    if len(parcalar) >= 2:
        ust, ad = parcalar[-2].lower(), parcalar[-1]
        if ust == "listeler":
            aday = os.path.join(KLASOR, "listeler", ad)
        elif ust == os.path.basename(KLASOR).lower():
            aday = os.path.join(KLASOR, ad)
        else:
            return ""
        if os.path.exists(aday):
            return aday
    return ""


def _goreli(yol: str) -> str:
    """Proje klasörünün içindeki yollar göreli saklanır; klasör taşınınca bozulmaz."""
    try:
        goreli = os.path.relpath(yol, KLASOR)
    except ValueError:  # farklı sürücü
        return yol
    return yol if goreli.startswith("..") else goreli


def oku() -> dict:
    """Ayarları tam yollarla döndürür; eskimiş yolları dosyada da günceller."""
    veri = _ham()
    dosyalar = dict(veri.get("son_dosyalar") or {})
    if veri.get("son_dosya"):
        dosyalar.setdefault("txt", veri["son_dosya"])
    cozulen = {tur: yol_coz(yol) for tur, yol in dosyalar.items()}
    yeni = {tur: _goreli(cozulen[tur]) if cozulen[tur] else yol for tur, yol in dosyalar.items()}
    if veri and (yeni != veri.get("son_dosyalar") or yeni.get("txt", "") != veri.get("son_dosya", "")):
        try:
            _yaz_ham({**veri, "son_dosyalar": yeni, "son_dosya": yeni.get("txt", "")})
        except OSError:
            logging.getLogger("referans").warning("ayarlar.json güncellenemedi")
    veri["son_dosyalar"] = {tur: yol for tur, yol in cozulen.items() if yol}
    veri["son_dosya"] = cozulen.get("txt", "")
    return veri


def yaz(son_dosyalar: dict = None, **degisen) -> None:
    veri = {**_ham(), **degisen}
    if son_dosyalar is not None:
        dosyalar = {**(veri.get("son_dosyalar") or {}), **{t: _goreli(y) for t, y in son_dosyalar.items()}}
        veri["son_dosyalar"] = dosyalar
        veri["son_dosya"] = dosyalar.get("txt", "")
    _yaz_ham(veri)


def gunluk_kur() -> None:
    """loglar/uygulama.log. E-posta, telefon ve API anahtarı günlüğe yazılmaz."""
    gunluk = logging.getLogger("referans")
    if gunluk.handlers:
        return
    os.makedirs(os.path.dirname(GUNLUK_DOSYASI), exist_ok=True)
    isleyici = RotatingFileHandler(GUNLUK_DOSYASI, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    isleyici.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    gunluk.addHandler(isleyici)
    gunluk.setLevel(logging.INFO)


def _kullanici_presetleri() -> dict:
    try:
        with open(PRESET_DOSYASI, encoding="utf-8") as f:
            veri = json.load(f)
        return veri if isinstance(veri, dict) else {}
    except OSError:
        return {}
    except ValueError:  # bozuk dosyanın üzerine yazıp profilleri kaybetmeyelim
        os.replace(PRESET_DOSYASI, PRESET_DOSYASI[:-5] + ".bozuk.json")
        logging.getLogger("referans").warning("presetler.json okunamadı, presetler.bozuk.json yapıldı")
        return {}


def presetler() -> dict:
    return {**HAZIR_PRESETLER, **_kullanici_presetleri()}


def _preset_yaz(veri: dict) -> None:
    with open(PRESET_DOSYASI, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=2)


def preset_kaydet(ad: str, icerik: dict) -> None:
    _preset_yaz({**_kullanici_presetleri(), ad: icerik})


def preset_sil(ad: str) -> bool:
    """Kullanıcı profilini siler; hazır profil silinemez (False)."""
    veri = _kullanici_presetleri()
    if ad not in veri:
        return False
    del veri[ad]
    _preset_yaz(veri)
    return True
