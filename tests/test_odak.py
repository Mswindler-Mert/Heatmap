"""Odak zamanlayıcısı (Pomodoro / Derin Çalışma), Mini Sayaç ve API testleri."""

import os
import tempfile
import unittest
from datetime import date, datetime

from fastapi.testclient import TestClient

from heatmap.depo import Depo
from heatmap.mini_sayac import mini_gorunum_verisi
from heatmap.motor import Durum, KararMotoru
from heatmap.odak import OdakZamanlayici, gunluk_odak_hesapla
from heatmap.ozet import Adlandirici
from heatmap.sinyal import DERS, DERS_DEGIL
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur

BASLIK = {"X-Heatmap": "1"}


class OdakZamanlayiciTesti(unittest.TestCase):
    def test_25_5_dongusu_ve_bildirimler(self):
        z = OdakZamanlayici()
        t = 1000.0
        d = z.baslat(mod="25_5", proje="Veri Yapıları", simdi=t)
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"], d["proje"]),
                         ("calisiyor", "odak", 1500, "Veri Yapıları"))

        # 10 dakika sonra duraklat
        t += 600.0
        d = z.duraklat(simdi=t)
        self.assertEqual((d["durum"], d["kalan_sn"]), ("duraklatildi", 900))

        # Duraklatılmışken zaman geçse bile sayaç inmez
        t += 500.0
        self.assertEqual(z.durum(simdi=t)["kalan_sn"], 900)

        # Devam et ve 15 dakika sonra odak bitsin -> mola başlar ve Windows bildirimi üretilir
        z.devam(simdi=t)
        t += 900.0
        bildirimler = z.tik(simdi=t)
        self.assertEqual(len(bildirimler), 1)
        self.assertIn("Odak süresi bitti", bildirimler[0][0])
        self.assertIn("Veri Yapıları", bildirimler[0][1])

        d = z.durum(simdi=t)
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"], d["tamamlanan_tur"]),
                         ("calisiyor", "mola", 300, 1))

        # 5 dakika sonra mola biter -> yeni odak için hazır bekler ve bildirim üretir
        t += 300.0
        bildirimler = z.tik(simdi=t)
        self.assertEqual(len(bildirimler), 1)
        self.assertIn("Mola bitti", bildirimler[0][0])

        d = z.durum(simdi=t)
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"]), ("hazir", "odak", 1500))

    def test_50_10_ozel_sifirla_ve_atla(self):
        z = OdakZamanlayici()
        d = z.baslat(mod="50_10", simdi=10.0)
        self.assertEqual((d["mod"], d["odak_dk"], d["mola_dk"], d["kalan_sn"]), ("50_10", 50, 10, 3000))

        # Aşamayı atla -> molaya hazır geçer
        d = z.atla(simdi=20.0)
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"]), ("hazir", "mola", 600))

        # Özel süre (molasız 15 dk)
        d = z.baslat(mod="ozel", odak_dk=15, mola_dk=0, simdi=30.0)
        self.assertEqual((d["mod"], d["odak_dk"], d["mola_dk"]), ("ozel", 15, 0))
        bildirimler = z.tik(simdi=30.0 + 900.0)
        self.assertEqual(len(bildirimler), 1)
        self.assertEqual(z.durum(simdi=930.0)["durum"], "hazir")

        # Sıfırla
        z.baslat(mod="25_5", simdi=1000.0)
        d = z.sifirla(simdi=1050.0)
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"]), ("hazir", "odak", 1500))


