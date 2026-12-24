"""Her zaman üstte duran, sürüklenebilir, yarı saydam mini masaüstü sayacı.

Kullanıcı istediği zaman tepsi menüsünden veya web arayüzünden açıp kapatabilir.
Ek kütüphane gerektirmez (Python ile gelen tkinter kullanılır). Pencere başlığı
"Takip Paneli · Mini Sayaç" olduğu için üzerine tıklamak/sürüklemek sayacı kesmez.

GİZLİLİK: Mini sayaçta ham pencere/sekme başlıkları ASLA gösterilmez; yalnızca
bugünkü çalışma süresi, hedef yüzdesi ve genel durum (çalışıyor/durdu) görünür.
"""

from collections.abc import Callable
import gc
import threading
import time
import webbrowser

MINI_SAYAC_BASLIK = "Takip Paneli · Mini Sayaç"

# Koyu tema renkleri (web arayüzüyle uyumlu)
RENK_ZEMIN = "#0f141e"
RENK_KENAR = "#253147"
RENK_RAY = "#1d2638"
RENK_YAZI = "#eef2f8"
RENK_SOLUK = "#8d99b2"
RENK_YESIL = "#3ecf8e"
RENK_SARI = "#fbbf24"
RENK_KIRMIZI = "#f87171"
RENK_MAVI = "#38bdf8"


def saat_bicimi(sn: int) -> str:
    """3725 -> '01:02:05'."""
    sn = max(0, int(sn))
    return f"{sn // 3600:02d}:{(sn % 3600) // 60:02d}:{sn % 60:02d}"


def dakika_bicimi(sn: int) -> str:
    """1500 -> '25:00'; 1 saat ve üzeriyse '01:05:00'."""
    sn = max(0, int(sn))
    if sn >= 3600:
        return saat_bicimi(sn)
    return f"{sn // 60:02d}:{sn % 60:02d}"


def sure_kisa(sn: int) -> str:
    """Kalan süre için kısa Türkçe metin: '1 sa 12 dk' veya '18 dk'."""
    sn = max(0, int(sn))
    if sn < 60:
        return f"{sn} sn"
    saat, dk = sn // 3600, (sn % 3600) // 60
    return f"{saat} sa {dk} dk" if saat else f"{dk} dk"


def _proje_kisalt(ad: str, en_uzun: int = 18) -> str:
    return ad if len(ad) <= en_uzun else ad[: en_uzun - 1] + "…"


