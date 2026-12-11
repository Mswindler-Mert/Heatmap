"""Gün sınırı (gun_baslangici) testleri.

Hiçbir test gerçek saate bakmaz: "şimdi" hep parametre ya da `Depo(saat=...)` ile verilir; bu yüzden
testler gecenin hangi saatinde çalışırsa çalışsın aynı sonucu verir. Sabit tarihler: 17-20 Kasım 2026
(17 = Salı, 18 = Çarşamba, 19 = Perşembe, 20 = Cuma).
"""

import ast
import os
import tempfile
import tomllib
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from heatmap.ayar_duzenleyici import dogrula
from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle
from heatmap.bildirim import BildirimYoneticisi
from heatmap.bulut import (
    BulutIstemci, canli_takvim_gunu_sn, gecmis_aralik, gecmis_gunluk_ozetleri_hazirla,
    gunluk_ozet_verisi_hazirla,
)
from heatmap.depo import Depo
from heatmap.gun import (
    ayardan_oku, bugunun_gunu, duvar_saati_zamani, gun_anahtari, gun_araligi, gun_baslangici_coz,
    gun_baslangici_dk, gun_baslangici_metni, gunlere_bol, takvim_gunu,
)
from heatmap.motor import Durum, KararMotoru
from heatmap.ozet import Adlandirici, saat_gun_matrisi, seri_hesapla, zaman_cizelgesi
from heatmap.sinyal import DERS
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from heatmap.zincir import zincir_durumu
from tests.test_bulut import KULLANICI_UUID, ORNEK_ANON, ORNEK_URL, _SahteSupabase
from tests.yardimci import sabit_saat

KOK = Path(__file__).resolve().parent.parent
BASLIK = {"X-Heatmap": "1"}
D17, D18, D19, D20 = date(2026, 11, 17), date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)
DORT = time(4, 0)


def an(gun: date, saat: int, dakika: int = 0) -> float:
    """Duvar saatini epoch'a çevirir (testlerde okunabilirlik için)."""
    return datetime(gun.year, gun.month, gun.day, saat, dakika).timestamp()


def oturum_ekle(depo: Depo, bas: float, bit: float, hukum: str = DERS, proje: str = "") -> int:
    oid = depo.oturum_baslat(Durum(hukum, "Code.exe", "pencere", "", "Code.exe", "", "", proje), bas)
    depo.oturum_bitisini_guncelle(oid, bit)
    return oid


