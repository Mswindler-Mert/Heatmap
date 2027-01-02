"""2 Ocak 2027 hata avında doğrulanan hataların testleri (sunucu tarafı)."""

import os
import tempfile
import unittest
from datetime import date, datetime

from fastapi.testclient import TestClient

from heatmap.bildirim import BildirimYoneticisi
from heatmap.dedektorler.tarayici import TarayiciDedektoru
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru
from heatmap.odak_oturumu import karne_hesapla
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL, DEVAM, FIKRIM_YOK, GIZLI, Sinyal
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from tests.test_odak_oturumu import ADLANDIRICI, T0, dk, satir
from tests.test_takipci import AYARLAR

BASLIKLI = {"X-Heatmap": "1"}


def an(gun: int, saat: int, dakika: int = 0) -> float:
    return datetime(2026, 12, gun, saat, dakika).timestamp()


class _Depolu(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.simdi = an(14, 12)

    def depo_ac(self, **ek) -> Depo:
        return Depo(os.path.join(self.klasor.name, "av.db"), saat=lambda: self.simdi, **ek)

    def ekle(self, depo, bas, bit, hukum=DERS, kaynak="pencere", baslik="a.py", uygulama="Code.exe"):
        oid = depo.oturum_baslat(Durum(hukum, "x", kaynak, "", uygulama, baslik), bas)
        depo.oturum_bitisini_guncelle(oid, bit)
        return oid

    def istemci(self, depo, ayarlar=None) -> TestClient:
        ayarlar = ayarlar or {**AYARLAR, "hedef": {"gunluk_dk": 60}}
        takipci = Takipci(ayarlar, depo, [], KararMotoru(5, 15))
        istemci = TestClient(uygulama_olustur(takipci, depo, ayarlar, TarayiciDedektoru()),
                             base_url="http://127.0.0.1")
        istemci.__enter__()
        self.addCleanup(istemci.__exit__, None, None, None)
        return istemci


class DefterSorusuTesti(_Depolu):
    """Sorunun cevabı, aralığın gerçek anına yazılmalı (gün dönümü ve gece taşması)."""

    def cevapla(self, istemci, ara):
        return istemci.post("/api/oturumlar/manuel", headers=BASLIKLI, json={
            "tarih": ara["tarih"], "sure_dk": ara["sure_dk"], "baslangic_saat": ara["baslangic_saat"],
            "baslangic_zamani": ara["baslangic_zamani"]})

    def test_gece_tasmasinda_dogru_geceye_yazilir(self):
        depo = self.depo_ac(gun_baslangici="04:00", tasma_baslangic="2026-12-01")
        self.ekle(depo, an(15, 3, 30), an(15, 4, 10))
        self.ekle(depo, an(15, 4, 40), an(15, 4, 50))
        self.simdi = an(15, 4, 50)
        istemci = self.istemci(depo)
        ara = istemci.get("/api/ekransiz-araliklar").json()["araliklar"][0]
        self.assertEqual(ara["tarih"], "2026-12-14")
        yanit = self.cevapla(istemci, ara)
        self.assertEqual(yanit.status_code, 200, yanit.text)
        self.assertEqual(yanit.json()["oturum"]["baslangic"][:16], "2026-12-15T04:10")

    def test_soru_acikken_gun_donerse_yine_dogru_gune_yazilir(self):
        depo = self.depo_ac(gun_baslangici="04:00")
        self.ekle(depo, an(15, 3, 0), an(15, 3, 30))
        self.ekle(depo, an(15, 3, 55), an(15, 3, 59))
        self.simdi = an(15, 3, 59)
        istemci = self.istemci(depo)
        ara = istemci.get("/api/ekransiz-araliklar").json()["araliklar"][0]
        self.simdi = an(15, 4, 1)
        yanit = self.cevapla(istemci, ara)
        self.assertEqual(yanit.status_code, 200, yanit.text)
        self.assertEqual(yanit.json()["oturum"]["baslangic"][:16], "2026-12-15T03:30")

    def test_gelecege_yazilamaz(self):
        depo = self.depo_ac()
        istemci = self.istemci(depo)
        yanit = istemci.post("/api/oturumlar/manuel", headers=BASLIKLI, json={
            "tarih": "2026-12-14", "sure_dk": 30, "baslangic_zamani": an(14, 13)})
        self.assertEqual(yanit.status_code, 400)


class GizliPencereTesti(_Depolu):
    def takipci(self, liste):
        return Takipci({**AYARLAR, "gizlilik": {"gizli_liste": liste}}, self.depo_ac(), [], KararMotoru(5, 15))

    def test_www_ve_takma_adli_site_girdileri_eslesir(self):
        takipci = self.takipci(["www.reddit.com", "https://twitter.com/home", "youtu.be"])
        for site in ("reddit.com", "old.reddit.com", "x.com", "youtube.com"):
            with self.subTest(site=site):
                sinyaller = {
                    "pencere": Sinyal("pencere", FIKRIM_YOK, "", {"surec": "chrome.exe", "baslik": "r/ozel"}),
                    "baslik": Sinyal("baslik", BELIRSIZ, "", {"temiz_baslik": "r/ozel", "alan_adi": site}),
                }
                anlik = Durum(BELIRSIZ, "chrome.exe|r/ozel", "baslik", "", "chrome.exe", "r/ozel", site)
                self.assertEqual(takipci._gizliyse_ortu(anlik, sinyaller).kaynak, GIZLI)

    def test_devam_kararinda_da_ad_ve_baslik_gider(self):
        takipci = self.takipci(["brave"])
        sinyaller = {"pencere": Sinyal("pencere", FIKRIM_YOK, "", {"surec": "brave.exe", "baslik": "Takip Paneli"})}
        anlik = Durum(DEVAM, "brave.exe|Takip Paneli", "baslik", "", "brave.exe", "Takip Paneli", "bankam.com")
        sonuc = takipci._gizliyse_ortu(anlik, sinyaller)
        self.assertEqual((sonuc.hukum, sonuc.uygulama, sonuc.baslik, sonuc.alan_adi), (DEVAM, "", "", ""))

    def test_odak_karnesinde_gizli_sure_dagilmadir(self):
        k = karne_hesapla({"baslangic": T0, "bitis": T0 + 50 * 60, "hedef_sn": None}, [],
                          [satir(0, 30), satir(30, 50, DERS_DEGIL, GIZLI, "")], T0 + 50 * 60, ADLANDIRICI)
        self.assertEqual(dk(k, "net_odak", "distraction", "afk"), (30, 20, 0))


class TahminAdayiTesti(_Depolu):
    def test_turkce_harf_farki_olan_basliklarin_hepsi_isaretlenir(self):
        depo = self.depo_ac()
        for i, baslik in enumerate(("Çalışma Notları", "çalışma notları")):
            self.ekle(depo, an(14, 9, i * 20), an(14, 9, i * 20 + 10), BELIRSIZ, "baslik", baslik, "brave.exe")

        class Tahminci:
            bilgi = {}

            def tahmin_et(self, baslik, alan):
                return {"hukum": "ders", "olasilik": 0.99}

            def __getattr__(self, ad):
                return lambda *a, **k: None

        ayarlar = {**AYARLAR, "hedef": {"gunluk_dk": 60}}
        takipci = Takipci(ayarlar, depo, [], KararMotoru(5, 15))
        uygulama = uygulama_olustur(takipci, depo, ayarlar, TarayiciDedektoru(), tahminci=Tahminci())
        with TestClient(uygulama, base_url="http://127.0.0.1") as istemci:
            onizleme = istemci.get("/api/karar-bekleyenler/tahmin-onizleme").json()
            sonuc = istemci.post("/api/karar-bekleyenler/tahmin-uygula", headers=BASLIKLI,
                                 json={"esik_yuzde": 90, "imza": onizleme["imza"]}).json()
        self.assertEqual(onizleme["oturum_sayisi"], 2)
        self.assertEqual(sonuc["duzeltilen"], 2)
        self.assertEqual(depo.karar_bekleyenler(en_fazla=None), [])


class GeriAlKuralTesti(_Depolu):
    def test_sonradan_degisen_kural_geri_almayla_silinmez(self):
        depo = self.depo_ac()
        self.ekle(depo, an(14, 9), an(14, 9, 10), BELIRSIZ, "baslik", "Video X", "brave.exe")
        istemci = self.istemci(depo)
        jeton = istemci.post("/api/karar-bekleyenler", headers=BASLIKLI, json={
            "tur": "baslik", "deger": "Video X", "hukum": "ders", "ogren": True}).json()["geri_al"]
        depo.kural_ekle("baslik", "Video X", "ders_degil")
        istemci.post("/api/karar-bekleyenler/geri-al", headers=BASLIKLI, json={"jeton": jeton})
        self.assertEqual([k["hukum"] for k in depo.ogrenilen_kurallar()], ["ders_degil"])


class MolaVeUzunOdakTesti(_Depolu):
    def test_kisa_mola_ayarinda_sonraki_blok_da_uyarilir(self):
        yonetici = BildirimYoneticisi()
        ayar = {"mola_hatirlatma_dk": 5, "gunluk_hedef": False, "aksam_hatirlatma": False}

        def uyari(bas, sure):
            return [b for b, _ in yonetici.kontrol_et(
                datetime.fromtimestamp(bas + sure), 0, 0, 0, {"bildirim": ayar}, None,
                suren_blok={"baslangic": bas, "sure_sn": sure}) if "Mola" in b]

        uyari(an(14, 9), 0)   # İlk kontrol yalnızca başlangıç durumunu okur
        self.assertEqual(len(uyari(an(14, 10), 300)), 1)
        self.assertEqual(len(uyari(an(14, 10, 9), 300)), 1)
        self.assertEqual(uyari(an(14, 10, 9), 900), [])

    def test_yeni_acilan_bos_satir_suren_blogu_bitmis_saydirmaz(self):
        depo = self.depo_ac()
        self.ekle(depo, an(14, 9), an(14, 10))
        acik = self.ekle(depo, an(14, 10), an(14, 10))
        self.assertIsNone(depo.son_tamamlanan_ders_blogu(date(2026, 12, 14), acik_oturum_id=acik, calisiyor=True))


if __name__ == "__main__":
    unittest.main()
