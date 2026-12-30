#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Dinamik Toplu Web Mail Scraper
sites.txt içerisindeki tüm siteleri sıra sıra tarar; ana sayfa ve
iletişim/hakkında alt sayfalarından e-postaları bulup hem terminale yazdırır
hem de raporlar klasörüne zaman damgalı dosya olarak kaydeder (--ekle: mails.txt sonuna).
"""

import logging
import os
import sys
import html
import re
import urllib.parse
import warnings
from datetime import datetime
from typing import Set, Dict, List, Tuple
import requests
from bs4 import BeautifulSoup
import tldextract
from colorama import init, Fore, Style

import ayarlar
import moduller
from bulucu import hukuk_mu, sade

gunluk = logging.getLogger("referans")

# Windows'ta çıktı dosyaya yönlendirilirse emoji/Türkçe karakterler hata vermesin
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

# Gereksiz uyarıları gizle
warnings.filterwarnings("ignore")
init(autoreset=True)

# İstek başlıkları (Bot engellerini aşmak için gerçekçi tarayıcı başlığı)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}

# Taranması öncelikli alt sayfa anahtar kelimeleri
CONTACT_KEYWORDS = [
    "iletisim", "contact", "bize-ulasin", "bizeulasin", "hakkimizda", 
    "about", "kunye", "destek", "support", "yardim", "help", 
    "subeler", "genel-mudurluk", "musteri-hizmetleri", "reach-us",
    "kvkk", "legal", "bilgi-toplumu-hizmetleri", "impressum"
]

# Göz ardı edilecek sahte/placeholder/görsel e-postalar ve uzantılar
IGNORED_EXTENSIONS = {
    "png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "tiff", 
    "ico", "css", "js", "woff", "woff2", "ttf", "eot", "mp4", "mp3"
}

IGNORED_DOMAINS = {
    "example.com", "domain.com", "email.com", "yourdomain.com", "test.com",
    "sentry.io", "wixpress.com", "bootstrap.com", "schema.org", "w3.org",
    "reactjs.org", "wordpress.org", "cloudflare.com", "google.com",
    "facebook.com", "twitter.com", "instagram.com", "linkedin.com",
    "apple.com", "android.com", "github.com", "youtube.com"
}


def get_domain_info(url: str) -> Tuple[str, str]:
    """URL'den ana alan adını (örn. garantibbva.com.tr) ve marka ismini (garantibbva) döndürür."""
    ext = tldextract.extract(url)
    registered_domain = f"{ext.domain}.{ext.suffix}".lower() if ext.suffix else ext.domain.lower()
    brand_name = ext.domain.lower()
    return registered_domain, brand_name


def normalize_url(raw_url: str) -> str:
    """Verilen URL'yi standart https:// formatına dönüştürür."""
    raw_url = raw_url.strip()
    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url
    return raw_url


def is_valid_email(email: str) -> bool:
    """E-postanın geçerli ve filtre dışı olduğunu kontrol eder."""
    email = email.strip().lower()
    
    if len(email) < 6 or len(email) > 100 or "@" not in email:
        return False
        
    parts = email.split("@")
    if len(parts) != 2:
        return False
        
    user, domain = parts
    if not user or not domain or "." not in domain:
        return False
        
    ext = domain.split(".")[-1]
    if ext in IGNORED_EXTENSIONS:
        return False
        
    for ignored in IGNORED_DOMAINS:
        if domain == ignored or domain.endswith("." + ignored):
            return False

    return True


