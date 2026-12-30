# -*- coding: utf-8 -*-
"""Veri modülleri: hangi bilginin toplanacağı, hangi sütunu dolduracağı ve ayıklama kuralları."""

import re
import urllib.parse

from bulucu import sade

# (anahtar, arayüz etiketi, sütun adı)
MODULLER = (
    ("web", "Web Sitesi (bul ve doğrula)", "Web sitesi"),
    ("eposta", "Kurumsal E-posta", "E-posta"),
    ("departman", "Departman E-postası (ik@, icra@, muhasebe@)", "Departman e-postası"),
    ("sabit", "Sabit Hat / 444", "Sabit Hat / 444"),
    ("cep", "Cep Telefonu", "Cep Telefonu"),
    ("sosyal", "Sosyal Medya Linkleri (firma hesapları)", "Sosyal Medya"),
)
ANAHTARLAR = tuple(m[0] for m in MODULLER)
VERI = ANAHTARLAR[1:]  # sitenin taranmasını gerektirenler


def veri_var(secili) -> bool:
    return bool(set(secili) & set(VERI))


def tamamla(secili) -> tuple:
    """Veri modülleri site gerektirdiği için 'web' de eklenir."""
    secili = set(secili) | ({"web"} if veri_var(secili) else set())
    return tuple(a for a in ANAHTARLAR if a in secili)


def sutunlar(secili) -> list:
    """Yalnızca seçili modüllerin sütunları."""
    secili = tamamla(secili)
    veri = [sutun for anahtar, _, sutun in MODULLER if anahtar in VERI and anahtar in secili]
    if "eposta" in secili:
        veri.insert(veri.index("E-posta") + 1, "KEP Adresi")
    return (["Kategori", "Firma"] + (["Web sitesi"] if "web" in secili else []) + ["Durum"]
            + veri + (["Kaynak URL"] if veri else []))


# ---- departman (rol bazlı) e-postaları: kişi adresleri değil, birim kutuları ----
DEPARTMANLAR = {
    "İK": {"ik", "hr", "insankaynaklari", "kariyer", "cv", "basvuru", "isbasvurusu"},
    "Yönetim": {"yonetim", "yonetici", "genelmudur", "genelmudurluk", "mudur", "sekreterya", "sekreter"},
    "İcra / Tahsilat": {"icra", "tahsilat", "alacak", "takip", "icratakip"},
    "Muhasebe / Finans": {"muhasebe", "finans", "accounting"},
    "Hukuk": {"hukuk", "legal"},
}
_ROL_IPUCU = {
    "İK": ("ik", "insan"), "Yönetim": ("yonet", "kurucu", "ortak", "mudur"),
    "İcra / Tahsilat": ("icra", "tahsilat", "alacak"), "Muhasebe / Finans": ("muhasebe", "finans"),
    "Hukuk": ("hukuk", "avukat"),
}


def departman_secimi(metin: str) -> list:
    """'İK, Yönetici Ortak' gibi bir yazıdan departman adları; boş ya da tanınmazsa hepsi."""
    secilen = []
    for parca in sade(metin or "").split(","):
        kelimeler = re.findall(r"[a-z]+", parca)
        for ad, ipuclari in _ROL_IPUCU.items():
            uyar = any(k == i if i == "ik" else k.startswith(i) for k in kelimeler for i in ipuclari)
            if uyar and ad not in secilen:
                secilen.append(ad)
    return secilen or list(DEPARTMANLAR)


def departman_epostasi_mi(adres: str, departmanlar) -> bool:
    """Adresin @ öncesi bütünüyle bir birim adı mı (ik@, insan.kaynaklari@, icra2@)?"""
    kelimeler = set().union(*(DEPARTMANLAR[d] for d in departmanlar))
    parcalar = [p for p in re.split(r"[^a-z]+", sade(adres.split("@")[0])) if p]
    return bool(parcalar) and ("".join(parcalar) in kelimeler or all(p in kelimeler for p in parcalar))


# ---- firmanın kendi sitesinde yayınladığı sosyal medya hesapları ----
SOSYAL_ALANLAR = ("instagram.com", "facebook.com", "x.com", "twitter.com", "youtube.com",
                  "tiktok.com", "linkedin.com")
_HESAP_OLMAYAN = {"share", "sharer", "sharer.php", "share.php", "intent", "dialog", "p", "reel", "watch",
                  "embed", "playlist", "hashtag", "search", "login", "plugins", "tr", "explore", "home"}


def sosyal_linkleri(soup) -> set:
    """Paylaş düğmeleri ve tekil gönderiler hariç hesap adresleri. LinkedIn'de yalnızca şirket/okul sayfası."""
    linkler = set()
    for a in soup.find_all("a", href=True):
        adres = urllib.parse.urlparse(a["href"].strip())
        alan = re.sub(r"^(www|m|tr)\.", "", adres.netloc.lower())
        yol = adres.path.strip("/")
        if alan not in SOSYAL_ALANLAR or not yol:
            continue
        ilk = yol.split("/")[0].lower()
        if ilk in _HESAP_OLMAYAN:
            continue
        if alan == "linkedin.com" and (ilk not in ("company", "school") or "/" not in yol):
            continue  # kişisel profiller (/in/) toplanmaz
        sorgu = "?" + adres.query if ilk == "profile.php" else ""
        linkler.add(f"https://{alan}/{yol}{sorgu}")
    return linkler
