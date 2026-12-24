"""Odak Oturumu testleri: karne hesabı (saf), durum makinesi, kurtarma ve bildirimler."""

import json
import random
import unittest
from datetime import datetime

from heatmap.odak_oturumu import KALEMLER, karne_hesapla
from heatmap.ozet import Adlandirici
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL

T0 = datetime(2026, 11, 18, 10, 0).timestamp()
GIZLI = "GIZLI BASLIK 4711"
ADLANDIRICI = Adlandirici({"adlar": {"Code.exe": "VS Code", "Discord.exe": "Discord"},
                           "siteler": {"YouTube": ["YouTube", "youtube.com"], "Reddit": ["reddit.com"]}})
_sira = iter(range(1, 10**9))


def satir(bas_dk: float, bit_dk: float, hukum: str = DERS, kaynak: str = "pencere", uygulama: str = "Code.exe",
          alan: str | None = None, duzeltme: str | None = None) -> dict:
    """`oturumlar` tablosundaki bir satırın benzeri; zamanlar T0'dan itibaren dakika."""
    return {"id": next(_sira), "baslangic": T0 + bas_dk * 60, "bitis": T0 + bit_dk * 60, "hukum": hukum,
            "duzeltme": duzeltme, "kaynak": kaynak, "uygulama": uygulama, "baslik": GIZLI, "alan_adi": alan}


def site(bas_dk, bit_dk, alan="youtube.com", hukum=DERS_DEGIL, **ek) -> dict:
    return satir(bas_dk, bit_dk, hukum, "baslik", "brave.exe", alan, **ek)


def bosta(bas_dk, bit_dk, **ek) -> dict:
    return satir(bas_dk, bit_dk, DERS_DEGIL, "bosta", "", **ek)


def karne(satirlar, sure_dk, molalar=(), hedef_dk=None, **ek) -> dict:
    oturum = {"baslangic": T0, "bitis": T0 + sure_dk * 60, "hedef_sn": hedef_dk * 60 if hedef_dk else None}
    mola = [{"baslangic": T0 + a * 60, "bitis": T0 + b * 60, "neden": "kullanici"} for a, b in molalar]
    return karne_hesapla(oturum, mola, list(satirlar), T0 + sure_dk * 60, ADLANDIRICI, **ek)


def dk(k: dict, *adlar) -> tuple:
    return tuple(round(k[f"{ad}_sn"] / 60, 2) for ad in adlar)


