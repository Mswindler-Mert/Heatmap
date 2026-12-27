"""Odak Oturumu testleri: karne hesabı (saf), durum makinesi, kurtarma ve bildirimler."""

from contextlib import contextmanager, redirect_stdout
from datetime import date, datetime
import io
import json
import os
import random
import tempfile
import unittest

from heatmap.checkpaper import bloklari_olustur, oturum_satiri
from heatmap.depo import Depo
from heatmap.motor import KararMotoru
from heatmap.odak_oturumu import AKTIF, BOSTA, KALEMLER, MOLA, OdakHatasi, OdakOturumuYoneticisi, karne_hesapla
from heatmap.ozet import Adlandirici
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL, FIKRIM_YOK, Dedektor, Sinyal
from heatmap.takipci import Takipci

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

    def test_kisa_ara_ritim_sayacini_sifirlamaz(self):
        for ara_dk, neden, beklenen in ((2, "kullanici", 25), (4.9, "kesinti", 25), (5, "kullanici", 15), (1, "ritim", 15)):
            with self.subTest(ara_dk=ara_dk, neden=neden):
                oturum = {"baslangic": T0, "bitis": None, "hedef_sn": None, "ritim_odak_dk": 25, "ritim_mola_dk": 5}
                mola = [{"baslangic": T0 + 600, "bitis": T0 + 600 + ara_dk * 60, "neden": neden}]
                k = karne_hesapla(oturum, mola, [satir(0, 10), satir(10 + ara_dk, 25 + ara_dk)],
                                  T0 + (25 + ara_dk) * 60, ADLANDIRICI)
                self.assertEqual(round(k["son_moladan_beri_net_sn"]), beklenen * 60)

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

    def test_cakisan_molalar_cift_sayilmaz_ve_toplam_tutar(self):
        for molalar in ([(10, 20), (19.9, 25)], [(19.9, 25), (10, 20), (12, 15)]):
            with self.subTest(molalar=molalar):
                k = karne([satir(0, 30)], 30, molalar=molalar)
                self.assertEqual(dk(k, "mola", "net_odak"), (15, 15))
                self.assertEqual(k["gecen_sn"], 30 * 60)


AYAR = {"genel": {"tarama_araligi_sn": 1}, "bosta": {"esik_sn": 120},
        "adlar": {"Code.exe": "VS Code"}, "siteler": {"YouTube": ["youtube.com"]}}


class SahtePencere(Dedektor):
    """Testin istediği pencereyi "görür": kod | youtube | bilinmeyen."""

    ad = "pencere"
    secim = "kod"

    def oku(self, onceki):
        surec, hukum = {"kod": ("Code.exe", DERS), "youtube": ("youtube.exe", DERS_DEGIL),
                        "bilinmeyen": ("Yeni.exe", BELIRSIZ)}[self.secim]
        return Sinyal("pencere", hukum, "", {"surec": surec, "baslik": GIZLI, "tarayici": False})


class SahteBosta(Dedektor):
    ad = "bosta"
    bosta_sn = 0

    def oku(self, onceki):
        hukum = DERS_DEGIL if self.bosta_sn >= 120 else FIKRIM_YOK
        return Sinyal("bosta", hukum, "", {"bosta_sn": self.bosta_sn, "video_esigi_asildi": True})


class HizliDepo(Depo):
    """Diske yazmayı beklemez; yalnızca testler hızlansın diye (davranış aynı)."""

    @contextmanager
    def _baglan(self):
        with super()._baglan() as vt:
            vt.execute("PRAGMA synchronous = OFF")
            yield vt


