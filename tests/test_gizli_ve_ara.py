"""Gizli liste, mola hatırlatması ve "Defterden mi çalıştın?" araları."""

import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime

from fastapi.testclient import TestClient

from heatmap.ayar_duzenleyici import dogrula
from heatmap.bildirim import BildirimYoneticisi
from heatmap.checkpaper import _AKTIF_OLMAYAN_KAYNAKLAR
from heatmap.dedektorler.baslik import BaslikDedektoru
from heatmap.dedektorler.bosta import BostaDedektoru
from heatmap.dedektorler.pencere import PencereDedektoru
from heatmap.dedektorler.tarayici import TarayiciDedektoru
from heatmap.depo import Depo
from heatmap.disa_aktar import oturumlar_csv
from heatmap.motor import Durum, KararMotoru, anlik_karar
from heatmap.ozet import Adlandirici
from heatmap.sinyal import BELIRSIZ, DERS_DEGIL, FIKRIM_YOK, Sinyal
from heatmap.takipci import Takipci, gizli_listeyi_oku
from heatmap.web.api import uygulama_olustur
from tests.test_takipci import AYARLAR, T0

GUN = date(2026, 11, 21)


def an(saat: int, dakika: int = 0) -> float:
    return datetime(2026, 11, 21, saat, dakika).timestamp()


def ekle(depo: Depo, bas: float, bit: float, hukum: str = "ders", kaynak: str = "pencere") -> int:
    oid = depo.oturum_baslat(Durum(hukum, "x", kaynak, "", "Code.exe", "a.py"), bas)
    depo.oturum_bitisini_guncelle(oid, bit)
    return oid


class GizliListeTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.yol = os.path.join(self.klasor.name, "gizli.db")
        self.pencere = ("WhatsApp.exe", "Ayşe ile sohbet")
        self.bosta_sn = 0.0
        self.t = T0
        self.depo = Depo(self.yol, saat=lambda: self.t)
        self.ayarlar = {**AYARLAR, "hedef": {"gunluk_dk": 60},
                        "gizlilik": {"gizli_liste": ["WhatsApp", "bankam.com", "ai"]}}
        self.takipci = Takipci(self.ayarlar, self.depo, [
            PencereDedektoru(AYARLAR, self.depo.ogrenilen_kurallar, okuyucu=lambda: self.pencere),
            BaslikDedektoru(AYARLAR, self.depo.ogrenilen_kurallar),
            BostaDedektoru(AYARLAR, okuyucu=lambda: self.bosta_sn),
        ], KararMotoru(5, 15))

    def tearDown(self):
        self.klasor.cleanup()

    def ilerle(self, saniye: int):
        for _ in range(saniye):
            self.t += 1
            self.takipci.tik(self.t)

    def veritabani_metni(self) -> str:
        """Veritabanındaki bütün satırlar tek metin: gizli ad hiçbir sütunda geçmemeli."""
        vt = sqlite3.connect(self.yol)
        try:
            return repr(vt.execute("SELECT * FROM oturumlar").fetchall())
        finally:
            vt.close()

    def test_ad_ve_baslik_hicbir_yere_yazilmaz(self):
        self.ilerle(30)
        oturum = self.depo.oturumlari_getir(T0, self.t + 1)[0]
        self.assertEqual((oturum["kaynak"], oturum["baslik"], oturum["uygulama"]), ("gizli", "Gizli", ""))
        self.assertEqual(oturum["hukum"], "ders_degil")
        self.assertGreater(oturum["bitis"] - oturum["baslangic"], 15)   # Süresi kalır
        for metin in (self.veritabani_metni(), repr(self.takipci.durum())):
            self.assertNotIn("WhatsApp", metin)
            self.assertNotIn("Ayşe", metin)
        self.assertEqual(self.depo.karar_bekleyenler(), [])
        self.assertEqual(Adlandirici(self.ayarlar).etiket(oturum)[0], "Gizli")
        self.assertIn("gizli", _AKTIF_OLMAYAN_KAYNAKLAR)

    def test_tarayici_sekmesi_ders_kelimesi_gecse_bile_gizlenir(self):
        self.pencere = ("chrome.exe", "bankam.com Lecture - Google Chrome")
        self.ilerle(30)
        self.assertNotIn("bankam", self.veritabani_metni())
        self.assertEqual(self.depo.ders_suresi(T0, self.t + 1), 0)

    def test_bosta_iken_canli_durumda_ad_gorunmez(self):
        self.bosta_sn = 600.0
        self.ilerle(30)
        self.assertEqual(self.takipci.durum()["kaynak"], "bosta")
        self.assertNotIn("WhatsApp", repr(self.takipci.durum()))

    def test_kamera_masada_degil_derse_karar_kalir_ad_gider(self):
        sinyaller = {
            "pencere": Sinyal("pencere", FIKRIM_YOK, "", {"surec": "WhatsApp.exe", "baslik": "Ayşe ile sohbet"}),
            "kamera": Sinyal("kamera", DERS_DEGIL, "Yüz görünmüyor", {"kamera_durumu": "yok", "sure_sn": 30}),
        }
        durum = self.takipci._gizliyse_ortu(anlik_karar(sinyaller), sinyaller)
        self.assertEqual((durum.kaynak, durum.uygulama, durum.baslik, durum.geriye_sn), ("kamera", "", "", 30))
        self.assertNotIn("pencere", sinyaller)

    def test_gorunen_ad_ve_eklentinin_bildirdigi_site_eslesir(self):
        self.takipci.ayarlari_uygula(
            {**self.ayarlar, "adlar": {"Code.exe": "VS Code"}, "gizlilik": {"gizli_liste": ["vs code", "bankam.com"]}},
            self.takipci.dedektorler)
        self.pencere = ("Code.exe", "main.py")
        self.ilerle(30)
        self.assertNotIn("Code.exe", self.veritabani_metni())
        sinyaller = {
            "pencere": Sinyal("pencere", FIKRIM_YOK, "", {"surec": "chrome.exe", "baslik": "Hesabım"}),
            "baslik": Sinyal("baslik", BELIRSIZ, "", {"temiz_baslik": "Hesabım", "alan_adi": "www.bankam.com"}),
        }
        self.assertEqual(self.takipci._gizliyse_ortu(anlik_karar(sinyaller), sinyaller).kaynak, "gizli")

    def test_listede_olmayan_pencere_etkilenmez(self):
        self.pencere = ("Code.exe", "WhatsAppKlonu.py")   # Tam kelime değil
        self.ilerle(30)
        self.assertEqual(self.depo.oturumlari_getir(T0, self.t + 1)[0]["kaynak"], "pencere")

    def test_kisa_kelime_yok_sayilir_ve_ayarda_reddedilir(self):
        self.assertEqual(gizli_listeyi_oku(self.ayarlar), ["WhatsApp", "bankam.com"])
        _, hatalar = dogrula({"gizlilik.gizli_liste": ["ai"]})
        self.assertIn("gizlilik.gizli_liste", hatalar)
        temiz, hatalar = dogrula({"gizlilik.gizli_liste": ["WhatsApp", ""]})
        self.assertEqual((temiz["gizlilik.gizli_liste"], hatalar), (["WhatsApp"], {}))

    def test_liste_kaydedilince_hemen_gecerli_olur(self):
        self.takipci.ayarlari_uygula({**self.ayarlar, "gizlilik": {"gizli_liste": []}}, self.takipci.dedektorler)
        self.ilerle(30)
        self.assertIn("WhatsApp", self.veritabani_metni())

    def test_arayuz_ve_csv_gizli_der(self):
        self.ilerle(30)
        app = uygulama_olustur(self.takipci, self.depo, self.ayarlar, TarayiciDedektoru())
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            oturumlar = istemci.get(f"/api/oturumlar?tarih={self.depo.bugun().isoformat()}")
            self.assertIn('"gorunen_ad":"Gizli"', oturumlar.text)
            self.assertNotIn("WhatsApp", oturumlar.text + istemci.get("/api/dashboard").text)
        gun = self.depo.bugun()
        self.assertIn(";Gizli;", oturumlar_csv(self.depo, Adlandirici(self.ayarlar), gun, gun, basliklar=True))


class AraTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.depo = Depo(os.path.join(self.klasor.name, "ara.db"), saat=lambda: an(18))

    def tearDown(self):
        self.klasor.cleanup()

    def araliklar(self):
        return [(a["baslangic"], a["bitis"]) for a in self.depo.ekransiz_araliklar(GUN)]

    def test_donulen_uzun_aralar_yeniden_eskiye(self):
        ekle(self.depo, an(9), an(10))
        ekle(self.depo, an(10), an(10, 40), "ders_degil", "bosta")     # 40 dk boşta
        ekle(self.depo, an(10, 40), an(11), "ders_degil")
        ekle(self.depo, an(11, 10), an(12))                             # 10 dk: kısa
        ekle(self.depo, an(13), an(13, 30))                             # Program kapalıydı
        ekle(self.depo, an(13, 30), an(14, 30), "ders_degil", "bosta")  # Henüz dönülmedi
        self.assertEqual(self.araliklar(), [(an(12), an(13)), (an(10), an(10, 40))])

    def test_cok_uzun_ve_dolu_ara_sorulmaz(self):
        ekle(self.depo, an(6), an(7))
        ekle(self.depo, an(12), an(13))                                 # 5 saat: uyku ya da okul
        ekle(self.depo, an(14), an(15))
        self.assertEqual(self.araliklar(), [(an(13), an(14))])
        self.depo.manuel_oturum_ekle(GUN, 30, baslangic_saat="13:10")
        self.assertEqual(self.araliklar(), [])

    def test_api_onerisi_dogrudan_eklenebilir(self):
        ekle(self.depo, an(9), an(10) + 20)
        ekle(self.depo, an(11) + 40, an(12))
        ayarlar = {**AYARLAR, "hedef": {"gunluk_dk": 60}}
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        app = uygulama_olustur(takipci, self.depo, ayarlar, TarayiciDedektoru())
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            ara = istemci.get("/api/ekransiz-araliklar").json()["araliklar"][0]
            self.assertEqual((ara["baslangic_saat"], ara["sure_dk"]), ("10:01", 59))
            yanit = istemci.post("/api/oturumlar/manuel", headers={"X-Heatmap": "1"}, json={
                "tarih": GUN.isoformat(), "sure_dk": ara["sure_dk"], "baslangic_saat": ara["baslangic_saat"]})
            self.assertEqual(yanit.status_code, 200)
            self.assertEqual(istemci.get("/api/ekransiz-araliklar").json()["araliklar"], [])
            ayarlar["bosta"] = {**ayarlar["bosta"], "donuste_sor": False}
            istemci.delete(f"/api/oturumlar/{yanit.json()['oturum']['id']}", headers={"X-Heatmap": "1"})
            self.assertEqual(istemci.get("/api/ekransiz-araliklar").json()["araliklar"], [])


class MolaTesti(unittest.TestCase):
    AYAR = {"bildirim": {"hedef_tamam": False, "aksam_hatirlatma": False, "mola_hatirlatma_dk": 90,
                         "uzun_odak_bildirim": True, "uzun_odak_dk": 60}, "zincir": {"otomatik_tak": False}}

    def test_suren_blok_kisa_arayla_bolunmez_uzun_arayla_bolunur(self):
        with tempfile.TemporaryDirectory() as klasor:
            depo = Depo(os.path.join(klasor, "mola.db"))
            ekle(depo, an(8), an(9))
            ekle(depo, an(9, 10), an(10))                     # 10 dk ara: yeni blok
            ekle(depo, an(10, 2), an(10, 50))                 # 2 dk ara: aynı blok
            depo.manuel_oturum_ekle(GUN, 10, baslangic_saat="09:00")   # Ekran başı değil
            blok = depo.suren_ders_blogu(an(10, 50))
            self.assertEqual((blok["baslangic"], blok["sure_sn"]), (an(9, 10), 100 * 60))
            self.assertIsNone(depo.suren_ders_blogu(an(11)))  # 10 dakikadır çalışma yok

    def test_blok_basina_bir_kez_ve_kalkinca_ikinci_bildirim_yok(self):
        y = BildirimYoneticisi()
        t = datetime(2026, 11, 21, 10, 0)

        def kontrol(suren=None, tamam=None, ayar=self.AYAR):
            return y.kontrol_et(t, 0, 0, 0, ayar, tamam, suren_blok=suren)

        self.assertEqual(kontrol({"baslangic": 1000.0, "sure_sn": 89 * 60}), [])
        ilk = kontrol({"baslangic": 1000.0, "sure_sn": 90 * 60})
        self.assertEqual(len(ilk), 1)
        self.assertIn("Mola", ilk[0][0])
        self.assertEqual(kontrol({"baslangic": 1000.0, "sure_sn": 120 * 60}), [])
        # Aynı blok bitince "uzun odak tamamlandı" ayrıca gelmez
        self.assertEqual(kontrol(tamam={"baslangic": 1000.0, "bitis": 1000.0 + 7200, "sure_sn": 7200}), [])
        # Sonraki blokta yeniden hatırlatır; 0 kapatır
        yeni = {"baslangic": 20000.0, "sure_sn": 95 * 60}
        kapali = {**self.AYAR, "bildirim": {**self.AYAR["bildirim"], "mola_hatirlatma_dk": 0}}
        self.assertEqual(kontrol(yeni, ayar=kapali), [])
        self.assertEqual(len(kontrol(yeni)), 1)


if __name__ == "__main__":
    unittest.main()