def kacis_coz(metin: str) -> str:
    """Sayfa kodundaki kaçışları çözer: \\u003e, u003e, &gt;, &#64; gibi."""
    metin = re.sub(r"\\+u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), metin)
    metin = re.sub(r"(?i)u0040", "@", metin)  # ters bölüsü daha önce silinmiş kaçışlar
    metin = re.sub(r"(?i)u00(?:3[cde]|22|26|27|2f|a0)", " ", metin)
    metin = re.sub(r"(?i)%40", "@", metin)
    metin = re.sub(r"(?i)%(?:20|22|3c|3e)", " ", metin)  # adres kodlaması: %20info@...
    return html.unescape(metin)


SERBEST_SAGLAYICILAR = {"gmail.com", "hotmail.com", "hotmail.com.tr", "outlook.com", "outlook.com.tr",
                        "yandex.com", "yandex.com.tr"}


def ilgili_eposta(adres: str, site_alanlari: set) -> bool:
    """Sitenin alan adı (ya da aynı marka), gmail/hotmail/outlook/yandex ve KEP dışındakiler elenir.
    site_alanlari: {(kayıtlı alan adı, marka)}. IP gibi alan adı olmayan sitede eleme yapılmaz."""
    sunucu = adres.rsplit("@", 1)[-1]
    if sunucu in SERBEST_SAGLAYICILAR or sunucu.endswith(".kep.tr") or all(a.replace(".", "").isdigit() or "." not in a
                                                                      for a, _ in site_alanlari):
        return True
    alan, marka = get_domain_info("http://" + sunucu)
    return any(alan == a or marka == m for a, m in site_alanlari)


def extract_emails_from_text(text: str) -> Set[str]:
    """Metin veya HTML içerisindeki e-posta adreslerini regex ile yakalar."""
    pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    found = re.findall(pattern, kacis_coz(text))
    valid_emails = set()
    
    for email in found:
        cleaned = email.strip(".,;:()[]{}'\"<>\\/ \t\n\r")
        if is_valid_email(cleaned):
            valid_emails.add(cleaned.lower())
            
    return valid_emails


def extract_mailto_links(soup: BeautifulSoup) -> Set[str]:
    """Sayfadaki mailto: bağlantılarını yakalar."""
    emails = set()
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].strip()
        if href.lower().startswith("mailto:"):
            mail_part = kacis_coz(urllib.parse.unquote(href[7:])).split("?")[0].split("&")[0].strip()
            for sub_mail in re.split(r'[,;\s<>"]+', mail_part):
                sub_mail = sub_mail.strip(".,;:()[]{}'\"<>\\/ \t\n\r")
                if is_valid_email(sub_mail):
                    emails.add(sub_mail.lower())
    return emails


# Türkiye cep numarası: başında +90 / 0090 / 0 olan ya da (5xx) şeklinde yazılanlar
PHONE_PATTERN = re.compile(
    r"(?<![\w+])"
    r"(?:(?:(?:\+|00)90[\s.\-]*(?:\(0\)[\s.\-]*)?|0[\s.\-]*)\(?5\d{2}\)?|\(5\d{2}\))"
    r"[\s.\-]*\d{3}[\s.\-]*\d{2}[\s.\-]*\d{2}(?!\d)"
)


