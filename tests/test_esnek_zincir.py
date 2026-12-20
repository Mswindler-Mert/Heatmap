"""Esnek zincir (Tam/Bronz/Hasta-Tatil Mazeret/Gümüş Kalkan) ve mazeret deposu testleri."""

import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from heatmap.depo import Depo
from heatmap.esnek_zincir import depo_esnek_zincir, esnek_kilometre_tasi, esnek_zincir_hesapla
from heatmap.motor import Durum
from heatmap.sinyal import DERS
from tests.yardimci import sabit_saat


def _gun_listesi(baslangic: date, sureler_dk: list[int]) -> list[dict]:
    return [
        {"tarih": (baslangic + timedelta(days=i)).isoformat(), "ders_sn": dk * 60}
        for i, dk in enumerate(sureler_dk)
    ]


class EsnekZincirTesti(unittest.TestCase):
    def test_tam_bronz_ve_devam_eden_bugun(self):
        # 5 gün: 3 tam, 1 bronz, bugün boş (henüz bitmedi -> zinciri kırmaz)
        bas = date(2026, 11, 10)
        bugun = bas + timedelta(days=4)
        gunler = _gun_listesi(bas, [120, 130, 120, 35, 0])

        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=7200, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 4)
        self.assertEqual(sonuc["tam_sayisi"], 3)
        self.assertEqual(sonuc["bronz_sayisi"], 1)
        self.assertEqual(sonuc["bugun_durumu"]["tur"], "bos")
        self.assertEqual(sonuc["kilometre_tasi"]["ad"], "Başlangıç")

        # Bugün de dolarsa seriye eklenir -> 5 gün
        gunler[-1]["ders_sn"] = 7200
        sonuc2 = esnek_zincir_hesapla(gunler, hedef_sn=7200, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc2["mevcut_seri"], 5)
        self.assertEqual(sonuc2["bugun_durumu"]["tur"], "tam")

    def test_mazeret_gunu_notr_kalir_ve_kalkan_sayacini_sifirlamaz(self):
        # 4 tam + 1 hasta + 3 tam = 7 tam -> 1 gümüş kalkan kazanılır, seri 7 olur (8 değil!)
        bas = date(2026, 11, 1)
        bugun = bas + timedelta(days=7)
        gunler = _gun_listesi(bas, [120, 120, 120, 120, 0, 120, 120, 120])
        hasta_gun = (bas + timedelta(days=4)).isoformat()

        sonuc = esnek_zincir_hesapla(
            gunler,
            hedef_sn=7200,
            bugun_tarih=bugun,
            kurtarma_sn=1800,
            mazeretler={hasta_gun: {"tur": "hasta", "not_metni": "Grip"}},
        )
        self.assertEqual(sonuc["mevcut_seri"], 7)
        self.assertEqual(sonuc["kalkan_hakki"], 1)
        self.assertEqual(sonuc["mazeret_sayisi"], 1)
        self.assertEqual(sonuc["kilometre_tasi"]["ad"], "Haftalık")
        hasta_kayit = next(g for g in sonuc["gunler"] if g["tarih"] == hasta_gun)
        self.assertEqual(hasta_kayit["tur"], "mazeret")
        self.assertEqual(hasta_kayit["mazeret_tur"], "hasta")
        self.assertEqual(hasta_kayit["mazeret_not"], "Grip")

    def test_mazeret_gununde_hedef_tutarsa_tam_sayilir(self):
        bas = date(2026, 11, 1)
        gunler = _gun_listesi(bas, [120])
        sonuc = esnek_zincir_hesapla(
            gunler,
            hedef_sn=7200,
            bugun_tarih=bas,
            mazeretler={bas.isoformat(): "tatil"},
        )
        self.assertEqual(sonuc["mevcut_seri"], 1)
        self.assertEqual(sonuc["bugun_durumu"]["tur"], "tam")
        self.assertEqual(sonuc["mazeret_sayisi"], 0)

    def test_kalkan_kazanimi_tavan_iki_ve_bos_gunu_kurtarma(self):
        # 21 gün tam -> tavan 2 kalkan; 22. gün boş -> 1 kalkan harcanır (seri 21 korunur, hak 1 kalır)
        # 23. gün tam -> seri 22 olur
        bas = date(2026, 10, 1)
        sureler = [60] * 21 + [0, 60]
        bugun = bas + timedelta(days=len(sureler) - 1)
        gunler = _gun_listesi(bas, sureler)

        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=3600, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 22)
        self.assertEqual(sonuc["kalkan_hakki"], 1)
        self.assertEqual(sonuc["kullanilan_kalkan"], 1)
        self.assertEqual(sonuc["kilometre_tasi"]["ad"], "Gümüş")
        bos_tarih = (bas + timedelta(days=21)).isoformat()
        kalkan_gun = next(g for g in sonuc["gunler"] if g["tarih"] == bos_tarih)
        self.assertEqual(kalkan_gun["tur"], "kalkan")

    def test_kalkan_yokken_bos_gun_zinciri_kirar(self):
        bas = date(2026, 11, 1)
        gunler = _gun_listesi(bas, [60, 60, 0, 60])
        bugun = bas + timedelta(days=3)
        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=3600, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 1)
        self.assertEqual(sonuc["en_uzun_seri"], 2)

    def test_kilometre_taslari(self):
        self.assertEqual((esnek_kilometre_tasi(0)["ad"], esnek_kilometre_tasi(0)["sonraki"]), ("Başlangıç", 7))
        self.assertEqual((esnek_kilometre_tasi(6)["ad"], esnek_kilometre_tasi(6)["sonraki"]), ("Başlangıç", 7))
        self.assertEqual((esnek_kilometre_tasi(7)["ad"], esnek_kilometre_tasi(7)["sonraki"]), ("Haftalık", 14))
        self.assertEqual((esnek_kilometre_tasi(14)["ad"], esnek_kilometre_tasi(14)["sonraki"]), ("Gümüş", 30))
        self.assertEqual((esnek_kilometre_tasi(30)["ad"], esnek_kilometre_tasi(30)["sonraki"]), ("Altın", 60))
        self.assertEqual((esnek_kilometre_tasi(60)["ad"], esnek_kilometre_tasi(60)["sonraki"]), ("Efsane", 100))
        self.assertEqual((esnek_kilometre_tasi(120)["ad"], esnek_kilometre_tasi(120)["sonraki"]), ("Efsane", 365))

    def test_depo_mazeret_ekle_listele_sil_ve_esnek_zincir(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        bugun = date(2026, 11, 20)
        depo = Depo(Path(gecici.name) / "mazeret.db", saat=sabit_saat(datetime(2026, 11, 20, 15, 0).timestamp()))

        # Dünden önceki gün tam (60 dk), dün tatil, bugün tam (60 dk)
        for gun in (bugun - timedelta(days=2), bugun):
            bas = datetime(gun.year, gun.month, gun.day, 10, 0).timestamp()
            oid = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe"), bas)
            depo.oturum_bitisini_guncelle(oid, bas + 3600)

        dun = bugun - timedelta(days=1)
        kayit = depo.mazeret_ekle(dun, "tatil", "Bayram tatili")
        self.assertEqual((kayit["tarih"], kayit["tur"], kayit["not_metni"]), (dun.isoformat(), "tatil", "Bayram tatili"))

        # Geçersiz tür ValueError verir
        with self.assertRaises(ValueError):
            depo.mazeret_ekle(dun, "bilinmeyen")

        durum = depo_esnek_zincir(depo, hedef_sn=3600, bugun=bugun, kurtarma_sn=1800)
        self.assertEqual(durum["mevcut_seri"], 2)
        self.assertEqual(durum["mazeret_sayisi"], 1)

        # Mazereti silince dün boş kalır ve zincir 1'e iner
        self.assertTrue(depo.mazeret_sil(dun))
        self.assertFalse(depo.mazeret_sil(dun))
        durum2 = depo_esnek_zincir(depo, hedef_sn=3600, bugun=bugun, kurtarma_sn=1800)
        self.assertEqual(durum2["mevcut_seri"], 1)


if __name__ == "__main__":
    unittest.main()
