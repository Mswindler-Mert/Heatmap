"""Sistem tepsisi (saatin yanındaki) ikonu.

İkon yeşilse sayaç çalışıyor, sarıysa durum belirsiz, griyse sayaç durmuş.
Sağ tık menüsü: arayüzü aç, takibi duraklat, ayar dosyasını aç,
Windows açılışında başlat (aç/kapat), çıkış.
"""

import subprocess
import sys
import threading
import webbrowser

try:
    import pystray
except Exception:
    pystray = None  # Görüntü sunucusu/arka ucu olmayan ortamlarda içe aktarma çökmesin
from PIL import Image, ImageDraw

from heatmap import otomatik_baslatma
from heatmap.ayarlar import KISISEL_DOSYA
from heatmap.takipci import Takipci

YESIL = (62, 207, 142)
SARI = (245, 183, 79)
GRI = (120, 128, 145)

WM_CLOSE = 0x0010  # Windows'un "kapan" mesajı (örn. taskkill, kurulum programları)


def _ikon_ciz(renk: tuple[int, int, int]) -> Image.Image:
    """Verilen renkte basit, yuvarlak bir ikon resmi üretir."""
    resim = Image.new("RGBA", (64, 64), (0, 0, 0, 0))  # Saydam zemin
    cizim = ImageDraw.Draw(resim)
    cizim.ellipse((6, 6, 58, 58), fill=renk)
    cizim.ellipse((22, 22, 42, 42), fill=(15, 17, 21))  # Ortadaki koyu nokta
    return resim


def ikon_durumu(durum: dict) -> tuple[str, str]:
    """Takipçi durumundan (ikon rengi anahtarı, fare üstüne gelince görünen ipucu) üretir.

    Anahtar: "ders" (yeşil), "belirsiz" (sarı) ya da "durdu" (gri).
    """
    if durum["duraklatildi"]:
        anahtar, yazi = "durdu", "duraklatıldı"
    elif durum["calisiyor"]:
        anahtar, yazi = "ders", "sayaç çalışıyor"
    elif durum.get("hukum") == "belirsiz":
        anahtar, yazi = "belirsiz", "belirsiz"
    else:
        anahtar, yazi = "durdu", "sayaç durdu"
    sn = durum["bugun_ders_sn"]
    return anahtar, f"Heatmap · bugün {sn // 3600} sa {sn % 3600 // 60} dk · {yazi}"