def normalize_mobile(raw: str) -> str:
    """Numarayı '+90 5XX XXX XX XX' biçimine çevirir; cep numarası değilse boş döner."""
    digits = re.sub(r"\D", "", raw.replace("(0)", ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("90"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or not digits.startswith("5"):
        return ""
    return f"+90 {digits[:3]} {digits[3:6]} {digits[6:8]} {digits[8:]}"


# Sabit hat: coğrafi alan kodları (2xx, 3xx, 4xx) ile 0850 / 0800
SABIT_PATTERN = re.compile(
    r"(?<![\w+])"
    r"(?:(?:(?:\+|00)90[\s.\-]*(?:\(0\)[\s.\-]*)?|0[\s.\-]*)\(?(?:[234]\d{2}|850|800)\)?|\([234]\d{2}\))"
    r"[\s.\-/]*\d{3}[\s.\-]*\d{2}[\s.\-]*\d{2}(?!\d)"
)
KISA_444 = re.compile(r"(?<![\w+])444[\s\-](?:\d[\s\-]?\d{3}|\d{2}[\s\-]\d{2})(?!\d)")


def normalize_phone(raw: str, sabit: bool = True) -> str:
    """Cep numarasını, sabit=True ise sabit hattı da standart biçime çevirir; değilse boş döner."""
    mobile = normalize_mobile(raw)
    if mobile or not sabit:
        return mobile
    digits = re.sub(r"\D", "", raw.replace("(0)", ""))
    if len(digits) == 7 and digits.startswith("444"):
        return f"444 {digits[3]} {digits[4:]}"
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("90"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or not (digits[0] in "234" or digits[:3] in ("850", "800")):
        return ""
    return f"+90 {digits[:3]} {digits[3:6]} {digits[6:8]} {digits[8:]}"


def _faks_mi(text: str, start: int) -> bool:
    """Numaranın hemen önünde yalnızca 'Faks' yazıyorsa telefon sayılmaz."""
    once = sade(text[max(0, start - 20):start])
    return bool(re.search(r"(faks|fax|belgegecer)\W*$", once)
                and not re.search(r"tel\w*\W*(ve\W*)?(faks|fax)\W*$", once))


def extract_phones(soup: BeautifulSoup, sabit: bool = True) -> Set[str]:
    """Sayfa metninden, tel: ve WhatsApp bağlantılarından telefon numaralarını yakalar."""
    candidates = []
    for a_tag in soup.find_all("a", href=True):
        href = urllib.parse.unquote(a_tag["href"].strip())
        lower = href.lower()
        if lower.startswith("tel:"):
            candidates.append(href[4:])
        elif "wa.me/" in lower or "whatsapp.com/send" in lower:
            match = re.search(r"(?:wa\.me/|phone=)\+?([\d\s]+)", href, re.IGNORECASE)
            if match:
                candidates.append(match.group(1))

    # get_text script/style içeriğini almaz, böylece koddaki rastgele sayılar karışmaz
    text = soup.get_text(separator=" ")
    patterns = (PHONE_PATTERN, SABIT_PATTERN, KISA_444) if sabit else (PHONE_PATTERN,)
    for pattern in patterns:
        candidates.extend(m.group(0) for m in pattern.finditer(text) if not _faks_mi(text, m.start()))

    return {phone for phone in (normalize_phone(c, sabit) for c in candidates) if phone}


def get_internal_contact_links(base_url: str, soup: BeautifulSoup, registered_domain: str) -> Set[str]:
    """Sayfa içerisindeki iletişim ve hakkında linklerini bulur."""
    contact_links = set()
    
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].strip()
        text = a_tag.get_text(separator=" ", strip=True).lower()
        
        full_url = urllib.parse.urljoin(base_url, href)
        parsed_link = urllib.parse.urlparse(full_url)
        
        if parsed_link.scheme not in ("http", "https"):
            continue
            
        link_domain, _ = get_domain_info(full_url)
        if link_domain != registered_domain:
            continue
            
        href_lower = href.lower()
        
        is_contact_page = any(
            keyword in href_lower or keyword in text 
            for keyword in CONTACT_KEYWORDS
        )
        
        if is_contact_page:
            clean_url = urllib.parse.urlunparse((
                parsed_link.scheme,
                parsed_link.netloc,
                parsed_link.path,
                parsed_link.params,
                parsed_link.query,
                ""
            ))
            contact_links.add(clean_url)
            
    return contact_links


def scrape_site_emails(target_url: str, max_pages: int = 10, sabit: bool = True, durdur=None, yaz=print,
                       bilgi: dict = None, topla: set = None) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], str, str]:
    """
    Belirtilen sitenin ana sayfasını ve ilgili alt sayfalarını tarayarak
    bulunan e-postaları ve bulundukları sayfaları döndürür.
    """
    normalized_url = normalize_url(target_url)
    registered_domain, brand_name = get_domain_info(normalized_url)
    
    if not registered_domain:
        return {}, {}, "", ""

    session = requests.Session()
    session.headers.update(HEADERS)

    visited_urls: Set[str] = set()
    urls_to_visit: List[str] = [normalized_url]
    
    parsed_base = urllib.parse.urlparse(normalized_url)
    base_origin = f"{parsed_base.scheme}://{parsed_base.netloc}"
    common_fallbacks = [
        f"{base_origin}/iletisim",
        f"{base_origin}/contact",
        f"{base_origin}/bize-ulasin",
        f"{base_origin}/hakkimizda",
        f"{base_origin}/kunye"
    ]

    found_emails: Dict[str, Set[str]] = {}
    found_phones: Dict[str, Set[str]] = {}

    page_count = 0
    site_alanlari = {(registered_domain, brand_name)}
    bilgi = {} if bilgi is None else bilgi
    bilgi.update(acilan=0, terim=False, sosyal={})
    # topla: çalışacak modüller. Verilmezse (komut satırı) e-posta + telefon
    if topla is None:
        topla = {"eposta", "cep"} | ({"sabit"} if sabit else set())
    eposta_ara = bool(topla & {"eposta", "departman"})
    tel_ara = bool(topla & {"sabit", "cep"})
    sosyal_ara = "sosyal" in topla

    while urls_to_visit and page_count < max_pages:
        if durdur is not None and durdur.is_set():
            break
        current_url = urls_to_visit.pop(0)
        
        if current_url in visited_urls:
            continue
            
        visited_urls.add(current_url)
        page_count += 1
        
        yaz(f"  {Fore.LIGHTBLACK_EX}→ [{page_count}/{max_pages}] Taranıyor:{Style.RESET_ALL} {current_url}")

        try:
            resp = session.get(current_url, timeout=8, allow_redirects=True)
            if resp.status_code != 200:
                continue
                
            content_type = resp.headers.get("Content-Type", "")
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            bilgi["acilan"] += 1
            if bilgi["acilan"] == 1:  # site başka alan adına yönleniyorsa o da firmanındır
                site_alanlari.add(get_domain_info(resp.url))
            if re.search(r"\b(icra(?!at)|tahsilat|alacak)", sade(soup.get_text(" "))):
                bilgi["terim"] = True

            if eposta_ara:
                page_emails = extract_mailto_links(soup).union(extract_emails_from_text(resp.text))
                for email in page_emails:
                    if not ilgili_eposta(email, site_alanlari):
                        continue
                    found_emails.setdefault(email, set()).add(current_url)

            if tel_ara:
                for phone in extract_phones(soup, "sabit" in topla):
                    if ("cep" if phone.startswith("+90 5") else "sabit") in topla:
                        found_phones.setdefault(phone, set()).add(current_url)

            if sosyal_ara:
                for link in moduller.sosyal_linkleri(soup):
                    bilgi["sosyal"].setdefault(link, set()).add(current_url)
                if bilgi["sosyal"] and not (eposta_ara or tel_ara):
                    break  # yalnızca sosyal medya isteniyorsa bulunca yeter

            if current_url == normalized_url or page_count == 1:
                discovered_links = get_internal_contact_links(normalized_url, soup, registered_domain)
                for link in discovered_links:
                    if link not in visited_urls and link not in urls_to_visit:
                        urls_to_visit.append(link)

        except requests.exceptions.RequestException as e:
            gunluk.info("%s: sayfa açılamadı (%s)", registered_domain, type(e).__name__)
        finally:
            # Ana sayfada e-posta ya da telefon eksikse yedek sayfalar mutlaka taranır
            cepler = any(p.startswith("+90 5") for p in found_phones)
            sabitler = any(not p.startswith("+90 5") for p in found_phones)
            eksik = ((eposta_ara and not found_emails) or ("cep" in topla and not cepler)
                     or ("sabit" in topla and not sabitler))
            if page_count == 1 and eksik:
                gezilen = {u.rstrip("/") for u in visited_urls}
                yedekler = [u for u in common_fallbacks if u not in gezilen]
                urls_to_visit = yedekler + [u for u in urls_to_visit if u.rstrip("/") not in yedekler]
                max_pages += len(yedekler)  # keşfedilen sayfaların hakkı azalmasın

    result_dict: Dict[str, List[str]] = {}
    
    def rank_email(mail: str) -> int:
        if registered_domain in mail:
            return 0
        if brand_name and brand_name in mail:
            return 1
        return 2

    sorted_emails = sorted(
        found_emails.keys(),
        key=lambda mail: (rank_email(mail), mail)
    )

    for mail in sorted_emails:
        result_dict[mail] = sorted(list(found_emails[mail]))

    phone_dict = {phone: sorted(found_phones[phone]) for phone in sorted(found_phones)}

    return result_dict, phone_dict, registered_domain, brand_name


def iletisim_topla(url: str, topla, durdur=None, departman: str = "") -> dict:
    """Seçili modüllere göre tek siteyi tarar; {sütun adı: hücre metni} döndürür."""
    topla = set(topla)
    bilgi = {}
    epostalar, telefonlar, domain, _ = scrape_site_emails(
        url, durdur=durdur, yaz=lambda *_: None, bilgi=bilgi, topla=topla)

    sonuc, kaynaklar = {}, set()

    def koy(sutun, bulunanlar: dict, bicim=str, ayirac=", "):
        sonuc[sutun] = ayirac.join(bicim(x) for x in bulunanlar)
        for yollar in bulunanlar.values():
            kaynaklar.update(yollar)

    # "+" ile başlayan hücreyi Excel formül sanabildiği için numaralar 0'lı yazılır
    yerel = lambda t: t.replace("+90 ", "0")
    # KEP (kayıtlı elektronik posta) adresleri ayrı sütuna
    kep = {m: y for m, y in epostalar.items() if m.endswith(".kep.tr")}
    epostalar = {m: y for m, y in epostalar.items() if m not in kep}
    if "eposta" in topla:
        koy("E-posta", epostalar)
        koy("KEP Adresi", kep)
    if "departman" in topla:
        birimler = moduller.departman_secimi(departman)
        koy("Departman e-postası",
            {m: y for m, y in epostalar.items() if moduller.departman_epostasi_mi(m, birimler)})
    if "sabit" in topla:
        koy("Sabit Hat / 444", {t: y for t, y in telefonlar.items() if not t.startswith("+90 5")}, yerel)
    if "cep" in topla:
        koy("Cep Telefonu", {t: y for t, y in telefonlar.items() if t.startswith("+90 5")}, yerel)
    if "sosyal" in topla:
        koy("Sosyal Medya", dict(sorted(bilgi.get("sosyal", {}).items())), ayirac=" | ")

    gunluk.info("%s: %d sayfa, bulunan: %s", domain, bilgi.get("acilan", 0),
                ", ".join(k for k, v in sonuc.items() if v) or "yok")
    sonuc["Kaynak URL"] = " | ".join(sorted(kaynaklar))
    sonuc.update(acilan=bilgi.get("acilan", 0), terim=bilgi.get("terim", False))
    return sonuc


def print_site_results(site_index: int, total_sites: int, target_url: str, results: Dict[str, List[str]], phones: Dict[str, List[str]], registered_domain: str, brand_name: str) -> None:
    """Tek bir siteye ait tarama sonuçlarını terminale yazdırır."""
    print(f"\n{Fore.CYAN}┌{'─' * 70}┐{Style.RESET_ALL}")
    print(f"{Fore.CYAN}│{Style.RESET_ALL} {Fore.YELLOW}{Style.BRIGHT}[{site_index}/{total_sites}] SONUÇ RAPORU:{Style.RESET_ALL} {Style.BRIGHT}{target_url}{Style.RESET_ALL}")
    print(f"{Fore.CYAN}└{'─' * 70}┘{Style.RESET_ALL}")

    if not results:
        print(f"  {Fore.RED}{Style.BRIGHT}❌ Mail bulunamadı{Style.RESET_ALL}")
        print(f"  {Fore.LIGHTBLACK_EX}(Bu sitede açık e-posta bulunamadı veya yalnızca iletişim formu kullanılıyor){Style.RESET_ALL}\n")
    else:
        print(f"  {Fore.GREEN}{Style.BRIGHT}✅ Bulunan E-postalar ({len(results)} Adet):{Style.RESET_ALL}\n")
        for idx, (email, sources) in enumerate(results.items(), start=1):
            if (registered_domain and registered_domain in email) or (brand_name and brand_name in email):
                tag = f"{Fore.GREEN}[FİRMA MAİLİ]{Style.RESET_ALL}"
                email_style = f"{Fore.GREEN}{Style.BRIGHT}{email}{Style.RESET_ALL}"
            else:
                tag = f"{Fore.CYAN}[GENEL/DİĞER]{Style.RESET_ALL}"
                email_style = f"{Fore.WHITE}{Style.BRIGHT}{email}{Style.RESET_ALL}"

            print(f"   {Fore.YELLOW}{idx}.{Style.RESET_ALL} {email_style} {tag}")
            for src in sources:
                print(f"      {Fore.LIGHTMAGENTA_EX}└── Kaynak:{Style.RESET_ALL} {Fore.WHITE}{src}{Style.RESET_ALL}")
            print()

    if phones:
        print(f"  {Fore.GREEN}{Style.BRIGHT}📱 Bulunan Telefonlar ({len(phones)} Adet):{Style.RESET_ALL}\n")
        for idx, (phone, sources) in enumerate(phones.items(), start=1):
            print(f"   {Fore.YELLOW}{idx}.{Style.RESET_ALL} {Style.BRIGHT}{phone}{Style.RESET_ALL}")
            for src in sources:
                print(f"      {Fore.LIGHTMAGENTA_EX}└── Kaynak:{Style.RESET_ALL} {Fore.WHITE}{src}{Style.RESET_ALL}")
            print()
    else:
        print(f"  {Fore.RED}📱 Telefon bulunamadı{Style.RESET_ALL}\n")

    print(f"{Fore.BLUE}{'═' * 72}{Style.RESET_ALL}\n")


def save_results_to_txt(all_results: List[Dict], output_file: str = "mails.txt", ekle: bool = False) -> None:
    """
    Tüm tarama sonuçlarını okunabilir, ayırt edilebilir ve şık bir şekilde
    mails.txt dosyasına kaydeder.
    """
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    total_sites = len(all_results)
    total_found_emails = sum(len(item["results"]) for item in all_results)
    successful_sites = sum(1 for item in all_results if item["results"])

    total_found_phones = sum(len(item["phones"]) for item in all_results)

    with open(output_file, "a" if ekle else "w", encoding="utf-8") as f:
        f.write("=" * 80 + "\n")
        f.write("                     WEB MAIL SCRAPER TARAMA RAPORU\n")
        f.write("=" * 80 + "\n")
        f.write(f"Tarama Tarihi       : {now_str}\n")
        f.write(f"Toplam Taranan Site : {total_sites}\n")
        f.write(f"Mail Bulunan Site   : {successful_sites}\n")
        f.write(f"Mail Bulunamayan    : {total_sites - successful_sites}\n")
        f.write(f"Toplam Bulunan Mail : {total_found_emails}\n")
        f.write(f"Toplam Telefon      : {total_found_phones}\n")
        f.write("=" * 80 + "\n\n")

        for item in all_results:
            idx = item["index"]
            site_url = item["url"]
            results = item["results"]
            registered_domain = item["domain"]
            brand_name = item["brand"]

            f.write("-" * 80 + "\n")
            f.write(f"[{idx}/{total_sites}] SİTE : {site_url}\n")
            
            if not results:
                f.write("DURUM      : ❌ Mail bulunamadı\n")
            else:
                f.write(f"DURUM      : ✅ {len(results)} Adet Mail Bulundu\n")
                f.write("MAİLLER    :\n")
                for m_idx, (email, sources) in enumerate(results.items(), start=1):
                    tag = "[FİRMA MAİLİ]" if ((registered_domain and registered_domain in email) or (brand_name and brand_name in email)) else "[GENEL/DİĞER]"
                    f.write(f"  {m_idx}. {email} {tag}\n")
                    for src in sources:
                        f.write(f"     └── Kaynak Sayfa: {src}\n")
            if item["phones"]:
                f.write("TELEFONLAR :\n")
                for p_idx, (phone, sources) in enumerate(item["phones"].items(), start=1):
                    f.write(f"  {p_idx}. {phone}\n")
                    for src in sources:
                        f.write(f"     └── Kaynak Sayfa: {src}\n")
            else:
                f.write("TELEFON    : Bulunamadı\n")
            f.write("-" * 80 + "\n\n")


def load_sites_from_file(file_path: str = "sites.txt") -> List[str]:
    """Belirtilen txt dosyasındaki geçerli web sitesi linklerini okur."""
    if not os.path.exists(file_path):
        return []
        
    sites = []
    with open(file_path, "r", encoding="utf-8-sig") as f:
        for line in f:
            cleaned = line.strip()
            if cleaned and not cleaned.startswith(("#", "--")):  # "--OTEL--" başlıktır
                sites.append(cleaned)
    return sites


def rapor_yolu(ekle: bool) -> str:
    """--ekle: mails.txt sonuna eklenir. Aksi halde her çalıştırma zaman damgalı yeni dosyadır."""
    if ekle:
        return "mails.txt"
    os.makedirs("raporlar", exist_ok=True)
    return os.path.join("raporlar", f"mails_{datetime.now():%Y-%m-%d_%H-%M-%S}.txt")


def main():
    """Ana program akışı."""
    ayarlar.gunluk_kur()
    args = [a for a in sys.argv[1:] if a != "--ekle"]
    ekle = "--ekle" in sys.argv[1:]
    ayar = ayarlar.oku()
    sabit = not ayar.get("sabit_haric", False)
    output_txt = rapor_yolu(ekle)

    if args and not args[0].endswith(".txt"):
        single_url = args[0]
        print(f"\n{Fore.GREEN}{Style.BRIGHT}========================================{Style.RESET_ALL}")
        print(f"{Fore.GREEN}{Style.BRIGHT}       DİNAMİK WEB MAIL SCRAPER         {Style.RESET_ALL}")
        print(f"{Fore.GREEN}{Style.BRIGHT}========================================{Style.RESET_ALL}\n")
        results, phones, domain, brand = scrape_site_emails(single_url, sabit=sabit)
        print_site_results(1, 1, single_url, results, phones, domain, brand)
        save_results_to_txt([{"index": 1, "url": single_url, "results": results, "phones": phones,
                              "domain": domain, "brand": brand}], output_txt, ekle)
        print(f"{Fore.GREEN}💾 Sonuçlar '{output_txt}' dosyasına kaydedildi.{Style.RESET_ALL}\n")
        return

    # Dosya verilmediyse yalnızca arayüzde kaydedilen son liste taranır; eski sites.txt'ye düşülmez
    txt_file = args[0] if args else ayar.get("son_dosya", "")
    if not txt_file:
        gunluk.warning("calistir: kayıtlı TXT listesi yok, tarama yapılmadı")
        print(f"{Fore.YELLOW}Kayıtlı bir TXT listesi bulunamadı, tarama yapılmadı.{Style.RESET_ALL}")
        print("arayuz.bat içinden TXT olarak kaydedin ya da bir .txt dosyasını calistir.bat üzerine sürükleyin.")
        return

    sites = load_sites_from_file(txt_file)
    # Hukuk/icra başlıklı listede sabit hat zorunlu
    if os.path.exists(txt_file):
        with open(txt_file, encoding="utf-8-sig") as f:
            sabit = sabit or any(s.startswith("--") and hukuk_mu(s.strip().strip("-")) for s in f)

    print(f"\n{Fore.GREEN}{Style.BRIGHT}========================================================================{Style.RESET_ALL}")
    print(f"{Fore.GREEN}{Style.BRIGHT}                DİNAMİK TOPLU WEB MAIL SCRAPER                          {Style.RESET_ALL}")
    print(f"{Fore.GREEN}{Style.BRIGHT}========================================================================{Style.RESET_ALL}")

    if not sites:
        print(f"\n{Fore.RED}❌ '{txt_file}' dosyası bulunamadı veya içi boş!{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}💡 Bilgi:{Style.RESET_ALL} Lütfen '{txt_file}' dosyasının içine satır satır taranacak siteleri ekleyin.\n")
        try:
            manual_url = input(f"{Fore.CYAN}Ya da taranacak web sitesi linkini şimdi girin: {Style.RESET_ALL}").strip()
            if manual_url:
                sites = [manual_url]
            else:
                sys.exit(0)
        except (KeyboardInterrupt, EOFError):
            print("\nÇıkış yapıldı.")
            sys.exit(0)

    total_sites = len(sites)
    print(f"\n{Fore.CYAN}📁 Kaynak Dosya:{Style.RESET_ALL} {txt_file}")
    print(f"{Fore.CYAN}🎯 Toplam Taranacak Site:{Style.RESET_ALL} {Style.BRIGHT}{total_sites}{Style.RESET_ALL}")
    print(f"{Fore.BLUE}{'═' * 72}{Style.RESET_ALL}\n")

    all_scraped_data = []
    total_found_emails = 0
    successful_sites = 0

    for idx, raw_site in enumerate(sites, start=1):
        norm_url = normalize_url(raw_site)
        print(f"{Fore.YELLOW}▶ [{idx}/{total_sites}] Başlatılıyor:{Style.RESET_ALL} {Style.BRIGHT}{norm_url}{Style.RESET_ALL}")
        
        results, phones, domain, brand = scrape_site_emails(norm_url, sabit=sabit)
        print_site_results(idx, total_sites, norm_url, results, phones, domain, brand)
        
        all_scraped_data.append({
            "index": idx,
            "url": norm_url,
            "results": results,
            "phones": phones,
            "domain": domain,
            "brand": brand
        })

        if results:
            successful_sites += 1
            total_found_emails += len(results)

    # mails.txt dosyasına kaydet
    save_results_to_txt(all_scraped_data, output_txt, ekle)

    # Genel Özet
    print(f"\n{Fore.GREEN}{Style.BRIGHT}╔{'═' * 70}╗{Style.RESET_ALL}")
    print(f"{Fore.GREEN}{Style.BRIGHT}║                         TOPLU TARAMA TAMAMLANDI                       ║{Style.RESET_ALL}")
    print(f"{Fore.GREEN}{Style.BRIGHT}╠{'═' * 70}╣{Style.RESET_ALL}")
    print(f"  Toplam Taranan Site : {Fore.CYAN}{total_sites}{Style.RESET_ALL}")
    print(f"  Mail Bulunan Site   : {Fore.GREEN}{successful_sites}{Style.RESET_ALL}")
    print(f"  Mail Bulunamayan    : {Fore.RED}{total_sites - successful_sites}{Style.RESET_ALL}")
    print(f"  Toplam Bulunan Mail : {Fore.YELLOW}{Style.BRIGHT}{total_found_emails}{Style.RESET_ALL}")
    total_found_phones = sum(len(item["phones"]) for item in all_scraped_data)
    print(f"  Toplam Telefon      : {Fore.YELLOW}{Style.BRIGHT}{total_found_phones}{Style.RESET_ALL}")
    print(f"  Kayıt Edilen Dosya  : {Fore.GREEN}{Style.BRIGHT}{output_txt}{Style.RESET_ALL}")
    print(f"{Fore.GREEN}{Style.BRIGHT}╚{'═' * 70}╝{Style.RESET_ALL}\n")


if __name__ == "__main__":
    main()
