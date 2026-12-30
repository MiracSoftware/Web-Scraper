# Dinamik Toplu Web Mail Scraper

Python ile geliştirilmiş, `sites.txt` dosyasındaki siteleri sıra sıra tarayıp e-posta adreslerini ve hangi sayfadan bulunduklarını terminale düzenli bir şekilde yazdıran scraper aracı.

---

## Nasıl Kullanılır? (Windows)
Önce [Python](https://www.python.org/downloads/) kurulu olmalı.

**`arayuz.bat`** kontrol panelini açar.
1. **Hedef**: sektör/kategori, bölge/şehir, ek anahtar kelimeler (virgülle; aramayı genişletir), hedef departman.
2. **Bu Taramada Ne Bulunsun?**: Web Sitesi, Kurumsal E-posta, Departman E-postası (ik@, icra@, muhasebe@...),
   Sabit Hat / 444, Cep Telefonu, Sosyal Medya (firma hesapları). İşaretlenmeyen modül çalışmaz; yalnızca Web Sitesi
   seçiliyse siteler taranmaz. Tablo ve Excel/CSV sütunları seçime göre oluşur.
3. **Preset**: hedef ve modül seçimini adla kaydedip tek tıkla geri yükleyin (`presetler.json`).

- **Durdur** aramayı keser; bulunanlar tabloda kalır.
- **Kaydet / Dışa aktar**: XLSX, CSV veya TXT (yalnızca site listesi); yeni dosya ya da mevcut dosyanın altına.
- **TXT listeden tara**: hazır bir site listesine seçili modülleri uygular.
- Satıra çift tıklayıp adresi düzeltirseniz o site yeniden taranır.
- Kişi bazlı e-posta tahmini ve LinkedIn kişi araması bilerek yoktur (KVKK: izinsiz kişisel veri toplanmaz).

### Tamamlanma ve otomatik kayıt
Tarama bitince sonuçlar `listeler\\Kategori_TARIH_SAAT.xlsx` olarak kendiliğinden yazılır; "Tamamlandı" ancak
dosya yazıldıktan sonra görünür. İptal ya da hata durumunda dosya yazılmaz, yüzde 100 olmaz; log: `loglar\\uygulama.log`.

### Mükerrer koruma
`loglar\\gecmis_kayitlar.json` taranıp kaydedilen alan adlarını tutar (www, http/https, yol ve sorgu atılır).
Yeni TXT/OSM/Google taramasında bunlar atlanır; "Mükerrerleri de tara" bunu kapatır. "Geçmişe aktar..." ile eski
XLSX/CSV/TXT dosyalarınızı ekleyebilirsiniz. Yalnızca web sitesi aranan taramalar geçmişe eklenmez.
`calistir.bat` geçmişi kullanmaz.

### E-posta temizliği
Sayfa kaçışları (`u003e`, `&gt;` ...) çözülür; `.kep.tr` adresleri `KEP Adresi` sütununa yazılır; sitenin alan adı
(ya da aynı marka adı) dışındaki adresler elenir (gmail, hotmail, outlook, yandex hariç).

### İzinli kişi listesi
"Kurumsal E-posta" altındaki düğmeyle kendi izinli listenizi (XLSX/CSV; CRM, form, kartvizit) ekleyin.
Başlıklar: `E-posta` (zorunlu), `Ad Soyad`, `Görev`, `İzin Kaynağı` (örnek: `izinli_kisiler_sablon.csv`).
- Eşleştirme yalnızca alan adıyla yapılır (`ad@firma.com` → `www.firma.com`). gmail, hotmail vb. eşleşmez.
  Aynı alan adındaki birden çok firma satırına aynı kişiler yazılır.
- Kişiler ayrı sütunlara yazılır; bir firmada birden çok kişi ` ; ` ile aynı sırada dizilir.
- Eşleşmeyenler XLSX'te `Eşleşmeyenler` sekmesine, CSV'de `..._eslesmeyen.csv` dosyasına düşer.
- İzin kaynağı boşsa `⚠ İZİN KAYNAĞI BOŞ` yazılır (XLSX'te satır sarı) ve dışa aktarmadan önce onay istenir.
- `.com` ve `.com.tr` ayrı alan adlarıdır, birbiriyle eşleşmez.
- Hücrelerin başındaki `=`, `+`, `-`, `@` işaretleri silinir (formül çalışmasın).
- XLSX: yeşil başlık, zebra satırlar, süzgeç, donmuş başlık, tıklanır adresler (hücrede birden çok adres varsa ilki).
  Mevcut dosyanın altına eklerken tablonun tamamı yeniden biçimlendirilir.
- Liste yalnızca bellekte tutulur; program kapanınca yeniden eklenir. Loglara adres yazılmaz.

**`calistir.bat`** (isteğe bağlı, komut satırı): en son kaydedilen TXT listesini tarar, sonucu
`raporlar\mails_TARIH_SAAT.txt` dosyasına yazar. `calistir.bat --ekle` ise `mails.txt` sonuna ekler.
Kayıtlı liste yoksa tarama yapmaz; bir `.txt` dosyasını üzerine sürükleyebilirsiniz.

Hatalar ve Google yedeği kayıtları: `loglar\uygulama.log` (e-posta, telefon ve API anahtarı yazılmaz).

Google Maps kaynağı için "Places API (New)" açık bir Google Cloud API anahtarı gerekir (ücretli olabilir; Google'ın şartları
sonuçların saklanmasını kısıtlar). Anahtar `ayarlar.json` dosyasında düz metin durur, paylaşmayın.