class Ortam:
    """Gerçek Takipci + KararMotoru + Depo; saat elle ilerletilir."""

    def __init__(self, klasor: str, ad="o.db", bas=T0, odakli=True, **depo_ek):
        self.t = bas
        self.yol = os.path.join(klasor, ad)
        self.depo_ek = depo_ek
        self.pencere, self.bosta = SahtePencere(), SahteBosta()
        self.odakli = odakli
        self.ayar = json.loads(json.dumps(AYAR))
        self.ac()

    def ac(self):
        """Programı (yeniden) açar."""
        self.depo = HizliDepo(self.yol, saat=lambda: self.t, **self.depo_ek)
        self.takipci = Takipci(self.ayar, self.depo, [self.pencere, self.bosta], KararMotoru(5, 15))
        self.odak = OdakOturumuYoneticisi(self.depo, self.takipci, lambda: self.ayar) if self.odakli else None
        self.bildirimler = []

    def ilerle(self, dk: float, secim: str | None = None, bosta: bool = False):
        """dk dakika ilerler: baştaki ve sondaki 60 sn saniyede bir, ortası 5 sn'de bir taranır.
        bosta=True: klavye/fareye hiç dokunulmaz."""
        if secim:
            self.pencere.secim = secim
        kalan = round(dk * 60)
        orta = max(0, kalan - 120) // 5
        for adim in [1] * min(60, kalan) + [5] * orta + [1] * (kalan - min(60, kalan) - orta * 5):
            self.t += adim
            self.bosta.bosta_sn = self.bosta.bosta_sn + adim if bosta else 0
            self.takipci.tik(self.t)
            if self.odak:
                self.odak.tik(self.t)
                self.bildirimler += self.odak.bildirimleri_al()

    def karne(self) -> dict:
        self.odak._onbellek = None
        return self.odak.durum(self.t)["karne"]