class GunSaflariTesti(unittest.TestCase):
    """heatmap/gun.py: saf işlevler, saat hep parametre."""

    def test_baslangic_cozme(self):
        self.assertEqual(gun_baslangici_coz("04:00"), time(4, 0))
        self.assertEqual(gun_baslangici_coz(" 4:30 "), time(4, 30))
        self.assertEqual(gun_baslangici_coz(time(5, 0, 30)), time(5, 0))
        self.assertEqual(gun_baslangici_coz("12:00"), time(12, 0))
        self.assertEqual(gun_baslangici_metni(time(4, 5)), "04:05")
        self.assertEqual(gun_baslangici_dk(time(4, 30)), 270)

    def test_gecersiz_baslangic_reddedilir(self):
        for kotu in ("12:01", "13:00", "24:00", "04:60", "abc", "", "4", "04:00:00", "-1:00"):
            with self.subTest(kotu=kotu), self.assertRaises(ValueError):
                gun_baslangici_coz(kotu)

    def test_gun_anahtari_dort_sinirinda(self):
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 2, 30), DORT), D17)   # gece 02:30 -> dün
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 3, 59, 59), DORT), D17)
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 4, 0), DORT), D18)    # tam sınır -> yeni gün
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 4, 30), DORT), D18)
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 23, 59), DORT), D18)

    def test_sifir_sifir_eski_davranis(self):
        gb = time(0, 0)
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 0, 0), gb), D18)
        self.assertEqual(gun_anahtari(datetime(2026, 11, 18, 2, 30), gb), D18)
        self.assertEqual(gun_anahtari(datetime(2026, 11, 17, 23, 59, 59), gb), D17)

    def test_bugunun_gunu_epoch_ve_datetime(self):
        self.assertEqual(bugunun_gunu(an(D18, 2, 30), DORT), D17)
        self.assertEqual(bugunun_gunu(datetime(2026, 11, 18, 4, 30), DORT), D18)
        self.assertEqual(takvim_gunu(an(D18, 2, 30)), D18)   # takvim günü gun_baslangici'ndan bağımsız

    def test_gun_araligi(self):
        bas, bit = gun_araligi(D18, DORT)
        self.assertEqual((bas, bit), (an(D18, 4), an(D19, 4)))
        bas0, bit0 = gun_araligi(D18, time(0, 0))
        self.assertEqual((bas0, bit0), (an(D18, 0), an(D19, 0)))

    def test_gunlere_bol(self):
        # 03:30-04:30: yarısı önceki günün, yarısı yeni günün
        parcalar = gunlere_bol(an(D18, 3, 30), an(D18, 4, 30), DORT)
        self.assertEqual([(g, round(b - a)) for g, a, b in parcalar], [(D17, 1800), (D18, 1800)])
        # 00:00 ile bölünmez
        parcalar0 = gunlere_bol(an(D18, 3, 30), an(D18, 4, 30), time(0, 0))
        self.assertEqual([(g, round(b - a)) for g, a, b in parcalar0], [(D18, 3600)])
        # Birkaç gün süren aralık
        uzun = gunlere_bol(an(D17, 22), an(D19, 6), DORT)
        self.assertEqual([g for g, _, _ in uzun], [D17, D18, D19])
        self.assertEqual(sum(b - a for _, a, b in uzun), an(D19, 6) - an(D17, 22))
        # Boş / ters aralık
        self.assertEqual(gunlere_bol(10.0, 10.0, DORT), [])
        self.assertEqual(gunlere_bol(20.0, 10.0, DORT), [])

    def test_duvar_saati_zamani(self):
        self.assertEqual(duvar_saati_zamani(D18, 14, 0, DORT), an(D18, 14))
        self.assertEqual(duvar_saati_zamani(D18, 4, 0, DORT), an(D18, 4))            # tam sınır: aynı gün
        self.assertEqual(duvar_saati_zamani(D18, 2, 30, DORT), an(D19, 2, 30))       # sınırdan önce: ertesi takvim günü
        self.assertEqual(duvar_saati_zamani(D18, 2, 30, time(0, 0)), an(D18, 2, 30))

    def test_ayardan_oku(self):
        self.assertEqual(ayardan_oku({"hedef": {"gun_baslangici": "04:00"}}), DORT)
        self.assertEqual(ayardan_oku({}), time(0, 0))
        self.assertEqual(ayardan_oku({"hedef": {"gun_baslangici": "saçma"}}), time(0, 0))
        self.assertEqual(ayardan_oku({"hedef": {"gun_baslangici": "15:00"}}), time(0, 0))


class DepoGunSiniriTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.klasor = Path(gecici.name)
        self.depo = Depo(self.klasor / "t.db", gun_baslangici="04:00", saat=sabit_saat())

    def gunluk(self, depo, ilk, son):
        return {g["tarih"]: g["ders_sn"] for g in depo.gunluk_sureler(ilk, son)}

    def test_bugun_saate_gore(self):
        for saat, beklenen in ((an(D18, 2, 30), D17), (an(D18, 3, 59), D17), (an(D18, 4, 0), D18), (an(D18, 4, 30), D18)):
            depo = Depo(self.klasor / "b.db", gun_baslangici="04:00", saat=lambda s=saat: s)
            self.assertEqual(depo.bugun(), beklenen, datetime.fromtimestamp(saat))

    def test_gece_oturumu_onceki_gune_yazilir(self):
        oturum_ekle(self.depo, an(D17, 23), an(D18, 2))   # 3 saat, gece yarısını geçiyor
        g = self.gunluk(self.depo, D17, D18)
        self.assertEqual(g, {"2026-11-17": 10800, "2026-11-18": 0})
        # "00:00" eski görünümü birebir geri getirir: 1 saat + 2 saat
        eski = self.gunluk(self.depo.gun_baslangiciyla("00:00"), D17, D18)
        self.assertEqual(eski, {"2026-11-17": 3600, "2026-11-18": 7200})

    def test_oturum_gun_sinirinda_bolunur(self):
        oturum_ekle(self.depo, an(D18, 3, 30), an(D18, 4, 30))
        self.assertEqual(self.gunluk(self.depo, D17, D18), {"2026-11-17": 1800, "2026-11-18": 1800})

    def test_tam_sinir_oturumlari_dogru_gune_gider(self):
        oturum_ekle(self.depo, an(D18, 3), an(D18, 4))    # 04:00'te biten: tamamı dünün
        oturum_ekle(self.depo, an(D18, 4), an(D18, 5))    # 04:00'te başlayan: tamamı bugünün
        self.assertEqual(self.gunluk(self.depo, D17, D18), {"2026-11-17": 3600, "2026-11-18": 3600})

    def test_gunluk_proje_sureleri_ayni_sekilde_boler(self):
        oturum_ekle(self.depo, an(D18, 3, 30), an(D18, 4, 30), proje="Veri Yapıları")
        self.assertEqual(self.depo.gunluk_proje_sureleri(D17, D18),
                         {"2026-11-17": {"Veri Yapıları": 1800}, "2026-11-18": {"Veri Yapıları": 1800}})

    def test_saat_gun_matrisi_satir_mantiksal_gunden_sutun_duvar_saatinden(self):
        # Cuma 01:00-02:00 (takvim Cuması) 04:00 sınırında PERŞEMBE gününe aittir; sütun yine 01.
        oturum_ekle(self.depo, an(D20, 1), an(D20, 2))
        m = self.depo.gun_saat_matrisi(D19, D20)
        self.assertEqual(m[3][1], 3600)   # Perşembe satırı, 01 sütunu
        self.assertEqual(m[4][1], 0)
        eski = self.depo.gun_baslangiciyla("00:00").gun_saat_matrisi(D19, D20)
        self.assertEqual((eski[3][1], eski[4][1]), (0, 3600))

    def test_saat_gun_matrisi_sinir_saatin_ortasindaysa_parca_boler(self):
        depo = Depo(self.klasor / "m.db", gun_baslangici="04:30", saat=sabit_saat())
        oturum_ekle(depo, an(D20, 4), an(D20, 5))   # 04:00-04:30 Perşembe, 04:30-05:00 Cuma
        m = depo.gun_saat_matrisi(D19, D20)
        self.assertEqual((m[3][4], m[4][4]), (1800, 1800))

    def test_saat_gun_matrisi_ozet_fonksiyonu(self):
        oturum_ekle(self.depo, an(D20, 1), an(D20, 2))
        ozet = saat_gun_matrisi(self.depo, D20, gun_sayisi=2)
        self.assertEqual(ozet["en_yogun_hucre"]["gun_adi"], "Per")

    def test_manuel_oturum_gun_sinirindan_onceki_saat_ertesi_takvim_gunune_duser(self):
        m = self.depo.manuel_oturum_ekle(D18, 30, baslangic_saat="02:30")
        self.assertEqual(m["baslangic"], an(D19, 2, 30))
        gun_bas, gun_bit = self.depo.gun_araligi(D18)
        self.assertTrue(gun_bas <= m["baslangic"] and m["bitis"] <= gun_bit)
        m2 = self.depo.manuel_oturum_ekle(D18, 30, baslangic_saat="14:00")
        self.assertEqual(m2["baslangic"], an(D18, 14))

    def test_manuel_oturum_varsayilan_saat_duvar_saati_09_00(self):
        m = self.depo.manuel_oturum_ekle(D18, 60)
        self.assertEqual(m["baslangic"], an(D18, 9))
        # Gün sınırı 12:00 ise 09:00 sınırdan önce kalır: günün ertesi takvim gününe düşer
        depo12 = Depo(self.klasor / "o.db", gun_baslangici="12:00", saat=sabit_saat())
        self.assertEqual(depo12.manuel_oturum_ekle(D18, 60)["baslangic"], an(D19, 9))

    def test_manuel_oturum_gunun_disina_tasamaz(self):
        with self.assertRaises(ValueError):
            self.depo.manuel_oturum_ekle(D18, 20, baslangic_saat="03:50")   # 04:10'da biter, gün 04:00'te biter

    def test_ayar_yeniden_baslatmadan_degisir(self):
        oturum_ekle(self.depo, an(D17, 23), an(D18, 2))
        self.assertEqual(self.gunluk(self.depo, D17, D17)["2026-11-17"], 10800)
        self.depo.gun_baslangicini_ayarla("00:00")
        self.assertEqual(self.gunluk(self.depo, D17, D17)["2026-11-17"], 3600)
        with self.assertRaises(ValueError):
            self.depo.gun_baslangicini_ayarla("13:00")
        self.assertEqual(self.depo.gun_baslangici, time(0, 0))   # Geçersiz değer eskisini bozmaz

    def test_gun_baslangiciyla_gorunumu_asilini_degistirmez(self):
        gorunum = self.depo.gun_baslangiciyla("00:00")
        self.assertEqual((self.depo.gun_baslangici, gorunum.gun_baslangici), (DORT, time(0, 0)))

    def test_seri_ve_zincir_yeni_tanimla_hesaplanir(self):
        # Üç gece 22:00-02:00 (4 saat); hedef 3 saat. 04:00 sınırında her gece tek günde 4 saat.
        for gun in (date(2026, 11, 15), date(2026, 11, 16), D17):
            oturum_ekle(self.depo, an(gun, 22), an(gun + timedelta(days=1), 2))
        hedef = 3 * 3600
        self.assertEqual(seri_hesapla(self.depo, hedef, D17), 3)
        z = zincir_durumu(self.depo, hedef, 0, True, D17)   # otomatik tak: bugünün halkası da sayılır
        self.assertEqual(z["zincir_uzunlugu"], 3)
        # Gece yarısı sınırıyla aynı veri: 15. gün yalnızca 2 saat, seri 2 günde kalır.
        eski = self.depo.gun_baslangiciyla("00:00")
        self.assertEqual(seri_hesapla(eski, hedef, D17), 2)

    def test_zaman_cizelgesi_gunun_basindan_itibaren_dakika(self):
        oturum_ekle(self.depo, an(D18, 5), an(D18, 6))
        adl = Adlandirici({"adlar": {"Code.exe": "VS Code"}})
        c = zaman_cizelgesi(self.depo, adl, D18)
        self.assertEqual(c["gun_baslangici_dk"], 240)
        self.assertEqual((c["parcalar"][0]["bas_dk"], c["parcalar"][0]["bit_dk"]), (60, 120))
        # Dünün şeridi: bu oturum yok; gece 23:00-02:00 oturumu dünün şeridinde 19. saatten başlar
        oturum_ekle(self.depo, an(D17, 23), an(D18, 2))
        dun = zaman_cizelgesi(self.depo, adl, D17)
        self.assertEqual(dun["parcalar"][0]["bas_dk"], 19 * 60)
        self.assertEqual(dun["parcalar"][0]["bit_dk"], 22 * 60)


