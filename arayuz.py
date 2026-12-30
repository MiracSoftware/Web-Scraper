# -*- coding: utf-8 -*-
"""Kontrol paneli: hedefi ve veri modüllerini seç, tara, tek tabloda gör; kaydetme "Dışa aktar" penceresinden."""

import logging
import os
import sys
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk

sys.dont_write_bytecode = True

import aktar
import ayarlar
import bulucu
import gecmis
import kisiler
import moduller
import scraper

KLASOR = ayarlar.KLASOR
LISTELER = os.path.join(KLASOR, "listeler")
OSM, GOOGLE = "osm", "google"
LISTEDEN, ICRA_YOK = "Listeden tarandı", "Sitede icra/tahsilat ifadesi yok"
KAYDEDILIR = (bulucu.DOGRU, bulucu.ELLE, LISTEDEN)
VARSAYILAN_MODULLER = ["web", "eposta", "sabit", "cep"]
TABLO_SUTUNLARI = (("Firma", 170), ("Web sitesi", 200), ("Durum", 200), ("E-posta", 220), ("KEP Adresi", 200),
                   ("Kişi E-postası", 220), ("Kişi Ad Soyad", 160), ("Kişi Görevi", 140), ("İzin Kaynağı", 210),
                   ("Departman e-postası", 200), ("Sabit Hat / 444", 180), ("Cep Telefonu", 170),
                   ("Sosyal Medya", 280), ("Kaynak URL", 320))
gunluk = logging.getLogger("referans")


def yol_goster(yol: str) -> str:
    """'C:\\Users\\x\\Desktop\\referans-mail-scrape\\...' -> 'Masaüstü\\referans-mail-scrape\\...'"""
    parcalar = os.path.normpath(yol).split(os.sep)
    for i, parca in enumerate(parcalar):
        if parca.lower() in ("desktop", "masaüstü"):
            return "\\".join(["Masaüstü", *parcalar[i + 1:]])
    goreli = os.path.relpath(yol, KLASOR) if os.path.splitdrive(yol)[0] == os.path.splitdrive(KLASOR)[0] else ".."
    if goreli.startswith(".."):
        return os.path.normpath(yol)
    return "\\".join([os.path.basename(KLASOR), *goreli.split(os.sep)])


def listeyi_oku(yol: str):
    """TXT listesinden (kategori, adres) çiftleri; '--OTEL--' satırları kategori başlığıdır."""
    kategori, sonuc = os.path.splitext(os.path.basename(yol))[0], []
    with open(yol, encoding="utf-8-sig") as f:
        for satir in (s.strip() for s in f):
            if satir.startswith("--") and satir.endswith("--") and len(satir) > 4:
                kategori = satir[2:-2].strip()
            elif satir and not satir.startswith(("#", "--")):
                url = bulucu.url_duzenle(satir)
                if url:
                    sonuc.append((kategori, url))
    return sonuc