def mini_gorunum_verisi(durum: dict, hedef_sn: int, odak_sn: int | None = None,
                        odak_oturumu: dict | None = None) -> dict:
    """Takipçi durumundan mini pencerede gösterilecek metin ve renkleri üretir (saf fonksiyon).

    odak_oturumu: `OdakOturumuYoneticisi.durum()` çıktısı (oturum yoksa {"durum": "bosta"}).
    """
    sn = int(durum.get("bugun_ders_sn", 0))
    if durum.get("duraklatildi"):
        nokta, durum_yazi = RENK_SOLUK, "Duraklatıldı"
    elif durum.get("calisiyor"):
        nokta, durum_yazi = RENK_YESIL, "Çalışma sayılıyor"
    elif durum.get("hukum") == "belirsiz":
        nokta, durum_yazi = RENK_SARI, "Belirsiz"
    else:
        nokta, durum_yazi = RENK_KIRMIZI, "Sayaç durdu"

    if hedef_sn > 0:
        oran = sn / hedef_sn
        yuzde = round(oran * 100)
        yuzde_yazi = f"%{yuzde}"
        cubuk_oran = min(1.0, max(0.0, oran))
        if sn >= hedef_sn:
            cubuk_oran = 1.0
            cubuk_renk = RENK_SARI
            hedef_yazi = "Hedef tamam!"
        else:
            cubuk_renk = RENK_YESIL
            hedef_yazi = f"Kalan {sure_kisa(hedef_sn - sn)}"
    else:
        yuzde_yazi = ""
        cubuk_oran = 0.0
        cubuk_renk = RENK_YESIL
        hedef_yazi = ""

    proje = durum.get("proje") or durum.get("aktif_manuel_proje") or ""
    odak_kodu = (odak_oturumu or {}).get("durum", "bosta")
    odak_renk = RENK_SOLUK
    if odak_kodu == "mola":
        mola = odak_oturumu["mola"]
        # Ritim molasında kalan süre, diğerlerinde geçen süre
        alt_sol = f"Mola {dakika_bicimi(mola['sure_sn'] if mola['kalan_sn'] is None else mola['kalan_sn'])}"
        odak_renk = RENK_YESIL
    elif odak_kodu == "aktif":
        karne = odak_oturumu["karne"]
        alt_sol = f"Odak {karne['net_odak_sn'] // 3600}:{karne['net_odak_sn'] % 3600 // 60:02d}"
        if karne["distraction_sn"] >= 60 or odak_oturumu["suren_sapma"]:
            alt_sol += f" · dağılma {sure_kisa(karne['distraction_sn'])}"
        elif odak_oturumu["proje"]:
            alt_sol += f" · {_proje_kisalt(odak_oturumu['proje'], 11)}"
        odak_renk = RENK_KIRMIZI if odak_oturumu["suren_sapma"] else RENK_MAVI
    elif odak_sn is not None:
        alt_sol = f"Odak {saat_bicimi(odak_sn)}"
    elif proje:
        alt_sol = f"🏷 {_proje_kisalt(proje)}"
    else:
        alt_sol = durum_yazi

    return {
        "zaman": saat_bicimi(sn),
        "nokta_renk": nokta,
        "yuzde": yuzde_yazi,
        "cubuk_oran": cubuk_oran,
        "cubuk_renk": cubuk_renk,
        "alt_sol": alt_sol,
        "alt_sag": hedef_yazi,
        "duraklatildi": bool(durum.get("duraklatildi")),
        "manuel_proje": bool(durum.get("aktif_manuel_proje")),
        "odak_durum": odak_kodu,
        "odak_renk": odak_renk,
    }


