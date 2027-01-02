"""Kayan mini sayaç görünüm mantığı, pencere yok sayma ve masaüstü bildirim testleri."""

import os
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from unittest import mock

from heatmap import windows_api
from heatmap.bildirim import BildirimYoneticisi
from heatmap.dedektorler.pencere import PencereDedektoru
from heatmap.depo import Depo
from heatmap.mini_sayac import MINI_SAYAC_BASLIK, RENK_SARI, RENK_YESIL, mini_gorunum_verisi
from heatmap.motor import Durum
from heatmap.sinyal import DEVAM


class MiniSayacMantikTesti(unittest.TestCase):
    def test_calisiyor_ve_kalan_hedef(self):
        v = mini_gorunum_verisi({"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 3600}, hedef_sn=7200)
        self.assertEqual(v["zaman"], "01:00:00")
        self.assertEqual(v["yuzde"], "%50")
        self.assertEqual(v["nokta_renk"], RENK_YESIL)
        self.assertAlmostEqual(v["cubuk_oran"], 0.5)
        self.assertEqual(v["alt_sag"], "Kalan 1 sa 0 dk")

    def test_hedef_tamamlaninca_altin_cubuk(self):
        v = mini_gorunum_verisi({"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 7500}, hedef_sn=7200)
        self.assertEqual(v["yuzde"], "%104")
        self.assertEqual(v["cubuk_oran"], 1.0)
        self.assertEqual(v["cubuk_renk"], RENK_SARI)
        self.assertEqual(v["alt_sag"], "Hedef tamam!")

    def test_odak_kronometresi_alt_satirda(self):
        v = mini_gorunum_verisi({"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 600},
                                hedef_sn=3600, odak_sn=125)
        self.assertEqual(v["alt_sol"], "Odak 00:02:05")

    def test_pencere_dedektoru_mini_sayaci_yok_sayar(self):
        ayar = {"pencere": {"ders_surecleri": [], "ders_degil_surecleri": [], "tarayici_surecleri": []}}
        d = PencereDedektoru(ayar, okuyucu=lambda: ("pythonw.exe", MINI_SAYAC_BASLIK))
        sinyal = d.oku({})
        self.assertEqual(sinyal.hukum, DEVAM)


@unittest.skipUnless(sys.platform == "win32", "Windows penceresi gerekir")
class KendiPenceremizTesti(unittest.TestCase):
    def test_pencere_mesgulken_baslik_okumak_beklemez(self):
        """Mini sayaca tıklanınca donma: pencerenin thread'i meşgulken başlığını okumak onu beklememeli."""
        hazir, birak, pencereler = threading.Event(), threading.Event(), []

        def pencere_sahibi():
            user32 = windows_api.ctypes.WinDLL("user32")   # Ayrı nesne: imzalar programınkine karışmasın
            olustur = user32.CreateWindowExW
            olustur.restype = windows_api.wintypes.HWND
            pencere = olustur(0, "STATIC", MINI_SAYAC_BASLIK, 0, 0, 0, 10, 10, None, None, None, None)
            pencereler.append(pencere)
            hazir.set()
            birak.wait(10)   # Mesajlara cevap vermiyor: kilit bekleyen mini sayaç gibi
            user32.DestroyWindow(windows_api.wintypes.HWND(pencere))

        sahip = threading.Thread(target=pencere_sahibi, daemon=True)
        sahip.start()
        self.assertTrue(hazir.wait(5))
        self.assertTrue(pencereler[0])
        sonuc = []
        with mock.patch.object(windows_api.user32, "GetForegroundWindow", lambda: pencereler[0]):
            okuyan = threading.Thread(target=lambda: sonuc.append(windows_api.aktif_pencereyi_oku()), daemon=True)
            okuyan.start()
            okuyan.join(2)
            dondu = okuyan.is_alive()
            birak.set()
            okuyan.join(5)
        sahip.join(5)
        self.assertFalse(dondu, "Başlık okuma, pencerenin thread'ini bekledi")
        self.assertEqual(sonuc[0][1], MINI_SAYAC_BASLIK)


class BildirimTesti(unittest.TestCase):
    def _ayar(self, **ek):
        b = {
            "hedef_tamam": True,
            "aksam_hatirlatma": True,
            "hatirlatma_saati": 22,
            "uzun_odak_bildirim": True,
            "uzun_odak_dk": 60,
        }
        b.update(ek)
        return {"bildirim": b, "zincir": {"otomatik_tak": False}}

    def test_acilista_hedef_zaten_tammamsa_tekrar_bildirmez(self):
        y = BildirimYoneticisi()
        t = datetime(2026, 11, 21, 15, 0)
        self.assertEqual(y.kontrol_et(t, 7200, 7200, 3, self._ayar()), [])
        self.assertEqual(y.kontrol_et(t, 7300, 7200, 3, self._ayar()), [])

    def test_hedef_gecilince_gunde_bir_kez_bildirir(self):
        y = BildirimYoneticisi()
        t1 = datetime(2026, 11, 21, 14, 0)
        self.assertEqual(y.kontrol_et(t1, 3000, 7200, 2, self._ayar()), [])  # İlk kontrol

        t2 = datetime(2026, 11, 21, 16, 0)
        bildirimler = y.kontrol_et(t2, 7200, 7200, 2, self._ayar())
        self.assertEqual(len(bildirimler), 1)
        self.assertIn("hedef tamam", bildirimler[0][0].lower())

        # Aynı gün ikinci kez bildirmez
        self.assertEqual(y.kontrol_et(t2, 7800, 7200, 3, self._ayar()), [])

        # Ertesi gün tekrar bildirir
        t3 = datetime(2026, 11, 22, 17, 0)
        self.assertEqual(len(y.kontrol_et(t3, 7200, 7200, 3, self._ayar())), 1)

    def test_aksam_zincir_hatirlatmasi(self):
        y = BildirimYoneticisi()
        y.kontrol_et(datetime(2026, 11, 21, 20, 0), 3600, 7200, 5, self._ayar())

        # Saat 21:59'da henüz hatırlatmaz
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 21, 59), 3600, 7200, 5, self._ayar()), [])

        # Saat 22:00'de zincir > 0 ve hedef bitmediyse 1 kez hatırlatır
        b = y.kontrol_et(datetime(2026, 11, 21, 22, 0), 3600, 7200, 5, self._ayar())
        self.assertEqual(len(b), 1)
        self.assertIn("Zinciri kırma", b[0][0])
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 22, 15), 4000, 7200, 5, self._ayar()), [])

    def test_kapali_ayarda_bildirim_yok(self):
        y = BildirimYoneticisi()
        ayar = self._ayar(hedef_tamam=False, aksam_hatirlatma=False, uzun_odak_bildirim=False)
        y.kontrol_et(datetime(2026, 11, 21, 10, 0), 0, 7200, 4, ayar)
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 22, 30), 1000, 7200, 4, ayar), [])
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 23, 0), 7200, 7200, 4, ayar), [])

    def test_uzun_odak_blogu_bitince_tek_seferlik_bildirir(self):
        y = BildirimYoneticisi()
        eski_blok = {"baslangic": 1000.0, "bitis": 5000.0, "sure_sn": 4000}
        # Açılışta var olan eski blok bildirilmez
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 10, 0), 0, 0, 0, self._ayar(), eski_blok), [])
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 10, 5), 0, 0, 0, self._ayar(), eski_blok), [])

        # Yeni tamamlanan 65 dk'lık blok (hedef_sn=0 olsa bile) tek sefer bildirilir
        yeni_blok = {"baslangic": 6000.0, "bitis": 9900.0, "sure_sn": 3900}
        b = y.kontrol_et(datetime(2026, 11, 21, 11, 10), 3900, 0, 0, self._ayar(), yeni_blok)
        self.assertEqual(len(b), 1)
        self.assertIn("Uzun odak tamamlandı", b[0][0])
        # Aynı blok tekrar bildirilmez
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 11, 15), 3900, 0, 0, self._ayar(), yeni_blok), [])

        # Eşiğin altındaki (45 dk) veya kapalı ayardaki blok bildirilmez
        kisa_blok = {"baslangic": 10000.0, "bitis": 12700.0, "sure_sn": 2700}
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 21, 12, 0), 6600, 0, 0, self._ayar(), kisa_blok), [])

    def test_depo_son_tamamlanan_ders_blogu(self):
        with tempfile.TemporaryDirectory() as klasor:
            depo = Depo(os.path.join(klasor, "blok.db"))
            gun = date(2026, 11, 21)
            bas = datetime(2026, 11, 21, 9, 0).timestamp()
            # İki ardışık bilgisayar oturumu birleşip 70 dk odak bloğu oluşturur
            o1 = depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe", "a.py"), bas)
            depo.oturum_bitisini_guncelle(o1, bas + 30 * 60)
            o2 = depo.oturum_baslat(Durum("ders", "brave.exe", "baslik", "", "brave.exe", "Docs"), bas + 30 * 60)
            depo.oturum_bitisini_guncelle(o2, bas + 70 * 60)
            # Manuel oturum uzun odak bildirim bloğuna katılmaz
            depo.manuel_oturum_ekle(gun, 90, proje="Matematik", not_metni="Kütüphane")

            # Hâlâ çalışıyorken açık oturum bloğu tamamlanmış sayılmaz
            self.assertIsNone(depo.son_tamamlanan_ders_blogu(gun, acik_oturum_id=o2, calisiyor=True))
            # Çalışma durunca tamamlanan 70 dk blok döner
            blok = depo.son_tamamlanan_ders_blogu(gun, acik_oturum_id=o2, calisiyor=False)
            self.assertIsNotNone(blok)
            self.assertEqual(blok["sure_sn"], 70 * 60)


if __name__ == "__main__":
    unittest.main()