class DurumMakinesiTesti(unittest.TestCase):
    def setUp(self):
        k = tempfile.TemporaryDirectory()
        self.addCleanup(k.cleanup)
        self.klasor = k.name
        self.o = Ortam(self.klasor)
        self.o.ilerle(1)

    def yakin(self, deger_sn, dk, pay=3):
        self.assertAlmostEqual(deger_sn, dk * 60, delta=pay)

    def test_gecisler_ve_hatali_istekler(self):
        o = self.o.odak
        self.assertEqual(o.durum(self.o.t), {"durum": BOSTA})
        for islem in (o.mola_ver, o.devam_et, o.bitir):
            self.assertRaises(OdakHatasi, islem, self.o.t)
        for ek in ({"tur": "hedefli"}, {"tur": "hedefli", "hedef_dk": 0}, {"tur": "hedefli", "hedef_dk": 961},
                   {"tur": "x"}, {"ritim": (0, 5)}, {"ritim": (25, 0)}):
            self.assertRaises(OdakHatasi, o.baslat, simdi=self.o.t, **ek)
        self.assertEqual(o.baslat("hedefli", 120, proje="Algoritma", simdi=self.o.t)["durum"], AKTIF)
        self.assertRaises(OdakHatasi, o.baslat, simdi=self.o.t)
        self.assertRaises(OdakHatasi, o.devam_et, self.o.t)
        self.o.ilerle(10)
        self.assertEqual(o.mola_ver(self.o.t)["durum"], MOLA)
        self.assertRaises(OdakHatasi, o.mola_ver, self.o.t)
        self.o.ilerle(5, "youtube")
        self.assertEqual(o.devam_et(self.o.t)["durum"], AKTIF)
        self.o.ilerle(10, "kod")
        k = o.bitir(self.o.t)
        self.assertEqual((k["tur"], k["proje"], k["bitis_nedeni"]), ("hedefli", "Algoritma", "kullanici"))
        self.yakin(k["karne"]["net_odak_sn"], 20, 8)
        self.yakin(k["karne"]["mola_sn"], 5)
        self.assertEqual(k["karne"]["distraction_sn"], 0)
        self.assertEqual(o.durum(self.o.t), {"durum": BOSTA})
        self.assertNotIn(GIZLI, json.dumps(k))

    def test_kisa_bakis_14_sn_iz_birakmaz_16_sn_sayilir(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.ilerle(14 / 60, "youtube")
        self.o.ilerle(5, "kod")
        self.assertEqual((self.o.karne()["sapma_sayisi"], self.o.karne()["distraction_sn"]), (0, 0))
        self.o.ilerle(16 / 60, "youtube")
        self.o.ilerle(5, "kod")
        k = self.o.karne()
        self.assertEqual((k["sapma_sayisi"], k["distraction_sn"]), (1, 16))
        self.assertEqual(k["tetikleyiciler"][0]["ad"], "youtube")

    def test_bilinmeyen_pencere_notr(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.ilerle(10, "bilinmeyen")
        k = self.o.karne()
        self.assertEqual(k["distraction_sn"], 0)
        self.yakin(k["kararsiz_sn"], 10)
        self.assertEqual(self.o.bildirimler, [])

    def test_afk_119_ve_121_sn(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.ilerle(119 / 60, bosta=True)
        self.o.ilerle(3)
        self.assertEqual(self.o.karne()["afk_sn"], 0)
        self.o.ilerle(10, bosta=True)
        self.yakin(self.o.karne()["afk_sn"], 8)   # İlk 120 sn günlük sayaçtaki gibi çalışma kalır
        self.assertEqual(self.o.karne()["distraction_sn"], 0)

    def test_hedef_yalnizca_net_odakla_dolar_ve_bir_kez_bildirilir(self):
        self.o.odak.baslat("hedefli", 10, simdi=self.o.t)
        self.o.ilerle(6)
        self.o.ilerle(1.5, "youtube")
        self.o.odak.mola_ver(self.o.t)
        self.o.ilerle(10)
        self.o.odak.devam_et(self.o.t)
        self.o.ilerle(3, "kod")
        self.assertEqual(self.o.bildirimler, [])
        self.o.ilerle(2)
        self.assertEqual([b[0] for b in self.o.bildirimler], ["Heatmap · Oturum hedefi tamam!"])
        self.o.ac()                               # Yeniden açılınca bildirim tekrarlanmaz, oturum sürer
        self.o.ilerle(2)
        self.assertEqual(self.o.bildirimler, [])
        self.assertGreater(self.o.karne()["hedef_orani"], 1)

    def test_ritim_molasi_kendiliginden_baslar_kullaniciyi_bekler(self):
        self.o.odak.baslat(ritim=(25, 5), simdi=self.o.t)
        self.o.ilerle(24.9)
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], AKTIF)
        self.o.ilerle(0.2)
        d = self.o.odak.durum(self.o.t)
        self.assertEqual((d["durum"], d["mola"]["neden"]), (MOLA, "ritim"))
        self.o.ilerle(8)
        self.assertEqual([b[0] for b in self.o.bildirimler], ["Heatmap · Mola zamanı!", "Heatmap · Mola bitti!"])
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], MOLA)
        self.o.odak.devam_et(self.o.t)
        self.o.ilerle(24)
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], AKTIF)

    def test_distraction_bildirimi_2_dk_sonra_10_dk_arayla(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.ilerle(1.9, "youtube")
        self.assertEqual(self.o.bildirimler, [])
        self.o.ilerle(0.2)
        self.assertEqual(len(self.o.bildirimler), 1)
        self.assertIn("youtube", self.o.bildirimler[0][1])
        self.assertNotIn(GIZLI, str(self.o.bildirimler))
        self.o.ilerle(3, "kod")
        self.o.ilerle(5, "youtube")               # Yeni sapma ama 10 dk dolmadı
        self.assertEqual(len(self.o.bildirimler), 1)
        self.o.ilerle(3)
        self.assertEqual(len(self.o.bildirimler), 2)

    def test_distraction_bildirimi_ayardan_kapanir_ve_molada_susar(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(2)
        self.o.odak.mola_ver(self.o.t)
        self.o.ilerle(10, "youtube")
        self.assertEqual(self.o.bildirimler, [])
        self.o.ayar["odak"] = {"distraction_bildirim": False}
        self.o.odak.devam_et(self.o.t)
        self.o.ilerle(10)
        self.assertEqual(self.o.bildirimler, [])

    # --- kurtarma ---------------------------------------------------------
    def test_uyku_ve_cokme_89_dk_mola_90_dk_bitis(self):
        for yeniden_ac in (False, True):
            for kesinti_dk, biter in ((89, False), (90.5, True)):
                with self.subTest(yeniden_ac=yeniden_ac, kesinti_dk=kesinti_dk):
                    o = Ortam(self.klasor, f"k{yeniden_ac}{kesinti_dk}.db")
                    o.ilerle(1)
                    o.odak.baslat(simdi=o.t)
                    o.ilerle(20)
                    birakilan = o.t
                    o.t += kesinti_dk * 60
                    if yeniden_ac:
                        o.ac()
                    o.ilerle(5)
                    if biter:
                        self.assertEqual(o.odak.durum(o.t), {"durum": BOSTA})
                        son = o.depo.odak_oturumlari(0, o.t)[0]
                        self.assertEqual(son["bitis_nedeni"], "kesinti")
                        self.assertLessEqual(birakilan - son["bitis"], 15)
                    else:
                        self.assertEqual(o.odak.durum(o.t)["durum"], AKTIF)
                        self.yakin(o.karne()["mola_sn"], kesinti_dk, 17)
                        self.yakin(o.karne()["net_odak_sn"], 25, 17)

    def test_molada_cokme_molada_acilir_90_dk_da_mola_basinda_biter(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(10)
        self.o.odak.mola_ver(self.o.t)
        mola_basi = self.o.t
        self.o.ilerle(1)
        self.o.t += 60 * 60
        self.o.ac()
        self.o.ilerle(1)
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], MOLA)
        self.o.ilerle(30)
        son = self.o.depo.odak_oturumlari(0, self.o.t)[0]
        self.assertEqual((son["bitis"], son["bitis_nedeni"]), (mola_basi, "uzun_mola"))
        self.assertEqual(self.o.odak.karne_getir(son["id"])["karne"]["mola_sn"], 0)

    def test_90_dk_afk_oturumu_afk_basinda_bitirir(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(10)
        birakilan = self.o.t
        self.o.ilerle(91.9, bosta=True)           # AFK kararı 2. dakikada verilir
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], AKTIF)
        self.o.ilerle(0.3, bosta=True)
        son = self.o.depo.odak_oturumlari(0, self.o.t)[0]
        self.assertEqual(son["bitis_nedeni"], "afk")
        self.yakin(son["bitis"] - birakilan, 2)
        self.assertEqual(self.o.odak.karne_getir(son["id"])["karne"]["afk_sn"], 0)

    def test_takip_duraklatilinca_mola_acilinca_surer(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.takipci.duraklatildi = True
        self.o.ilerle(10)
        d = self.o.odak.durum(self.o.t)
        self.assertEqual((d["durum"], d["mola"]["neden"]), (MOLA, "takip_duraklatildi"))
        self.assertRaises(OdakHatasi, self.o.odak.devam_et, self.o.t)
        self.o.takipci.duraklatildi = False
        self.o.ilerle(5)
        self.assertEqual(self.o.odak.durum(self.o.t)["durum"], AKTIF)
        self.yakin(self.o.karne()["mola_sn"], 10)
        self.o.odak.bitir(self.o.t)
        self.o.takipci.duraklatildi = True
        self.assertRaises(OdakHatasi, self.o.odak.baslat, simdi=self.o.t)

    def test_duzgun_kapanis_oturumu_bitirmez(self):
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(5)
        self.o.odak.kapat(self.o.t)
        self.assertEqual(self.o.depo.acik_odak_oturumu()["son_nabiz"], self.o.t)

    def test_uyku_sonrasi_kapat_kesintiyi_isler(self):
        # 40 dk uyku sonrası hemen kapatma: kesinti molası eklenir, oturum açık kalır ve nabız güncellenir
        self.o.odak.baslat(simdi=self.o.t)
        self.o.ilerle(10)
        son_ayakta = self.o.t
        self.o.t += 40 * 60
        self.o.odak.kapat(self.o.t)
        acik = self.o.depo.acik_odak_oturumu()
        self.assertIsNotNone(acik)
        self.assertEqual(acik["son_nabiz"], self.o.t)
        molalar = self.o.depo.odak_molalari(acik["id"])
        self.assertEqual(len(molalar), 1)
        self.assertEqual((molalar[0]["baslangic"], molalar[0]["bitis"], molalar[0]["neden"]),
                         (son_ayakta, self.o.t, "kesinti"))

        # 100 dk uyku sonrası hemen kapatma: oturum bırakıldığı anda kapanır, nabız yazılmaz
        o2 = Ortam(self.klasor, "kapat_uzun.db")
        o2.ilerle(1)
        o2.odak.baslat(simdi=o2.t)
        o2.ilerle(10)
        son_ayakta2 = o2.t
        o2.t += 100 * 60
        o2.odak.kapat(o2.t)
        self.assertIsNone(o2.depo.acik_odak_oturumu())
        son = o2.depo.odak_oturumlari(0, o2.t)[0]
        self.assertEqual((son["bitis"], son["bitis_nedeni"]), (son_ayakta2, "kesinti"))

    # --- pasif takip değişmez ---------------------------------------------
    def test_pasif_kayitlar_ve_checkpaper_yuku_oturumdan_etkilenmez(self):
        def senaryo(odakli: bool):
            o = Ortam(self.klasor, f"p{odakli}.db", odakli=odakli)
            o.ilerle(3)
            if odakli:
                o.odak.baslat("hedefli", 5, ritim=(5, 5), simdi=o.t)
            o.ilerle(7)
            o.ilerle(4, "youtube")
            if odakli:
                o.odak.devam_et(o.t)
            o.ilerle(6, "kod")
            o.ilerle(5, bosta=True)
            if odakli and o.odak.durum(o.t)["durum"] != BOSTA:
                o.odak.bitir(o.t)
            o.ilerle(3)
            satirlar = o.depo.oturumlari_getir(0, o.t + 1)
            return satirlar, [oturum_satiri("c", b) for b in bloklari_olustur(satirlar)]
        self.assertEqual(senaryo(True), senaryo(False))

    def test_kancadaki_hata_takibi_durdurmaz(self):
        def bozuk(_simdi):
            raise RuntimeError("bozuk")
        self.o.takipci.tik_kancasi = bozuk
        with redirect_stdout(io.StringIO()) as cikti:
            self.o.takipci._kancayi_calistir(self.o.t)
        self.assertIn("bozuk", cikti.getvalue())


class GeceTasmasiTesti(unittest.TestCase):
    """Karne gün sınırında bölünmez; başladığı ÇALIŞMA gününe yazılır."""

    GUN = date(2026, 11, 18)

    def setUp(self):
        k = tempfile.TemporaryDirectory()
        self.addCleanup(k.cleanup)
        self.klasor = k.name

    @staticmethod
    def an(saat, dakika=0):
        return datetime(2026, 11, 19, saat, dakika).timestamp()

    def kur(self, ad, tasma, dersler, odak):
        """dersler / odak: 19 Kasım gecesinin epoch aralıkları. (karne özeti, depo) döndürür."""
        depo = Depo(os.path.join(self.klasor, ad), gun_baslangici="04:00", saat=lambda: self.an(9),
                    tasma_baslangic="2026-11-01" if tasma else None)
        with depo._baglan() as vt:
            for bas, bit in dersler:
                vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, uygulama)"
                           " VALUES (?, ?, 'ders', 'pencere', 'Code.exe')", (bas, bit))
        takipci = Takipci(AYAR, depo, [], KararMotoru(5, 15))
        oid = depo.odak_oturumu_baslat(odak[0], "acik")
        depo.odak_oturumu_bitir(oid, odak[1], "kullanici")
        return OdakOturumuYoneticisi(depo, takipci, lambda: AYAR).karne_getir(oid), depo

    def test_0350_0420_karnesi_butun_kalir(self):
        aralik = (self.an(3, 50), self.an(4, 20))
        for tasma, dunku_dk in ((True, 30), (False, 10)):
            with self.subTest(tasma=tasma):
                k, depo = self.kur(f"a{tasma}.db", tasma, [aralik], aralik)
                self.assertEqual((k["gun"], k["karne"]["net_odak_sn"]), ("2026-11-18", 1800))
                self.assertEqual(depo.ders_suresi(*depo.gun_araligi(self.GUN)), dunku_dk * 60)

    def test_0400_sonrasi_baslayan_oturumun_gunu(self):
        # 03:00-04:05 ders, 45 dk ara, 04:50-05:30 oturum: blok sürüyor -> dün; 46 dk ara -> bugün
        for ara, gun in ((45, "2026-11-18"), (46, "2026-11-19")):
            with self.subTest(ara=ara):
                bas = self.an(4, 5) + ara * 60
                k, _ = self.kur(f"b{ara}.db", True, [(self.an(3), self.an(4, 5)), (bas, self.an(5, 30))],
                                (bas, self.an(5, 30)))
                self.assertEqual(k["gun"], gun)

    def test_0700_tavani(self):
        ders = (self.an(3), self.an(8))
        k, depo = self.kur("c.db", True, [ders], ders)
        self.assertEqual((k["gun"], k["karne"]["net_odak_sn"]), ("2026-11-18", 5 * 3600))
        self.assertEqual(depo.ders_suresi(*depo.gun_araligi(self.GUN)), 4 * 3600)
        self.assertEqual(depo.anin_gunu(self.an(6, 59)).isoformat(), "2026-11-18")
        self.assertEqual(depo.anin_gunu(self.an(7)).isoformat(), "2026-11-19")

    def test_odak_oturumu_gece_blogunu_uzatmaz(self):
        k, depo = self.kur("d.db", True, [(self.an(2), self.an(3))], (self.an(2), self.an(6)))
        self.assertEqual(depo.gun_araligi(self.GUN)[1], self.an(4))
        self.assertEqual(k["gun"], "2026-11-18")


if __name__ == "__main__":
    unittest.main()
