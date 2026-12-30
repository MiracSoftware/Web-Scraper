# -*- coding: utf-8 -*-
"""OpenStreetMap (Overpass API) üzerinden kategori ve bölgeye göre firma web sitesi bulur."""

import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from urllib.parse import urlparse

import requests

gunluk = logging.getLogger("referans")

SUNUCULAR = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
BASLIK = {"User-Agent": "referans-site-bulucu/1.0"}

# Plaka sırasına göre iller (TR-01 ... TR-81)
ILLER = (
    "Adana Adıyaman Afyonkarahisar Ağrı Amasya Ankara Antalya Artvin Aydın Balıkesir Bilecik Bingöl "
    "Bitlis Bolu Burdur Bursa Çanakkale Çankırı Çorum Denizli Diyarbakır Edirne Elazığ Erzincan "
    "Erzurum Eskişehir Gaziantep Giresun Gümüşhane Hakkari Hatay Isparta Mersin İstanbul İzmir Kars "
    "Kastamonu Kayseri Kırklareli Kırşehir Kocaeli Konya Kütahya Malatya Manisa Kahramanmaraş Mardin "
    "Muğla Muş Nevşehir Niğde Ordu Rize Sakarya Samsun Siirt Sinop Sivas Tekirdağ Tokat Trabzon "
    "Tunceli Şanlıurfa Uşak Van Yozgat Zonguldak Aksaray Bayburt Karaman Kırıkkale Batman Şırnak "
    "Bartın Ardahan Iğdır Yalova Karabük Kilis Osmaniye Düzce"
).split()

BOLGELER = {
    "Karadeniz": [5, 8, 14, 19, 28, 29, 37, 52, 53, 55, 57, 60, 61, 67, 69, 74, 78, 81],
    "Marmara": [10, 11, 16, 17, 22, 34, 39, 41, 54, 59, 77],
    "Ege": [3, 9, 20, 35, 43, 45, 48, 64],
    "Akdeniz": [1, 7, 15, 31, 32, 33, 46, 80],
    "İç Anadolu": [6, 18, 26, 38, 40, 42, 50, 51, 58, 66, 68, 70, 71],
    "Doğu Anadolu": [4, 12, 13, 23, 24, 25, 30, 36, 44, 49, 62, 65, 75, 76],
    "Güneydoğu Anadolu": [2, 21, 27, 47, 56, 63, 72, 73, 79],
}

TUM_TURKIYE = "Türkiye geneli"

# Hazır kategoriler -> OpenStreetMap etiketleri
KATEGORILER = {
    "Otel": ['["tourism"="hotel"]'],
    "Pansiyon": ['["tourism"="guest_house"]'],
    "Restoran": ['["amenity"="restaurant"]'],
    "Kafe": ['["amenity"="cafe"]'],
    "Diş kliniği": ['["amenity"="dentist"]', '["healthcare"="dentist"]'],
    "Hastane": ['["amenity"="hospital"]'],
    "Eczane": ['["amenity"="pharmacy"]'],
    "Özel okul / okul": ['["amenity"="school"]'],
    "Oto servis": ['["shop"="car_repair"]'],
    "Mobilya mağazası": ['["shop"="furniture"]'],
    "Güzellik salonu": ['["shop"="beauty"]'],
    "Emlak ofisi": ['["office"="estate_agent"]'],
    "Hukuk bürosu": [],               # filtreleri hukuk_filtreleri() üretir
    "İcra / tahsilat hukuk bürosu": [],
}

SOSYAL = (
    "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "linkedin.com",
    "google.com", "goo.gl", "wa.me", "whatsapp.com", "wikipedia.org", "linktr.ee",
)
# Otelin kendi sitesi olmayan rezervasyon / yorum siteleri
ARACI = (
    "booking.com", "tripadvisor.com", "tripadvisor.com.tr", "etstur.com", "otelz.com", "hotels.com",
    "tatilbudur.com", "jollytur.com", "tatilsepeti.com", "trivago.com", "trivago.com.tr", "agoda.com",
    "expedia.com", "neredekal.com", "odamax.com", "ourhotel.store",
)
KAMU = ("gov.tr", "bel.tr", "k12.tr", "iett.istanbul", "iski.istanbul")