class BildirimGunTesti(unittest.TestCase):
    AYAR = {"bildirim": {"hedef_tamam": True, "aksam_hatirlatma": True, "hatirlatma_saati": 22}, "zincir": {}}

    def test_hedef_bildirimi_mantiksal_gunde_bir_kez(self):
        y = BildirimYoneticisi()
        y.kontrol_et(datetime(2026, 11, 17, 20, 0), 0, 7200, 3, self.AYAR, bugun=D17)   # ilk çağrı
        ilk = y.kontrol_et(datetime(2026, 11, 17, 23, 50), 7300, 7200, 3, self.AYAR, bugun=D17)
        self.assertEqual(len(ilk), 1)
        # Gece yarısı geçti ama gün sınırı 04:00: hâlâ aynı mantıksal gün, ikinci kez bildirme
        gece = y.kontrol_et(datetime(2026, 11, 18, 1, 30), 8000, 7200, 3, self.AYAR, bugun=D17)
        self.assertEqual(gece, [])
        # 04:00'ten sonra yeni gün: hedef yeniden tamamlanınca bildirilir
        yeni = y.kontrol_et(datetime(2026, 11, 18, 9, 0), 7300, 7200, 3, self.AYAR, bugun=D18)
        self.assertEqual(len(yeni), 1)

    def test_aksam_hatirlatmasi_duvar_saatine_gore_ve_gunde_bir_kez(self):
        y = BildirimYoneticisi()
        y.kontrol_et(datetime(2026, 11, 17, 20, 0), 0, 7200, 5, self.AYAR, bugun=D17)
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 17, 21, 59), 600, 7200, 5, self.AYAR, bugun=D17), [])
        self.assertEqual(len(y.kontrol_et(datetime(2026, 11, 17, 22, 0), 600, 7200, 5, self.AYAR, bugun=D17)), 1)
        # 00:30'da saat 0 < 22: hatırlatma saati duvar saati olduğu için yeniden gelmez
        self.assertEqual(y.kontrol_et(datetime(2026, 11, 18, 0, 30), 900, 7200, 5, self.AYAR, bugun=D17), [])

    def test_bugun_verilmezse_takvim_gunu(self):
        y = BildirimYoneticisi()
        y.kontrol_et(datetime(2026, 11, 17, 20, 0), 0, 7200, 0, self.AYAR)
        self.assertEqual(len(y.kontrol_et(datetime(2026, 11, 17, 21, 0), 7300, 7200, 0, self.AYAR)), 1)


