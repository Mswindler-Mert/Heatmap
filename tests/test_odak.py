"""Odak zamanlayıcısı (Pomodoro / Derin Çalışma), Mini Sayaç ve API testleri."""

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from heatmap.depo import Depo
from heatmap.mini_sayac import mini_gorunum_verisi
from heatmap.motor import KararMotoru
from heatmap.odak import OdakZamanlayici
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


if __name__ == "__main__":
    unittest.main()
