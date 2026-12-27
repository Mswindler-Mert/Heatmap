"""Esnek zincir (Tam / Bronz / Gümüş Kalkan) testleri."""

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
        self.assertEqual(sonuc["kalkan_sayisi"], 0)
        self.assertNotIn("mazeret_sayisi", sonuc)
        self.assertEqual(sonuc["bugun_durumu"]["tur"], "bos")
        self.assertEqual(sonuc["kilometre_tasi"]["ad"], "Başlangıç")

        # Bugün de dolarsa seriye eklenir -> 5 gün
        gunler[-1]["ders_sn"] = 7200
        sonuc2 = esnek_zincir_hesapla(gunler, hedef_sn=7200, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc2["mevcut_seri"], 5)
        self.assertEqual(sonuc2["bugun_durumu"]["tur"], "tam")

    def test_bronz_gun_seriyi_uzatir_ama_kalkan_sayacini_sifirlar(self):
        # 4 tam + 1 bronz + 3 tam = seri 8 ama kesintisiz 7 tam olmadığı için kalkan 0 kalır
        bas = date(2026, 11, 1)
        sureler = [120, 120, 120, 120, 35, 120, 120, 120]
        bugun = bas + timedelta(days=len(sureler) - 1)
        gunler = _gun_listesi(bas, sureler)

        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=7200, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 8)
        self.assertEqual(sonuc["tam_sayisi"], 7)
        self.assertEqual(sonuc["bronz_sayisi"], 1)
        self.assertEqual(sonuc["kalkan_hakki"], 0)
        self.assertEqual(sonuc["tam_blok_sayaci"], 3)
        self.assertEqual(sonuc["sonraki_kalkana_kalan"], 4)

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
        self.assertEqual(sonuc["kalkan_sayisi"], 1)
        self.assertEqual(sonuc["tam_blok_sayaci"], 1)
        self.assertEqual(sonuc["kilometre_tasi"]["ad"], "Gümüş")
        bos_tarih = (bas + timedelta(days=21)).isoformat()
        kalkan_gun = next(g for g in sonuc["gunler"] if g["tarih"] == bos_tarih)
        self.assertEqual(kalkan_gun["tur"], "kalkan")

    def test_kalkan_bitince_bos_gun_zinciri_kirar(self):
        # 14 gün tam -> 2 kalkan kazanılır; sonraki 2 boş gün 2 kalkanı tüketir;
        # 3. boş günde kalkan bittiği için zincir kırılır, son gün tam olunca seri 1'den başlar.
        bas = date(2026, 10, 1)
        sureler = [60] * 14 + [0, 0, 0, 60]
        bugun = bas + timedelta(days=len(sureler) - 1)
        gunler = _gun_listesi(bas, sureler)

        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=3600, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["en_uzun_seri"], 14)
        self.assertEqual(sonuc["mevcut_seri"], 1)
        self.assertEqual(sonuc["kalkan_hakki"], 0)
        self.assertEqual(sonuc["kullanilan_kalkan"], 2)
        self.assertEqual(sonuc["kalkan_sayisi"], 2)
        kirilan_tarih = (bas + timedelta(days=16)).isoformat()
        kirilan_gun = next(g for g in sonuc["gunler"] if g["tarih"] == kirilan_tarih)
        self.assertEqual(kirilan_gun["tur"], "bos")

    def test_kalkan_yokken_bos_gun_zinciri_kirar(self):
        bas = date(2026, 11, 1)
        gunler = _gun_listesi(bas, [60, 60, 0, 60])
        bugun = bas + timedelta(days=3)
        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=3600, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 1)
        self.assertEqual(sonuc["en_uzun_seri"], 2)

    def test_hedef_kapaliyken_bronz_ve_seri_uretmez(self):
        bas = date(2026, 11, 10)
        bugun = bas + timedelta(days=3)
        gunler = _gun_listesi(bas, [120, 60, 35, 90])
        sonuc = esnek_zincir_hesapla(gunler, hedef_sn=0, bugun_tarih=bugun, kurtarma_sn=1800)
        self.assertEqual(sonuc["mevcut_seri"], 0)
        self.assertEqual(sonuc["en_uzun_seri"], 0)
        self.assertEqual(sonuc["zincir_uzunlugu"], 0)
        self.assertEqual(sonuc["tam_sayisi"], 0)
        self.assertEqual(sonuc["bronz_sayisi"], 0)
        self.assertEqual(sonuc["bugun_durumu"]["tur"], "bos")
        self.assertTrue(all(g["tur"] == "bos" for g in sonuc["gunler"]))

    def test_manuel_kalkan_bos_gunu_korur(self):
        bas = date(2026, 11, 1)
        gunler = _gun_listesi(bas, [60, 0, 60])
        bugun = bas + timedelta(days=2)
        orta_tarih = (bas + timedelta(days=1)).isoformat()

        sonuc = esnek_zincir_hesapla(
            gunler,
            hedef_sn=3600,
            bugun_tarih=bugun,
            kurtarma_sn=1800,
            manuel_kalkanlar={orta_tarih: "kalkan"},
        )
        self.assertEqual(sonuc["mevcut_seri"], 2)
        self.assertEqual(sonuc["kalkan_sayisi"], 1)
        self.assertEqual(sonuc["kullanilan_kalkan"], 1)

    def test_kilometre_taslari(self):
        self.assertEqual((esnek_kilometre_tasi(0)["ad"], esnek_kilometre_tasi(0)["sonraki"]), ("Başlangıç", 7))
        self.assertEqual((esnek_kilometre_tasi(6)["ad"], esnek_kilometre_tasi(6)["sonraki"]), ("Başlangıç", 7))
        self.assertEqual((esnek_kilometre_tasi(7)["ad"], esnek_kilometre_tasi(7)["sonraki"]), ("Haftalık", 14))
        self.assertEqual((esnek_kilometre_tasi(14)["ad"], esnek_kilometre_tasi(14)["sonraki"]), ("Gümüş", 30))
        self.assertEqual((esnek_kilometre_tasi(30)["ad"], esnek_kilometre_tasi(30)["sonraki"]), ("Altın", 60))
        self.assertEqual((esnek_kilometre_tasi(60)["ad"], esnek_kilometre_tasi(60)["sonraki"]), ("Efsane", 100))
        self.assertEqual((esnek_kilometre_tasi(120)["ad"], esnek_kilometre_tasi(120)["sonraki"]), ("Efsane", 365))

    def test_depo_esnek_zincir_tam_bronz_ve_kalkan(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        bugun = date(2026, 11, 20)
        depo = Depo(Path(gecici.name) / "esnek.db", saat=sabit_saat(datetime(2026, 11, 20, 15, 0).timestamp()))

        # 7 gün tam (11-11 .. 11-17) -> 1 kalkan kazanılır;
        # 11-18 boş -> kalkan harcanır (seri 7 korunur);
        # 11-19 bronz (35 dk) -> seri 8; 11-20 tam (60 dk) -> seri 9.
        for offset in range(9, 2, -1):
            gun = bugun - timedelta(days=offset)
            bas = datetime(gun.year, gun.month, gun.day, 10, 0).timestamp()
            oid = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe"), bas)
            depo.oturum_bitisini_guncelle(oid, bas + 3600)

        dun = bugun - timedelta(days=1)
        bas_dun = datetime(dun.year, dun.month, dun.day, 10, 0).timestamp()
        oid_dun = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe"), bas_dun)
        depo.oturum_bitisini_guncelle(oid_dun, bas_dun + 35 * 60)

        bas_bugun = datetime(bugun.year, bugun.month, bugun.day, 10, 0).timestamp()
        oid_bugun = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe"), bas_bugun)
        depo.oturum_bitisini_guncelle(oid_bugun, bas_bugun + 3600)

        durum = depo_esnek_zincir(depo, hedef_sn=3600, bugun=bugun, kurtarma_sn=1800)
        self.assertEqual(durum["mevcut_seri"], 9)
        self.assertEqual(durum["tam_sayisi"], 8)
        self.assertEqual(durum["bronz_sayisi"], 1)
        self.assertEqual(durum["kalkan_sayisi"], 1)
        self.assertEqual(durum["kalkan_hakki"], 0)
        self.assertEqual(durum["kullanilan_kalkan"], 1)


if __name__ == "__main__":
    unittest.main()
