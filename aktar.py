# -*- coding: utf-8 -*-
"""Sonuçları TXT, CSV veya XLSX olarak yeni dosyaya yazar ya da mevcut dosyanın altına ekler.

Satırlar {sütun adı: değer} sözlükleridir; sütunlar seçili modüllere göre belirlenir."""

import csv
import io
import os
import re

from kisiler import AYIRICI, BOS_IZIN, ESLESMEYEN_SUTUNLARI, SUTUNLAR as KISI_SUTUNLARI, temizle

TUM_SUTUNLAR = ["Kategori", "Firma", "Web sitesi", "Durum", "E-posta", *KISI_SUTUNLARI, "KEP Adresi", "Departman e-postası",
                "Sabit Hat / 444", "Cep Telefonu", "Telefon", "Sosyal Medya", "Kaynak URL"]
ZORUNLU = TUM_SUTUNLAR[:4]  # "Telefon": önceki sürümün dosyalarında kalan sütun
BAGLANTI_SUTUNLARI = ("Web sitesi", "Sosyal Medya", "Kaynak URL")
EN_GENIS = 60  # daha uzun içerik hücrede alt satıra kayar


def baslik_yap(kategori: str) -> str:
    return "--" + kategori.strip().replace("i", "İ").replace("ı", "I").upper() + "--"


def dosya_adi(kategori: str) -> str:
    ad = re.sub(r'[\\/:*?"<>|]', " ", kategori).strip(" .")
    ad = " ".join(ad.split())[:60] or "liste"
    return ad[0].replace("i", "İ").upper() + ad[1:]


def bos_yol(yol: str) -> str:
    """Otel.xlsx varsa Otel-1.xlsx, Otel-2.xlsx ... döndürür."""
    kok, uzanti = os.path.splitext(yol)
    aday, no = yol, 0
    while os.path.exists(aday):
        no += 1
        aday = f"{kok}-{no}{uzanti}"
    return aday


def _guvenli(deger: str) -> str:
    """Excel'in hücreyi formül sanmasını ve geçersiz karakterleri engeller."""
    return temizle(deger)[:32000]


def _uyumsuz(yol):
    return ValueError(f"{os.path.basename(yol)} dosyasının sütunları bu programınkiyle uyumlu değil. "
                      "Kayma olmaması için ekleme yapılmadı; yeni dosya oluşturun.")


def _basliklar(yol, tablo, sutunlar) -> list:
    """Mevcut dosyanın başlığı + dosyada olmayan yeni sütunlar (sona). Uyumsuzsa hata."""
    baslik = [str(x) if x is not None else "" for x in tablo[0]]
    while baslik and not baslik[-1]:
        baslik.pop()
    fazla = any(x not in (None, "") for r in tablo for x in r[len(baslik):])
    if (not set(ZORUNLU) <= set(baslik) or not set(baslik) <= set(TUM_SUTUNLAR)
            or len(set(baslik)) != len(baslik) or fazla):
        raise _uyumsuz(yol)
    return baslik + [s for s in sutunlar if s not in baslik]


def _sozluk(baslik, satir) -> dict:
    return {ad: (satir[i] if i < len(satir) and satir[i] is not None else "") for i, ad in enumerate(baslik)}


def txt_yaz(yol, satirlar, sutunlar, ekle) -> int:
    """Yalnızca site listesi: her kategori kendi başlığı altında."""
    eski = ""
    if ekle:
        with open(yol, encoding="utf-8-sig") as f:
            eski = f.read().rstrip()
    mevcut = {s.strip() for s in eski.splitlines()}
    gruplar = {}
    for satir in satirlar:
        url = satir.get("Web sitesi", "")
        if url and url not in mevcut:
            mevcut.add(url)
            gruplar.setdefault(satir.get("Kategori", ""), []).append(url)
    if gruplar:
        bolumler = "\n".join(baslik_yap(k) + "\n" + "".join(u + "\n" for u in urller)
                             for k, urller in gruplar.items())
        with open(yol, "w", encoding="utf-8") as f:
            f.write((eski + "\n\n" if eski else "") + bolumler)
    return sum(map(len, gruplar.values()))


def _kisi_listesi(satir) -> list:
    """Dört kişi sütununu kişi demetlerine böler."""
    sutunlar = [str(satir.get(ad) or "").split(AYIRICI) for ad in KISI_SUTUNLARI]
    if not sutunlar[0][0]:
        return []
    return [tuple(s[i] if i < len(s) else "" for s in sutunlar) for i in range(len(sutunlar[0]))]


def _kisileri_birlestir(eski, yeni) -> bool:
    """Yeni kişileri aynı sırayla ekler; boş izin kaynağı sonradan doluysa günceller."""
    liste = _kisi_listesi(eski)
    sira = {k[0].lower(): i for i, k in enumerate(liste)}
    degisti = False
    for kisi in _kisi_listesi(yeni):
        i = sira.get(kisi[0].lower())
        if i is None:
            sira[kisi[0].lower()] = len(liste)
            liste.append(kisi)
            degisti = True
        elif liste[i][3] == BOS_IZIN and kisi[3] != BOS_IZIN:
            liste[i] = kisi
            degisti = True
    if degisti:
        for no, ad in enumerate(KISI_SUTUNLARI):
            eski[ad] = AYIRICI.join(k[no] for k in liste)
    return degisti