# Sayfada bunlardan biri varsa alan adı boş ya da satılıktır
BOS_ALAN = (
    "domain is for sale", "buy this domain", "alan adi satilik", "domain satilik", "sedoparking",
    "hugedomains", "parkingcrew", "bodis.com", "domain has expired", "account suspended",
)
GENEL_KELIMELER = set(
    "otel oteli hotel hotels resort spa suite suites butik boutique pansiyon konak apart club "
    "su aritma sistemleri cihazlari ltd sti san tic limited sirketi restoran restaurant cafe kafe "
    "the and istanbul ankara izmir antalya "
    "hukuk burosu buro avukat avukatlik ortakligi icra tahsilat alacak danismanlik".split()
)
DUZELTME_DOSYASI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "duzeltmeler.txt")
TARAYICI = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.7",
}

DOGRU, ELLE, SITE_YOK, ARACI_SITE = "Doğrulandı", "Elle düzeltildi", "Web sitesi yok", "Kendi sitesi yok (aracı/sosyal)"


def sade(metin: str) -> str:
    """Karşılaştırma için küçük harfe çevirir ve Türkçe karakterleri sadeleştirir."""
    metin = metin.replace("İ", "i").replace("I", "ı").lower()
    return metin.translate(str.maketrans("çğıöşüâîû", "cgiosuaiu"))


def metni_coz(metin: str, bolge: str):
    """'Karadenizde 4 yıldızlı otel' gibi bir yazıyı (arama, bölge, yıldız) olarak ayırır."""
    yildiz = None
    eslesme = re.search(r"([1-5])\s*[yY][ıiİI][lL][dD][ıiİI][zZ][lL][ıiİI]", metin)
    if eslesme:
        yildiz = int(eslesme.group(1))
        metin = metin[:eslesme.start()] + metin[eslesme.end():]

    adlar = {sade(ad): ad for ad in list(BOLGELER) + ILLER}
    ekler = ("", "de", "da", "te", "ta", "deki", "daki", "teki", "taki")
    kelimeler = metin.split()
    kalan = []
    i = 0
    while i < len(kelimeler):
        bulundu = None
        for uzunluk in (2, 1):  # "İç Anadolu" iki kelime
            parca = sade(" ".join(kelimeler[i:i + uzunluk])).replace("'", "").replace("’", "")
            for anahtar, ad in adlar.items():
                if parca.startswith(anahtar) and parca[len(anahtar):] in ekler:
                    bulundu = (ad, uzunluk)
                    break
            if bulundu:
                break
        if bulundu:
            bolge = bulundu[0]
            i += bulundu[1]
            if i < len(kelimeler) and sade(kelimeler[i]).startswith("bolge"):
                i += 1
        else:
            kalan.append(kelimeler[i])
            i += 1
    return " ".join(kalan).strip(), bolge, yildiz


def _regex(arama: str) -> str:
    """Serbest aramayı, Türkçe büyük/küçük harfe duyarsız bir kalıba çevirir."""
    gruplar = {"c": "cCçÇ", "g": "gGğĞ", "i": "iİıI", "o": "oOöÖ", "s": "sSşŞ", "u": "uUüÜ"}
    parcalar = []
    for kelime in sade(arama).split():
        # "arıtmacılar" -> "arıtma", "mobilyacı" -> "mobilya"
        kok = re.sub(r"(c[iu]lar|c[iu]ler|lari|leri|lar|ler|c[iu])$", "", kelime)
        kelime = kok if len(kok) >= 3 else kelime
        parca = ""
        for harf in kelime:
            if harf in gruplar:
                parca += "(" + "|".join(gruplar[harf]) + ")"
            elif harf.isalnum():
                parca += f"({harf}|{harf.upper()})"
        if parca:
            parcalar.append(parca)
    return ".*".join(parcalar)


def otel_mi(arama: str) -> bool:
    kelimeler = sade(arama).split()
    return any(k.startswith(("otel", "hotel")) for k in kelimeler)


