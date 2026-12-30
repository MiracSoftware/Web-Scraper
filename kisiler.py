# -*- coding: utf-8 -*-
"""İzinli kişi listesi (CRM kaydı, form, kartvizit): okur ve firmalarla yalnızca alan adından eşleştirir.

Kişi araması ya da adres tahmini yapılmaz; liste diske ayrıca kaydedilmez."""

import csv
import io
import re

import tldextract

from bulucu import sade

SUTUNLAR = ["Kişi E-postası", "Kişi Ad Soyad", "Kişi Görevi", "İzin Kaynağı"]
ESLESMEYEN_SUTUNLARI = SUTUNLAR + ["Neden"]
BOS_IZIN = "⚠ İZİN KAYNAĞI BOŞ"
YOK = "(yok)"
AYIRICI = " ; "  # bir firmada birden çok kişi: dört sütunda aynı sırayla

_alan_cozucu = tldextract.TLDExtract(suffix_list_urls=())  # ağ erişimi olmadan
# Bu alan adları bir firmaya ait değildir; üzerinden eşleştirme yapılmaz
ORTAK = {"gmail.com", "hotmail.com", "hotmail.com.tr", "outlook.com", "outlook.com.tr", "yahoo.com",
         "yahoo.com.tr", "icloud.com", "live.com", "msn.com", "yandex.com", "yandex.com.tr", "proton.me",
         "protonmail.com", "mynet.com", "windowslive.com", "facebook.com", "instagram.com", "linkedin.com",
         "google.com", "business.site", "wixsite.com", "wordpress.com", "blogspot.com", "blogspot.com.tr",
         "weebly.com", "linktr.ee"}
_BASLIKLAR = {
    "eposta": {"eposta", "email", "mail", "epostaadresi", "emailadresi", "mailadresi", "kisieposta",
               "kisiepostasi", "kisiseleposta", "kisiselmail"},
    "ad": {"adsoyad", "adisoyadi", "adsoyadi", "ad", "adi", "isim", "fullname", "name", "kisiadsoyad"},
    "soyad": {"soyad", "soyadi", "surname"},
    "gorev": {"gorev", "gorevi", "unvan", "unvani", "rol", "pozisyon", "title", "kisigorevi"},
    "izin": {"izinkaynagi", "rizakaynagi", "onaykaynagi"},
}
_GECERSIZ_IZIN = {"", "-", "?", "yok", "hayir", "bilinmiyor", "bos", sade(BOS_IZIN)}


def alan(metin: str) -> str:
    """Web adresi ya da e-posta alan adından kayıtlı alan adı: mail.ornek.com.tr -> ornek.com.tr"""
    e = _alan_cozucu(metin)
    return f"{e.domain}.{e.suffix}".lower() if e.domain and e.suffix else ""


def maskele(adres: str) -> str:
    ad, _, sunucu = adres.partition("@")
    return f"{ad[:1]}***@{sunucu}" if sunucu else "***"


def _tablo(yol: str) -> list:
    if yol.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        kitap = load_workbook(yol, read_only=True, data_only=True)
        try:
            return [list(r) for r in kitap.worksheets[0].iter_rows(values_only=True)]
        finally:
            kitap.close()
    with open(yol, "rb") as f:
        ham = f.read()
    try:
        metin = ham.decode("utf-8-sig")
    except UnicodeDecodeError:
        metin = ham.decode("cp1254")  # Türkçe Excel'in eski CSV kodlaması
    ilk = metin.split("\n", 1)[0]
    return list(csv.reader(io.StringIO(metin), delimiter=max(";,\t", key=ilk.count)))


def temizle(deger) -> str:
    """Hücreyi formüle çevirebilecek baştaki = + - @ işaretlerini ve kontrol karakterlerini atar."""
    metin = re.sub(r"[\x00-\x1f]", " ", "" if deger is None else str(deger))
    return re.sub(r"^[\s=+\-@＝＋－＠]+", "", metin).rstrip()


def _temiz(deger) -> str:
    if deger is None:
        return ""
    metin = " ".join(str(deger).replace(";", ",").split())  # ';' kişileri ayırmak için kullanılır
    return temizle(metin)[:200]