class Uygulama:
    def __init__(self, kok):
        self.kok = kok
        kok.title("Firma İletişim Bulucu")
        kok.geometry("1240x740")
        kok.minsize(1080, 660)
        ayar = ayarlar.oku()  # taşınan klasörden kalan yollar burada güncellenir
        self.son_dosyalar = ayar.get("son_dosyalar", {})
        self.durdur = threading.Event()
        self.arama_no = 0  # durdurulan aramadan geç gelen sonuçlar yok sayılır
        self.kategori_adi = ""
        self.kaydedildi = True
        self.calisiyor = False
        self.satirlar = {}
        self.notlar = []
        self.icra_vardi = False
        self.hukuk_vardi = False
        self.profil_uygulaniyor = False
        self.secim = ()  # tablodaki sonuçların toplandığı modüller
        self.kisiler, self.kisi_alanlari = [], {}  # izinli liste; yalnızca bellekte tutulur
        self.yuzde = self.atlanan = 0
        self.gecmis_seti = set()
        self.tekrar_tara = tk.BooleanVar(value=False)  # her açılışta kapalı
        self.aktif = {"kaynak": {}, "dogrula": {}, "tara": {}}

        self.kaynak = tk.StringVar(value=ayar.get("kaynak", OSM))
        self.anahtar = tk.StringVar(value=ayar.get("google_anahtari", ""))
        self.kategori = tk.StringVar()
        self.bolge = tk.StringVar(value=bulucu.TUM_TURKIYE)
        self.kelimeler = tk.StringVar()
        self.departman = tk.StringVar()
        self.yildiz = tk.StringVar(value="Hepsi")
        self.en_az = tk.StringVar(value="10")
        self.en_cok = tk.StringVar(value="100")
        self.icra_filtre = tk.BooleanVar(value=False)
        self.osm_yedek = tk.BooleanVar(value=ayar.get("osm_yedek", False))
        kayitli = ayar.get("moduller", VARSAYILAN_MODULLER)
        self.modul = {a: tk.BooleanVar(value=a in kayitli) for a in moduller.ANAHTARLAR}
        self.profil = tk.StringVar()

        ust = ttk.Frame(kok, padding=(10, 8, 10, 0))
        ust.pack(fill="x")
        ust.columnconfigure(0, weight=1)
        self.hedef_paneli(ust).grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.modul_paneli(ust).grid(row=0, column=1, sticky="nsew")

        self.ozet = ttk.Label(kok, font=("Segoe UI", 10, "bold"), wraplength=1200, padding=(12, 6, 12, 2))
        self.ozet.pack(fill="x")
        dugmeler = ttk.Frame(kok, padding=(10, 2))
        dugmeler.pack(fill="x")
        self.bul = ttk.Button(dugmeler, text="Taramayı başlat", command=self.baslat)
        self.bul.pack(side="left")
        self.listeden = ttk.Button(dugmeler, text="TXT listeden tara...", command=self.listeden_tara)
        self.listeden.pack(side="left", padx=(8, 0))
        self.dur = ttk.Button(dugmeler, text="Durdur", command=self.dur_tiklandi)
        self.dur.pack(side="left", padx=8)
        self.aktar_dugmesi = ttk.Button(dugmeler, text="Kaydet / Dışa aktar...", command=self.aktar_penceresi)
        self.aktar_dugmesi.pack(side="left")
        self.cubuk = ttk.Progressbar(dugmeler, length=140, maximum=100)
        self.cubuk.pack(side="left", padx=(12, 6))
        self.yuzde_yazisi = ttk.Label(dugmeler, text="")
        self.yuzde_yazisi.pack(side="left", padx=(0, 8))
        self.atlanan_yazisi = ttk.Label(dugmeler, text="", font=("Segoe UI", 9, "bold"))
        self.atlanan_yazisi.pack(side="left", padx=(0, 8))
        self.adim_yazisi = ttk.Label(dugmeler, text="")
        self.adim_yazisi.pack(side="left")

        self.durum = tk.StringVar(value="Bir satıra çift tıklayarak web adresini düzeltebilirsiniz.")
        alt = ttk.Label(kok, textvariable=self.durum, padding=(12, 6), wraplength=1040)
        alt.pack(side="bottom", fill="x")
        alt.bind("<Configure>", lambda e: alt.config(wraplength=e.width - 30))  # uzun mesaj kesilmesin
        alan = ttk.Frame(kok, padding=(10, 4, 10, 0))
        alan.pack(fill="both", expand=True)
        self.tablo = ttk.Treeview(alan, columns=[s[0] for s in TABLO_SUTUNLARI], show="headings", height=8)
        for ad, genislik in TABLO_SUTUNLARI:
            self.tablo.heading(ad, text="Web" if ad == "Web sitesi" else ad)
            self.tablo.column(ad, width=genislik, minwidth=80, stretch=False)
        dikey = ttk.Scrollbar(alan, orient="vertical", command=self.tablo.yview)
        yatay = ttk.Scrollbar(alan, orient="horizontal", command=self.tablo.xview)
        self.tablo.configure(yscrollcommand=dikey.set, xscrollcommand=yatay.set)
        dikey.pack(side="right", fill="y")
        yatay.pack(side="bottom", fill="x")
        self.tablo.pack(fill="both", expand=True)
        self.tablo.bind("<Double-1>", self.duzelt)

        for degisken in (self.kaynak, self.anahtar, self.kategori, self.bolge, self.kelimeler,
                         self.departman, self.osm_yedek):
            degisken.trace_add("write", self.guncelle)
        for degisken in self.modul.values():
            degisken.trace_add("write", self.modul_degisti)
        self.yildiz_alani.bind("<<ComboboxSelected>>", self.guncelle)
        kok.protocol("WM_DELETE_WINDOW", self.kapat)
        self.modul_degisti()

    def hedef_paneli(self, ana):
        panel = ttk.LabelFrame(ana, text="1. Hedef", padding=8)
        panel.columnconfigure(1, weight=1)
        rakam = (self.kok.register(lambda s: s == "" or s.isdigit()), "%P")

        def satir(no, etiket, alan):
            ttk.Label(panel, text=etiket).grid(row=no, column=0, sticky="w", padx=(0, 10), pady=2)
            alan.grid(row=no, column=1, sticky="we", pady=2)

        kaynaklar = ttk.Frame(panel)
        ttk.Radiobutton(kaynaklar, text="OpenStreetMap (ücretsiz)", variable=self.kaynak, value=OSM).pack(side="left")
        ttk.Radiobutton(kaynaklar, text="Google Maps (ücretli)",
                        variable=self.kaynak, value=GOOGLE).pack(side="left", padx=12)
        satir(0, "Nereden aransın?", kaynaklar)
        self.anahtar_alani = ttk.Entry(panel, textvariable=self.anahtar, show="•")
        satir(1, "Google API anahtarı", self.anahtar_alani)
        satir(2, "Sektör / Kategori", ttk.Combobox(panel, textvariable=self.kategori,
                                                   values=list(bulucu.KATEGORILER)))
        self.bolge_alani = ttk.Combobox(
            panel, textvariable=self.bolge,
            values=[bulucu.TUM_TURKIYE, *bulucu.BOLGELER, *sorted(bulucu.ILLER, key=bulucu.sade)])
        satir(3, "Bölge / Şehir", self.bolge_alani)
        satir(4, "Ek kelimeler (virgülle)", ttk.Entry(panel, textvariable=self.kelimeler))
        self.departman_alani = ttk.Combobox(panel, textvariable=self.departman,
                                            values=list(moduller.DEPARTMANLAR))
        satir(5, "Hedef departman", self.departman_alani)
        sayilar = ttk.Frame(panel)
        for etiket, degisken in (("En az", self.en_az), ("En çok", self.en_cok)):
            ttk.Label(sayilar, text=etiket).pack(side="left", padx=(0, 4))
            ttk.Spinbox(sayilar, textvariable=degisken, from_=1, to=5000, width=7,
                        validate="key", validatecommand=rakam).pack(side="left", padx=(0, 16))
        satir(6, "Kaç site?", sayilar)
        self.yildiz_alani = ttk.Combobox(panel, textvariable=self.yildiz, values=["Hepsi", "1", "2", "3", "4", "5"])
        satir(7, "Otel yıldızı", self.yildiz_alani)
        return panel

    def modul_paneli(self, ana):
        panel = ttk.LabelFrame(ana, text="2. Bu Taramada Ne Bulunsun?", padding=8)
        panel.columnconfigure(1, minsize=190)
        self.modul_kutu, self.modul_durum = {}, {}
        for no, (anahtar, etiket, _) in enumerate(moduller.MODULLER):
            kutu = ttk.Checkbutton(panel, text=etiket, variable=self.modul[anahtar])
            sira = no if no < 2 else no + 1  # 2. satır: Kurumsal E-posta altındaki izinli liste
            kutu.grid(row=sira, column=0, sticky="w", pady=1)
            yazi = ttk.Label(panel, width=25)
            yazi.grid(row=sira, column=1, sticky="w", padx=(10, 0))
            self.modul_kutu[anahtar], self.modul_durum[anahtar] = kutu, yazi
        liste = ttk.Frame(panel)
        liste.grid(row=2, column=0, sticky="w", padx=(22, 0), pady=1)
        ttk.Button(liste, text="İzinli kişi listesi ekle...", command=self.kisi_sec).pack(side="left")
        self.kisi_kaldir_dugmesi = ttk.Button(liste, text="Kaldır", width=7, command=self.kisi_kaldir,
                                              state="disabled")
        self.kisi_kaldir_dugmesi.pack(side="left", padx=(6, 0))
        self.kisi_yazisi = ttk.Label(panel, width=25, text="liste yok", wraplength=230)
        self.kisi_yazisi.grid(row=2, column=1, sticky="w", padx=(10, 0))
        self.icra_kutu = ttk.Checkbutton(panel, variable=self.icra_filtre,
                                         text="Yalnızca sitesinde icra / tahsilat / alacak geçenleri say")
        self.icra_kutu.grid(row=10, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.yedek_kutu = ttk.Checkbutton(panel, variable=self.osm_yedek,
                                          text="OSM yetersizse Google ile tamamla (ücretli olabilir)")
        self.yedek_kutu.grid(row=11, column=0, columnspan=2, sticky="w")

        mukerrer = ttk.Frame(panel)
        mukerrer.grid(row=12, column=0, columnspan=2, sticky="we", pady=(4, 0))
        ttk.Checkbutton(mukerrer, text="Mükerrerleri de tara", variable=self.tekrar_tara).pack(side="left")
        ttk.Button(mukerrer, text="Geçmişe aktar...", command=self.gecmise_aktar_sor).pack(side="left", padx=8)
        self.gecmis_yazisi = ttk.Label(mukerrer)
        self.gecmis_yazisi.pack(side="left")
        self.gecmis_goster()

        profiller = ttk.Frame(panel)
        profiller.grid(row=13, column=0, columnspan=2, sticky="we", pady=(6, 0))
        ttk.Label(profiller, text="Kayıtlı profil").pack(side="left")
        self.profil_alani = ttk.Combobox(profiller, textvariable=self.profil, state="readonly", width=22,
                                         values=list(ayarlar.presetler()))
        self.profil_alani.pack(side="left", padx=6)
        self.profil_alani.bind("<<ComboboxSelected>>", lambda _: self.profil_uygula(self.profil.get()))
        ttk.Button(profiller, text="Preset olarak kaydet...", command=self.profil_kaydet_sor).pack(side="left")
        ttk.Button(profiller, text="Sil", width=5, command=self.profil_sil).pack(side="left", padx=(6, 0))
        return panel

    # ---------- modüller ve profiller ----------
    def secili_moduller(self) -> tuple:
        return moduller.tamamla(a for a, v in self.modul.items() if v.get())

    def modul_degisti(self, *_):
        self.guncelle()
        if not self.calisiyor:
            for anahtar, yazi in self.modul_durum.items():
                yazi.config(text="○ hazır" if self.modul[anahtar].get() else "– kapalı")

    def sutunlari_goster(self, secili):
        gorunen = moduller.sutunlar(secili) + (kisiler.SUTUNLAR if self.kisiler else [])
        self.tablo.config(displaycolumns=[ad for ad, _ in TABLO_SUTUNLARI if ad in gorunen])

    def profil_icerigi(self) -> dict:
        return {"kategori": self.kategori.get().strip(), "bolge": self.bolge.get(),
                "kelimeler": self.kelimeler.get().strip(), "departman": self.departman.get().strip(),
                "moduller": list(self.secili_moduller()), "icra_filtre": self.icra_filtre.get()}

    def profil_uygula(self, ad):
        profil = ayarlar.presetler().get(ad)
        if not profil:
            return
        self.profil_uygulaniyor = True  # otomatik işaretlemeler profilin seçimini ezmesin
        try:
            for alan, degisken in (("kategori", self.kategori), ("bolge", self.bolge),
                                   ("kelimeler", self.kelimeler), ("departman", self.departman)):
                if alan in profil:
                    degisken.set(profil[alan])
            secili = profil.get("moduller", [])
            for anahtar, degisken in self.modul.items():
                degisken.set(anahtar in secili)
        finally:
            self.profil_uygulaniyor = False
        if "icra_filtre" in profil:
            self.icra_filtre.set(profil["icra_filtre"])
        self.profil.set(ad)
        self.modul_degisti()
        self.durum.set(f"'{ad}' profili uygulandı.")

    def profil_kaydet_sor(self):
        ad = simpledialog.askstring("Preset olarak kaydet", "Profil adı:", initialvalue=self.profil.get(),
                                    parent=self.kok)
        if ad and ad.strip():
            ad = ad.strip()
            if ad in ayarlar.presetler() and not messagebox.askyesno(
                    "Profil var", f"'{ad}' profilinin üzerine yazılsın mı?"):
                return
            self.profil_kaydet(ad)

    def profil_kaydet(self, ad):
        try:
            ayarlar.preset_kaydet(ad, self.profil_icerigi())
        except OSError as e:
            return messagebox.showerror("Kaydedilemedi", str(e))
        self.profil_alani.config(values=list(ayarlar.presetler()))
        self.profil.set(ad)
        self.durum.set(f"'{ad}' profili kaydedildi.")

    def profil_sil(self):
        ad = self.profil.get()
        if not ad or not messagebox.askyesno("Profili sil", f"'{ad}' silinsin mi?"):
            return
        try:
            silindi = ayarlar.preset_sil(ad)
        except OSError as e:
            return messagebox.showerror("Silinemedi", str(e))
        self.profil_alani.config(values=list(ayarlar.presetler()))
        if silindi:
            self.profil.set("")
            self.durum.set(f"'{ad}' profili silindi.")
        else:
            self.durum.set("Hazır profiller silinemez.")

    # ---------- mükerrer geçmişi ----------
    def gecmis_goster(self):
        self.gecmis_yazisi.config(text=f"Geçmiş: {len(gecmis.oku())} alan adı")

    def gecmise_aktar_sor(self):
        yol = filedialog.askopenfilename(title="Daha önce taranan kayıtlar", initialdir=LISTELER
                                         if os.path.isdir(LISTELER) else KLASOR,
                                         filetypes=[("Excel / CSV / TXT", "*.xlsx *.xlsm *.csv *.txt")])
        if yol:
            self.gecmise_aktar(yol)

    def gecmise_aktar(self, yol):
        try:
            if yol.lower().endswith(".txt"):
                urller = [url for _, url in listeyi_oku(yol)]
            else:
                urller = gecmis.dosyadan(yol, (*KAYDEDILIR, ICRA_YOK))
            yeni = gecmis.ekle(urller)
        except ValueError as e:
            return messagebox.showerror("Aktarılamadı", str(e))
        except Exception as e:
            gunluk.error("Geçmişe aktarma hatası: %s", type(e).__name__)
            return messagebox.showerror("Aktarılamadı", f"Dosya işlenemedi ({type(e).__name__}).")
        tekil = len({gecmis.anahtar(u) for u in urller} - {""})
        gunluk.info("Geçmişe aktarıldı: %d yeni alan adı", yeni)
        self.gecmis_goster()
        mesaj = f"{len(urller)} kayıt okundu: {yeni} yeni alan adı eklendi, {tekil - yeni} zaten vardı."
        self.durum.set(mesaj)
        messagebox.showinfo("Geçmişe aktarıldı", mesaj)

    def gecmise_yaz(self, satirlar):
        """Dosyaya yazılmış (ya da filtreyle elenmiş) ve gerçekten taranmış siteleri geçmişe ekler."""
        if moduller.veri_var(self.secim):  # yalnızca web sitesi modunda site taranmaz
            gecmis.ekle(s["Web sitesi"] for s in satirlar
                        if s.get("_tarandi") and s["Durum"] in (*KAYDEDILIR, ICRA_YOK))
            self.gecmis_goster()

    def atlandi(self, no):
        if no == self.arama_no:
            self.atlanan += 1
            self.atlanan_yazisi.config(text=f"{self.atlanan} mükerrer atlandı")

    # ---------- izinli kişi listesi ----------
    def kisi_sec(self):
        yol = filedialog.askopenfilename(
            title="İzinli kişi listesi", filetypes=[("Excel / CSV", "*.xlsx *.xlsm *.csv")], initialdir=KLASOR)
        if yol:
            self.kisi_yukle(yol)

    def kisi_yukle(self, yol):
        try:
            liste = kisiler.oku(yol)
        except ValueError as e:
            return messagebox.showerror("Liste okunamadı", str(e))
        except Exception as e:  # bozuk ya da açık dosya
            gunluk.error("Kişi listesi okunamadı: %s", type(e).__name__)
            return messagebox.showerror("Liste okunamadı", "Dosya açılamadı. XLSX ya da CSV seçin.")
        if not liste:
            return messagebox.showinfo("Liste boş", "Dosyada e-posta adresi yok.")
        self.kisileri_ayarla(liste)
        bos = sum(not k["izin"] for k in liste)
        if bos:
            gunluk.warning("İzinli liste: %d kayıtta izin kaynağı boş", bos)
            messagebox.showwarning("İzin kaynağı boş",
                                   f"{len(liste)} kişinin {bos} tanesinde izin kaynağı boş.\n"
                                   f"Tabloda ve dışa aktarımda '{kisiler.BOS_IZIN}' olarak işaretlenecek.")

    def kisi_kaldir(self):
        self.kisileri_ayarla([])

    def kisileri_ayarla(self, liste):
        self.kisiler, self.kisi_alanlari = liste, kisiler.harita(liste)
        self.kisi_kaldir_dugmesi.config(state="normal" if liste else "disabled")
        for kimlik in self.satirlar:
            self.goster(kimlik)
        if self.satirlar:
            self.kaydedildi = False
        self.sutunlari_goster(self.secim if self.satirlar or self.calisiyor else self.secili_moduller())
        self.kisi_durumu()

    def kisi_durumu(self):
        if not self.kisiler:
            metin = "liste yok"
        elif not self.satirlar:
            metin = f"{len(self.kisiler)} kişi yüklü"
        else:  # sayılar tablodaki dolu satırlarla birebir aynıdır
            satirlar = list(self.satirlar.values())
            yeni, kalan = kisiler.eslestir(self.kisiler, satirlar)
            dolu = [s for s in yeni if s["Kişi E-postası"]]
            metin = f"{len(dolu)} satırda {len(self.kisiler) - len(kalan)} kişi · {len(kalan)} eşleşmedi"
            disarida = sum(s["Durum"] not in KAYDEDILIR for s in dolu)
            if disarida:
                metin += f"\n{disarida} satır doğrulanmadı (aktarılmaz)"
        self.kisi_yazisi.config(text=metin)

    def ek_kelimeler(self) -> list:
        return [k.strip() for k in self.kelimeler.get().split(",") if k.strip()]

    def cozumle(self):
        """Formdaki seçimlerden (arama, bölge, yıldız) üretir."""
        arama, bolge, yazilan = bulucu.metni_coz(self.kategori.get(), self.bolge.get())
        if yazilan and not arama:
            arama = "otel"
        yildiz = None
        if bulucu.otel_mi(arama):
            secili = self.yildiz.get()
            yildiz = yazilan or (int(secili) if secili.isdigit() else None)
        return arama, bolge, yildiz

    def guncelle(self, *_):
        arama, bolge, _yildiz = self.cozumle()
        _, yazi_bolgesi, yazi_yildizi = bulucu.metni_coz(self.kategori.get(), "")
        otel = bulucu.otel_mi(arama)
        if not otel:
            self.yildiz.set("Hepsi")
        elif yazi_yildizi:
            self.yildiz.set(str(yazi_yildizi))
        # Yazının içinde bölge/yıldız varsa ilgili kutu kilitlenir
        self.yildiz_alani.config(state="readonly" if otel and not yazi_yildizi else "disabled")
        self.bolge_alani.config(state="disabled" if yazi_bolgesi else "normal")
        google = self.kaynak.get() == GOOGLE
        yedek = not google and self.osm_yedek.get()
        self.anahtar_alani.config(state="normal" if google or yedek else "disabled")
        self.yedek_kutu.config(state="disabled" if google else "normal")

        hukuk, icra = bulucu.hukuk_mu(arama), bulucu.icra_terimi_mi(arama)
        secili = self.secili_moduller()
        veri = moduller.veri_var(secili)
        if veri and not self.modul["web"].get():
            self.modul["web"].set(True)  # veri modülleri site gerektirir
        self.modul_kutu["web"].config(state="disabled" if veri else "normal")
        if icra != self.icra_vardi:  # terim yazılınca filtre kendiliğinden açılır, kapatılabilir
            self.icra_filtre.set(icra)
            self.icra_vardi = icra
        if not (hukuk and veri):  # filtre siteyi taramayı gerektirir
            self.icra_filtre.set(False)
        self.icra_kutu.config(state="normal" if hukuk and veri else "disabled")
        # hukuk/icra taramasında sabit hat baştan işaretlenir; istenirse kaldırılır
        onceki, self.hukuk_vardi = self.hukuk_vardi, hukuk and veri
        if self.hukuk_vardi and not onceki and not self.profil_uygulaniyor:
            self.modul["sabit"].set(True)
        self.departman_alani.config(state="normal" if self.modul["departman"].get() else "disabled")

        metin = f"Aranacak: {arama or '-'}  |  {bolge}"
        if otel:
            yildiz_secimi = self.yildiz.get()
            metin += f"  |  {yildiz_secimi + ' yıldız' if yildiz_secimi.isdigit() else 'tüm yıldızlar'}"
            if google and yildiz_secimi.isdigit():
                metin += "  (Google yıldız bilgisi vermez, sonuç yaklaşıktır)"
        if self.ek_kelimeler():
            metin += "  |  ek: " + ", ".join(self.ek_kelimeler())
        if "departman" in secili:
            metin += "  |  departman: " + (", ".join(moduller.departman_secimi(self.departman.get()))
                                           if self.departman.get().strip() else "hepsi")
        if not secili:
            metin += "  |  En az bir veri modülü seçin"
        self.ozet.config(text=metin)
        if not self.satirlar and not self.calisiyor:
            self.sutunlari_goster(secili)
        hazir = bool(arama) and bool(secili) and (not (google or yedek) or self.anahtar.get().strip())
        self.listeden.config(state="disabled" if self.calisiyor or not secili else "normal")
        self.bul.config(state="normal" if hazir and not self.calisiyor else "disabled")
        self.dur.config(state="normal" if self.calisiyor else "disabled")
        self.aktar_dugmesi.config(state="normal" if self.satirlar else "disabled")

    def ayar_kaydet(self):
        ayarlar.yaz(son_dosyalar=self.son_dosyalar, kaynak=self.kaynak.get(),
                    google_anahtari=self.anahtar.get().strip(),
                    moduller=list(self.secili_moduller()), osm_yedek=self.osm_yedek.get(),
                    sabit_haric=not self.modul["sabit"].get())  # calistir.bat bunu okur

    def yeni_is(self, kategori: str):
        """Tabloyu temizleyip yeni bir arama/tarama başlatır; (iş no, durdurma işareti) döndürür."""
        self.kategori_adi = kategori
        self.secim = self.secili_moduller()
        self.aktif = {"kaynak": {}, "dogrula": {}, "tara": {}}
        self.tablo.delete(*self.tablo.get_children())
        self.sutunlari_goster(self.secim)
        self.satirlar, self.notlar = {}, []
        self.kaydedildi = True
        self.yuzde = self.atlanan = 0
        self.gecmis_seti = set() if self.tekrar_tara.get() else set(gecmis.oku())
        self.yuzde_yazisi.config(text="aranıyor...")
        self.atlanan_yazisi.config(text="")
        self.kisi_durumu()
        self.arama_no += 1
        durdur = self.durdur = threading.Event()
        self.calisiyor = True
        self.guncelle()
        self.cubuk.config(mode="indeterminate", value=0)
        self.cubuk.start(15)
        self.modul_durumlari()
        try:
            self.ayar_kaydet()
        except OSError:
            gunluk.warning("ayarlar.json yazılamadı")  # arama yine de sürsün
        return self.arama_no, durdur

    def adim_isle(self, no, tur, ad, basladi):
        if no != self.arama_no:
            return
        sayac = self.aktif[tur]
        sayac[ad] = sayac.get(ad, 0) + (1 if basladi else -1)
        if sayac[ad] <= 0:
            del sayac[ad]
        self.modul_durumlari()

    def modul_durumlari(self, son: str = ""):
        """Her modülün canlı durumu. son: iş bittiyse 'bitti', 'durduruldu' ya da 'hata'."""
        aktif = {tur: list(sayac) for tur, sayac in self.aktif.items()}
        for anahtar, _, sutun in moduller.MODULLER:
            if anahtar not in self.secim:
                metin = "– kapalı"
            else:
                adet = (self.dogru_sayisi() if anahtar == "web"
                        else sum(bool(s.get(sutun)) for s in self.satirlar.values()))
                birim = f"{adet} doğrulandı" if anahtar == "web" else f"{adet} sitede bulundu"
                if son:
                    metin = {"bitti": "✔ bitti", "durduruldu": "■ durduruldu", "hata": "✖ hata"}[son]
                elif anahtar == "web":
                    metin = ("⏳ aranıyor" if aktif["kaynak"] and not self.satirlar else
                             "⏳ doğrulanıyor" if aktif["dogrula"] else "● çalışıyor")
                else:
                    metin = "⏳ taranıyor" if aktif["tara"] else "○ sırada"
                metin += f" · {birim}"
            self.modul_durum[anahtar].config(text=metin)

        def kisa(adlar):
            return ", ".join(adlar[:2]) + (f" (+{len(adlar) - 2})" if len(adlar) > 2 else "")

        parcalar = []
        if not son:
            if aktif["kaynak"] and not self.satirlar:
                parcalar.append(f"{kisa(aktif['kaynak'])} aranıyor")
            if aktif["dogrula"]:
                parcalar.append(f"doğrulanıyor: {kisa(aktif['dogrula'])}")
            if aktif["tara"]:
                parcalar.append(f"taranıyor: {kisa(aktif['tara'])}")
        self.adim_yazisi.config(text="  |  ".join(parcalar)[:90])

    def is_bitti(self, sonuc: str):
        """sonuc: 'bitti' (dosya yazıldı), 'kayitsiz' (yazılacak kayıt yok), 'durduruldu', 'hata'.
        %100 yalnızca ilk ikisinde görünür."""
        self.calisiyor = False
        self.aktif = {"kaynak": {}, "dogrula": {}, "tara": {}}
        if sonuc in ("bitti", "kayitsiz"):
            self.yuzde = 100
        self.cubuk.stop()
        self.cubuk.config(mode="determinate", value=self.yuzde)
        ek = {"bitti": "Tamamlandı", "kayitsiz": "kayıt yok", "durduruldu": "İptal edildi",
              "hata": "Hata ile durdu"}[sonuc]
        self.yuzde_yazisi.config(text=f"%{self.yuzde} · {ek}")
        self.modul_durumlari("bitti" if sonuc == "kayitsiz" else sonuc)
        self.guncelle()

    def calistir(self, hedef, kutu, no, en_az=0):
        """İşi ayrı parçacıkta yürütür; sonuç ancak parçacık tamamen bittikten sonra işlenir."""
        is_parcacigi = threading.Thread(target=hedef, daemon=True)
        is_parcacigi.start()

        def bekle():
            if no != self.arama_no:  # iptal edildi
                return
            if is_parcacigi.is_alive():
                self.kok.after(100, bekle)
            else:  # parçacığın son gönderdiği satırlar önce işlensin
                self.kok.after(10, self.sonlandir, no, kutu, en_az)

        self.kok.after(100, bekle)

    def otomatik_kaydet(self, satirlar):
        """Sonuçları listeler klasörüne yeni bir XLSX olarak yazar; (yol, eşleşmeyen kişiler) döndürür."""
        os.makedirs(LISTELER, exist_ok=True)
        ad = f"{aktar.dosya_adi(self.kategori_adi)}_{datetime.now():%Y-%m-%d_%H%M}.xlsx"
        yol = aktar.bos_yol(os.path.join(LISTELER, ad))
        sutunlar, ek, kalan = moduller.sutunlar(self.secim), {}, []
        if self.kisiler:
            satirlar, kalan = kisiler.eslestir(self.kisiler, satirlar, list(self.satirlar.values()))
            sutunlar, ek = kisiler.sutunlara_ekle(sutunlar), {"eslesmeyen": kalan}
        gecici = yol + ".yaziliyor"
        try:
            aktar.xlsx_yaz(gecici, satirlar, sutunlar, False, **ek)
            os.replace(gecici, yol)  # yarım dosya kalmaz
        finally:
            if os.path.exists(gecici):
                os.remove(gecici)
        return yol, kalan

    def sonlandir(self, no, kutu, en_az):
        """Parçacık bitti: dosyayı yaz, geçmişi işle, ancak ondan sonra 'Tamamlandı' de."""
        if no != self.arama_no:
            return
        if not kutu.get("tamam"):
            return self.hata_ile_dur(kutu.get("hata") or "Tarama beklenmedik biçimde sonlandı.")
        tum = list(self.satirlar.values())
        adresli = [s for s in tum if s["Web sitesi"]]
        if adresli and all(s["Durum"] == "Açılmıyor" for s in adresli):
            gunluk.error("Hiçbir site açılamadı (%d adres)", len(adresli))
            return self.hata_ile_dur("Hiçbir site açılamadı (bağlantı sorunu ya da zaman aşımı).")

        satirlar = [s for s in tum if s["Durum"] in KAYDEDILIR]
        self.cubuk.stop()
        self.durum.set("Tarama bitti, sonuç dosyası yazılıyor...")
        self.kok.update_idletasks()
        yol, kalan = "", []
        try:
            if satirlar:
                yol, kalan = self.otomatik_kaydet(satirlar)
        except Exception as e:
            gunluk.error("Otomatik kayıt başarısız: %s", type(e).__name__)
            return self.hata_ile_dur(f"Çıktı dosyası yazılamadı ({type(e).__name__}). Sonuçlar tabloda; "
                                     "'Kaydet / Dışa aktar' ile kaydedin.")
        try:
            self.gecmise_yaz(tum)
        except OSError as e:
            gunluk.error("Geçmiş yazılamadı: %s", type(e).__name__)
            yazildi = f" Çıktı dosyası yazıldı: {yol_goster(yol)}." if yol else ""
            return self.hata_ile_dur("Mükerrer geçmişi kaydedilemedi." + yazildi)
        self.kaydedildi = True
        self.is_bitti("bitti" if yol else "kayitsiz")

        parcalar = [f"Tamamlandı: {len(satirlar)} kayıt yazıldı: {yol_goster(yol)}" if yol else
                    "Tarama sonlandı: yazılacak yeni kayıt yok, dosya oluşturulmadı."]
        if moduller.veri_var(self.secim) and satirlar:
            alanlar = moduller.sutunlar(self.secim)[4:-1]
            dolu = sum(any(s.get(a) for a in alanlar) for s in satirlar)
            parcalar.append(f"{dolu} sitede seçili bilgilerden en az biri bulundu.")
        if self.atlanan:
            parcalar.append(f"{self.atlanan} mükerrer atlandı.")
        if kalan:
            parcalar.append(f"{len(kalan)} kişi eşleşmedi ('Eşleşmeyenler' sekmesi).")
        bos = sum(not k["izin"] for k in self.kisiler)
        if yol and bos:
            parcalar.append(f"UYARI: {bos} kişide izin kaynağı boş.")
        eksik = len(satirlar) < en_az
        if eksik:
            parcalar.append(f"İstediğiniz en az {en_az} sayısına ulaşılamadı.")
        parcalar += self.notlar
        gunluk.info("Tarama tamamlandı: %d kayıt, %d mükerrer atlandı", len(satirlar), self.atlanan)
        self.durum.set("  |  ".join(parcalar))
        uyar = eksik or self.notlar or (yol and bos)
        (messagebox.showwarning if uyar else messagebox.showinfo)(
            "Tamamlandı" if yol else "Tarama sonlandı", "\n\n".join(parcalar))

    def silinebilir(self) -> bool:
        return self.kaydedildi or messagebox.askyesno(
            "Kaydedilmemiş sonuçlar", "Tablodaki sonuçlar kaydedilmedi. Silinip devam edilsin mi?")

    def baslat(self):
        try:
            en_az, en_cok = int(self.en_az.get()), int(self.en_cok.get())
        except ValueError:
            return messagebox.showerror("Hata", "En az ve en çok alanlarına sayı yazın.")
        if en_az < 1 or en_cok < en_az:
            return messagebox.showerror("Hata", "'En çok' sayısı 'en az' sayısından küçük olamaz.")

        if not self.silinebilir():
            return

        arama, bolge, yildiz = self.cozumle()
        girilen = self.anahtar.get().strip()
        google = self.kaynak.get() == GOOGLE
        anahtar = girilen if google else None
        yedek = girilen if not google and self.osm_yedek.get() else None
        filtre, ekler, departman = self.icra_filtre.get(), self.ek_kelimeler(), self.departman.get()
        kategori = self.kategori.get().strip()
        no, durdur = self.yeni_is(kategori)
        secim = self.secim
        veri = moduller.veri_var(secim)
        self.durum.set("Aranıyor; seçili bilgiler toplanıyor..." if veri else "Web siteleri aranıyor...")

        def incele(url, durum):
            bilgi = scraper.iletisim_topla(url, secim, durdur, departman)
            if filtre and bilgi["acilan"] and not bilgi["terim"]:
                durum = ICRA_YOK
            return durum, bilgi

        def bildir(ad, url, durum, ek):
            self.kok.after(0, self.satir_ekle, no, kategori, ad, url, durum, ek)

        def not_dus(mesaj):
            self.kok.after(0, self.not_ekle, no, mesaj)

        gecmis_seti, kutu = self.gecmis_seti, {}

        def atla(url):
            if gecmis.anahtar(url) not in gecmis_seti:
                return False
            self.kok.after(0, self.atlandi, no)
            return True

        def calis():
            try:
                bulucu.ara(arama, bolge, yildiz, en_cok, anahtar, bildir, durdur,
                           en_az=en_az, yedek_anahtar=yedek, bilgi=not_dus, ekler=ekler,
                           incele=incele if veri else None,  # veri modülü yoksa tarayıcı çalışmaz
                           adim=lambda *a: self.kok.after(0, self.adim_isle, no, *a), atla=atla,
                           ilerleme=lambda i, t: self.kok.after(0, self.ilerleme, no, i, t))
                kutu["tamam"] = True
            except Exception as e:
                gunluk.error("Arama hatası: %s", type(e).__name__)
                kutu["hata"] = str(e)

        self.calistir(calis, kutu, no, en_az)

    def listeden_tara(self):
        son = self.son_dosyalar.get("txt", "")
        yol = filedialog.askopenfilename(
            title="Taranacak site listesi", filetypes=[("TXT dosyası", "*.txt")],
            initialdir=os.path.dirname(son) if son else KLASOR,
            initialfile=os.path.basename(son) if son else "")
        if yol:
            self.listeyi_tara(yol)

    def listeyi_tara(self, yol):
        try:
            liste = listeyi_oku(yol)
        except (OSError, UnicodeError) as e:
            return messagebox.showerror("Liste okunamadı", str(e))
        if not liste:
            return messagebox.showinfo("Liste boş", "Dosyada web adresi yok.")
        if not self.silinebilir():
            return
        no, durdur = self.yeni_is(os.path.splitext(os.path.basename(yol))[0])
        secim, departman = self.secim, self.departman.get()
        veri = moduller.veri_var(secim)
        if not self.tekrar_tara.get():
            gorulen, yeniler = set(self.gecmis_seti), []
            for kategori, url in liste:
                alan = gecmis.anahtar(url)
                if alan and alan in gorulen:
                    self.atlandi(no)
                else:
                    gorulen.add(alan)
                    yeniler.append((kategori, url))
            liste = yeniler
        self.cubuk.stop()
        self.cubuk.config(mode="determinate", value=0)
        self.yuzde_yazisi.config(text=f"%0 · 0/{len(liste)} kayıt")
        self.durum.set(f"{len(liste)} site işleniyor...")

        def tek(kategori, url):
            tur, alan = ("tara" if veri else "dogrula"), bulucu.alan_adi(url)
            if durdur.is_set():
                return kategori, url, "", {}
            self.kok.after(0, self.adim_isle, no, tur, alan, True)
            ek, durum = {}, "Açılmıyor"
            try:
                if veri:
                    ek = scraper.iletisim_topla(url, secim, durdur, departman)
                    durum = LISTEDEN if ek["acilan"] else "Açılmıyor"
                else:  # yalnızca web sitesi: tarayıcı açılmaz, adres kontrol edilir
                    sonuc = bulucu.dogrula("", url)
                    durum = LISTEDEN if sonuc == bulucu.DOGRU else sonuc
            except Exception as e:
                gunluk.error("%s taranamadı: %s", alan, type(e).__name__)
            self.kok.after(0, self.adim_isle, no, tur, alan, False)
            return kategori, url, durum, ek

        kutu = {}

        def calis():
            havuz = ThreadPoolExecutor(max_workers=8)
            try:
                isler = as_completed([havuz.submit(tek, *kayit) for kayit in liste])
                for sira, is_ in enumerate(isler, start=1):
                    if durdur.is_set():
                        break
                    kategori, url, durum, ek = is_.result()
                    self.kok.after(0, self.satir_ekle, no, kategori, bulucu.alan_adi(url), url, durum, ek)
                    self.kok.after(0, self.ilerleme, no, sira, len(liste))
                kutu["tamam"] = True
            except Exception as e:
                gunluk.error("Liste taraması hatası: %s", type(e).__name__)
                kutu["hata"] = f"Liste taraması yarıda kaldı ({type(e).__name__})."
            finally:
                havuz.shutdown(cancel_futures=True)

        self.calistir(calis, kutu, no)

    def ilerleme(self, no, yapilan, toplam):
        """İşlenen kayıt yüzdesi. 99'da bekler; %100 ancak dosya yazıldıktan sonra."""
        if no == self.arama_no and toplam:
            self.yuzde = min(99, 100 * yapilan // toplam)
            self.cubuk.stop()
            self.cubuk.config(mode="determinate", value=self.yuzde)
            self.yuzde_yazisi.config(text=f"%{self.yuzde} · {yapilan}/{toplam} kayıt")

    def not_ekle(self, no, mesaj):
        if no == self.arama_no:
            self.notlar.append(mesaj)
            self.durum.set(mesaj)

    def goster(self, kimlik):
        satir = self.satirlar[kimlik]
        satir = {**satir, **kisiler.satir_alanlari(satir, self.kisi_alanlari)}
        self.tablo.item(kimlik, values=[kisiler.temizle(satir.get(ad, "")) for ad, _ in TABLO_SUTUNLARI])

    def satir_ekle(self, no, kategori, ad, url, durum, ek=None):
        if no != self.arama_no:
            return
        ek = ek or {}
        kimlik = self.tablo.insert("", "end")
        self.satirlar[kimlik] = {"Kategori": kategori, "Firma": ad, "Web sitesi": url, "Durum": durum,
                                 **{s: ek.get(s, "") for s in moduller.sutunlar(self.secim)[4:]},
                                 "_tarandi": bool(ek.get("acilan"))}
        self.goster(kimlik)
        self.kaydedildi = False
        self.durum.set(f"Kontrol edilen firma: {len(self.satirlar)}, doğrulanan site: {self.dogru_sayisi()}")
        self.aktar_dugmesi.config(state="normal")
        if self.kisiler:
            self.kisi_durumu()
        if self.calisiyor:
            self.modul_durumlari()

    def dogru_sayisi(self):
        return sum(s["Durum"] in KAYDEDILIR for s in self.satirlar.values())

    def dur_tiklandi(self):
        self.durdur.set()
        self.arama_no += 1
        self.is_bitti("durduruldu")
        gunluk.info("Tarama iptal edildi: %d kayıt tabloda", len(self.satirlar))
        self.durum.set(f"İptal edildi. Dosya yazılmadı; {self.dogru_sayisi()} doğrulanmış site tabloda "
                       f"('Kaydet / Dışa aktar' ile kaydedebilirsiniz). Log: {yol_goster(ayarlar.GUNLUK_DOSYASI)}")

    def hata_ile_dur(self, mesaj):
        self.is_bitti("hata")
        log = yol_goster(ayarlar.GUNLUK_DOSYASI)
        self.durum.set(f"Hata ile durdu: {mesaj} Log: {log}")
        messagebox.showerror("Hata ile durdu", f"{mesaj}\n\nLog: {log}")

    def kapat(self):
        if self.kaydedildi or messagebox.askyesno("Çıkış", "Sonuçlar kaydedilmedi. Yine de kapatılsın mı?"):
            self.durdur.set()
            self.kok.destroy()

    def aktar_penceresi(self):
        pencere = tk.Toplevel(self.kok)
        pencere.title("Kaydet / Dışa aktar")
        pencere.transient(self.kok)
        pencere.resizable(False, False)
        cerceve = ttk.Frame(pencere, padding=16)
        cerceve.pack(fill="both")
        tur = tk.StringVar(value="excel")
        excel_turu = tk.StringVar(value="xlsx")
        ekle = tk.BooleanVar(value=False)
        hepsi = tk.BooleanVar(value=False)

        ttk.Label(cerceve, text="Dosya türü").pack(anchor="w")
        ttk.Radiobutton(cerceve, text="TXT (yalnızca site listesi)", variable=tur, value="txt").pack(anchor="w")
        ttk.Radiobutton(cerceve, text="Excel", variable=tur, value="excel").pack(anchor="w")
        excel_alani = ttk.Frame(cerceve, padding=(24, 0, 0, 0))
        ttk.Radiobutton(excel_alani, text="XLSX (Excel çalışma kitabı)", variable=excel_turu, value="xlsx").pack(anchor="w")
        ttk.Radiobutton(excel_alani, text="CSV (noktalı virgülle ayrılmış)", variable=excel_turu, value="csv").pack(anchor="w")
        ttk.Checkbutton(excel_alani, text="Doğrulanmayan ve sitesi olmayan firmaları da yaz", variable=hepsi).pack(anchor="w")

        nasil = ttk.Frame(cerceve)
        nasil.pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Label(nasil, text="Nasıl kaydedilsin?").pack(anchor="w")
        ttk.Radiobutton(nasil, text="Yeni dosya oluştur", variable=ekle, value=False).pack(anchor="w")
        ttk.Radiobutton(nasil, text="Mevcut bir dosyanın altına ekle", variable=ekle, value=True).pack(anchor="w")

        def excel_goster(*_):
            if tur.get() == "excel":
                excel_alani.pack(anchor="w", before=nasil)
            else:
                excel_alani.pack_forget()

        tur.trace_add("write", excel_goster)
        excel_goster()

        def devam():
            uzanti = "txt" if tur.get() == "txt" else excel_turu.get()
            tumu = uzanti != "txt" and hepsi.get()
            satirlar = [s for s in self.satirlar.values() if tumu or s["Durum"] in KAYDEDILIR]
            if not satirlar:
                return messagebox.showinfo("Kaydedilecek kayıt yok", "Doğrulanmış site yok.", parent=pencere)
            if uzanti != "txt" and not self.izin_onayi(pencere):
                return
            yol = self.dosya_sor(uzanti, ekle.get(), pencere)
            if yol and self.disa_aktar(uzanti, yol, ekle.get(), satirlar, pencere):
                pencere.destroy()

        ttk.Button(cerceve, text="Dosyayı seç ve kaydet", command=devam).pack(anchor="e", pady=(12, 0))
        pencere.grab_set()
        return pencere

    def izin_onayi(self, ust) -> bool:
        bos = sum(not k["izin"] for k in self.kisiler)
        return not bos or messagebox.askokcancel(
            "İzin kaynağı boş", f"{bos} kişide izin kaynağı boş. Dosyada '{kisiler.BOS_IZIN}' olarak "
                                "işaretlenecek.\n\nDevam edilsin mi?", icon="warning", parent=ust)

    def dosya_sor(self, uzanti, ekle, ust):
        turler = [(uzanti.upper() + " dosyası", "*." + uzanti)]
        son = self.son_dosyalar.get(uzanti, "")
        if not son and uzanti == "txt":
            son = os.path.join(KLASOR, "sites.txt")
        if ekle:
            return filedialog.askopenfilename(
                parent=ust, title="Altına eklenecek dosya", filetypes=turler,
                initialdir=os.path.dirname(son) if son else LISTELER,
                initialfile=os.path.basename(son) if os.path.exists(son) else "")
        os.makedirs(LISTELER, exist_ok=True)
        oneri = aktar.bos_yol(os.path.join(LISTELER, aktar.dosya_adi(self.kategori_adi) + "." + uzanti))
        yol = filedialog.asksaveasfilename(
            parent=ust, title="Yeni dosya", filetypes=turler, defaultextension="." + uzanti,
            initialdir=LISTELER, initialfile=os.path.basename(oneri), confirmoverwrite=False)
        return aktar.bos_yol(yol) if yol else ""  # var olan dosyanın üzerine yazılmaz

    def disa_aktar(self, uzanti, yol, ekle, satirlar, ust):
        yol = os.path.normpath(yol)
        sutunlar, ek, kalan = moduller.sutunlar(self.secim), {}, []
        if self.kisiler and uzanti != "txt":
            satirlar, kalan = kisiler.eslestir(self.kisiler, satirlar, list(self.satirlar.values()))
            sutunlar, ek = kisiler.sutunlara_ekle(sutunlar), {"eslesmeyen": kalan}
        try:
            adet = aktar.YAZICILAR[uzanti](yol, satirlar, sutunlar, ekle, **ek)
            self.son_dosyalar[uzanti] = yol
            self.ayar_kaydet()
        except PermissionError:
            messagebox.showerror("Kaydedilemedi", "Dosya başka bir programda (örn. Excel) açık olabilir. "
                                                  "Kapatıp tekrar deneyin.", parent=ust)
            return False
        except Exception as e:  # bozuk dosya, uyumsuz sütun vb.
            gunluk.error("Dışa aktarma hatası: %s", type(e).__name__)
            messagebox.showerror("Kaydedilemedi", str(e), parent=ust)
            return False
        self.kaydedildi = True
        if uzanti != "txt":  # TXT yalnızca adres listesi; toplanan veri kaydedilmiş sayılmaz
            try:
                self.gecmise_yaz(satirlar)
            except OSError as e:
                gunluk.error("Geçmiş yazılamadı: %s", type(e).__name__)
        not_ = ""
        if kalan:
            gunluk.warning("İzinli liste: %d kişi eşleşmedi", len(kalan))
            yer = ("'Eşleşmeyenler' sekmesinde" if uzanti == "xlsx"
                   else os.path.basename(os.path.splitext(yol)[0]) + "_eslesmeyen dosyasında")
            not_ = f"  |  Eşleşmeyen {len(kalan)} kişi {yer}."
        elif self.kisiler and uzanti == "txt":
            not_ = "  |  TXT yalnızca site listesidir; kişi listesi yazılmadı."
        if not adet:
            self.durum.set(f"Bu kayıtlar {os.path.basename(yol)} dosyasında zaten var, ekleme yapılmadı." + not_)
            return True
        self.durum.set(f"{adet} kayıt yazıldı: {yol_goster(yol)}" + not_)
        if hasattr(os, "startfile") and messagebox.askyesno(
                "Kaydedildi", f"{adet} kayıt yazıldı:\n{yol_goster(yol)}\n{not_}\n\nKlasör açılsın mı?", parent=ust):
            os.startfile(os.path.dirname(yol))
        return True

    def duzelt(self, olay):
        kimlik = self.tablo.identify_row(olay.y)
        if not kimlik or self.calisiyor:
            return
        satir = self.satirlar[kimlik]
        yeni_url = bulucu.url_duzenle(simpledialog.askstring(
            "Adresi düzelt", f"{satir['Firma']}\nDoğru web adresini yazın:",
            initialvalue=satir["Web sitesi"], parent=self.kok))
        if yeni_url:
            self.adres_degistir(kimlik, yeni_url)

    def adres_degistir(self, kimlik, yeni_url):
        satir = self.satirlar[kimlik]
        ad, url = satir["Firma"], satir["Web sitesi"]
        if url and url != yeni_url:
            bulucu.duzeltme_ekle(url, yeni_url)
        for sutun in moduller.sutunlar(self.secim)[4:]:
            satir[sutun] = ""
        satir.update({"Web sitesi": yeni_url, "Durum": bulucu.ELLE, "_tarandi": False})
        self.goster(kimlik)
        self.kisi_durumu()
        self.kaydedildi = False
        self.aktar_dugmesi.config(state="normal")
        if not moduller.veri_var(self.secim):
            return
        self.durum.set(f"{ad}: yeni adres taranıyor...")
        no, secim, departman = self.arama_no, self.secim, self.departman.get()

        def bitir(ek):
            mevcut = self.satirlar.get(kimlik)
            if no != self.arama_no or not mevcut or mevcut["Web sitesi"] != yeni_url:
                return
            mevcut.update({s: ek.get(s, "") for s in moduller.sutunlar(secim)[4:]},
                          _tarandi=bool(ek.get("acilan")))
            self.goster(kimlik)
            self.kaydedildi = False
            self.durum.set(f"{ad}: tarandı." if ek.get("acilan") else f"{ad}: yeni adres açılamadı.")

        def calis():
            try:
                ek = scraper.iletisim_topla(yeni_url, secim, departman=departman)
            except Exception as e:
                gunluk.error("%s taranamadı: %s", bulucu.alan_adi(yeni_url), type(e).__name__)
                ek = {}
            self.kok.after(0, bitir, ek)

        threading.Thread(target=calis, daemon=True).start()


if __name__ == "__main__":
    ayarlar.gunluk_kur()
    pencere = tk.Tk()
    Uygulama(pencere)
    pencere.mainloop()