def hukuk_mu(arama: str) -> bool:
    return any(k.startswith(("hukuk", "avukat", "icra", "tahsilat", "alacak")) for k in sade(arama).split())


def icra_terimi_mi(arama: str) -> bool:
    return any(k.startswith(("icra", "tahsilat", "alacak")) for k in sade(arama).split())


def hukuk_filtreleri():
    """OSM'de büroların çoğu office=lawyer; etiketsizleri adlarından yakalanır."""
    adlar = "|".join(_regex(k) for k in ("hukuk", "avukat", "icra", "tahsilat", "alacak"))
    return ['["office"="lawyer"]', f'["office"]["name"~"({adlar})"]',
            f'["name"~"({_regex("hukuk")}.*{_regex("büro")}|{_regex("avukat")})"]']


def filtreler(arama: str, yildiz=None):
    """Arama metnine karşılık gelen Overpass etiket filtreleri."""
    es_anlam = {"oteller": "Otel", "restoranlar": "Restoran", "lokanta": "Restoran",
                "disci": "Diş kliniği", "disciler": "Diş kliniği", "okul": "Özel okul / okul",
                "mobilyaci": "Mobilya mağazası", "emlakci": "Emlak ofisi"}
    aranan = sade(arama)
    kategori = es_anlam.get(aranan)
    for ad in KATEGORILER:
        if sade(ad) == aranan:
            kategori = ad
    if otel_mi(arama):
        kategori = kategori or "Otel"
    else:
        yildiz = None  # yıldız yalnızca otelde anlamlı

    if hukuk_mu(arama):
        secilen = hukuk_filtreleri()
    elif kategori:
        secilen = list(KATEGORILER[kategori])
    else:
        kalip = _regex(arama)
        if not kalip:
            raise ValueError("Ne aranacağını yazın (örn. su arıtma).")
        secilen = [f'["{anahtar}"~"{kalip}"]' for anahtar in ("name", "description", "operator", "brand")]

    if yildiz:
        secilen = [f + f'["stars"~"^{yildiz}"]' for f in secilen]
    return secilen


def sorgu_olustur(arama: str, bolge: str, yildiz=None, ekler=()) -> str:
    if bolge == TUM_TURKIYE or not bolge:
        alan = 'area["ISO3166-1"="TR"]["admin_level"="2"]->.a;'
    else:
        if bolge in BOLGELER:
            plakalar = BOLGELER[bolge]
        else:
            iller = {sade(il): no for no, il in enumerate(ILLER, start=1)}
            if sade(bolge) not in iller:
                raise ValueError(f"Bölge veya il tanınmadı: {bolge}")
            plakalar = [iller[sade(bolge)]]
        kodlar = "|".join(f"{p:02d}" for p in plakalar)
        alan = f'area["ISO3166-2"~"^TR-({kodlar})$"]->.a;'

    secilen = filtreler(arama, yildiz)
    for kelime in ekler:  # ek anahtar kelimeler aramayı genişletir
        kalip = _regex(kelime)
        if kalip:
            ek = ('["office"]' if hukuk_mu(arama) else "") + f'["name"~"{kalip}"]'
            secilen.append(ek + (f'["stars"~"^{yildiz}"]' if yildiz and otel_mi(arama) else ""))
    govde = "".join(f"nwr(area.a){f};" for f in secilen)
    return f"[out:json][timeout:120];{alan}({govde});out tags;"


def alan_adi(url: str) -> str:
    alan = urlparse(url).netloc.lower()
    return alan[4:] if alan.startswith("www.") else alan


def _listede(alan: str, liste) -> bool:
    return any(alan == a or alan.endswith("." + a) for a in liste)


def url_duzenle(ham: str) -> str:
    url = (ham or "").split(";")[0].strip()
    if not url or " " in url:
        return ""
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    return url if "." in alan_adi(url) else ""


def duzeltmeleri_oku():
    """'yanlisalan.com = https://dogru-adres' satırlarını okur."""
    duzeltme = {}
    if os.path.exists(DUZELTME_DOSYASI):
        with open(DUZELTME_DOSYASI, encoding="utf-8-sig") as f:
            for satir in f:
                if "=" in satir and not satir.startswith("#"):
                    eski, yeni = satir.split("=", 1)
                    duzeltme[eski.strip().lower()] = yeni.strip()
    return duzeltme


