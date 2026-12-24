"""Eski Odak Zamanlayıcısı arayüzünün (`/api/odak`, dashboard "odak" alanı) yeni karşılığı.

Süreyi artık tek motor tutar: Odak Oturumu (heatmap/odak_oturumu.py). Bu ince katman yalnızca eski
alan adlarını (durum, asama, mod, kalan_sn...) o motordan doldurur ve eski komutları ona çevirir.
Seçili kip (25/5, 50/10, özel) oturum açık değilken gösterilen bir tercihtir; bellekte durur.
"""

from heatmap.odak_oturumu import AKTIF, BOSTA, MOLA, RITIMLER, OdakOturumuYoneticisi
from heatmap.proje import proje_temizle


class OdakZamanlayiciUyumu:
    def __init__(self, yonetici: OdakOturumuYoneticisi):
        self.yonetici = yonetici
        self.odak_dk, self.mola_dk = RITIMLER["25_5"]
        self.proje = ""

    # --- tercihler --------------------------------------------------------
    @staticmethod
    def _mod(odak_dk: int, mola_dk: int) -> str:
        return next((ad for ad, sureler in RITIMLER.items() if sureler == (odak_dk, mola_dk)), "ozel")

    def ayarla(self, mod: str | None = None, odak_dk: int | None = None, mola_dk: int | None = None,
               proje: str | None = None) -> dict:
        """Bir sonraki oturumun kipini seçer; süren oturumu değiştirmez."""
        if mod in RITIMLER:
            self.odak_dk, self.mola_dk = RITIMLER[mod]
        else:
            self.odak_dk = max(1, min(240, self.odak_dk if odak_dk is None else odak_dk))
            self.mola_dk = max(0, min(120, self.mola_dk if mola_dk is None else mola_dk))
        if proje is not None:
            self.proje_bagla(proje)
        return self.durum()

    def proje_bagla(self, proje: str | None) -> None:
        self.proje = proje_temizle(proje) or ""

    # --- komutlar ---------------------------------------------------------
    def baslat(self, mod: str | None = None, odak_dk: int | None = None, mola_dk: int | None = None,
               proje: str | None = None) -> dict:
        self.ayarla(mod, odak_dk, mola_dk, proje)
        if self.mola_dk > 0:
            self.yonetici.baslat("acik", ritim=(self.odak_dk, self.mola_dk), proje=self.proje)
        else:   # Molasız özel süre = net odak hedefi
            self.yonetici.baslat("hedefli", self.odak_dk, proje=self.proje)
        return self.durum()

    def duraklat(self) -> dict:
        if self.yonetici.durum()["durum"] == AKTIF:
            self.yonetici.mola_ver()
        return self.durum()

    def devam(self) -> dict:
        if self.yonetici.durum()["durum"] == MOLA:
            self.yonetici.devam_et()
        return self.durum()

    def atla(self) -> dict:
        """Odaktan molaya ya da moladan odağa geçer."""
        return self.duraklat() if self.yonetici.durum()["durum"] == AKTIF else self.devam()

    def sifirla(self, mod: str | None = None, odak_dk: int | None = None, mola_dk: int | None = None) -> dict:
        if self.yonetici.durum()["durum"] != BOSTA:
            self.yonetici.bitir()
        return self.ayarla(mod, odak_dk, mola_dk)

    # --- eski alan adlarıyla durum ------------------------------------------
    def durum(self) -> dict:
        d = self.yonetici.durum()
        odak_dk, mola_dk, proje = self.odak_dk, self.mola_dk, self.proje
        kod, asama, tur = "hazir", "odak", 0
        toplam = kalan = odak_dk * 60
        if d["durum"] != BOSTA:
            kod, proje = "calisiyor", d["proje"]
            ritim, hedef_sn = d["ritim"], d["karne"]["hedef_sn"]
            if ritim is not None:
                odak_dk, mola_dk, tur = ritim["odak_dk"], ritim["mola_dk"], ritim["tamamlanan_tur"]
                toplam, kalan = odak_dk * 60, ritim["molaya_kalan_sn"]
            elif hedef_sn:
                odak_dk, mola_dk = hedef_sn // 60, 0
                toplam, kalan = hedef_sn, max(0, hedef_sn - d["karne"]["net_odak_sn"])
            else:       # Açık oturum: geri sayım yok
                mola_dk, toplam, kalan = 0, 0, 0
            if d["durum"] == MOLA and d["mola"]["neden"] == "ritim":
                asama, toplam, kalan = "mola", mola_dk * 60, d["mola"]["kalan_sn"]
            elif d["durum"] == MOLA:
                kod = "duraklatildi"
        return {"durum": kod, "asama": asama, "mod": self._mod(odak_dk, mola_dk), "odak_dk": odak_dk,
                "mola_dk": mola_dk, "toplam_sn": toplam, "kalan_sn": kalan, "proje": proje,
                "tamamlanan_tur": tur, "son_olay": ""}