def _birlestir(mevcut, satirlar, baslik):
    """Yeni satırları sona ekler; dosyada olan firmanın boş hücrelerini doldurur.
    Değişen satırların sıra numaralarını döndürür."""
    def kimlik(r):  # web adresi varsa ona, yoksa firma adına göre
        return str(r.get("Web sitesi") or "") or "ad:" + str(r.get("Firma") or "")

    sira = {kimlik(r): i for i, r in enumerate(mevcut)}
    degisen = set()
    for satir in satirlar:
        satir = {ad: _guvenli(satir.get(ad, "")) for ad in baslik}
        anahtar = kimlik(satir)
        if anahtar not in sira:
            sira[anahtar] = len(mevcut)
            degisen.add(len(mevcut))
            mevcut.append(satir)
            continue
        i = sira[anahtar]
        if KISI_SUTUNLARI[0] in baslik and _kisileri_birlestir(mevcut[i], satir):
            degisen.add(i)
        for ad in baslik[1:]:
            if ad not in KISI_SUTUNLARI and satir[ad] and not mevcut[i].get(ad):
                mevcut[i][ad] = satir[ad]
                degisen.add(i)
    return degisen


def _eslesmeyenler(eski, yeni, ana_satirlar) -> list:
    """Eski + yeni eşleşmeyenler; ana tabloya girmiş adresler listeden düşer."""
    yerlesen = {k[0].lower() for r in ana_satirlar for k in _kisi_listesi(r)}
    sonuc = {}
    for satir in [*eski, *({ad: _guvenli(r.get(ad, "")) for ad in ESLESMEYEN_SUTUNLARI} for r in yeni)]:
        adres = str(satir.get(ESLESMEYEN_SUTUNLARI[0]) or "").lower()
        if adres and adres not in yerlesen:
            onceki = sonuc.get(adres)
            if not onceki or onceki.get("İzin Kaynağı") == BOS_IZIN:
                sonuc[adres] = satir
    return list(sonuc.values())


def eslesmeyen_yolu(yol, ekle) -> str:
    aday = os.path.splitext(yol)[0] + "_eslesmeyen.csv"
    return aday if ekle else bos_yol(aday)


def _eslesmeyen_csv(yol, eslesmeyen, ana_satirlar, ekle):
    hedef, eski = eslesmeyen_yolu(yol, ekle), []
    if ekle and os.path.exists(hedef):
        with open(hedef, encoding="utf-8-sig", newline="") as f:
            tablo = list(csv.reader(f, delimiter=";"))
        if tablo and tablo[0] == ESLESMEYEN_SUTUNLARI:
            eski = [_sozluk(tablo[0], r) for r in tablo[1:] if any(r)]
        else:
            hedef = bos_yol(hedef)  # tanımadığımız dosyanın üzerine yazılmaz
    liste = _eslesmeyenler(eski, eslesmeyen, ana_satirlar)
    if not liste and not eski:
        return
    with open(hedef, "w", encoding="utf-8-sig", newline="") as f:
        yazici = csv.writer(f, delimiter=";", lineterminator="\r\n")
        yazici.writerow(ESLESMEYEN_SUTUNLARI)
        yazici.writerows([r.get(ad, "") for ad in ESLESMEYEN_SUTUNLARI] for r in liste)


def csv_yaz(yol, satirlar, sutunlar, ekle, eslesmeyen=None) -> int:
    # Türkçe Excel ';' ayırıcı ve BOM'lu UTF-8 bekler
    ayirici, mevcut, baslik = ";", [], list(sutunlar)
    if ekle:
        with open(yol, encoding="utf-8-sig", newline="") as f:
            metin = f.read()
        if metin.strip():
            ilk = metin.splitlines()[0]
            ayirici = "," if ilk.count(",") > ilk.count(";") else ";"
            tablo = list(csv.reader(io.StringIO(metin), delimiter=ayirici))
            baslik = _basliklar(yol, tablo, sutunlar)
            mevcut = [_sozluk(baslik, r) for r in tablo[1:] if any(r)]
    degisen = _birlestir(mevcut, satirlar, baslik)
    if degisen:
        with open(yol, "w", encoding="utf-8-sig", newline="") as f:
            yazici = csv.writer(f, delimiter=ayirici, lineterminator="\r\n")
            yazici.writerow(baslik)
            yazici.writerows([r.get(ad, "") for ad in baslik] for r in mevcut)
    if eslesmeyen is not None:
        _eslesmeyen_csv(yol, eslesmeyen, mevcut, ekle)
    return len(degisen)