def duzeltme_ekle(eski_url: str, yeni_url: str) -> None:
    with open(DUZELTME_DOSYASI, "a", encoding="utf-8") as f:
        f.write(f"{alan_adi(eski_url)} = {yeni_url}\n")


def dogrula(ad: str, url: str) -> str:
    """Siteyi açıp gerçekten çalıştığını ve firmaya ait göründüğünü kontrol eder."""
    try:
        yanit = requests.get(url, headers=TARAYICI, timeout=10)
    except requests.RequestException:
        return "Açılmıyor"
    if yanit.status_code in (401, 403, 429):
        return "Site engelledi, elle kontrol et"
    if yanit.status_code >= 400:
        return "Açılmıyor"
    son = alan_adi(yanit.url)
    if _listede(son, ARACI + SOSYAL):
        return ARACI_SITE
    if "charset" not in yanit.headers.get("Content-Type", "").lower():
        yanit.encoding = yanit.apparent_encoding
    metin = sade(yanit.text)
    if any(isaret in metin for isaret in BOS_ALAN):
        return "Boş / satılık alan adı"
    for alan in (alan_adi(url), son):
        metin = metin.replace(alan, " ")
    ayirt = [k for k in re.findall(r"[a-z0-9]+", sade(ad)) if len(k) >= 3 and k not in GENEL_KELIMELER]
    if ayirt and not any(k in metin for k in ayirt):
        return "Sayfada firma adı yok, elle kontrol et"
    return DOGRU


FIRMA_OLMAYAN = (("highway", None), ("public_transport", None), ("office", "government"),
                 ("man_made", "wastewater_plant"), ("man_made", "water_works"), ("boundary", None), ("amenity", "courthouse"))


def osm_adaylari(arama: str, bolge: str, yildiz=None, ekler=()):
    """(firma adı, web sitesi) çiftleri; sitesi olmayan firmalar boş adresle gelir."""
    sorgu = sorgu_olustur(arama, bolge, yildiz, ekler)
    hata = None
    for sunucu in SUNUCULAR:
        try:
            yanit = requests.post(sunucu, data={"data": sorgu}, headers=BASLIK, timeout=150)
            yanit.raise_for_status()
            veri = yanit.json()
            # Sunucu zaman aşımında 200 döndürüp hatayı "remark" alanına yazar
            if "error" in veri.get("remark", ""):
                raise ValueError(veri["remark"])
            break
        except (requests.RequestException, ValueError) as e:
            kod = getattr(getattr(e, "response", None), "status_code", None)
            hata = f"{urlparse(sunucu).netloc}: " + (f"HTTP {kod}" if kod else f"{type(e).__name__}: {str(e)[:200]}")
            gunluk.warning("OSM sunucusu başarısız - %s", hata)
            time.sleep(2)
    else:
        raise RuntimeError(f"OpenStreetMap sunucularına ulaşılamadı, biraz sonra tekrar deneyin.\n\n{hata}")

    ogeler = []
    for oge in veri.get("elements", []):
        t = oge.get("tags", {})
        if any(k in t and (v is None or t[k] == v) for k, v in FIRMA_OLMAYAN):
            continue
        url = url_duzenle(t.get("website") or t.get("contact:website") or t.get("url"))
        if t.get("name") or url:
            ogeler.append((t.get("name") or alan_adi(url), url))
    gunluk.info("OSM: %d aday, %d tanesinde web sitesi var", len(ogeler), sum(bool(o[1]) for o in ogeler))
    # Web sitesi olanlar önce kontrol edilsin
    return sorted(ogeler, key=lambda o: not o[1])