class MiniSayacOdakGorunumuTesti(unittest.TestCase):
    def test_mini_sayac_odak_ve_mola_gorunumu(self):
        temel = {"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 1800}
        v_odak = mini_gorunum_verisi(
            temel,
            hedef_sn=7200,
            odak_durum={"durum": "calisiyor", "asama": "odak", "kalan_sn": 1455, "proje": "Algoritmalar"},
        )
        self.assertEqual(v_odak["alt_sol"], "Odak 24:15 · Algoritmal…")

        v_durak = mini_gorunum_verisi(
            temel,
            hedef_sn=7200,
            odak_durum={"durum": "duraklatildi", "asama": "mola", "kalan_sn": 120, "proje": ""},
        )
        self.assertEqual(v_durak["alt_sol"], "⏸ Mola 02:00")


class OdakApiTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "odak.db"))
        ayar = {"genel": {"tarama_araligi_sn": 1}}
        self.takipci = Takipci(ayar, self.depo, [], KararMotoru(5, 15))
        self.odak = OdakZamanlayici()
        self.istemci = TestClient(
            uygulama_olustur(self.takipci, self.depo, ayar, odak_zamanlayici=self.odak),
            base_url="http://127.0.0.1",
        )
        self.addCleanup(self.istemci.close)

    def test_odak_api_baslat_proje_bagla_duraklat_sifirla(self):
        # X-Heatmap olmadan 403
        self.assertEqual(self.istemci.post("/api/odak", json={"islem": "baslat"}).status_code, 403)

        # Proje etiketiyle 50/10 başlat -> takipçi aktif projesi de güncellenir
        y = self.istemci.post(
            "/api/odak",
            json={"islem": "baslat", "mod": "50_10", "proje": "Veri Yapıları"},
            headers=BASLIK,
        )
        self.assertEqual(y.status_code, 200)
        veri = y.json()
        self.assertEqual((veri["durum"], veri["mod"], veri["proje"]), ("calisiyor", "50_10", "Veri Yapıları"))
        self.assertEqual(self.takipci.aktif_proje(), "Veri Yapıları")
        self.assertIn("Veri Yapıları", self.depo.proje_etiketleri())

        # Duraklat -> Devam et -> Özel süreye sıfırla
        d = self.istemci.post("/api/odak", json={"islem": "duraklat"}, headers=BASLIK).json()
        self.assertEqual(d["durum"], "duraklatildi")

        d = self.istemci.post("/api/odak", json={"islem": "devam"}, headers=BASLIK).json()
        self.assertEqual(d["durum"], "calisiyor")

        d = self.istemci.post(
            "/api/odak",
            json={"islem": "sifirla", "mod": "ozel", "odak_dk": 40, "mola_dk": 8},
            headers=BASLIK,
        ).json()
        self.assertEqual((d["durum"], d["mod"], d["odak_dk"], d["mola_dk"]), ("hazir", "ozel", 40, 8))

        # GET /api/odak aynı durumu döndürür
        self.assertEqual(self.istemci.get("/api/odak").json()["odak_dk"], 40)


