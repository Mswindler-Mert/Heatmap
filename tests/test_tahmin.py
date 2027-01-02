"""Öğrenen sınıflandırıcı testleri: özellikler, kalibrasyon, gruplu CV, aktif öğrenme ve API."""

import os
import random
import tempfile
import time
import unittest
from datetime import datetime

from fastapi.testclient import TestClient

from heatmap.dedektorler.baslik import BaslikDedektoru
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL
from heatmap.tahmin import (
    EN_AZ_ORNEK,
    SICAKLIK_IZGARASI,
    NaiveBayes,
    Tahminci,
    capraz_dogrulama,
    grup_anahtari,
    gruplari_katmanlara_bol,
    kelimelere_bol,
    ozellikleri_cikar,
)
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur

BASLIK = {"X-Heatmap": "1"}
# Kuralların tanımadığı ama kanal / konu kelimeleri ortak olan başlıklar
CALISMA = ["Neso Academy Pipelining Explained", "Neso Academy Cache Memory", "Neso Academy TCP Handshake",
           "Abdul Bari Dijkstra Algorithm", "Abdul Bari Dynamic Programming", "MIT OpenCourseWare Recursion",
           "MIT OpenCourseWare Graph Search", "Neso Academy Virtual Memory"]
EGLENCE = ["Elden Ring Boss Fight", "Elden Ring Funny Moments", "Minecraft Hardcore Day 100",
           "Minecraft Speedrun World Record", "Valorant Clutch Montage", "Valorant Ranked Highlights",
           "Elden Ring DLC Trailer Reaction"]
AYAR = {
    "baslik": {"ders_kelimeleri": [], "ders_degil_kelimeleri": [], "video_isaretleri": [],
               "ders_alanlari": [], "ders_degil_alanlari": [], "yok_sayilan_basliklar": []},
    "tahmin": {"etkin": True, "otomatik_karar": True, "esik_yuzde": 80},
}


def ornekler(basliklar, sinif, alan_adi=""):
    return [(ozellikleri_cikar(b, alan_adi), sinif, 1) for b in basliklar]