def google_adaylari(arama: str, bolge: str, yildiz, anahtar: str, en_fazla_istek: int = 100, ekler=()):
    """Google Places (New) Text Search. Sorgu başına en çok 60 sonuç verdiği için il il arar."""
    if bolge in BOLGELER:
        yerler = [ILLER[p - 1] for p in BOLGELER[bolge]]
    elif bolge and bolge != TUM_TURKIYE:
        yerler = [bolge]
    else:
        yerler = ["Türkiye", *ILLER]
    ana = arama or "otel"
    terimler = [ana]
    if hukuk_mu(ana):
        terimler += (["icra hukuk bürosu", "tahsilat hukuk bürosu", "alacak takibi avukat"]
                     if icra_terimi_mi(ana) else ["hukuk bürosu", "avukat"])
    if yildiz and otel_mi(ana):
        terimler = [f"{yildiz} yıldızlı {ana}"]
    terimler += [f"{kelime} {ana}" for kelime in ekler]
    terimler = list(dict.fromkeys(terimler))

    istek = 0
    for yer in yerler:
        for terim in terimler:
            jeton = None
            for _ in range(3):
                if istek >= en_fazla_istek:
                    gunluk.warning("Google: %d istek sınırına ulaşıldı", en_fazla_istek)
                    return
                govde = {"textQuery": f"{terim} {yer}", "languageCode": "tr", "regionCode": "TR", "pageSize": 20}
                if jeton:
                    govde["pageToken"] = jeton
                try:
                    yanit = requests.post(
                        "https://places.googleapis.com/v1/places:searchText", json=govde, timeout=30,
                        headers={"X-Goog-Api-Key": anahtar, "X-Goog-FieldMask":
                                 "places.displayName,places.websiteUri,places.formattedAddress,nextPageToken"})
                except requests.RequestException as e:
                    gunluk.error("Google'a bağlanılamadı: %s", type(e).__name__)
                    raise RuntimeError("Google'a bağlanılamadı; internet bağlantınızı kontrol edin.") from e
                istek += 1
                if yanit.status_code != 200:
                    ayrinti = _google_hatasi(yanit, anahtar)
                    gunluk.error("Google HTTP %s - %s", yanit.status_code, ayrinti)
                    raise RuntimeError(f"Google isteği reddetti (HTTP {yanit.status_code}). API anahtarını, "
                                       f"'Places API (New)' iznini ve faturalandırmayı kontrol edin.\n\n{ayrinti}")
                veri = yanit.json()
                gunluk.info("Google isteği %d: '%s %s' -> %d sonuç", istek, terim, yer, len(veri.get("places", [])))
                for p in veri.get("places", []):
                    adres = sade(p.get("formattedAddress", ""))
                    if yer != "Türkiye" and sade(yer) not in adres:
                        continue  # başka ildeki sonuçları alma
                    yield p.get("displayName", {}).get("text", ""), url_duzenle(p.get("websiteUri"))
                jeton = veri.get("nextPageToken")
                if not jeton:
                    break


def _google_hatasi(yanit, anahtar: str) -> str:
    try:
        hata = yanit.json()["error"]
        metin = f"{hata.get('status', '')}: {hata.get('message', '')}"
    except (ValueError, KeyError, TypeError, AttributeError):
        metin = yanit.text
    return metin.replace(anahtar, "***")[:300]