class AyarDuzenleyiciSaatTesti(unittest.TestCase):
    def test_saat_alani_dogrulama(self):
        temiz, hatalar = dogrula({"hedef.gun_baslangici": "4:00"})
        self.assertEqual((temiz, hatalar), ({"hedef.gun_baslangici": "04:00"}, {}))
        for kotu in ("13:00", "abc", "", 4, None, True):
            with self.subTest(kotu=kotu):
                temiz, hatalar = dogrula({"hedef.gun_baslangici": kotu})
                self.assertIn("hedef.gun_baslangici", hatalar)
                self.assertEqual(temiz, {})

    def test_ornek_ayar_dosyasinda_varsayilan_sifir_sifir(self):
        with open(ORNEK_DOSYA, "rb") as dosya:
            self.assertEqual(tomllib.load(dosya)["hedef"]["gun_baslangici"], "00:00")


class ApiGunTesti(unittest.TestCase):
    """API: saat 18 Kasım 02:30, gün sınırı 04:00 -> "bugün" 17 Kasım."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.klasor = Path(gecici.name)
        self.dosya = self.klasor / "config.toml"
        self.dosya.write_text('[hedef]\ngunluk_dk = 120\ngun_baslangici = "04:00"\n', encoding="utf-8")
        self.ayarlar = ayarlari_yukle(ORNEK_DOSYA, self.dosya)
        self.depo = Depo(os.path.join(self.klasor, "t.db"), gun_baslangici=ayardan_oku(self.ayarlar),
                         saat=sabit_saat(an(D18, 2, 30)))
        takipci = Takipci(self.ayarlar, self.depo, [], KararMotoru(5, 15))
        self.istemci = TestClient(
            uygulama_olustur(takipci, self.depo, self.ayarlar, ayar_dosyasi=self.dosya,
                             yedek_klasoru=self.klasor / "yedek"),
            base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)
        oturum_ekle(self.depo, an(D17, 23), an(D18, 2))   # 3 saat

    def test_durum_bugunu_ve_gun_sinirini_sunucudan_verir(self):
        d = self.istemci.get("/api/durum").json()
        self.assertEqual((d["bugun"], d["gun_baslangici_dk"]), ("2026-11-17", 240))
        self.assertEqual(d["bugun_ders_sn"], 10800)   # gece 02:30'daki çalışma hâlâ "bugün"

    def test_ozet_ve_zaman_cizelgesi(self):
        self.assertEqual(self.istemci.get("/api/ozet/bugun").json(), {"tarih": "2026-11-17", "ders_sn": 10800})
        c = self.istemci.get("/api/zaman-cizelgesi").json()
        self.assertEqual((c["tarih"], c["gun_baslangici_dk"]), ("2026-11-17", 240))
        self.assertEqual(c["parcalar"][0]["bas_dk"], 19 * 60)

    def test_ayarlar_arayuzde_saat_alani_olarak_gorunur(self):
        gruplar = self.istemci.get("/api/ayarlar").json()["gruplar"]
        alan = next(a for g in gruplar for a in g["alanlar"] if a["anahtar"] == "hedef.gun_baslangici")
        self.assertEqual((alan["tur"], alan["deger"]), ("saat", "04:00"))

    def test_kaydedince_yeniden_baslatmadan_uygulanir(self):
        y = self.istemci.post("/api/ayarlar", json={"degisiklikler": {"hedef.gun_baslangici": "00:00"}},
                              headers=BASLIK)
        self.assertEqual(y.status_code, 200)
        self.assertEqual(self.depo.gun_baslangici, time(0, 0))
        self.assertEqual(self.istemci.get("/api/durum").json()["bugun"], "2026-11-18")
        self.assertIn('gun_baslangici = "00:00"', self.dosya.read_text(encoding="utf-8"))

    def test_gecersiz_deger_kaydedilmez(self):
        y = self.istemci.post("/api/ayarlar", json={"degisiklikler": {"hedef.gun_baslangici": "13:00"}},
                              headers=BASLIK)
        self.assertEqual(y.status_code, 400)
        self.assertEqual(self.depo.gun_baslangici, DORT)
        self.assertIn('gun_baslangici = "04:00"', self.dosya.read_text(encoding="utf-8"))


class BulutOrtakGunTesti(unittest.TestCase):
    """Bulut herkes için takvim gece yarısını kullanır (arkadaşların gun_baslangici ayarı farklı olabilir)."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(self.kok / "t.db", gun_baslangici="04:00", saat=lambda: self.simdi)
        self.takipci = Takipci({"genel": {"tarama_araligi_sn": 1}}, self.depo, [], KararMotoru(5, 15))

    def test_gunluk_ozet_yerel_sinirdan_bagimsiz_takvim_gunu(self):
        oturum_ekle(self.depo, an(D18, 1), an(D18, 2))   # 18 Kasım 01:00-02:00
        self.assertEqual(self.depo.gunluk_sureler(D18, D18)[0]["ders_sn"], 0)   # Yerelde 17'ye ait
        ozet = gunluk_ozet_verisi_hazirla(self.depo, hedef_sn=3600, gun=D18)
        self.assertEqual(ozet["total_seconds"], 3600)                           # Bulutta 18'e ait
        self.assertEqual(canli_takvim_gunu_sn(self.depo, self.takipci, self.simdi), 3600)

    def test_gecmis_ozetler_takvim_gunune_gore(self):
        oturum_ekle(self.depo, an(D17, 23), an(D18, 1))   # 1 saat 17'ye, 1 saat 18'e (takvim)
        ozetler = gecmis_gunluk_ozetleri_hazirla(self.depo, hedef_sn=3600, bugun=D18)
        self.assertEqual({o["day"]: o["total_seconds"] for o in ozetler}, {"2026-11-17": 3600, "2026-11-18": 3600})

    def istemci_hazirla(self, bulutta_dolu_gunler):
        sahte = _SahteSupabase()
        sahte.bulut_satirlari = [{"day": g} for g in bulutta_dolu_gunler]
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json", http_acici=sahte,
                               saat_kaynagi=lambda: self.simdi)
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        return sahte, istemci

    def test_yeni_tanimda_sifira_dusen_gunler_bulutta_sifirlanir(self):
        oturum_ekle(self.depo, an(D18, 9), an(D18, 10))   # Yerelde yalnızca 18 Kasım dolu
        sahte, istemci = self.istemci_hazirla(["2026-11-12", "2026-11-18"])
        gecmis = gecmis_gunluk_ozetleri_hazirla(self.depo, hedef_sn=3600, bugun=D18)
        sonuc = istemci.gecmis_ozetleri_esitle(gecmis, aralik=gecmis_aralik(D18))
        self.assertEqual((sonuc["tamam"], sonuc["sifirlanan_gun"]), (True, 1))
        gonderilen = {k["day"]: k for k in sahte.gunluk_ozetler[-1]}
        self.assertEqual(gonderilen["2026-11-12"]["total_seconds"], 0)   # eski dolu gün sıfırlandı
        self.assertEqual(gonderilen["2026-11-12"]["project_breakdown_json"], {})
        self.assertEqual(gonderilen["2026-11-12"]["streak_days"], 0)
        self.assertEqual(gonderilen["2026-11-18"]["total_seconds"], 3600)
        # Yalnızca kendi satırlarım: sorgu user_id ile süzülür, yazılan her kayıt benim kimliğimle
        sorgu = next(i for i in sahte.istekler if i["yontem"] == "GET" and "daily_summaries" in i["url"])
        self.assertIn(f"user_id=eq.{KULLANICI_UUID}", sorgu["url"])
        self.assertTrue(all(k["user_id"] == KULLANICI_UUID for k in sahte.gunluk_ozetler[-1]))

    def test_aralik_verilmezse_temizlik_yapilmaz(self):
        oturum_ekle(self.depo, an(D18, 9), an(D18, 10))
        sahte, istemci = self.istemci_hazirla(["2026-11-12"])
        gecmis = gecmis_gunluk_ozetleri_hazirla(self.depo, hedef_sn=3600, bugun=D18)
        sonuc = istemci.gecmis_ozetleri_esitle(gecmis)
        self.assertEqual(sonuc["sifirlanan_gun"], 0)
        self.assertFalse(any(i["yontem"] == "GET" and "daily_summaries" in i["url"] for i in sahte.istekler))