class MiniSayac:
    """Tkinter tabanlı kayan mini sayaç penceresinin yaşam döngüsünü yönetir.

    Tkinter yalnızca kendi oluşturduğu thread içinden çağrılır; dışarıdan ac() / kapat()
    çağrıları thread güvenlidir.
    """

    def __init__(self, takipci, hedef_kaynagi: Callable[[], int], adres: str,
                 proje_secici: Callable[[str | None], None] | None = None,
                 etiket_kaynagi: Callable[[], list[str]] | None = None,
                 odak_oturumu=None):
        self.takipci = takipci
        self.hedef_kaynagi = hedef_kaynagi
        self.adres = adres
        self.proje_secici = proje_secici
        self.etiket_kaynagi = etiket_kaynagi
        self.odak_oturumu = odak_oturumu   # OdakOturumuYoneticisi (yoksa yerel kronometre)
        self._kilit = threading.Lock()
        self._thread: threading.Thread | None = None
        self._gorunur = False
        self._sonlandir = False
        self._konum: tuple[int, int] | None = None  # Son bırakılan ekran konumu (x, y)

    @property
    def acik(self) -> bool:
        with self._kilit:
            return self._gorunur

    def ac(self) -> bool:
        """Mini sayacı görünür yapar (Tkinter thread'ini ilk açılışta bir kez başlatır)."""
        with self._kilit:
            self._sonlandir = False
            self._gorunur = True
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._pencere_dongusu, name="mini-sayac", daemon=True)
                self._thread.start()
            return True

    def kapat(self) -> bool:
        """Mini sayacı gizler (Heatmap çalışmaya devam eder; tekrar açmak anında olur)."""
        with self._kilit:
            self._gorunur = False
        return False

    def sonlandir(self) -> None:
        """Program kapanırken Tkinter thread'ini tamamen kapatır."""
        with self._kilit:
            self._gorunur = False
            self._sonlandir = True
            thread = self._thread
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=2.0)

    def degistir(self) -> bool:
        """Açıksa gizler, kapalıysa gösterir; yeni durumu döndürür."""
        return self.kapat() if self.acik else self.ac()

    def _pencere_dongusu(self) -> None:
        try:
            self._pencere_calistir()
        except Exception as hata:
            print(f"UYARI: Mini sayaç hatası ({hata}).", flush=True)
        finally:
            # Tkinter nesnelerini kendi thread'inde temizle (Tcl_AsyncDelete hatasını önler).
            gc.collect()
            with self._kilit:
                self._gorunur = False

    def _pencere_calistir(self) -> None:
        import tkinter as tk

        genislik, yukseklik = 276, 88
        kok = tk.Tk()
        kok.title(MINI_SAYAC_BASLIK)
        kok.overrideredirect(True)           # Başlık çubuğusuz sade kart
        kok.attributes("-topmost", True)     # Her zaman üstte
        try:
            kok.attributes("-alpha", 0.93)   # Hafif yarı saydam
        except tk.TclError:
            pass
        kok.configure(bg=RENK_KENAR)

        # Konum: daha önce sürüklendiyse orası, yoksa ekranın sağ alt köşesi (görev çubuğunun üstü)
        if self._konum is not None:
            x, y = self._konum
        else:
            x = max(20, kok.winfo_screenwidth() - genislik - 24)
            y = max(20, kok.winfo_screenheight() - yukseklik - 64)
        kok.geometry(f"{genislik}x{yukseklik}+{x}+{y}")

        # 1px kenarlık etkisi için iç çerçeve
        ic = tk.Frame(kok, bg=RENK_ZEMIN, padx=12, pady=9)
        ic.pack(fill="both", expand=True, padx=1, pady=1)

        # Üst satır: durum noktası + sayaç + yüzde + küçük düğmeler
        ust = tk.Frame(ic, bg=RENK_ZEMIN)
        ust.pack(fill="x")

        nokta_tuval = tk.Canvas(ust, width=12, height=12, bg=RENK_ZEMIN, highlightthickness=0)
        nokta_daire = nokta_tuval.create_oval(2, 2, 10, 10, fill=RENK_SOLUK, outline="")
        nokta_tuval.pack(side="left", padx=(0, 7))

        sayac_etiket = tk.Label(ust, text="00:00:00", bg=RENK_ZEMIN, fg=RENK_YAZI,
                                font=("Segoe UI", 17, "bold"))
        sayac_etiket.pack(side="left")

        yuzde_etiket = tk.Label(ust, text="", bg=RENK_ZEMIN, fg=RENK_YESIL,
                                font=("Segoe UI", 10, "bold"))
        yuzde_etiket.pack(side="left", padx=(6, 0), pady=(4, 0))

        # Odak düğmesi: Odak Oturumu yöneticisi varsa ona bağlanır, yoksa yerel kronometre
        odak = {"aktif": False, "baslangic": 0.0}

        def _bagli_proje() -> str:
            d = self.takipci.durum()
            return d.get("proje") or d.get("aktif_manuel_proje") or ""

        odak_hatasi = {"metin": "", "bitis": 0.0}   # "Takip duraklatılmış" gibi; birkaç saniye görünür

        def odak_islemi(islem: Callable, *arg, **ek):
            """Oturum düğmesi: yapılamayan istek pencereyi bozmaz, nedeni alt satırda gösterilir."""
            odak_hatasi["bitis"] = 0.0
            try:
                islem(*arg, **ek)
            except ValueError as hata:   # OdakHatasi
                odak_hatasi["metin"], odak_hatasi["bitis"] = str(hata), time.monotonic() + 4

        def odak_baslat(tur: str = "acik", hedef_dk: int | None = None, ritim: tuple[int, int] | None = None):
            odak_islemi(self.odak_oturumu.baslat, tur, hedef_dk, ritim, _bagli_proje())

        def odak_degistir():
            if self.odak_oturumu is not None:
                durum = self.odak_oturumu.durum()["durum"]
                if durum == "aktif":
                    odak_islemi(self.odak_oturumu.mola_ver)
                elif durum == "mola":
                    odak_islemi(self.odak_oturumu.devam_et)
                else:
                    odak_baslat()
                return
            if not odak["aktif"]:
                odak["aktif"] = True
                odak["baslangic"] = time.monotonic()
                odak_dugme.configure(fg=RENK_MAVI)
            else:
                odak["aktif"] = False
                odak_dugme.configure(fg=RENK_SOLUK)

        def odak_bitir():
            odak_islemi(self.odak_oturumu.bitir)   # Karnesi arayüzde (Özet / Oturumlar) görünür

        def odak_menusu_ac(_olay=None):
            menu = tk.Menu(kok, tearoff=0, bg=RENK_ZEMIN, fg=RENK_YAZI,
                           activebackground=RENK_RAY, activeforeground=RENK_MAVI)
            if self.odak_oturumu.durum()["durum"] == "bosta":
                menu.add_command(label="Açık uçlu oturum", command=odak_baslat)
                menu.add_command(label="Hedef: 50 dk net odak", command=lambda: odak_baslat("hedefli", 50))
                menu.add_command(label="Hedef: 2 sa net odak", command=lambda: odak_baslat("hedefli", 120))
                menu.add_separator()
                menu.add_command(label="25/5 mola ritmi", command=lambda: odak_baslat(ritim=(25, 5)))
                menu.add_command(label="50/10 mola ritmi", command=lambda: odak_baslat(ritim=(50, 10)))
            else:
                molada = self.odak_oturumu.durum()["durum"] == "mola"
                menu.add_command(label="Devam et" if molada else "Mola ver", command=odak_degistir)
                menu.add_command(label="Oturumu bitir", command=odak_bitir)
            try:
                x_pos = odak_dugme.winfo_rootx()
                y_pos = odak_dugme.winfo_rooty() + odak_dugme.winfo_height()
                menu.tk_popup(x_pos, y_pos)
            finally:
                menu.grab_release()

        def duraklat_degistir():
            self.takipci.duraklat(not self.takipci.duraklatildi)

        def pencereyi_gizle():
            with self._kilit:
                self._gorunur = False

        dugme_stili = {"bg": RENK_ZEMIN, "fg": RENK_SOLUK, "activebackground": RENK_RAY,
                       "activeforeground": RENK_YAZI, "bd": 0, "highlightthickness": 0,
                       "cursor": "hand2", "font": ("Segoe UI", 10)}

        kapat_dugme = tk.Button(ust, text="✕", command=pencereyi_gizle, **dugme_stili)
        kapat_dugme.pack(side="right", padx=(2, 0))

        duraklat_dugme = tk.Button(ust, text="⏸", command=duraklat_degistir, **dugme_stili)
        duraklat_dugme.pack(side="right", padx=(2, 0))

        odak_bitir_dugme = None
        if self.odak_oturumu is not None:
            odak_bitir_dugme = tk.Button(ust, text="■", command=odak_bitir, **dugme_stili)
            odak_bitir_dugme.pack(side="right", padx=(2, 0))

        odak_dugme = tk.Button(ust, text="⏱", command=odak_degistir, **dugme_stili)
        odak_dugme.pack(side="right", padx=(2, 0))
        if self.odak_oturumu is not None:
            odak_dugme.bind("<Button-3>", odak_menusu_ac)

        proje_dugme = None
        if self.proje_secici is not None:
            def proje_menusu_ac():
                menu = tk.Menu(kok, tearoff=0, bg=RENK_ZEMIN, fg=RENK_YAZI,
                               activebackground=RENK_RAY, activeforeground=RENK_YESIL)
                aktif = self.takipci.aktif_proje() if hasattr(self.takipci, "aktif_proje") else None
                menu.add_command(
                    label=("✓ " if not aktif else "   ") + "Otomatik (Etiketi kapat)",
                    command=lambda: self.proje_secici(None),
                )
                etiketler = self.etiket_kaynagi() if self.etiket_kaynagi else []
                if etiketler:
                    menu.add_separator()
                    for ad in etiketler:
                        isaret = "✓ " if aktif and aktif.lower() == ad.lower() else "   "
                        menu.add_command(
                            label=f"{isaret}{ad}",
                            command=lambda secilen=ad: self.proje_secici(secilen),
                        )
                try:
                    x_pos = proje_dugme.winfo_rootx()
                    y_pos = proje_dugme.winfo_rooty() + proje_dugme.winfo_height()
                    menu.tk_popup(x_pos, y_pos)
                finally:
                    menu.grab_release()

            proje_dugme = tk.Button(ust, text="🏷", command=proje_menusu_ac, **dugme_stili)
            proje_dugme.pack(side="right", padx=(2, 0))

        # Orta: ince günlük hedef ilerleme çubuğu
        cubuk_genislik = genislik - 26
        cubuk = tk.Canvas(ic, width=cubuk_genislik, height=5, bg=RENK_RAY, highlightthickness=0)
        cubuk_dolgu = cubuk.create_rectangle(0, 0, 0, 5, fill=RENK_YESIL, outline="")
        cubuk.pack(fill="x", pady=(7, 5))

        # Alt satır: durum (veya odak kronometresi) + kalan hedef
        alt = tk.Frame(ic, bg=RENK_ZEMIN)
        alt.pack(fill="x")
        alt_sol = tk.Label(alt, text="bağlanıyor…", bg=RENK_ZEMIN, fg=RENK_SOLUK, font=("Segoe UI", 9))
        alt_sol.pack(side="left")
        alt_sag = tk.Label(alt, text="", bg=RENK_ZEMIN, fg=RENK_SOLUK, font=("Segoe UI", 9))
        alt_sag.pack(side="right")

        # Sürükle-taşı ve çift tıkla arayüzü aç
        surukle = {"x": 0, "y": 0}

        def basla(olay):
            surukle["x"], surukle["y"] = olay.x, olay.y

        def tasi(olay):
            nx = kok.winfo_x() + (olay.x - surukle["x"])
            ny = kok.winfo_y() + (olay.y - surukle["y"])
            kok.geometry(f"+{nx}+{ny}")
            self._konum = (nx, ny)

        def arayuzu_ac(_olay=None):
            webbrowser.open(self.adres)

        for eleman in (ic, ust, alt, nokta_tuval, sayac_etiket, yuzde_etiket, cubuk, alt_sol, alt_sag):
            eleman.bind("<ButtonPress-1>", basla)
            eleman.bind("<B1-Motion>", tasi)
            eleman.bind("<Double-Button-1>", arayuzu_ac)

        ekranda = {"durum": True}

        def guncelle():
            if self._sonlandir:
                kok.destroy()
                return
            hedef_gorunur = self.acik
            if hedef_gorunur and not ekranda["durum"]:
                kok.deiconify()
                kok.attributes("-topmost", True)
                ekranda["durum"] = True
            elif not hedef_gorunur and ekranda["durum"]:
                kok.withdraw()
                ekranda["durum"] = False

            if ekranda["durum"]:
                try:
                    if self.odak_oturumu is not None:
                        v = mini_gorunum_verisi(self.takipci.durum(), self.hedef_kaynagi(),
                                                odak_oturumu=self.odak_oturumu.durum())
                    else:
                        odak_sn = int(time.monotonic() - odak["baslangic"]) if odak["aktif"] else None
                        v = mini_gorunum_verisi(self.takipci.durum(), self.hedef_kaynagi(), odak_sn)
                    nokta_tuval.itemconfig(nokta_daire, fill=v["nokta_renk"])
                    sayac_etiket.configure(text=v["zaman"])
                    yuzde_etiket.configure(text=v["yuzde"], fg=v["cubuk_renk"])
                    cubuk.coords(cubuk_dolgu, 0, 0, round(cubuk_genislik * v["cubuk_oran"]), 5)
                    cubuk.itemconfig(cubuk_dolgu, fill=v["cubuk_renk"])
                    if self.odak_oturumu is not None:
                        if time.monotonic() < odak_hatasi["bitis"]:
                            alt_sol.configure(text=odak_hatasi["metin"], fg=RENK_SARI)
                        else:
                            alt_sol.configure(text=v["alt_sol"], fg=v["odak_renk"])
                        odak_dugme.configure(fg=v["odak_renk"])
                        odak_bitir_dugme.configure(fg=RENK_YAZI if v["odak_durum"] != "bosta" else RENK_SOLUK)
                    else:
                        alt_sol.configure(text=v["alt_sol"], fg=RENK_MAVI if odak["aktif"] else RENK_SOLUK)
                    alt_sag.configure(text=v["alt_sag"])
                    duraklat_dugme.configure(text="▶" if v["duraklatildi"] else "⏸")
                    if proje_dugme is not None:
                        proje_dugme.configure(fg=RENK_YESIL if v["manuel_proje"] else RENK_SOLUK)
                except Exception:
                    pass
            kok.after(250, guncelle)

        kok.after(50, guncelle)
        kok.mainloop()