def oku(yol: str) -> list:
    """Kişiler: {eposta, ad, gorev, izin}. Aynı adres bir kez alınır (izin kaynağı dolu olan kalır)."""
    tablo = _tablo(yol)
    sira = {}
    for no, baslik in enumerate(tablo[0] if tablo else []):
        anahtar = re.sub(r"[^a-z]", "", sade(str(baslik or "")))
        for alan_, adlar in _BASLIKLAR.items():
            if anahtar in adlar:
                sira.setdefault(alan_, no)
    if "eposta" not in sira:
        raise ValueError("Dosyanın ilk satırında 'E-posta' başlıklı bir sütun olmalı.")

    kisiler = {}
    for satir in tablo[1:]:
        h = {a: _temiz(satir[i]) if i < len(satir) else "" for a, i in sira.items()}
        eposta = h["eposta"].lower().removeprefix("mailto:")
        if not eposta:
            continue
        izin = h.get("izin", "")
        kisi = {"eposta": eposta, "ad": " ".join(x for x in (h.get("ad"), h.get("soyad")) if x),
                "gorev": h.get("gorev", ""), "izin": "" if sade(izin) in _GECERSIZ_IZIN else izin}
        if eposta not in kisiler or (kisi["izin"] and not kisiler[eposta]["izin"]):
            kisiler[eposta] = kisi
    return list(kisiler.values())


def _adres_alani(eposta: str) -> str:
    return alan(eposta.rsplit("@", 1)[1]) if re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,.]+", eposta) else ""


def harita(kisiler: list) -> dict:
    """alan adı -> o alan adındaki kişiler (ortak sağlayıcılar hariç)."""
    sonuc = {}
    for kisi in kisiler:
        a = _adres_alani(kisi["eposta"])
        if a and a not in ORTAK:
            sonuc.setdefault(a, []).append(kisi)
    return sonuc


def _hucreler(kisiler: list) -> dict:
    return {"Kişi E-postası": AYIRICI.join(k["eposta"] for k in kisiler),
            "Kişi Ad Soyad": AYIRICI.join(k["ad"] or YOK for k in kisiler),
            "Kişi Görevi": AYIRICI.join(k["gorev"] or YOK for k in kisiler),
            "İzin Kaynağı": AYIRICI.join(k["izin"] or BOS_IZIN for k in kisiler)}


def satir_alanlari(satir: dict, alan_haritasi: dict) -> dict:
    bulunan = alan_haritasi.get(alan(satir.get("Web sitesi", "")), [])
    return _hucreler(bulunan) if bulunan else dict.fromkeys(SUTUNLAR, "")


def eslestir(kisiler: list, satirlar: list, tum_satirlar: list = ()):
    """(kişi sütunları eklenmiş satır kopyaları, eşleşmeyen kişi satırları) döndürür.
    tum_satirlar: tablodaki her şey; dışarıda bırakılan firmaya ait kişileri ayırt etmek için."""
    alanlar = harita(kisiler)
    yeni = [{**s, **satir_alanlari(s, alanlar)} for s in satirlar]
    yazilan = {alan(s.get("Web sitesi", "")) for s in satirlar}
    tabloda = {alan(s.get("Web sitesi", "")) for s in tum_satirlar}
    eslesmeyen = []
    for kisi in kisiler:
        a = _adres_alani(kisi["eposta"])
        if not a:
            neden = "Geçersiz e-posta"
        elif a in ORTAK:
            neden = "Genel e-posta sağlayıcısı; firmaya bağlanamaz"
        elif a in yazilan:
            continue
        elif a in tabloda:
            neden = "Firma bu dışa aktarıma dahil değil (doğrulanmadı ya da filtrelendi)"
        else:
            neden = "Bu alan adında firma bulunamadı"
        eslesmeyen.append({**_hucreler([kisi]), "Neden": neden})
    return yeni, eslesmeyen


def sutunlara_ekle(sutunlar: list) -> list:
    """Kişi sütunları kurumsal e-postanın hemen altına (yoksa Durum'dan sonraya) girer."""
    yer = sutunlar.index("E-posta" if "E-posta" in sutunlar else "Durum") + 1
    return sutunlar[:yer] + SUTUNLAR + sutunlar[yer:]
