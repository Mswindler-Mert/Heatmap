"""Sessiz masaüstü bildirimleri: günlük hedef tamamlandığında ve akşam zincir hatırlatması.

Karar mantığı zamandan bağımsızdır (`simdi: datetime` parametre olarak verilir); böylece
testler saati beklemeden her senaryoyu deneyebilir. Gerçek bildirim pystray'in yerleşik
Windows bildirim desteği (`ikon.notify`) ile gösterilir — ek paket gerekmez.
"""

from datetime import date, datetime

from heatmap.mini_sayac import sure_kisa


class BildirimYoneticisi:
    """Her bildirim türünü günde (ve tamamlanan uzun odak bloğunda) en fazla bir kez üretir."""

    def __init__(self):
        self._ilk_kontrol = True
        self._hedef_bildirilen_gun: date | None = None
        self._hatirlatma_gunu: date | None = None
        self._son_blok_bitis: float | None = None
        self._mola_blok_bas: float | None = None      # Uyarısı verilmiş sürekli çalışma bloğu
        self._mola_uyari_zamani: float | None = None

    def kontrol_et(self, simdi: datetime, bugun_sn: int, hedef_sn: int,
                   zincir_uzunlugu: int, ayarlar: dict,
                   tamamlanan_blok: dict | None = None,
                   bugun: date | None = None,
                   suren_blok: dict | None = None) -> list[tuple[str, str]]:
        """Gösterilmesi gereken (baslik, mesaj) bildirimlerinin listesini döndürür.

        bugun: MANTIKSAL gün (gun_baslangici'na göre; bkz. heatmap/gun.py). Verilmezse takvim günü.
        Hedef bildirimi ve akşam hatırlatması günde bir kez bu güne göre verilir. Hatırlatma saati ise
        duvar saatidir (`simdi.hour`): gün sınırı 04:00 olsa da 22:00'de hatırlatır.
        suren_blok: depo.suren_ders_blogu() çıktısı. Odak oturumu sürerken None verilmeli (onun kendi
        mola ritmi var).
        """
        bugun = bugun or simdi.date()

        # Uygulama açıldığında hedef zaten tamamlanmışsa veya eski bir odak bloğu varsa tekrar bildirme.
        if self._ilk_kontrol:
            self._ilk_kontrol = False
            if hedef_sn > 0 and bugun_sn >= hedef_sn:
                self._hedef_bildirilen_gun = bugun
            if tamamlanan_blok and tamamlanan_blok.get("bitis") is not None:
                self._son_blok_bitis = float(tamamlanan_blok["bitis"])
            return []

        bildirim_ayari = ayarlar.get("bildirim", {})
        zincir_ayari = ayarlar.get("zincir", {})
        sonuc: list[tuple[str, str]] = []

        if hedef_sn > 0:
            # 1) Günlük hedef tamamlandı bildirimi
            if (bildirim_ayari.get("hedef_tamam", True)
                    and bugun_sn >= hedef_sn
                    and self._hedef_bildirilen_gun != bugun):
                self._hedef_bildirilen_gun = bugun
                ek = ("Yeni halkan zincire otomatik eklendi."
                      if zincir_ayari.get("otomatik_tak", False)
                      else "Yeni zincir halkan hazır — arayüzden takabilirsin.")
                sonuc.append((
                    "Heatmap · Günlük hedef tamam!",
                    f"Bugünkü {sure_kisa(hedef_sn)} hedefine ulaştın! {ek}",
                ))

            # 2) Akşam zinciri kurtarma hatırlatması
            hatirlatma_saati = int(bildirim_ayari.get("hatirlatma_saati", 22))
            if (bildirim_ayari.get("aksam_hatirlatma", True)
                    and simdi.hour >= hatirlatma_saati
                    and bugun_sn < hedef_sn
                    and zincir_uzunlugu > 0
                    and self._hatirlatma_gunu != bugun):
                self._hatirlatma_gunu = bugun
                kalan = hedef_sn - bugun_sn
                sonuc.append((
                    "Heatmap · Zinciri kırma!",
                    f"{zincir_uzunlugu} günlük zincirin devam ediyor. Bugünkü hedefine {sure_kisa(kalan)} kaldı.",
                ))

        # 3) Uzun süredir ara verilmediyse, çalışma SÜRERKEN mola hatırlatması (blok başına bir kez)
        mola_dk = int(bildirim_ayari.get("mola_hatirlatma_dk", 90))
        if suren_blok and mola_dk > 0 and suren_blok["sure_sn"] >= mola_dk * 60:
            # Blok başlangıcı sonradan yapılan düzeltmeyle biraz kayabilir; yakınsa aynı bloktur.
            if (self._mola_blok_bas is None or abs(suren_blok["baslangic"] - self._mola_blok_bas) > 600
                    or suren_blok["baslangic"] > self._mola_uyari_zamani):   # Uyarıdan sonra başlayan yeni bloktur
                self._mola_blok_bas = suren_blok["baslangic"]
                self._mola_uyari_zamani = suren_blok["baslangic"] + suren_blok["sure_sn"]
                sonuc.append((
                    "Heatmap · Mola zamanı",
                    f"{sure_kisa(suren_blok['sure_sn'])} ara vermeden çalıştın. Kısa bir mola iyi gelir.",
                ))

        # 4) Kesintisiz uzun odak bloğu bitirildiğinde tek seferlik nazik bildirim
        if tamamlanan_blok and tamamlanan_blok.get("bitis") is not None:
            blok_bitis = float(tamamlanan_blok["bitis"])
            blok_sn = int(tamamlanan_blok.get("sure_sn", 0))
            if self._son_blok_bitis is None or blok_bitis > self._son_blok_bitis:
                self._son_blok_bitis = blok_bitis
                uzun_esik_sn = max(1, int(bildirim_ayari.get("uzun_odak_dk", 60))) * 60
                # Bu blok için az önce "mola zamanı" dendiyse kalkınca ikinci bildirim gelmesin.
                mola_dendi = (self._mola_uyari_zamani is not None
                              and blok_bitis - blok_sn <= self._mola_uyari_zamani <= blok_bitis + 180)
                if bildirim_ayari.get("uzun_odak_bildirim", True) and blok_sn >= uzun_esik_sn and not mola_dendi:
                    sonuc.append((
                        "Heatmap · Uzun odak tamamlandı!",
                        f"{sure_kisa(blok_sn)} kesintisiz odak bloğunu bitirdin. Kısa bir mola iyi gelecektir.",
                    ))

        return sonuc
