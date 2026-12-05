"""Odak zamanlayıcısı (Pomodoro / Derin Çalışma): web arayüzü ve Mini Sayaç ortak durumu.

Hazır kipler:
  * 25_5  : 25 dk odak + 5 dk mola (klasik Pomodoro)
  * 50_10 : 50 dk odak + 10 dk mola (derin çalışma)
  * ozel  : kullanıcının seçtiği odak (1-240 dk) ve mola (0-120 dk) süresi

Zaman hesaplaması test edilebilirlik için `simdi` parametresi üzerinden yapılır.
Süre veya mola bittiğinde Windows tepsi bildirimi için (baslik, mesaj) üretir.
"""

import math
import threading
import time

from heatmap.proje import proje_temizle

ODAK_MODLARI: dict[str, tuple[int, int]] = {
    "25_5": (25, 5),
    "50_10": (50, 10),
}


class OdakZamanlayici:
    """Web arayüzü ve kayan mini sayacın paylaştığı thread güvenli odak zamanlayıcısı."""

    def __init__(self, odak_dk: int = 25, mola_dk: int = 5):
        self._kilit = threading.RLock()
        self.mod, self.odak_dk, self.mola_dk = self._mod_coz(None, odak_dk, mola_dk)
        self.asama = "odak"            # "odak" | "mola"
        self.durum_kodu = "hazir"      # "hazir" | "calisiyor" | "duraklatildi"
        self.proje = ""
        self.tamamlanan_tur = 0
        self._kalan_sn = float(self.odak_dk * 60)
        self._son_tik: float | None = None
        self._bildirimler: list[tuple[str, str]] = []
        self._son_olay = ""

    def _mod_coz(self, mod: str | None, odak_dk: int | None, mola_dk: int | None) -> tuple[str, int, int]:
        if mod in ODAK_MODLARI:
            o, m = ODAK_MODLARI[mod]
            return mod, o, m
        o = max(1, min(240, int(odak_dk if odak_dk is not None else self.odak_dk)))
        m = max(0, min(120, int(mola_dk if mola_dk is not None else self.mola_dk)))
        if (o, m) == ODAK_MODLARI["25_5"]:
            return "25_5", o, m
        if (o, m) == ODAK_MODLARI["50_10"]:
            return "50_10", o, m
        return "ozel", o, m

    @staticmethod
    def _zaman(simdi: float | None) -> float:
        return time.monotonic() if simdi is None else float(simdi)

    def _asama_toplam_sn(self) -> int:
        return (self.odak_dk if self.asama == "odak" else self.mola_dk) * 60

    def _ilerle(self, simdi: float) -> None:
        if self.durum_kodu != "calisiyor":
            return
        if self._son_tik is None:
            self._son_tik = simdi
            return
        gecen = max(0.0, simdi - self._son_tik)
        self._son_tik = simdi
        self._kalan_sn -= gecen

        while self.durum_kodu == "calisiyor" and self._kalan_sn <= 0:
            fazla = -self._kalan_sn
            proje_eki = f"[{self.proje}] " if self.proje else ""
            if self.asama == "odak":
                self.tamamlanan_tur += 1
                if self.mola_dk > 0:
                    mesaj = f"{proje_eki}{self.odak_dk} dk odak tamamlandı. {self.mola_dk} dk mola başladı!"
                    self._bildirimler.append(("Heatmap · Odak süresi bitti!", mesaj))
                    self._son_olay = mesaj
                    self.asama = "mola"
                    self._kalan_sn = float(self.mola_dk * 60) - fazla
                else:
                    mesaj = f"{proje_eki}{self.odak_dk} dk odak tamamlandı!"
                    self._bildirimler.append(("Heatmap · Odak süresi bitti!", mesaj))
                    self._son_olay = mesaj
                    self.durum_kodu = "hazir"
                    self.asama = "odak"
                    self._kalan_sn = float(self.odak_dk * 60)
                    self._son_tik = None
            else:
                mesaj = f"{proje_eki}{self.mola_dk} dk mola sona erdi. Yeni odak turuna hazırsın."
                self._bildirimler.append(("Heatmap · Mola bitti!", mesaj))
                self._son_olay = mesaj
                self.durum_kodu = "hazir"
                self.asama = "odak"
                self._kalan_sn = float(self.odak_dk * 60)
                self._son_tik = None

    def proje_bagla(self, proje: str | None) -> None:
        with self._kilit:
            self.proje = proje_temizle(proje) or ""

    def ayarla(self, mod: str | None = None, odak_dk: int | None = None,
               mola_dk: int | None = None, proje: str | None = None,
               simdi: float | None = None) -> dict:
        with self._kilit:
            t = self._zaman(simdi)
            self._ilerle(t)
            if proje is not None:
                self.proje = proje_temizle(proje) or ""
            if mod is not None or odak_dk is not None or mola_dk is not None:
                self.mod, self.odak_dk, self.mola_dk = self._mod_coz(mod, odak_dk, mola_dk)
                if self.durum_kodu == "hazir":
                    self.asama = "odak"
                    self._kalan_sn = float(self.odak_dk * 60)
            return self._ozet()

    def baslat(self, mod: str | None = None, odak_dk: int | None = None,
               mola_dk: int | None = None, proje: str | None = None,
               simdi: float | None = None) -> dict:
        with self._kilit:
            t = self._zaman(simdi)
            self._ilerle(t)
            if proje is not None:
                self.proje = proje_temizle(proje) or ""
            yeni_kip = mod is not None or odak_dk is not None or mola_dk is not None
            if yeni_kip:
                self.mod, self.odak_dk, self.mola_dk = self._mod_coz(mod, odak_dk, mola_dk)
                self.asama = "odak"
                self._kalan_sn = float(self.odak_dk * 60)
            elif self.durum_kodu == "hazir":
                self._kalan_sn = float(self._asama_toplam_sn())
            self.durum_kodu = "calisiyor"
            self._son_tik = t
            self._son_olay = ""
            return self._ozet()

    def duraklat(self, simdi: float | None = None) -> dict:
        with self._kilit:
            t = self._zaman(simdi)
            self._ilerle(t)
            if self.durum_kodu == "calisiyor":
                self.durum_kodu = "duraklatildi"
                self._son_tik = None
            return self._ozet()

    def devam(self, simdi: float | None = None) -> dict:
        with self._kilit:
            t = self._zaman(simdi)
            if self.durum_kodu == "duraklatildi":
                self.durum_kodu = "calisiyor"
                self._son_tik = t
            return self._ozet()

    def sifirla(self, mod: str | None = None, odak_dk: int | None = None,
                mola_dk: int | None = None, simdi: float | None = None) -> dict:
        with self._kilit:
            if mod is not None or odak_dk is not None or mola_dk is not None:
                self.mod, self.odak_dk, self.mola_dk = self._mod_coz(mod, odak_dk, mola_dk)
            self.durum_kodu = "hazir"
            self.asama = "odak"
            self._kalan_sn = float(self.odak_dk * 60)
            self._son_tik = None
            self._son_olay = ""
            return self._ozet()

    def atla(self, simdi: float | None = None) -> dict:
        """Aktif aşamayı sonlandırıp sıradaki aşamaya (mola veya yeni odak) hazır konumda geçer."""
        with self._kilit:
            t = self._zaman(simdi)
            self._ilerle(t)
            if self.asama == "odak" and self.mola_dk > 0:
                self.asama = "mola"
                self._kalan_sn = float(self.mola_dk * 60)
            else:
                self.asama = "odak"
                self._kalan_sn = float(self.odak_dk * 60)
            self.durum_kodu = "hazir"
            self._son_tik = None
            return self._ozet()

    def tik(self, simdi: float | None = None) -> list[tuple[str, str]]:
        """Zamanlayıcıyı ilerletir ve üretilen bildirimleri döndürür."""
        with self._kilit:
            self._ilerle(self._zaman(simdi))
            bildirimler = list(self._bildirimler)
            self._bildirimler.clear()
            return bildirimler

    def bildirimleri_al(self) -> list[tuple[str, str]]:
        with self._kilit:
            bildirimler = list(self._bildirimler)
            self._bildirimler.clear()
            return bildirimler

    def durum(self, simdi: float | None = None) -> dict:
        with self._kilit:
            self._ilerle(self._zaman(simdi))
            return self._ozet()

    def _ozet(self) -> dict:
        toplam = self._asama_toplam_sn()
        kalan = toplam if self.durum_kodu == "hazir" else max(0, math.ceil(self._kalan_sn))
        return {
            "durum": self.durum_kodu,
            "asama": self.asama,
            "mod": self.mod,
            "odak_dk": self.odak_dk,
            "mola_dk": self.mola_dk,
            "toplam_sn": toplam,
            "kalan_sn": kalan,
            "proje": self.proje,
            "tamamlanan_tur": self.tamamlanan_tur,
            "son_olay": self._son_olay,
        }