# ----------------------------------------------------------------------------------------------
#  BEKÇİ: elle gün hesabı yapan kod yeni gün tanımını atlar. Tek tanım heatmap/gun.py.
# ----------------------------------------------------------------------------------------------
# Bilerek izin verilenler: {dosya: (en fazla kaç yerde, neden)}
IZINLI = {
    "heatmap/sema.py": (1, "yedek DOSYA ADI damgası (takvim günü; gün hesabı değil)"),
    "heatmap/yedek.py": (1, "günlük yedek DOSYA ADI damgası (takvim günü; gün hesabı değil)"),
    "heatmap/bulut.py": (2, "yarış 'Bugün'/'Bu hafta' pencereleri bilerek takvim gece yarısı: bulutta herkes için ortak tanım"),
}


def _yasakli_kullanimlar(yol: Path) -> list[str]:
    """Dosyada date.today(), datetime.now().date(), datetime.min.time ve .replace(hour=0, ...) kullanımlarını bulur."""
    bulunan = []
    for dugum in ast.walk(ast.parse(yol.read_text(encoding="utf-8"))):
        if isinstance(dugum, ast.Call) and isinstance(dugum.func, ast.Attribute):
            if dugum.func.attr == "today":
                bulunan.append(f"satır {dugum.lineno}: .today()")
            elif (dugum.func.attr == "date" and isinstance(dugum.func.value, ast.Call)
                  and isinstance(dugum.func.value.func, ast.Attribute) and dugum.func.value.func.attr == "now"):
                bulunan.append(f"satır {dugum.lineno}: .now().date()")
            elif dugum.func.attr == "replace" and any(
                    k.arg == "hour" and isinstance(k.value, ast.Constant) and k.value.value == 0 for k in dugum.keywords):
                bulunan.append(f"satır {dugum.lineno}: .replace(hour=0, ...)")
        elif isinstance(dugum, ast.Attribute) and dugum.attr == "min" and isinstance(dugum.value, ast.Name) \
                and dugum.value.id == "datetime":
            bulunan.append(f"satır {dugum.lineno}: datetime.min (elle gün başı)")
    return bulunan