class KarneTesti(unittest.TestCase):
    def test_kalemler_ayrisir_ve_toplam_gecen_sureye_esittir(self):
        k = karne([satir(0, 30), site(30, 40), satir(40, 60), satir(60, 65, BELIRSIZ, uygulama="Yeni.exe"),
                   bosta(65, 80), satir(80, 90), satir(90, 100, uygulama="Code.exe")],
                  110, molalar=[(90, 100)], hedef_dk=120)
        self.assertEqual(dk(k, "net_odak", "distraction", "kararsiz", "afk", "mola", "kayit_yok", "hazirlik"),
                         (60, 10, 5, 15, 10, 10, 0))
        self.assertEqual(k["gecen_sn"], 110 * 60)
        self.assertEqual(k["hedef_orani"], 0.5)     # Hedefi yalnızca net odak doldurur
        self.assertEqual((k["sapma_sayisi"], k["en_uzun_sapma_sn"]), (1, 600))

    def test_rastgele_oturumlarda_toplam_hep_tutar(self):
        r = random.Random(7)
        for _ in range(400):
            t, satirlar = -5.0, []
            while t < 70:
                u = r.random() * r.choice([0.3, 3, 15])
                tur = r.choice([satir, site, bosta])
                satirlar.append(tur(t, t + u, duzeltme=r.choice([None, None, DERS, DERS_DEGIL])))
                if r.random() < .2:
                    satirlar.append(satir(t, t + u * 2, kaynak=r.choice(["tablet", "manuel"])))
                t += u + r.choice([0, 0, 0, 2 * r.random()])
            k = karne(satirlar, 60.37, molalar=[(10, 10 + r.random() * 9), (30, 31)])
            self.assertEqual(sum(k[f"{ad}_sn"] for ad in KALEMLER), round(60.37 * 60))
            self.assertTrue(all(k[f"{ad}_sn"] >= 0 for ad in KALEMLER))

    def test_mola_ve_afk_distraction_sayilmaz(self):
        # Molada YouTube izlemek serbest; AFK ayrı kalem
        k = karne([satir(0, 20), site(20, 30), bosta(30, 60)], 60, molalar=[(20, 30)])
        self.assertEqual(dk(k, "distraction", "mola", "afk"), (0, 10, 30))

    def test_fark_edilmemis_afk_sapmadan_dusulur_net_odaktan_dusulmez(self):
        # YouTube'un son 120 sn'sinde kimse yoktu (boşta eşiği)
        k = karne([satir(0, 20), site(20, 30), bosta(30, 40)], 40, bosta_esik_sn=120)
        self.assertEqual(dk(k, "net_odak", "distraction", "afk"), (20, 8, 12))
        # Pay birden çok sapma satırına yayılabilir: 1 dk Reddit + öncesindeki 1 dk YouTube
        k = karne([satir(0, 20), site(20, 29), site(29, 30, "reddit.com"), bosta(30, 40)], 40)
        self.assertEqual(dk(k, "distraction", "afk"), (8, 12))
        k = karne([satir(0, 30), bosta(30, 40)], 40)
        self.assertEqual(dk(k, "net_odak", "afk"), (30, 10))

    def test_kilit_ekrani_ve_kamera_afk_sayilir(self):
        k = karne([satir(0, 10), satir(10, 20, BELIRSIZ, uygulama="LockApp.exe"),
                   satir(20, 30, DERS_DEGIL, "kamera")], 30)
        self.assertEqual(dk(k, "net_odak", "afk", "distraction", "kararsiz"), (10, 20, 0, 0))

    def test_belirsiz_notrdur_ve_duzeltme_karneye_yansir(self):
        satirlar = [satir(0, 20), site(20, 30, "bilinmeyen.org", BELIRSIZ)]
        self.assertEqual(dk(karne(satirlar, 30), "net_odak", "distraction", "kararsiz"), (20, 0, 10))
        satirlar[1]["duzeltme"] = DERS
        self.assertEqual(dk(karne(satirlar, 30), "net_odak", "distraction", "kararsiz"), (30, 0, 0))
        satirlar[1]["duzeltme"] = DERS_DEGIL
        self.assertEqual(dk(karne(satirlar, 30), "net_odak", "distraction", "kararsiz"), (20, 10, 0))
        # "Kitap okuyordum": AFK satırı çalışma diye düzeltilirse net odağa geçer
        self.assertEqual(dk(karne([satir(0, 10), bosta(10, 30, duzeltme=DERS)], 30), "net_odak", "afk"), (30, 0))

    def test_baslangic_ve_mola_donusu_payi_60_sn(self):
        # YouTube açıkken başlatıldı ve 3 dk daha izlendi: ilk 60 sn hazırlık, sonrası sapma
        k = karne([site(-10, 3), satir(3, 20)], 20)
        self.assertEqual(dk(k, "hazirlik", "distraction", "net_odak"), (1, 2, 17))
        self.assertEqual(dk(karne([site(-10, 1), satir(1, 20)], 20), "hazirlik", "distraction"), (1, 0))
        k = karne([satir(0, 10), site(10, 17), satir(17, 30)], 30, molalar=[(10, 15)])
        self.assertEqual(dk(k, "mola", "hazirlik", "distraction"), (5, 1, 1))

    def test_tablet_cakismasi_cift_saymaz_ve_sapmayi_bastirir(self):
        k = karne([satir(0, 60), satir(30, 80, kaynak="tablet", uygulama="com.notes")], 80)
        self.assertEqual(dk(k, "net_odak", "kayit_yok"), (80, 0))
        # Bilgisayarda YouTube açık ama tablette not alınıyor: günlük sayaç gibi çalışma sayılır
        k = karne([satir(0, 10), site(10, 30), satir(10, 30, kaynak="tablet", uygulama="com.notes")], 30)
        self.assertEqual(dk(k, "net_odak", "distraction"), (30, 0))
        # "Çalışma değildi" diye düzeltilen tablet kaydı ne sapma ne AFK üretir
        k = karne([satir(0, 10), satir(10, 30, kaynak="tablet", duzeltme=DERS_DEGIL)], 30)
        self.assertEqual(dk(k, "distraction", "afk", "kayit_yok"), (0, 0, 20))

    def test_tetikleyiciler_ve_gizlilik(self):
        k = karne([satir(0, 10), site(10, 14), site(14, 20, "reddit.com"), satir(20, 30), site(30, 35),
                   satir(35, 38, DERS_DEGIL, uygulama="Discord.exe"), satir(38, 60)], 60)
        self.assertEqual([(t["ad"], t["sure_sn"]) for t in k["tetikleyiciler"]],
                         [("YouTube", 540), ("Reddit", 360), ("Discord", 180)])
        self.assertEqual((k["sapma_sayisi"], k["en_uzun_sapma_sn"]), (2, 600))
        self.assertNotIn(GIZLI, json.dumps(k))

    def test_suren_oturum_acik_satiri_simdiye_uzatir(self):
        acik = site(20, 21)      # Veritabanındaki bitiş geride
        oturum = {"baslangic": T0, "bitis": None, "hedef_sn": None}
        k = karne_hesapla(oturum, [], [satir(0, 20), acik], T0 + 23 * 60, ADLANDIRICI, acik_satir_id=acik["id"])
        self.assertEqual(dk(k, "distraction", "kayit_yok"), (3, 0))
        self.assertEqual((k["suren_sapma"]["sure_sn"], k["suren_sapma"]["ad"]), (180, "YouTube"))
        self.assertIsNone(karne([satir(0, 20), site(20, 25), satir(25, 26)], 26)["suren_sapma"])

    def test_son_etkinlik_ve_moladan_beri_net(self):
        k = karne([satir(0, 20), satir(25, 40), bosta(40, 90)], 90, molalar=[(20, 25)])
        self.assertEqual((k["son_etkinlik"] - T0) / 60, 40)
        self.assertEqual(k["son_moladan_beri_net_sn"], 15 * 60)

    def test_puan_senaryolari(self):
        """Tasarımda onaylanan dört senaryo + sınırlar."""
        self.assertEqual(karne([satir(0, 25)], 25)["puan"], 100)
        self.assertEqual(karne([satir(0, 24 + 50 / 60)], 25)["puan"], 100)
        self.assertEqual(karne([satir(0, 30), site(30, 120)], 120)["puan"], 22)
        self.assertEqual(karne([satir(0, 60)], 60)["puan"], 100)
        self.assertIsNone(karne([satir(0, 4.9)], 4.9)["puan"])
        self.assertIsNotNone(karne([satir(0, 5)], 5)["puan"])
        self.assertIsNone(karne([], 0)["puan"])

    def test_distraction_yoksa_puan_gunluk_formulle_ayni(self):
        from heatmap.odak import gunluk_odak_hesapla
        satirlar = [satir(0, 30), satir(30, 40, uygulama="Word.exe"), bosta(40, 50), satir(50, 95)]
        gunluk = gunluk_odak_hesapla(satirlar, datetime.fromtimestamp(T0).date(), adlandirici=ADLANDIRICI)
        self.assertEqual(karne(satirlar, 95)["puan"], gunluk["puan"])


if __name__ == "__main__":
    unittest.main()