class Tepsi:
    def __init__(self, takipci: Takipci, adres: str, kamera=None, mini_sayac=None, bildirim_kontrol=None):
        """kamera: KameraDedektoru (kapalıysa None). mini_sayac: kayan masaüstü sayacı."""
        if pystray is None:
            raise RuntimeError("Sistem tepsisi bu ortamda kullanılamıyor (pystray arka ucu yok).")
        self.takipci = takipci
        self.adres = adres
        self.kamera = kamera
        self.mini_sayac = mini_sayac
        self.bildirim_kontrol = bildirim_kontrol
        self._ikonlar = {"ders": _ikon_ciz(YESIL), "belirsiz": _ikon_ciz(SARI), "durdu": _ikon_ciz(GRI)}
        self._dur = threading.Event()  # Kurulunca güncelleme döngüsü biter

        menu = pystray.Menu(
            # default=True: ikona çift/sol tıklayınca bu çalışır.
            pystray.MenuItem("Arayüzü aç", self._arayuzu_ac, default=True),
            pystray.MenuItem("Mini sayacı göster", self._mini_sayac_degistir,
                             checked=lambda oge: bool(self.mini_sayac and self.mini_sayac.acik),
                             visible=lambda oge: self.mini_sayac is not None),
            pystray.MenuItem("Takibi duraklat", self._duraklat_degistir,
                             checked=lambda oge: self.takipci.duraklatildi),
            pystray.MenuItem("Ayar dosyasını aç", self._ayarlari_ac),
            pystray.MenuItem("Kamera açık", self._kamera_degistir,
                             checked=lambda oge: bool(self.kamera and self.kamera.acik),
                             visible=lambda oge: self.kamera is not None),  # ayar değişince güncellenir
            # İşaret, kayıt defterindeki gerçek duruma göre her menü açılışında yeniden okunur.
            pystray.MenuItem("Windows açılışında başlat", self._otomatik_baslatma_degistir,
                             checked=lambda oge: otomatik_baslatma.acik_mi()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Çıkış", self._cikis),
        )
        self.ikon = pystray.Icon("heatmap", self._ikonlar["durdu"], "Heatmap", menu)
        self._kapat_mesajini_dinle()

    # --- Menü işlemleri --------------------------------------------------
    def _arayuzu_ac(self, ikon=None, oge=None):
        webbrowser.open(self.adres)

    def _mini_sayac_degistir(self, ikon=None, oge=None):
        if self.mini_sayac is not None:
            self.mini_sayac.degistir()

    def _duraklat_degistir(self, ikon=None, oge=None):
        self.takipci.duraklat(not self.takipci.duraklatildi)

    def _ayarlari_ac(self, ikon=None, oge=None):
        duzenleyici = "notepad.exe" if sys.platform == "win32" else "xdg-open"
        subprocess.Popen([duzenleyici, str(KISISEL_DOSYA)])

    def _kamera_degistir(self, ikon=None, oge=None):
        if self.kamera is not None:
            self.kamera.ayarla_acik(not self.kamera.acik)

    def _otomatik_baslatma_degistir(self, ikon=None, oge=None):
        otomatik_baslatma.ayarla(not otomatik_baslatma.acik_mi())

    def _kapat_mesajini_dinle(self) -> None:
        """Windows'un "kapan" mesajını "Çıkış" menüsü gibi işler (açık oturum kaydedilir).

        pystray bu mesajı yok sayar: uygulama açık kalır, üstelik menünün gizli penceresi kapandığı
        için sağ tık menüsü de bir daha açılmaz. pystray'in bunun için açık bir yolu yok; iç
        tablosu yoksa (Linux ya da farklı bir sürüm) hiçbir şey değiştirilmez.
        """
        isleyiciler = getattr(self.ikon, "_message_handlers", None)
        if isinstance(isleyiciler, dict):
            isleyiciler[WM_CLOSE] = lambda _wparam, _lparam: self._cikis()

    def _cikis(self, ikon=None, oge=None):
        self._dur.set()
        self.ikon.stop()

    # --- İkonu güncel tutma ----------------------------------------------
    def _guncelleme_dongusu(self, ikon):
        """pystray bunu ayrı bir thread'de çalıştırır: her saniye ikon rengini ve ipucunu yeniler."""
        ikon.visible = True
        onceki = None
        while not self._dur.is_set():
            try:
                anahtar, ipucu = ikon_durumu(self.takipci.durum())
                if anahtar != onceki:  # Resmi sadece değişince yenile
                    ikon.icon = self._ikonlar[anahtar]
                    onceki = anahtar
                ikon.title = ipucu
            except Exception as hata:  # Örn. veritabanı bir an meşgul: döngü ölmesin, sonraki turda yenilensin
                print(f"[tepsi] hata: {hata!r}", flush=True)
            if self.bildirim_kontrol is not None:
                try:
                    for baslik, mesaj in self.bildirim_kontrol():
                        ikon.notify(mesaj, baslik)
                except Exception:
                    pass
            self._dur.wait(1)

    def calistir(self):
        """İkonu gösterir ve "Çıkış" seçilene kadar burada bekler (ana thread'i tutar)."""
        try:
            self.ikon.run(setup=self._guncelleme_dongusu)
        except OSError:
            # "Kapan" mesajı menünün gizli penceresine de gittiyse o pencere çoktan kapanmıştır;
            # pystray onu ikinci kez kapatmaya çalışıp hata verir. Çıkış istendiyse zararsızdır.
            if not self._dur.is_set():
                raise
        finally:
            # İkon "Çıkış" menüsü dışında da kapanabilir (örn. pencereye doğrudan kapanış mesajı
            # gelirse). pystray güncelleme döngüsünü daemon OLMAYAN bir thread'de çalıştırır;
            # burada da durdurulmazsa döngü sürer ve kayıtlar bittiği hâlde süreç asılı kalır.
            self._dur.set()