def ara(arama, bolge, yildiz, en_cok, anahtar=None, bildir=None, durdur=None,
        en_az=0, yedek_anahtar=None, incele=None, bilgi=None, ekler=(), adim=None, atla=None, ilerleme=None):
    """Adayları doğrular. Her sonuç için bildir(ad, url, durum, ek) çağrılır.

    incele(url, durum) -> (durum, ek): doğrulanan sitede iletişim taraması.
    yedek_anahtar: OSM yetersiz kalırsa kullanılacak Google anahtarı.
    ekler: ek anahtar kelimeler. adim(aşama, ad, başladı_mı): canlı durum göstergesi.
    bilgi(mesaj): kullanıcıya gösterilecek açıklamalar. Doğrulanmış (ad, url) listesi döner.
    atla(url): True ise aday hiç açılmaz (geçmişte taranmış). ilerleme(işlenen, toplam): aday sayacı."""
    duzeltme = duzeltmeleri_oku()
    bulunan, gorulen = [], set()

    def soyle(mesaj):
        gunluk.info(mesaj)
        if bilgi:
            bilgi(mesaj)

    @contextmanager
    def asama(tur, ad):
        if adim:
            adim(tur, ad, True)
        try:
            yield
        finally:
            if adim:
                adim(tur, ad, False)

    def durduruldu():
        return durdur is not None and durdur.is_set()

    def durdu():
        return durduruldu() or len(bulunan) >= en_cok

    def kontrol(aday):
        ad, url = aday
        if not url:
            return ad, url, SITE_YOK, None
        if alan_adi(url) in duzeltme:
            url, durum = duzeltme[alan_adi(url)], ELLE
        elif _listede(alan_adi(url), ARACI + SOSYAL):
            return ad, url, ARACI_SITE, None
        else:
            with asama("dogrula", alan_adi(url)):
                durum = dogrula(ad, url)
        ek = None
        if incele and durum in (DOGRU, ELLE) and not durdu():
            try:
                with asama("tara", alan_adi(url)):
                    durum, ek = incele(url, durum)
            except Exception as e:  # tek bir site tüm aramayı düşürmesin
                gunluk.error("%s taranamadı: %s", alan_adi(url), type(e).__name__)
        return ad, url, durum, ek

    def tara(adaylar):
        secilen = []
        for ad, url in adaylar:
            if url and _listede(alan_adi(url), KAMU) and "belediye" not in sade(arama):
                continue
            imza = alan_adi(url) if url and not _listede(alan_adi(url), ARACI + SOSYAL) else sade(ad)
            if imza in gorulen:
                continue
            gorulen.add(imza)
            if url and atla and atla(duzeltme.get(alan_adi(url), url)):
                continue
            secilen.append((ad, url))

        with ThreadPoolExecutor(max_workers=10) as havuz:
            islenen = 0
            if ilerleme:
                ilerleme(0, len(secilen))

            def isle(grup):
                nonlocal islenen
                for is_ in as_completed([havuz.submit(kontrol, a) for a in grup]):
                    ad, url, durum, ek = is_.result()
                    islenen += 1
                    if ilerleme:
                        ilerleme(islenen, len(secilen))
                    if durdu():
                        return
                    if durum in (DOGRU, ELLE):
                        bulunan.append((ad, url))
                    if bildir:
                        bildir(ad, url, durum, ek)

            for bas in range(0, len(secilen), 10):
                if durdu():
                    break
                isle(secilen[bas:bas + 10])

    gunluk.info("Arama: '%s' / %s / kaynak=%s", arama, bolge, "Google" if anahtar else "OSM")
    def google_tara(key):
        with asama("kaynak", "Google Maps"):
            tara(google_adaylari(arama, bolge, yildiz, key, ekler=ekler))

    if anahtar:
        google_tara(anahtar)
    else:
        osm_hatasi = None
        try:
            with asama("kaynak", "OpenStreetMap"):
                adaylar = osm_adaylari(arama, bolge, yildiz, ekler)
            tara(adaylar)
        except RuntimeError as e:
            if not yedek_anahtar:
                gunluk.error("OSM araması başarısız, Google yedeği kapalı")
                raise
            osm_hatasi = e
        hedef = max(en_az, 1)
        if len(bulunan) < min(hedef, en_cok) and not durduruldu():
            durum = "OpenStreetMap'e ulaşılamadı" if osm_hatasi else \
                f"OpenStreetMap {len(bulunan)} doğrulanmış site verdi (hedef en az {hedef})"
            if not yedek_anahtar:
                soyle(durum + ". Google ile tamamlamak için 'OSM yetersizse Google ile tamamla' kutusunu "
                              "işaretleyip API anahtarı girin.")
            else:
                soyle(durum + ". Google Maps yedeğine geçildi.")
                onceki = len(bulunan)
                try:
                    google_tara(yedek_anahtar)
                    soyle(f"Google Maps yedeği {len(bulunan) - onceki} site ekledi.")
                except RuntimeError as e:
                    soyle(f"Google Maps yedeği başarısız: {e}")
                    if not bulunan:
                        raise
    gunluk.info("Arama bitti: %d doğrulanmış site%s", len(bulunan), " (durduruldu)" if durduruldu() else "")
    return bulunan
