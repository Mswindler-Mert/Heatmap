"""Odak Puanı analitiği, Mini Sayaç odak satırı ve Odak Oturumu API testleri."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime

from fastapi.testclient import TestClient

from heatmap.depo import Depo
from heatmap.mini_sayac import RENK_KIRMIZI, RENK_MAVI, RENK_YESIL, mini_gorunum_verisi
from heatmap.motor import Durum, KararMotoru
from heatmap.odak import gunluk_odak_hesapla
from heatmap.odak_oturumu import OdakOturumuYoneticisi
from heatmap.ozet import Adlandirici
from heatmap.sinyal import DERS, DERS_DEGIL
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur

BASLIK = {"X-Heatmap": "1"}
GIZLI = "GIZLI BASLIK 4711"


class MiniSayacOdakGorunumuTesti(unittest.TestCase):
    TEMEL = {"calisiyor": True, "duraklatildi": False, "bugun_ders_sn": 1800}

    def gorunum(self, durum="aktif", net=5040, distraction=0, sapma=None, mola=None, proje=""):
        v = mini_gorunum_verisi(self.TEMEL, hedef_sn=7200, odak_oturumu={
            "durum": durum, "proje": proje, "mola": mola, "suren_sapma": sapma,
            "karne": {"net_odak_sn": net, "distraction_sn": distraction}})
        return v["alt_sol"], v["odak_renk"]

    def test_mini_sayac_oturum_satiri(self):
        self.assertEqual(self.gorunum(), ("Odak 1:24", RENK_MAVI))
        self.assertEqual(self.gorunum(proje="Algoritmalar"), ("Odak 1:24 · Algoritmal…", RENK_MAVI))
        self.assertEqual(self.gorunum(distraction=360, proje="X"), ("Odak 1:24 · dağılma 6 dk", RENK_MAVI))
        self.assertEqual(self.gorunum(distraction=30, sapma={"sure_sn": 30, "ad": "YouTube"}),
                         ("Odak 1:24 · dağılma 30 sn", RENK_KIRMIZI))
        self.assertEqual(self.gorunum("mola", mola={"sure_sn": 130, "kalan_sn": None}), ("Mola 02:10", RENK_YESIL))
        self.assertEqual(self.gorunum("mola", mola={"sure_sn": 130, "kalan_sn": 170}), ("Mola 02:50", RENK_YESIL))
        bos = mini_gorunum_verisi(self.TEMEL, hedef_sn=7200, odak_oturumu={"durum": "bosta"})
        self.assertEqual((bos["alt_sol"], bos["odak_durum"]), ("Çalışma sayılıyor", "bosta"))


class OdakApiTesti(unittest.TestCase):
    """Odak Oturumu uçları ve eski `/api/odak` sözleşmesi (aynı alan adları, yeni motor)."""

    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.t = datetime(2026, 11, 18, 10, 0).timestamp()
        self.depo = Depo(os.path.join(self.klasor.name, "odak.db"), saat=lambda: self.t)
        ayar = {"genel": {"tarama_araligi_sn": 1}, "adlar": {"Code.exe": "VS Code"}}
        self.takipci = Takipci(ayar, self.depo, [], KararMotoru(5, 15))
        self.yonetici = OdakOturumuYoneticisi(self.depo, self.takipci, lambda: ayar)
        self.istemci = TestClient(
            uygulama_olustur(self.takipci, self.depo, ayar, odak_oturumu=self.yonetici),
            base_url="http://127.0.0.1",
        )
        self.addCleanup(self.istemci.close)

    def gonder(self, uc="/api/odak-oturumu", kod=200, **govde):
        y = self.istemci.post(uc, json=govde, headers=BASLIK)
        self.assertEqual(y.status_code, kod, y.text)
        return y.json()

    def ilerle(self, dk, hukum=DERS, uygulama="Code.exe"):
        """dk dakika geçirir: o aralığa pasif kayıt yazar ve saniyelik taramayı taklit eder."""
        oid = self.depo.oturum_baslat(Durum(hukum, uygulama, "pencere", GIZLI, uygulama), self.t)
        for _ in range(round(dk * 60 / 20)):
            self.t += 20
            self.depo.oturum_bitisini_guncelle(oid, self.t)
            self.yonetici.tik(self.t)

    def test_yeni_uclar_baslik_dogrulama_ve_yasam_dongusu(self):
        self.assertEqual(self.istemci.get("/api/odak-oturumu").json(), {"durum": "bosta"})
        self.assertEqual(self.istemci.post("/api/odak-oturumu", json={"islem": "baslat"}).status_code, 403)
        self.assertEqual(self.istemci.delete("/api/odak-oturumlari/1").status_code, 403)
        for govde in ({"islem": "x"}, {"islem": "baslat", "tur": "hedefli", "hedef_dk": 0},
                      {"islem": "baslat", "ritim": "1_1"}, {"islem": "baslat", "tur": "hedefli", "hedef_dk": 961}):
            self.gonder(kod=422, **govde)
        self.gonder(kod=400, islem="baslat", tur="hedefli")
        for islem in ("mola", "devam", "bitir"):
            self.gonder(kod=409, islem=islem)

        d = self.gonder(islem="baslat", tur="hedefli", hedef_dk=60, proje="Algoritma")
        self.assertEqual((d["durum"], d["proje"], d["karne"]["hedef_sn"]), ("aktif", "Algoritma", 3600))
        self.assertEqual(self.takipci.aktif_proje(), "Algoritma")
        self.gonder(kod=409, islem="baslat", proje="Baska")
        self.assertEqual(self.takipci.aktif_proje(), "Algoritma")   # Reddedilen istek projeyi değiştirmez
        self.ilerle(30)
        self.ilerle(10, DERS_DEGIL, "Oyun.exe")
        panel = self.istemci.get("/api/dashboard")
        self.assertEqual(panel.json()["odak"]["oturum"], {
            "durum": "aktif", "net_odak_sn": 1800, "distraction_sn": 600, "hedef_sn": 3600, "hedef_orani": 0.5,
            "mola_sn": 0, "suren_sapma": {"sure_sn": 600, "ad": "Oyun"}})
        self.assertNotIn(GIZLI, panel.text)
        self.assertEqual(self.gonder(islem="mola")["durum"], "mola")
        self.ilerle(5, DERS_DEGIL, "Oyun.exe")
        self.assertEqual(self.gonder(islem="devam")["durum"], "aktif")
        canli = self.istemci.get("/api/odak-oturumu")
        self.assertEqual(self.istemci.get("/api/odak-oturumlari").json(), {"oturumlar": []})
        d = self.gonder(islem="bitir")
        k = d["biten"]["karne"]
        self.assertEqual((k["net_odak_sn"], k["distraction_sn"], k["mola_sn"], k["gecen_sn"]), (1800, 600, 300, 2700))
        self.assertEqual(k["tetikleyiciler"], [{"ad": "Oyun", "tur": "uygulama", "sure_sn": 600}])

        gecmis = self.istemci.get("/api/odak-oturumlari")
        self.assertEqual(gecmis.json()["oturumlar"], [d["biten"]])
        self.assertEqual(d["biten"]["gun"], "2026-11-18")
        for metin in (canli.text, gecmis.text, json.dumps(d), self.istemci.get("/api/odak").text):
            self.assertNotIn(GIZLI, metin)

        # Karneyi silmek pasif kayıtlara dokunmaz
        satirlar = self.depo.oturumlari_getir(0, self.t + 1)
        uc = f"/api/odak-oturumlari/{d['biten']['id']}"
        self.assertEqual(self.istemci.delete(uc, headers=BASLIK).status_code, 200)
        self.assertEqual(self.istemci.delete(uc, headers=BASLIK).status_code, 404)
        self.assertEqual(self.depo.oturumlari_getir(0, self.t + 1), satirlar)

    def test_gecmis_30_gunle_sinirli_ve_duzeltme_yansir(self):
        for gun_once in (40, 1):
            bas = self.t - gun_once * 86400
            oid = self.depo.oturum_baslat(Durum("belirsiz", "Yeni.exe", "pencere", GIZLI, "Yeni.exe"), bas)
            self.depo.oturum_bitisini_guncelle(oid, bas + 1800)
            self.depo.odak_oturumu_bitir(self.depo.odak_oturumu_baslat(bas, "acik"), bas + 1800, "kullanici")
        liste = self.istemci.get("/api/odak-oturumlari").json()["oturumlar"]
        self.assertEqual([(o["gun"], o["karne"]["kararsiz_sn"]) for o in liste], [("2026-11-17", 1800)])
        self.depo.oturum_duzelt(oid, DERS)
        liste = self.istemci.get("/api/odak-oturumlari").json()["oturumlar"]
        self.assertEqual((liste[0]["karne"]["kararsiz_sn"], liste[0]["karne"]["net_odak_sn"]), (0, 1800))

    def test_eski_odak_ucu_ayni_alanlarla_calisir(self):
        uc = "/api/odak"
        self.assertEqual(self.istemci.post(uc, json={"islem": "baslat"}).status_code, 403)
        d = self.istemci.get(uc).json()
        self.assertEqual((d["durum"], d["asama"], d["mod"], d["kalan_sn"]), ("hazir", "odak", "25_5", 1500))

        # Proje etiketiyle 50/10 başlat -> takipçi aktif projesi de güncellenir
        d = self.gonder(uc, islem="baslat", mod="50_10", proje="Veri Yapıları")
        self.assertEqual((d["durum"], d["mod"], d["proje"], d["kalan_sn"]), ("calisiyor", "50_10", "Veri Yapıları", 3000))
        self.assertEqual(self.takipci.aktif_proje(), "Veri Yapıları")
        self.assertIn("Veri Yapıları", self.depo.proje_etiketleri())
        self.gonder(uc, kod=409, islem="baslat", mod="25_5")

        self.ilerle(10)
        d = self.gonder(uc, islem="duraklat")
        self.assertEqual((d["durum"], d["kalan_sn"]), ("duraklatildi", 2400))
        self.t += 20
        self.assertEqual(self.gonder(uc, islem="devam")["durum"], "calisiyor")

        # 50 dk net odak dolunca ritim molası kendiliğinden başlar; "atla" molayı bitirir
        self.ilerle(40)
        d = self.istemci.get(uc).json()
        self.assertEqual((d["durum"], d["asama"], d["kalan_sn"], d["tamamlanan_tur"]), ("calisiyor", "mola", 600, 1))
        self.assertEqual((self.gonder(uc, islem="atla")["asama"]), "odak")

        # Sıfırla oturumu bitirir ve yeni tercihi uygular
        d = self.gonder(uc, islem="sifirla", mod="ozel", odak_dk=40, mola_dk=0)
        self.assertEqual((d["durum"], d["mod"], d["odak_dk"], d["mola_dk"]), ("hazir", "ozel", 40, 0))
        self.assertEqual(len(self.istemci.get("/api/odak-oturumlari").json()["oturumlar"]), 1)

        # Molasız özel süre hedefli oturum olur
        self.assertEqual(self.gonder(uc, islem="baslat")["kalan_sn"], 2400)
        self.assertEqual(self.yonetici.durum()["tur"], "hedefli")
        self.assertEqual(self.istemci.get("/api/dashboard").json()["odak"]["toplam_sn"], 2400)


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