class GunBekciTesti(unittest.TestCase):
    def test_heatmap_icinde_elle_gun_hesabi_yok(self):
        sorunlar = []
        for yol in sorted((KOK / "heatmap").rglob("*.py")):
            goreli = yol.relative_to(KOK).as_posix()
            bulunan = _yasakli_kullanimlar(yol)
            en_fazla = IZINLI.get(goreli, (0, ""))[0]
            if len(bulunan) > en_fazla:
                sorunlar.append(f"{goreli}: {bulunan}")
        self.assertEqual(sorunlar, [],
                         "Gün hesabı için depo.bugun() / depo.gun_araligi() / heatmap.gun kullan "
                         "(bilerek gerekiyorsa IZINLI listesine NEDENİYLE ekle).")

    def test_izinli_listesi_guncel(self):
        """İzin verilen yer artık yoksa listeden de silinmeli (liste şişmesin)."""
        for goreli, (en_fazla, _) in IZINLI.items():
            self.assertTrue((KOK / goreli).exists(), goreli)
            self.assertEqual(len(_yasakli_kullanimlar(KOK / goreli)), en_fazla, f"{goreli}: izin sayısı eski")

    def test_testler_gercek_saate_bakmaz(self):
        """Testler date.today() / datetime.now().date() kullanmaz: sabit saat (tests/yardimci.py) kullanır."""
        sorunlar = []
        for yol in sorted((KOK / "tests").glob("*.py")):
            bulunan = [b for b in _yasakli_kullanimlar(yol) if "datetime.min" not in b]
            if bulunan:
                sorunlar.append(f"{yol.name}: {bulunan}")
        self.assertEqual(sorunlar, [], "Testte gerçek saate bağlı gün hesabı var; sabit_saat() kullan.")


if __name__ == "__main__":
    unittest.main()