class GunlukOdakAnalitikTesti(unittest.TestCase):
    def _oturum(self, bas: float, sure_dk: float, hukum: str = DERS, uygulama: str = "Code.exe",
                kaynak: str = "pencere", alan_adi: str = "") -> dict:
        return {
            "baslangic": bas,
            "bitis": bas + sure_dk * 60.0,
            "hukum": hukum,
            "duzeltme": None,
            "kaynak": kaynak,
            "uygulama": uygulama,
            "baslik": "",
            "alan_adi": alan_adi,
        }

    def test_bos_gun_notr_cikti(self):
        gun = date(2026, 11, 18)
        sonuc = gunluk_odak_hesapla([], gun, gun_baslangici="04:00")
        self.assertFalse(sonuc["veri_var"])
        self.assertEqual(sonuc["puan"], 0)
        self.assertEqual(sonuc["seviye_kodu"], "bos")
        self.assertIsNone(sonuc["zirve_saat"])
        self.assertEqual(sonuc["derin_blok_sayisi"], 0)

    def test_derin_odak_mikro_bosluk_birlestirme_ve_gun_baslangici_04(self):
        # gun_baslangici="04:00" iken 19 Kasım 01:00 -> 18 Kasım gününe aittir!
        gun = date(2026, 11, 18)
        t0 = datetime(2026, 11, 18, 9, 0).timestamp()
        # 20 dk + 90 sn mikro boşluk + 35 dk = 55 dk tek derin blok!
        o1 = self._oturum(t0, 20, DERS, "Code.exe")
        o2 = self._oturum(t0 + 20 * 60 + 90, 35, DERS, "Code.exe")
        # Gece 01:00'de 30 dk derin çalışma -> 04:00 sınırıyla aynı güne (18 Kasım) girer
        t_gece = datetime(2026, 11, 19, 1, 0).timestamp()
        o3 = self._oturum(t_gece, 30, DERS, "Code.exe")
        # Ertesi sabah 04:10'daki çalışma 19 Kasım'a aittir, 18 Kasım'a dahil olmaz
        t_sonraki = datetime(2026, 11, 19, 4, 10).timestamp()
        o4 = self._oturum(t_sonraki, 40, DERS, "Code.exe")

        sonuc = gunluk_odak_hesapla([o1, o2, o3, o4], gun, gun_baslangici="04:00")
        self.assertTrue(sonuc["veri_var"])
        self.assertEqual(sonuc["toplam_ders_sn"], 85 * 60)
        self.assertEqual(sonuc["derin_blok_sayisi"], 2)
        self.assertEqual(sonuc["derin_calisma_sn"], 85 * 60)
        self.assertEqual(sonuc["en_uzun_blok_dk"], 55)
        self.assertEqual(sonuc["zirve_saat"], "09:00-10:00")
        self.assertGreaterEqual(sonuc["puan"], 85)
        self.assertEqual(sonuc["seviye"], "Derin Odak")

    def test_parcali_ve_yuksek_baglam_degisimli_gun(self):
        gun = date(2026, 11, 18)
        t = datetime(2026, 11, 18, 14, 0).timestamp()
        oturumlar = []
        # 6 kez 5 dk ders + 4 dk ders_degil (aradaki boşluk > 2 dk olduğu için derin blok yok, geçiş çok yüksek)
        for i in range(6):
            oturumlar.append(self._oturum(t, 5, DERS, "Code.exe" if i % 2 == 0 else "Obsidian.exe"))
            t += 5 * 60
            oturumlar.append(self._oturum(t, 4, DERS_DEGIL, "chrome.exe", kaynak="baslik", alan_adi="x.com"))
            t += 4 * 60

        adlandirici = Adlandirici({"adlar": {"Code.exe": "VS Code", "Obsidian.exe": "Obsidian"}, "kategoriler": {"Kod": ["VS Code"], "Not": ["Obsidian"]}})
        sonuc = gunluk_odak_hesapla(oturumlar, gun, adlandirici=adlandirici)
        self.assertEqual(sonuc["derin_blok_sayisi"], 0)
        self.assertEqual(sonuc["parcalanma_orani"], 1.0)
        self.assertGreater(sonuc["saatlik_gecis"], 15.0)
        self.assertLess(sonuc["puan"], 40)
        self.assertEqual(sonuc["seviye"], "Dağınık")

    def test_depo_ile_calisma_ve_simdi_siniri(self):
        klasor = tempfile.TemporaryDirectory()
        self.addCleanup(klasor.cleanup)
        depo = Depo(os.path.join(klasor.name, "odak_analitik.db"), gun_baslangici="04:00")
        gun = date(2026, 11, 18)
        bas = datetime(2026, 11, 18, 10, 0).timestamp()
        oid = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe"), bas)
        depo.oturum_bitisini_guncelle(oid, bas + 60 * 60)

        # simdi = 10:30 verilirse yalnızca 30 dk sayılır
        sonuc = gunluk_odak_hesapla(depo, gun, simdi=bas + 30 * 60)
        self.assertEqual(sonuc["toplam_ders_sn"], 30 * 60)
        self.assertEqual(sonuc["derin_blok_sayisi"], 1)
        self.assertEqual(sonuc["en_uzun_blok_dk"], 30)

    def test_tablet_ve_manuel_cakismasi_iki_kez_sayilmaz(self):
        """Aynı 60 dk hem bilgisayarda hem tablette/elle kayıtlıysa puan, yalnız bilgisayardakiyle aynıdır."""
        gun = date(2026, 11, 18)
        t = datetime(2026, 11, 18, 10, 0).timestamp()
        pc = self._oturum(t, 60)
        yalniz_pc = gunluk_odak_hesapla([pc], gun)
        self.assertEqual((yalniz_pc["puan"], yalniz_pc["toplam_ders_sn"]), (100, 3600))
        for kaynak in ("tablet", "telefon", "manuel"):
            with self.subTest(kaynak=kaynak):
                ayni = self._oturum(t, 60, uygulama="com.notes", kaynak=kaynak)
                self.assertEqual(gunluk_odak_hesapla([pc, ayni], gun), yalniz_pc)

        # Kısmi çakışma: 10:00-11:00 bilgisayar + 10:40-11:20 tablet = 80 dk (100 değil)
        kismi = gunluk_odak_hesapla([pc, self._oturum(t + 2400, 40, uygulama="com.notes", kaynak="tablet")], gun)
        self.assertEqual((kismi["toplam_ders_sn"], kismi["en_uzun_blok_sn"]), (4800, 4800))
        self.assertEqual(kismi["derin_calisma_orani"], 1.0)


if __name__ == "__main__":
    unittest.main()
