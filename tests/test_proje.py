"""Ders / Proje bazlı takip: başlık ayrıştırma, öncelik kuralı, oturum bölme ve API testleri."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from heatmap.dedektorler.baslik import BaslikDedektoru
from heatmap.dedektorler.bosta import BostaDedektoru
from heatmap.dedektorler.pencere import PencereDedektoru
from heatmap.depo import Depo
from heatmap.mini_sayac import mini_gorunum_verisi
from heatmap.motor import Durum, KararMotoru
from heatmap.ozet import proje_hedef_ozeti
from heatmap.proje import ETIKETSIZ_PROJE, proje_ayristir, proje_kurali_eslestir, proje_temizle
from heatmap.sinyal import DERS, FIKRIM_YOK, Dedektor, Sinyal
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from tests.yardimci import sabit_saat

BASLIK = {"X-Heatmap": "1"}
AYARLAR = {
    "genel": {"tarama_araligi_sn": 1},
    "pencere": {
        "ders_surecleri": ["Code.exe", "Antigravity.exe"],
        "ders_degil_surecleri": ["Discord.exe"],
        "tarayici_surecleri": ["chrome.exe"],
        "bilinmeyen_hukum": "belirsiz",
    },
    "baslik": {"ders_kelimeleri": ["Lecture"], "ders_degil_kelimeleri": [], "video_isaretleri": ["YouTube"],
               "yok_sayilan_basliklar": ["Takip Paneli"]},
    "bosta": {"esik_sn": 120, "video_esik_sn": 1800},
}


class SahteKamera(Dedektor):
    ad = "kamera"

    def __init__(self):
        self.sinyal = Sinyal("kamera", FIKRIM_YOK, "ekrana bakıyor",
                             {"kamera_durumu": "ekrana_bakiyor", "masada": True})

    def oku(self, onceki):
        return self.sinyal


class BaslikAyristirmaTesti(unittest.TestCase):
    def test_vscode_ve_antigravity_projeleri(self):
        self.assertEqual(proje_ayristir("Code.exe", "api.py - ders-takip - Visual Studio Code"), "ders-takip")
        self.assertEqual(proje_ayristir("Code.exe", "● ayarlar.py - Heatmap (Workspace) - Visual Studio Code"),
                         "Heatmap")
        self.assertEqual(proje_ayristir("Code.exe", "main.py - api-sunucu [WSL: Ubuntu] - Visual Studio Code"),
                         "api-sunucu")
        self.assertEqual(proje_ayristir("Antigravity.exe", "proje.py - ders-takip - Antigravity"), "ders-takip")
        self.assertEqual(proje_ayristir("Antigravity.exe", "ders-takip - Antigravity"), "ders-takip")
        self.assertEqual(proje_ayristir("Cursor.exe", "app.tsx - web-panel [SSH: dev] - Cursor"), "web-panel")
        self.assertEqual(proje_ayristir("Windsurf.exe", "foo - bar.md - notlar - Windsurf"), "notlar")

    def test_proje_acik_degilse_none(self):
        self.assertIsNone(proje_ayristir("Code.exe", "Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Antigravity.exe", "Antigravity"))
        self.assertIsNone(proje_ayristir("Code.exe", "Welcome - Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Antigravity.exe", "Hoş Geldiniz - Antigravity"))
        self.assertIsNone(proje_ayristir("Code.exe", "Settings - Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Code.exe", "Extension: Python - Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Code.exe", "Untitled-1 - Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Code.exe", "notlar.txt - Visual Studio Code"))
        self.assertIsNone(proje_ayristir("Antigravity.exe", "● deneme.py - Antigravity"))
        self.assertIsNone(proje_ayristir("chrome.exe", "api.py - ders-takip - Visual Studio Code - Google Chrome"))

    def test_jetbrains_ve_visual_studio(self):
        self.assertEqual(proje_ayristir("pycharm64.exe", "algoritmalar – odev.py"), "algoritmalar")
        self.assertEqual(proje_ayristir("idea64.exe", "veritabani – Main.java [core]"), "veritabani")
        self.assertIsNone(proje_ayristir("pycharm64.exe", "Welcome to PyCharm"))
        self.assertEqual(proje_ayristir("devenv.exe", "OyunMotoru (Running) - Microsoft Visual Studio"), "OyunMotoru")
        self.assertIsNone(proje_ayristir("devenv.exe", "Start Page - Microsoft Visual Studio"))

    def test_proje_temizle(self):
        self.assertIsNone(proje_temizle("   "))
        self.assertEqual(proje_temizle("  Veri   Yapıları  "), "Veri Yapıları")

    def test_proje_kurali_eslestirme_ve_uzunluk_onceligi(self):
        kurallar = {
            "Web": ["react", "web"],
            "İleri Veri Yapıları": ["veri yapıları", "binary tree"],
            "Algoritmalar": ["algoritma"],
        }
        self.assertEqual(
            proje_kurali_eslestir(kurallar, baslik="VERİ YAPILARI Ders 3 - YouTube"),
            "İleri Veri Yapıları",
        )
        self.assertEqual(
            proje_kurali_eslestir(kurallar, baslik="app.tsx - web-panel - Cursor", ide_proje="web-panel"),
            "Web",
        )
        # Uzun (daha özgül) anahtar kelime kazanır
        self.assertEqual(
            proje_kurali_eslestir(
                {"Genel": ["alg"], "Graf Teorisi": ["algoritma"]},
                baslik="Graf Algoritmaları",
            ),
            "Graf Teorisi",
        )
        self.assertIsNone(proje_kurali_eslestir(kurallar, baslik="Müzik Dinleme"))


class TakipciProjeOnceligiTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(Path(self.klasor.name) / "test.db")
        self.pencere = ("Code.exe", "main.py - ProjeA - Visual Studio Code")
        self.bosta_sn = 0.0
        self.kamera = SahteKamera()
        dedektorler = [
            PencereDedektoru(AYARLAR, self.depo.ogrenilen_kurallar, okuyucu=lambda: self.pencere),
            BaslikDedektoru(AYARLAR, self.depo.ogrenilen_kurallar),
            BostaDedektoru(AYARLAR, okuyucu=lambda: self.bosta_sn),
            self.kamera,
        ]
        self.takipci = Takipci(AYARLAR, self.depo, dedektorler, KararMotoru(5, 15))
        self.t = 1_800_000_000.0

    def ilerle(self, saniye: int) -> None:
        for _ in range(saniye):
            self.t += 1
            self.takipci.tik(self.t)

    def test_otomatik_ide_proje_degisince_oturum_bolunur(self):
        self.ilerle(20)
        # Aynı projede başka dosya -> bölünmez
        self.pencere = ("Code.exe", "api.py - ProjeA - Visual Studio Code")
        self.ilerle(20)
        self.assertEqual(len(self.depo.oturumlari_getir(0, self.t + 10)), 1)

        # Başka projeye geçiş -> 15 sn tolerans sonrası bölünür
        self.pencere = ("Antigravity.exe", "app.py - ProjeB - Antigravity")
        self.ilerle(25)
        oturumlar = self.depo.oturumlari_getir(0, self.t + 10)
        self.assertEqual([o["proje"] for o in oturumlar], ["ProjeB", "ProjeA"])

    def test_manuel_oncelik_bosta_haric_ve_kamera_dahil(self):
        # Önce otomatik proje
        self.ilerle(10)
        # Manuel etiket açılınca açık oturum bölünür ve yeni oturum manuel etiketi alır
        self.takipci.aktif_projeyi_ayarla("Veri Yapıları", self.t)
        self.ilerle(10)
        self.assertEqual(self.takipci.durum()["proje"], "Veri Yapıları")
        self.assertEqual(self.takipci.durum()["proje_kaynagi"], "manuel")

        # Kamera deftere çalışma (uzun aşağı bakma -> BELIRSIZ, kaynak="kamera") de manuel etiketi almalı!
        self.kamera.sinyal = Sinyal("kamera", FIKRIM_YOK, "aşağı bakıyor",
                                    {"kamera_durumu": "asagi_bakiyor", "masada": True, "not_alma_doldu": True})
        self.bosta_sn = 300
        self.ilerle(25)
        kamera_oturumu = self.depo.oturumlari_getir(0, self.t + 10)[0]
        self.assertEqual(kamera_oturumu["kaynak"], "kamera")
        self.assertEqual(kamera_oturumu["proje"], "Veri Yapıları")

        # Boşta kalınca (bosta): manuel etiket aktif olsa bile bosta oturumuna yazılmamalı!
        self.kamera.sinyal = Sinyal("kamera", FIKRIM_YOK, "bilinmiyor",
                                    {"kamera_durumu": "bilinmiyor", "masada": None})
        self.bosta_sn = 300
        self.ilerle(25)
        bosta_oturumu = self.depo.oturumlari_getir(0, self.t + 10)[0]
        self.assertEqual(bosta_oturumu["kaynak"], "bosta")
        self.assertIsNone(bosta_oturumu["proje"])

    def test_mini_sayac_gorunumunde_proje(self):
        v = mini_gorunum_verisi(
            {"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 600,
             "proje": "Veri Yapıları", "aktif_manuel_proje": "Veri Yapıları"},
            hedef_sn=3600,
        )
        self.assertIn("Veri Yapıları", v["alt_sol"])
        self.assertTrue(v["manuel_proje"])

    def test_proje_kurali_otomatik_atanir_ve_canli_guncellenir(self):
        ayar_kural = {
            **AYARLAR,
            "proje_kurallari": {"Bitirme": ["ders-takip", "bitirme"]},
        }
        self.takipci.ayarlari_uygula(ayar_kural, self.takipci.dedektorler)
        self.pencere = ("Code.exe", "api.py - ders-takip - Visual Studio Code")
        self.ilerle(10)
        d = self.takipci.durum()
        self.assertEqual(d["proje"], "Bitirme")
        self.assertEqual(d["proje_kaynagi"], "kural")

        # Tarayıcı başlığında da kural eşleşir
        self.pencere = ("chrome.exe", "Bitirme Tezi Raporu - Google Docs - Google Chrome")
        self.ilerle(20)
        d2 = self.takipci.durum()
        self.assertEqual(d2["proje"], "Bitirme")
        self.assertEqual(d2["proje_kaynagi"], "kural")

        # Manuel etiket açılınca manuel etiket kuraldan baskındır
        self.takipci.aktif_projeyi_ayarla("Manuel Ders", self.t)
        self.ilerle(5)
        self.assertEqual(self.takipci.durum()["proje"], "Manuel Ders")
        self.assertEqual(self.takipci.durum()["proje_kaynagi"], "manuel")


class ProjeApiTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "t.db"), saat=sabit_saat())
        ayar = {"genel": {"tarama_araligi_sn": 1}}
        self.takipci = Takipci(ayar, self.depo, [], KararMotoru(5, 15))
        self.istemci = TestClient(uygulama_olustur(self.takipci, self.depo, ayar), base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)

    def test_proje_etiket_yonetimi_ve_oturum_duzenleme(self):
        # X-Heatmap başlığı olmadan yazma reddedilir
        self.assertEqual(self.istemci.post("/api/proje", json={"proje": "Algoritmalar"}).status_code, 403)

        # Yeni etiket seç ve başlat
        y = self.istemci.post("/api/proje", json={"proje": "Algoritmalar"}, headers=BASLIK)
        self.assertEqual(y.status_code, 200)
        self.assertEqual(y.json()["aktif_proje"], "Algoritmalar")
        self.assertEqual(y.json()["etiketler"], ["Algoritmalar"])

        # Kapatınca listede kalır ama aktiflik kalkar
        kapat = self.istemci.post("/api/proje", json={"proje": None}, headers=BASLIK).json()
        self.assertEqual(kapat["aktif_proje"], "")
        self.assertEqual(kapat["etiketler"], ["Algoritmalar"])

        # Bugüne iki oturum ekle ve geçmiş oturumun etiketini sonradan düzenle
        bugun = self.depo.bugun()   # Sabit saatten
        bas = datetime(bugun.year, bugun.month, bugun.day, 10, 0).timestamp()
        o1 = self.depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "", "", "Heatmap"), bas)
        self.depo.oturum_bitisini_guncelle(o1, bas + 1800)
        o2 = self.depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "", "", ""), bas + 2000)
        self.depo.oturum_bitisini_guncelle(o2, bas + 2600)

        duzenle = self.istemci.post(f"/api/oturumlar/{o2}/proje", json={"proje": "Bitirme"}, headers=BASLIK)
        self.assertEqual(duzenle.status_code, 200)
        self.assertEqual(duzenle.json()["proje"], "Bitirme")

        # Döküm gruplama=proje
        dokum = self.istemci.get("/api/dokum?gruplama=proje").json()
        self.assertEqual([(u["ad"], u["sure_sn"]) for u in dokum["uygulamalar"]],
                         [("Heatmap", 1800), ("Bitirme", 600)])

        # Etiketi temizle -> Etiketsiz olarak görünür
        self.istemci.post(f"/api/oturumlar/{o2}/proje", json={"proje": None}, headers=BASLIK)
        dokum2 = self.istemci.get("/api/dokum?gruplama=proje").json()
        self.assertEqual([(u["ad"], u["sure_sn"]) for u in dokum2["uygulamalar"]],
                         [("Heatmap", 1800), (ETIKETSIZ_PROJE, 600)])

        # Hızlı listeden silme geçmiş oturumu bozmaz
        sil = self.istemci.delete("/api/proje/etiketler/Algoritmalar", headers=BASLIK)
        self.assertEqual(sil.status_code, 200)
        self.assertNotIn("Algoritmalar", sil.json()["etiketler"])

    def test_proje_haftalik_hedef_ve_geri_sayim(self):
        bugun = self.depo.bugun()   # Sabit saatten
        # Etiket oluştur ve bu haftaya 90 dk çalışma oturumu ekle
        self.istemci.post("/api/proje", json={"proje": "Veri Yapıları"}, headers=BASLIK)
        self.istemci.post("/api/proje", json={"proje": None}, headers=BASLIK)
        bas = datetime(bugun.year, bugun.month, bugun.day, 11, 0).timestamp()
        oid = self.depo.oturum_baslat(
            Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "", "", "veri yapıları"),
            bas,
        )
        self.depo.oturum_bitisini_guncelle(oid, bas + 5400)

        # X-Heatmap başlığı olmadan reddedilir
        self.assertEqual(
            self.istemci.post("/api/proje/hedef", json={"ad": "Veri Yapıları", "haftalik_hedef_dk": 180}).status_code,
            403,
        )
        # Kayıtlı olmayan etiket 404 döner
        self.assertEqual(
            self.istemci.post(
                "/api/proje/hedef",
                json={"ad": "Yok", "haftalik_hedef_dk": 180},
                headers=BASLIK,
            ).status_code,
            404,
        )

        teslim = (bugun + timedelta(days=5)).isoformat()
        yanit = self.istemci.post(
            "/api/proje/hedef",
            json={"ad": "Veri Yapıları", "haftalik_hedef_dk": 180, "teslim_tarihi": teslim},
            headers=BASLIK,
        )
        self.assertEqual(yanit.status_code, 200)
        hedefler = yanit.json()["hedefler"]
        self.assertEqual(len(hedefler), 1)
        kayit = hedefler[0]
        self.assertEqual(kayit["haftalik_hedef_dk"], 180)
        self.assertEqual(kayit["bu_hafta_sn"], 5400)
        self.assertAlmostEqual(kayit["ilerleme_orani"], 0.5)
        self.assertFalse(kayit["hedef_tamam"])
        self.assertEqual(kayit["teslim_tarihi"], teslim)
        self.assertEqual(kayit["kalan_gun"], 5)

        # GET /api/proje/hedefler ve farklı geri sayım günleri
        hedef_api = self.istemci.get("/api/proje/hedefler").json()
        self.assertEqual(hedef_api["projeler"][0]["ad"], "Veri Yapıları")

        self.depo.proje_hedef_guncelle("Veri Yapıları", 60, (bugun - timedelta(days=2)).isoformat())
        ozet_gecmis = proje_hedef_ozeti(self.depo, bugun)[0]
        self.assertTrue(ozet_gecmis["hedef_tamam"])
        self.assertEqual(ozet_gecmis["kalan_gun"], -2)

        # Hedefi temizleme
        temiz = self.istemci.post(
            "/api/proje/hedef",
            json={"ad": "Veri Yapıları", "haftalik_hedef_dk": None, "teslim_tarihi": None},
            headers=BASLIK,
        ).json()["hedefler"][0]
        self.assertIsNone(temiz["haftalik_hedef_dk"])
        self.assertIsNone(temiz["teslim_tarihi"])
        self.assertIsNone(temiz["kalan_gun"])


if __name__ == "__main__":
    unittest.main()