def bicimle(sayfa, baslik):
    """Koyu yeşil başlık, zebra satırlar, ince gri kenarlık, mavi bağlantılar, içeriğe göre genişlik.
    İzin kaynağı boş kişi içeren satır yumuşak sarı olur."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    def dolgu(renk):
        return PatternFill("solid", fgColor=renk)

    kenar = Side(style="thin", color="C9CFCC")
    cerceve = Border(left=kenar, right=kenar, top=kenar, bottom=kenar)
    baslik_dolgu, sari, beyaz, acik = dolgu("2F4F3E"), dolgu("FFF3CD"), dolgu("FFFFFF"), dolgu("F4F7F5")
    baslik_yazi, yazi = Font(bold=True, color="FFFFFF"), Font()
    baglanti = Font(color="0563C1", underline="single")

    son = 1
    for no, degerler in enumerate(sayfa.iter_rows(max_col=len(baslik), values_only=True), start=1):
        if any(v not in (None, "") for v in degerler):
            son = no
    genislik = [len(ad) + 5 for ad in baslik]  # +5: süzgeç oku için yer
    for no in range(1, son + 1):
        hucreler = [sayfa.cell(no, s) for s in range(1, len(baslik) + 1)]
        uyari = no > 1 and any(BOS_IZIN in str(h.value or "") for h in hucreler)
        for i, (ad, hucre) in enumerate(zip(baslik, hucreler)):
            metin = str(hucre.value) if hucre.value is not None else ""
            hucre.border = cerceve
            if no == 1:
                hucre.fill, hucre.font = baslik_dolgu, baslik_yazi
                hucre.alignment = Alignment(vertical="center")
                continue
            genislik[i] = max(genislik[i], len(metin) + 2)
            hucre.fill = sari if uyari else beyaz if no % 2 == 0 else acik
            hucre.alignment = Alignment(vertical="top", wrap_text=len(metin) + 2 > EN_GENIS)
            adres = metin.split(" | ")[0].strip() if ad in BAGLANTI_SUTUNLARI else ""
            if adres.lower().startswith(("http://", "https://")) and " " not in adres:
                hucre.hyperlink = adres  # hücrede birden çok adres varsa ilki açılır
                hucre.font = baglanti
            else:
                hucre.hyperlink = None
                hucre.font = yazi
    for i, en in enumerate(genislik, start=1):
        sayfa.column_dimensions[get_column_letter(i)].width = min(en, EN_GENIS)
    sayfa.freeze_panes = "A2"
    sayfa.auto_filter.ref = f"A1:{get_column_letter(len(baslik))}{son}"


def _eslesmeyen_sayfasi(kitap, eslesmeyen, ana_satirlar) -> bool:
    """'Eşleşmeyenler' sekmesini günceller; dosya değiştiyse True."""
    ad_, eski = "Eşleşmeyenler", []
    sayfa = kitap[ad_] if ad_ in kitap.sheetnames else None
    if sayfa is not None:
        tablo = [list(r) for r in sayfa.iter_rows(values_only=True)]
        eski = [_sozluk(tablo[0], r) for r in tablo[1:] if any(r)]
    liste = _eslesmeyenler(eski, eslesmeyen, ana_satirlar)
    if liste == eski:
        return False
    if sayfa is not None:
        kitap.remove(sayfa)
    if liste:
        sayfa = kitap.create_sheet(ad_)
        sayfa.append(ESLESMEYEN_SUTUNLARI)
        for satir in liste:
            sayfa.append([satir.get(ad, "") for ad in ESLESMEYEN_SUTUNLARI])
    return True


def xlsx_yaz(yol, satirlar, sutunlar, ekle, eslesmeyen=None) -> int:
    from openpyxl import Workbook, load_workbook

    mevcut, satir_nolari, baslik = [], [], list(sutunlar)
    if ekle:
        kitap = load_workbook(yol)
        sayfa = kitap.worksheets[0]
        tablo = [list(r) for r in sayfa.iter_rows(values_only=True)]
        if any(v is not None for r in tablo for v in r):
            baslik = _basliklar(yol, tablo, sutunlar)
            for no, r in enumerate(tablo[1:], start=2):
                if any(v is not None for v in r):
                    mevcut.append(_sozluk(baslik, r))
                    satir_nolari.append(no)
    else:
        kitap = Workbook()
        sayfa = kitap.active
        sayfa.title = "Siteler"
    degisen = _birlestir(mevcut, satirlar, baslik)
    sekme_degisti = eslesmeyen is not None and _eslesmeyen_sayfasi(kitap, eslesmeyen, mevcut)
    if not degisen and not sekme_degisti:
        return 0
    for sutun, ad in enumerate(baslik, start=1):
        sayfa.cell(1, sutun, ad)
    son = satir_nolari[-1] if satir_nolari else 1
    for i in sorted(degisen):
        if i >= len(satir_nolari):
            son += 1
            satir_nolari.append(son)
        for sutun, ad in enumerate(baslik, start=1):
            sayfa.cell(satir_nolari[i], sutun, mevcut[i].get(ad, ""))
    bicimle(sayfa, baslik)
    if "Eşleşmeyenler" in kitap.sheetnames:
        bicimle(kitap["Eşleşmeyenler"], ESLESMEYEN_SUTUNLARI)
    kitap.save(yol)
    return len(degisen)


YAZICILAR = {"txt": txt_yaz, "csv": csv_yaz, "xlsx": xlsx_yaz}