class ModelTesti(unittest.TestCase):
    def test_kelimelere_bolme(self):
        self.assertEqual(kelimelere_bol("(3) İşletim Sistemleri — Ders 5 | YouTube", "www.YouTube.com"),
                         ["işletim", "sistemleri", "ders", "@www.youtube.com"])  # tek harf/rakam (bildirim sayısı) atılır

    def test_ozellikleri_cikar_onekler_ayri(self):
        oz = ozellikleri_cikar("Veri Yapıları", "YouTube.com")
        self.assertIn("veri", oz)
        self.assertIn("yapıları", oz)
        self.assertIn("i:veri yapıları", oz)
        self.assertIn("c:<ve", oz)
        self.assertIn("c:<ver", oz)
        self.assertIn("@youtube.com", oz)

    def test_benzer_basliklari_tanir(self):
        model = NaiveBayes(ornekler(CALISMA, DERS) + ornekler(EGLENCE, DERS_DEGIL))
        self.assertEqual(model.tahmin(ozellikleri_cikar("Neso Academy Deadlock"))[0], DERS)
        self.assertEqual(model.tahmin(ozellikleri_cikar("Elden Ring Lore Explained"))[0], DERS_DEGIL)
        sinif, olasilik, kelimeler = model.tahmin(ozellikleri_cikar("Abdul Bari Heap Sort"))
        self.assertEqual(sinif, DERS)
        self.assertGreater(olasilik, 0.8)
        self.assertIn("bari", kelimeler)
        # Kararı açıklayan listede n-gram önekleri ('i:', 'c:') bulunmaz
        self.assertFalse(any(k.startswith(("i:", "c:")) for k in kelimeler))

    def test_karakter_ngram_turkce_ek(self):
        """'algoritmalar' ile eğitilen model karakter n-gramları sayesinde 'algoritmaları'nı DERS tanır."""
        ders_basliklari = [
            "Veri Yapıları ve Algoritmalar",
            "Graf Teorisi Algoritmalar",
            "Temel Sıralama Algoritmalar",
            "Dinamik Programlama Algoritmalar",
        ]
        eglence_basliklari = [
            "Komik Kedi Videoları",
            "Oyun İnceleme Bölümü",
            "Müzik Listesi Akşam",
            "Film Fragmanı Tepki",
        ]
        model = NaiveBayes(ornekler(ders_basliklari, DERS) + ornekler(eglence_basliklari, DERS_DEGIL))
        sinif, olasilik, kelimeler = model.tahmin(ozellikleri_cikar("algoritmaları"))
        self.assertEqual(sinif, DERS)
        self.assertGreater(olasilik, 0.8)
        self.assertFalse(any(k.startswith(("i:", "c:")) for k in kelimeler))
        # Kapsam kuralı da ekli kelimeyi tanıdık saymalı; yoksa tahmin_et hiç tahmin yapmazdı.
        self.assertTrue(model.yeterince_tanidik_mi(ozellikleri_cikar("algoritmaları")))

    def test_benzer_kelime_tanidikligi_sinirli(self):
        """Parçaların çoğu tanıdık değilse ya da kelime kısaysa benzerlik yoluyla tanıdık sayılmaz."""
        model = NaiveBayes(ornekler(["Algoritmalar dersi", "Algoritmalar tekrar"], DERS)
                           + ornekler(["Kedi videosu", "Oyun videosu"], DERS_DEGIL))
        self.assertTrue(model.kelime_tanidik_mi("algoritmaları"))   # 12 parçanın 10'u ortak
        self.assertFalse(model.kelime_tanidik_mi("algebra"))         # Yalnızca 'alg' başı ortak
        self.assertFalse(model.kelime_tanidik_mi("kedy"))            # Kısa kelime: benzerlik yolu kapalı

    def test_capraz_dogrulama(self):
        veri = ornekler(CALISMA, DERS) + ornekler(EGLENCE, DERS_DEGIL)
        sonuc = capraz_dogrulama(veri)
        self.assertIsNotNone(sonuc)
        self.assertEqual(sonuc["dogruluk"], 1.0)         # Tahmin yaptığı her başlıkta doğru
        self.assertGreaterEqual(sonuc["kapsam"], 0.5)    # Tanıdık kelime oranı < 0.3 olanlar atlanır
        self.assertIn(sonuc["sicaklik"], SICAKLIK_IZGARASI)
        self.assertIsNone(capraz_dogrulama(veri[:3]))    # örnek azsa ölçülmez

    def test_rastgele_etiketle_dogruluk_dusuk(self):
        """Model gerçekten öğreniyor mu? Etiketler rastgele karışınca doğruluk belirgin düşmeli."""
        basliklar = CALISMA + EGLENCE
        rastgele = random.Random(1)
        karisik = [(ozellikleri_cikar(b), rastgele.choice((DERS, DERS_DEGIL)), 1) for b in basliklar]
        gercek = capraz_dogrulama(ornekler(CALISMA, DERS) + ornekler(EGLENCE, DERS_DEGIL))["dogruluk"]
        rastgele_dogruluk = capraz_dogrulama(karisik)["dogruluk"]
        self.assertLess(rastgele_dogruluk, gercek)

    def test_gruplu_cv_rakam_farkli_basliklar_ayni_katmanda(self):
        """'Ders 1'..'Ders 10' gibi yalnızca rakamla ayrılan başlıklar aynı katmana düşmeli."""
        self.assertEqual(grup_anahtari("Ders 1", "youtube.com"), grup_anahtari("Ders 10", "youtube.com"))
        self.assertNotEqual(grup_anahtari("Ders 1", "youtube.com"), grup_anahtari("Ders 1", "coursera.org"))

        dizi = [(ozellikleri_cikar(f"Ders {i}", "youtube.com"), DERS, 1) for i in range(1, 11)]
        diger = ornekler(CALISMA, DERS) + ornekler(EGLENCE, DERS_DEGIL)
        katmanlar = gruplari_katmanlara_bol(dizi + diger, katman=5, tohum=7)
        ders_katmanlari = [
            idx for idx, katman in enumerate(katmanlar)
            if any("ders" in oz for oz, _, _ in katman)
        ]
        self.assertEqual(len(ders_katmanlari), 1)
        self.assertEqual(sum(1 for oz, _, _ in katmanlar[ders_katmanlari[0]] if "ders" in oz), 10)

    def test_kalibrasyon_asiri_ozguvenli_veride_sicaklik_artar(self):
        """Gürültülü/aşırı özgüvenli sentetik veride T > 1 seçilir ve olasılık 0.5'e yaklaşır."""
        veri = []
        # Her başlık benzersiz harf eki taşır (farklı grup anahtarı), ortak kelimeler %80 tutarlıdır.
        for i in range(20):
            ek = f"{chr(97 + (i // 5))}{chr(97 + (i % 5))}"
            sinif_a = DERS_DEGIL if i % 5 == 0 else DERS
            sinif_b = DERS if i % 5 == 0 else DERS_DEGIL
            veri.append((ozellikleri_cikar(f"kanalalpha matematik fizik kimya biyoloji konu{ek}"), sinif_a, 1))
            veri.append((ozellikleri_cikar(f"kanalbeta oyun macera komedi eglence bolum{ek}"), sinif_b, 1))

        olcum = capraz_dogrulama(veri)
        self.assertIsNotNone(olcum)
        sicaklik = olcum["sicaklik"]
        self.assertIn(sicaklik, SICAKLIK_IZGARASI)
        self.assertGreater(sicaklik, 1.0)

        sorgu = ozellikleri_cikar("kanalalpha matematik fizik kimya biyoloji yeni")
        ham_p = NaiveBayes(veri, sicaklik=1.0).tahmin(sorgu)[1]
        kalibre_p = NaiveBayes(veri, sicaklik=sicaklik).tahmin(sorgu)[1]
        self.assertLess(abs(kalibre_p - 0.5), abs(ham_p - 0.5))


class TahminciTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.depo = Depo(os.path.join(gecici.name, "t.db"))
        self.t = datetime(2026, 11, 20, 9).timestamp()

    def oturum(self, baslik, hukum, duzeltme=None, alan="", sure=600, kaynak="baslik", uygulama="brave.exe"):
        oid = self.depo.oturum_baslat(Durum(hukum, uygulama, kaynak, "", uygulama, baslik, alan), self.t)
        self.depo.oturum_bitisini_guncelle(oid, self.t + sure)
        self.t += sure + 100
        if duzeltme:
            self.depo.oturum_duzelt(oid, duzeltme)
        return oid

    def doldur(self):
        for b in CALISMA:
            self.oturum(b, BELIRSIZ, duzeltme=DERS)
        for b in EGLENCE:
            self.oturum(b, DERS_DEGIL)

    def test_az_ornekle_hazir_degil(self):
        for b in CALISMA[:3]:
            self.oturum(b, DERS)
        t = Tahminci(self.depo)
        bilgi = t.yeniden_egit()
        self.assertFalse(bilgi["hazir"])
        self.assertLess(bilgi["ornek_sayisi"], EN_AZ_ORNEK)
        self.assertEqual(bilgi["sicaklik"], 1.0)
        self.assertIsNone(t.tahmin_et("Neso Academy Deadlock"))

    def test_egitim_ve_tahmin(self):
        self.doldur()
        self.oturum("Neso Academy Pipelining Explained", DERS)   # aynı başlık tekrar: tek örnek sayılır
        t = Tahminci(self.depo)
        bilgi = t.yeniden_egit()
        self.assertTrue(bilgi["hazir"])
        self.assertEqual(bilgi["ornek_sayisi"], len(CALISMA) + len(EGLENCE))
        self.assertEqual(t.tahmin_et("Neso Academy Deadlock")["hukum"], DERS)
        self.assertIsNone(t.tahmin_et("Tamamen yabancı kelimeler"))  # hiç tanıdık kelime yok

    def test_bilgi_yeni_ve_eski_alanlar(self):
        self.doldur()
        t = Tahminci(self.depo, saat=lambda: 1234.0)
        bilgi = t.yeniden_egit()
        for alan in ("ornek_sayisi", "sinif_sayilari", "dogruluk", "kapsam", "egitim_zamani",
                     "hazir", "en_az_ornek", "sicaklik", "yuksek_guven_dogrulugu", "yuksek_guven_sayisi"):
            self.assertIn(alan, bilgi)
        self.assertEqual(bilgi["egitim_zamani"], 1234.0)
        self.assertIn(bilgi["sicaklik"], SICAKLIK_IZGARASI)
        self.assertIsNotNone(bilgi["kapsam"])
        self.assertGreater(bilgi["yuksek_guven_sayisi"], 0)
        self.assertEqual(bilgi["yuksek_guven_dogrulugu"], 1.0)

    def test_yalnizca_site_tanidikken_tahmin_yok(self):
        for b in CALISMA:
            self.oturum(b, DERS, alan="youtube.com")
        for b in EGLENCE:
            self.oturum(b, DERS_DEGIL, alan="twitch.tv")
        t = Tahminci(self.depo)
        t.yeniden_egit()
        # Yalnızca "@youtube.com" tanıdık, başlık kelimeleri bilinmiyor -> None
        self.assertIsNone(t.tahmin_et("Bambaşka yabancı kelimeler", alan_adi="youtube.com"))
        self.assertIsNone(t.tahmin_et("", alan_adi="youtube.com"))
        # Tanıdık kelime oranı %30'un altında (1/5 = 0.2) -> None
        self.assertIsNone(t.tahmin_et("Neso bambaşka yabancı alakasız kelimeler", alan_adi="youtube.com"))
        # Başlık kelimeleri yeterince tanıdıksa tahmin yapar
        self.assertEqual(t.tahmin_et("Neso Academy Deadlock", alan_adi="youtube.com")["hukum"], DERS)

    def test_otomatik_karar_yalnizca_izinle(self):
        self.doldur()
        t = Tahminci(self.depo)
        t.yeniden_egit()
        acik = BaslikDedektoru(AYAR, tahminci=t)
        hukum, aciklama = acik.siniflandir("Neso Academy Deadlock")
        self.assertEqual(hukum, DERS)
        self.assertIn("Tahmin", aciklama)
        kapali = BaslikDedektoru({**AYAR, "tahmin": {"otomatik_karar": False}}, tahminci=t)
        self.assertEqual(kapali.siniflandir("Neso Academy Deadlock")[0], BELIRSIZ)  # varsayılan davranış
        cok_yuksek_esik = BaslikDedektoru({**AYAR, "tahmin": {"otomatik_karar": True, "esik_yuzde": 99.99}},
                                          tahminci=t)
        self.assertEqual(cok_yuksek_esik.siniflandir("Neso Elden")[0], BELIRSIZ)  # emin değil

    def test_kural_her_zaman_tahminden_once(self):
        self.doldur()
        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {**AYAR, "baslik": {**AYAR["baslik"], "ders_degil_kelimeleri": ["Academy"]}}
        self.assertEqual(BaslikDedektoru(ayar, tahminci=t).siniflandir("Neso Academy Deadlock")[0], DERS_DEGIL)

    def test_api_oneri_toplu_karar_ve_yeniden_egitim(self):
        self.doldur()
        bekleyen = [self.oturum("Neso Academy Deadlock", BELIRSIZ), self.oturum("Neso Academy Deadlock", BELIRSIZ)]
        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {"genel": {"tarama_araligi_sn": 1}, "tahmin": {"etkin": True}}
        app = uygulama_olustur(Takipci(ayar, self.depo, [], KararMotoru(5, 15)), self.depo, ayar, tahminci=t)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            oturumlar = istemci.get("/api/oturumlar?tarih=2026-11-20").json()
            oneri = next(o for o in oturumlar if o["id"] == bekleyen[0])["oneri"]
            self.assertEqual(oneri["hukum"], DERS)

            liste = istemci.get("/api/karar-bekleyenler").json()
            self.assertEqual([(k["deger"], k["oturum_sayisi"]) for k in liste], [("Neso Academy Deadlock", 2)])
            self.assertEqual(liste[0]["oneri"]["hukum"], DERS)
            self.assertIn("belirsizlik", liste[0])

            once = istemci.get("/api/tahmin").json()["ornek_sayisi"]
            y = istemci.post("/api/karar-bekleyenler", headers=BASLIK, json={
                "tur": "baslik", "deger": "Neso Academy Deadlock", "hukum": "ders", "ogren": True})
            self.assertEqual(y.json()["duzeltilen"], 2)
            self.assertEqual(istemci.get("/api/karar-bekleyenler").json(), [])
            self.assertEqual(istemci.get("/api/tahmin").json()["ornek_sayisi"], once + 1)  # yeniden eğitildi
            kurallar = istemci.get("/api/kurallar").json()
            self.assertIn(("baslik", "Neso Academy Deadlock"), [(k["tur"], k["desen"]) for k in kurallar])

    def test_api_karar_bekleyenler_belirsizlik_ve_oncelik_siralamasi(self):
        self.doldur()
        # Emin ama uzun (800 sn, belirsizlik ~0 -> öncelik ~400)
        self.oturum("Neso Academy Deadlock", BELIRSIZ, sure=800)
        # Hiç tanınmayan başlık (700 sn, belirsizlik 1.0 -> öncelik 1050)
        self.oturum("Tamamen Yabancı Başlık", BELIRSIZ, sure=700)
        # İki sınıftan da kelime içeren kararsız başlık (600 sn, tahmini var ve kararsız)
        self.oturum("Neso Elden", BELIRSIZ, sure=600)
        # Uygulama satırında belirsizlik 1.0 kabul edilir (200 sn -> öncelik 300)
        self.oturum("", BELIRSIZ, sure=200, kaynak="pencere", uygulama="YeniUygulama.exe")

        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {"genel": {"tarama_araligi_sn": 1}, "tahmin": {"etkin": True}}
        app = uygulama_olustur(Takipci(ayar, self.depo, [], KararMotoru(5, 15)), self.depo, ayar, tahminci=t)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            liste = istemci.get("/api/karar-bekleyenler").json()
            self.assertEqual(len(liste), 4)
            for satir in liste:
                self.assertIn("belirsizlik", satir)
                self.assertGreaterEqual(satir["belirsizlik"], 0.0)
                self.assertLessEqual(satir["belirsizlik"], 1.0)

            satirlar = {s["deger"]: s for s in liste}
            self.assertEqual(satirlar["Tamamen Yabancı Başlık"]["belirsizlik"], 1.0)
            self.assertIsNone(satirlar["Tamamen Yabancı Başlık"]["tahmin"])
            self.assertEqual(satirlar["YeniUygulama.exe"]["belirsizlik"], 1.0)
            self.assertIsNotNone(satirlar["Neso Elden"]["tahmin"])
            self.assertLess(satirlar["Neso Academy Deadlock"]["belirsizlik"], 0.2)

            # Varsayılan sıralama: sure_sn * (0.5 + belirsizlik) büyükten küçüğe
            oncelikler = [s["sure_sn"] * (0.5 + s["belirsizlik"]) for s in liste]
            self.assertEqual(oncelikler, sorted(oncelikler, reverse=True))
            # Daha kısa olmasına rağmen bilinmeyen başlık, çok emin olunan başlıktan üstte
            self.assertEqual(liste[0]["deger"], "Tamamen Yabancı Başlık")

            # "sure" sıralaması toplam süreye göre büyükten küçüğe döner
            sure_liste = istemci.get("/api/karar-bekleyenler?sirala=sure").json()
            self.assertEqual(
                [s["deger"] for s in sure_liste],
                ["Neso Academy Deadlock", "Tamamen Yabancı Başlık", "Neso Elden", "YeniUygulama.exe"],
            )

    def test_oneriler_kapatilabilir(self):
        self.doldur()
        self.oturum("Neso Academy Deadlock", BELIRSIZ)
        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {"genel": {"tarama_araligi_sn": 1}, "tahmin": {"etkin": False}}
        app = uygulama_olustur(Takipci(ayar, self.depo, [], KararMotoru(5, 15)), self.depo, ayar, tahminci=t)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            satir = istemci.get("/api/karar-bekleyenler").json()[0]
            self.assertIsNone(satir["oneri"])
            self.assertIsNone(satir["tahmin"])
            self.assertEqual(satir["belirsizlik"], 1.0)

    def test_tahmin_toplu_onizleme_ve_tek_seferlik_uygulama(self):
        self.doldur()
        # Yüksek güvenli çalışma ve çalışma dışı başlıklar + düşük/belirsiz bir başlık
        self.oturum("Neso Academy Deadlock", BELIRSIZ)
        self.oturum("Neso Academy Deadlock", BELIRSIZ)
        self.oturum("Valorant Clutch Highlights", BELIRSIZ)
        self.oturum("Tamamen Yabanci Baslik", BELIRSIZ)

        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {"genel": {"tarama_araligi_sn": 1}, "tahmin": {"etkin": True}}
        app = uygulama_olustur(Takipci(ayar, self.depo, [], KararMotoru(5, 15)), self.depo, ayar, tahminci=t)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            kurallar_once = istemci.get("/api/kurallar").json()

            onizleme = istemci.get("/api/karar-bekleyenler/tahmin-onizleme?esik_yuzde=70").json()
            self.assertEqual(onizleme["baslik_sayisi"], 2)
            self.assertEqual(onizleme["oturum_sayisi"], 3)
            self.assertEqual(onizleme["ders_baslik_sayisi"], 1)
            self.assertEqual(onizleme["ders_degil_baslik_sayisi"], 1)

            # Başlıksız istek reddedilir
            self.assertEqual(
                istemci.post("/api/karar-bekleyenler/tahmin-uygula",
                             json={"esik_yuzde": 70, "imza": onizleme["imza"]}).status_code,
                403,
            )

            uygula = istemci.post("/api/karar-bekleyenler/tahmin-uygula", headers=BASLIK,
                                  json={"esik_yuzde": 70, "imza": onizleme["imza"]})
            self.assertEqual(uygula.status_code, 200)
            self.assertEqual(uygula.json()["baslik_sayisi"], 2)
            self.assertEqual(uygula.json()["duzeltilen"], 3)

            # Kalıcı kural eklenmemeli (tek seferlik)
            self.assertEqual(istemci.get("/api/kurallar").json(), kurallar_once)
            # Yalnızca tahmini olmayan başlık beklemeli
            kalan = istemci.get("/api/karar-bekleyenler").json()
            self.assertEqual([k["deger"] for k in kalan], ["Tamamen Yabanci Baslik"])
            self.assertEqual(istemci.get("/api/karar-bekleyenler/sayi").json()["toplam"], 1)

            # "Geri al": hepsi yeniden karar bekler; aynı jeton ikinci kez çalışmaz, başlıksız istek reddedilir
            jeton = {"jeton": uygula.json()["geri_al"]}
            self.assertEqual(istemci.post("/api/karar-bekleyenler/geri-al", json=jeton).status_code, 403)
            geri = istemci.post("/api/karar-bekleyenler/geri-al", headers=BASLIK, json=jeton)
            self.assertEqual(geri.json()["geri_donen"], 3)
            self.assertEqual(istemci.get("/api/karar-bekleyenler/sayi").json()["toplam"], 3)
            self.assertEqual(istemci.post("/api/karar-bekleyenler/geri-al", headers=BASLIK, json=jeton).status_code, 404)

            # Tek kararın geri alınması, o kararla eklenen kalıcı kuralı da siler
            tek = istemci.post("/api/karar-bekleyenler", headers=BASLIK,
                               json={"tur": "baslik", "deger": "Tamamen Yabanci Baslik", "hukum": "ders"}).json()
            self.assertEqual(len(istemci.get("/api/kurallar").json()), len(kurallar_once) + 1)
            istemci.post("/api/karar-bekleyenler/geri-al", headers=BASLIK, json={"jeton": tek["geri_al"]})
            self.assertEqual(istemci.get("/api/kurallar").json(), kurallar_once)

    def test_tahmin_toplu_liste_degisince_409(self):
        self.doldur()
        self.oturum("Neso Academy Deadlock", BELIRSIZ)
        t = Tahminci(self.depo)
        t.yeniden_egit()
        ayar = {"genel": {"tarama_araligi_sn": 1}, "tahmin": {"etkin": True}}
        app = uygulama_olustur(Takipci(ayar, self.depo, [], KararMotoru(5, 15)), self.depo, ayar, tahminci=t)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            onizleme = istemci.get("/api/karar-bekleyenler/tahmin-onizleme?esik_yuzde=70").json()
            self.assertEqual(onizleme["baslik_sayisi"], 1)

            # Önizlemeden sonra yeni bir belirsiz oturum eklenir -> liste değişti
            self.oturum("Neso Academy Deadlock", BELIRSIZ)

            uygula = istemci.post("/api/karar-bekleyenler/tahmin-uygula", headers=BASLIK,
                                  json={"esik_yuzde": 70, "imza": onizleme["imza"]})
            self.assertEqual(uygula.status_code, 409)
            # Hiçbir oturum değiştirilmedi
            self.assertEqual(istemci.get("/api/karar-bekleyenler").json()[0]["oturum_sayisi"], 2)

    def test_performans_2000_baslik(self):
        """2000 sentetik başlıkla eğitim + gruplu CV + T araması 2 saniyeden kısa sürmeli."""
        ders_konular = ["algoritma", "veritabani", "isletim", "sistemleri", "aglar", "derleyici", "graf", "dinamik"]
        eglence_konular = ["oyun", "macera", "komedi", "fragman", "yayin", "muzik", "turnuva", "hikaye"]
        oturumlar = []
        for i in range(1000):
            k1 = ders_konular[i % len(ders_konular)]
            k2 = ders_konular[(i // len(ders_konular)) % len(ders_konular)]
            ek = f"{chr(97 + (i % 26))}{chr(97 + ((i // 26) % 26))}"
            oturumlar.append({
                "baslik": f"Ders {k1} {k2} bolum{i // 5} ornek{ek}",
                "alan_adi": "youtube.com",
                "duzeltme": DERS if i % 4 == 0 else None,
                "hukum": DERS,
            })
            e1 = eglence_konular[i % len(eglence_konular)]
            e2 = eglence_konular[(i // len(eglence_konular)) % len(eglence_konular)]
            oturumlar.append({
                "baslik": f"Video {e1} {e2} seri{i // 5} parca{ek}",
                "alan_adi": "youtube.com",
                "duzeltme": DERS_DEGIL if i % 4 == 0 else None,
                "hukum": DERS_DEGIL,
            })

        class SahteDepo:
            def etiketli_tarayici_oturumlari(self):
                return oturumlar

        t = Tahminci(SahteDepo(), saat=lambda: 1000.0)
        bas = time.perf_counter()
        bilgi = t.yeniden_egit()
        sure = time.perf_counter() - bas
        self.assertTrue(bilgi["hazir"])
        self.assertEqual(bilgi["ornek_sayisi"], 2000)
        self.assertLess(sure, 2.0, f"2000 başlık eğitimi çok yavaş: {sure:.2f} sn")


if __name__ == "__main__":
    unittest.main()
