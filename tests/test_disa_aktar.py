"""CSV dışa aktarma testleri."""

import csv
import io
import os
import tempfile
import unittest
from datetime import date, datetime

from heatmap.depo import Depo
from heatmap.disa_aktar import gunluk_csv, oturumlar_csv, ozet_markdown
from heatmap.motor import Durum
from heatmap.ozet import Adlandirici

GUN = date(2026, 11, 20)
GIZLI = "GIZLIBASLIK"


def oku(metin: str) -> list[list[str]]:
    assert metin.startswith("﻿"), "Excel için UTF-8 BOM eksik"
    return list(csv.reader(io.StringIO(metin[1:]), delimiter=";"))


class DisaAktarTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.depo = Depo(os.path.join(self.klasor.name, "t.db"))
        bas = datetime.combine(GUN, datetime.min.time()).timestamp() + 9 * 3600
        for i, (surec, kaynak, baslik, alan, dk, proje) in enumerate([
            ("Code.exe", "pencere", f"{GIZLI}.py", "", 90, "Veri Yapıları"),
            ("brave.exe", "baslik", f"{GIZLI} - YouTube", "youtube.com", 30, ""),
        ]):
            oid = self.depo.oturum_baslat(Durum("ders", surec, kaynak, "", surec, baslik, alan, proje), bas + i * 7200)
            self.depo.oturum_bitisini_guncelle(oid, bas + i * 7200 + dk * 60)
        self.depo.saglik_kaydet(GUN, adim=8200)
        self.adl = Adlandirici({"adlar": {"Code.exe": "VS Code"}, "siteler": {"YouTube": ["youtube.com"]}})

    def tearDown(self):
        self.klasor.cleanup()

    def test_gunluk(self):
        satirlar = oku(gunluk_csv(self.depo, GUN, GUN))
        self.assertEqual(satirlar, [["tarih", "calisma_dk", "adim", "egzersiz_dk", "uyku_dk"],
                                    ["2026-11-20", "120", "8200", "", ""]])

    def test_oturumlar_basliksiz_varsayilan(self):
        metin = oturumlar_csv(self.depo, self.adl, GUN, GUN)
        self.assertNotIn(GIZLI, metin)
        satirlar = oku(metin)
        self.assertEqual(satirlar[0][-1], "kaynak")
        self.assertEqual([(s[2], s[3], s[5], s[6]) for s in satirlar[1:]],
                         [("5400", "ders", "VS Code", ""), ("1800", "ders", "brave.exe", "YouTube")])

    def test_basliklar_istenirse_eklenir(self):
        satirlar = oku(oturumlar_csv(self.depo, self.adl, GUN, GUN, basliklar=True))
        self.assertEqual(satirlar[0][-1], "pencere_basligi")
        self.assertEqual(satirlar[1][-1], f"{GIZLI}.py")

    def test_csv_formul_enjeksiyonu_korumasi(self):
        tehlikeli = [
            '=HYPERLINK("http://ornek.test";"tikla")',
            "+cmd|' /C calc'!A0",
            "-2+3",
            "@SUM(1+1)",
            "\t=1+1",
            "\r=1+1",
        ]
        bas = datetime.combine(GUN, datetime.min.time()).timestamp() + 14 * 3600
        for i, baslik in enumerate(tehlikeli):
            oid = self.depo.oturum_baslat(
                Durum("ders", "brave.exe", "baslik", "", "brave.exe", baslik, "ornek.test", ""),
                bas + i * 300,
            )
            self.depo.oturum_bitisini_guncelle(oid, bas + i * 300 + 60)

        satirlar = oku(oturumlar_csv(self.depo, self.adl, GUN, GUN, basliklar=True))
        # İlk iki oturum normal başlık (koruma eklenmez), sonraki 6'sı tehlikeli önekli.
        self.assertEqual(satirlar[1][-1], f"{GIZLI}.py")
        eklenen_basliklar = [s[-1] for s in satirlar[3:]]
        self.assertEqual(eklenen_basliklar, ["'" + b for b in tehlikeli])

    def test_ozet_markdown_baslik_sizdirmaz_ve_bolumleri_icerir(self):
        md = ozet_markdown(self.depo, self.adl, GUN, GUN)
        self.assertNotIn(GIZLI, md)
        self.assertIn("# Heatmap Çalışma Özeti (2026-11-20 – 2026-11-20)", md)
        self.assertIn("**Toplam çalışma süresi:** 2 sa 0 dk", md)
        self.assertIn("| Veri Yapıları | 1 sa 30 dk | %75 |", md)
        self.assertIn("| VS Code | Uygulama | 1 sa 30 dk | %75 |", md)
        self.assertIn("| YouTube | Site | 30 dk | %25 |", md)
        self.assertIn("| 2026-11-20 | 2 sa 0 dk | 8200 | — | — |", md)


if __name__ == "__main__":
    unittest.main()
