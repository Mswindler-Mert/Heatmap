"""Çift saymama testleri: çalışma süresi = zaman aralıklarının BİRLEŞİMİ (Heatmap Mobil, Aşama 1).

Bilgisayar ve tablet aynı dakikada "çalışma" görünse bile o dakika bir kez sayılmalı; seri, zincir,
hedef, bulut özeti ve yarış skoru bu birleşik süreyi kullanır (hepsi depo fonksiyonlarından beslenir).
"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, time as dt_time, timedelta
from pathlib import Path

from heatmap.checkpaper import aktif_pc_mi
from heatmap.depo import Depo, ders_parcalari
from heatmap.motor import Durum
from heatmap.sema import GOCLER, GUNCEL_SURUM, semayi_guncelle, surumu_oku
from tests.yardimci import sabit_saat

DK = 60


def satir(kimlik, kaynak, bas_dk, bit_dk):
    """Saf fonksiyon testleri için dakika cinsinden oturum satırı (0. dakika = 0 epoch)."""
    return {"id": kimlik, "kaynak": kaynak, "baslangic": bas_dk * DK, "bitis": bit_dk * DK}


def toplam_dk(parcalar):
    return sum(bit - bas for _, bas, bit in parcalar) / DK


class SafBirlesimTesti(unittest.TestCase):
    """depo.ders_parcalari: veritabanı olmadan, saf aralık hesabı."""

    def test_ornek_80_dakika(self):
        # Bilgisayar 14:00-15:00 + tablet 14:40-15:20 = 80 dk (aynı 20 dk iki kez sayılmaz)
        parcalar = ders_parcalari([satir(1, "pencere", 840, 900), satir(2, "tablet", 880, 920)], 0, 2000 * DK)
        self.assertEqual(toplam_dk(parcalar), 80)
        tablet = [(b / DK, s / DK) for r, b, s in parcalar if r["id"] == 2]
        self.assertEqual(tablet, [(900, 920)])   # Tabletin yalnızca yeni kalan kısmı

    def test_bilgisayar_tabletin_ortasinda(self):
        # Tablet 13:00-16:00, bilgisayar 14:00-15:00 → tablet iki parçaya bölünür, toplam 180 dk
        parcalar = ders_parcalari([satir(1, "tablet", 780, 960), satir(2, "baslik", 840, 900)], 0, 2000 * DK)
        self.assertEqual(toplam_dk(parcalar), 180)
        tablet = sorted((b / DK, s / DK) for r, b, s in parcalar if r["id"] == 1)
        self.assertEqual(tablet, [(780, 840), (900, 960)])

    def test_tamamen_icerde_kalan_tablet_hic_sayilmaz(self):
        parcalar = ders_parcalari([satir(1, "pencere", 0, 120), satir(2, "tablet", 30, 60)], 0, 1000 * DK)
        self.assertEqual(toplam_dk(parcalar), 120)
        self.assertNotIn(2, [r["id"] for r, _, _ in parcalar])

    def test_iki_tablet_ayni_anda(self):
        # Telefon ve tablet aynı anda açık: 10-40 ve 20-50 → 40 dk
        parcalar = ders_parcalari([satir(1, "tablet", 10, 40), satir(2, "telefon", 20, 50)], 0, 1000 * DK)
        self.assertEqual(toplam_dk(parcalar), 40)

    def test_manuel_bilgisayardan_sonra_tabletten_once_sayilir(self):
        # Bilgisayar 0-30, manuel 20-60, tablet 50-80: manuel 30-60, tablet 60-80 → toplam 80
        parcalar = ders_parcalari(
            [satir(1, "tablet", 50, 80), satir(2, "manuel", 20, 60), satir(3, "pencere", 0, 30)], 0, 1000 * DK)
        self.assertEqual(toplam_dk(parcalar), 80)
        dagilim = {}
        for r, bas, bit in parcalar:
            dagilim[r["kaynak"]] = dagilim.get(r["kaynak"], 0) + (bit - bas) / DK
        self.assertEqual(dagilim, {"pencere": 30, "manuel": 30, "tablet": 20})

    def test_aralik_disina_tasan_kirpilir(self):
        parcalar = ders_parcalari([satir(1, "pencere", 0, 100), satir(2, "tablet", 90, 200)], 50 * DK, 150 * DK)
        self.assertEqual(toplam_dk(parcalar), 100)   # 50-150 aralığının tamamı

    def test_cakismasiz_bilgisayar_oturumlari_aynen_kalir(self):
        # Eski davranış: hiç çakışma yoksa her oturum kendi süresiyle sayılır
        satirlar = [satir(i, "pencere", i * 10, i * 10 + 7) for i in range(50)]
        parcalar = ders_parcalari(satirlar, 0, 10_000 * DK)
        self.assertEqual(len(parcalar), 50)
        self.assertEqual(toplam_dk(parcalar), 50 * 7)

    def test_bircok_bilgisayar_oturumunu_kesen_uzun_tablet(self):
        # Bilgisayar 0-10, 20-30, 40-50; tablet 5-45 → tablet 10-20 ve 30-40 → toplam 50
        satirlar = [satir(1, "pencere", 0, 10), satir(2, "pencere", 20, 30), satir(3, "pencere", 40, 50),
                    satir(4, "tablet", 5, 45)]
        parcalar = ders_parcalari(satirlar, 0, 1000 * DK)
        self.assertEqual(toplam_dk(parcalar), 50)
        tablet = sorted((b / DK, s / DK) for r, b, s in parcalar if r["id"] == 4)
        self.assertEqual(tablet, [(10, 20), (30, 40)])


class DepoBirlesimTesti(unittest.TestCase):
    """Gerçek (geçici) veritabanıyla: bütün süre fonksiyonları birleşimi kullanıyor mu?"""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.depo = Depo(Path(gecici.name) / "birlesim.db", saat=sabit_saat())
        self.bugun = self.depo.bugun()
        self.gun_bas, self.gun_bit = self.depo.gun_araligi(self.bugun)

    def saat(self, saat, dakika=0):
        """Bugünün belirtilen duvar saati (epoch). Gün sınırı varsayılan 00:00; sabit saat 14:30."""
        return datetime.combine(self.bugun, dt_time(saat, dakika)).timestamp()

    def pc_ekle(self, bas, bit, uygulama="Code.exe", kaynak="pencere"):
        oid = self.depo.oturum_baslat(Durum("ders", uygulama, kaynak, "", uygulama, "x", ""), bas)
        self.depo.oturum_bitisini_guncelle(oid, bit)
        return oid

    def tablet_ekle(self, kimlik, bas, bit, paket="com.samsung.android.app.notes", kaynak="tablet"):
        return self.depo.mobil_oturum_yaz([{"dis_kimlik": kimlik, "kaynak": kaynak, "uygulama": paket,
                                            "cihaz_adi": "Galaxy Tab", "baslangic": bas, "bitis": bit}])

    def ornek_kur(self):
        self.pc_ekle(self.saat(10), self.saat(11))
        self.tablet_ekle("a" * 64, self.saat(10, 40), self.saat(11, 20))

    def test_ders_suresi_ve_oturum_sayisi(self):
        self.ornek_kur()
        self.assertEqual(self.depo.ders_suresi(self.gun_bas, self.gun_bit), 80 * DK)
        self.assertEqual(self.depo.aralik_ders_ozeti(self.gun_bas, self.gun_bit), (80 * DK, 2))

    def test_gunluk_sureler_birlesik(self):
        self.ornek_kur()
        gunler = self.depo.gunluk_sureler(self.bugun - timedelta(days=1), self.bugun)
        self.assertEqual(gunler[-1], {"tarih": self.bugun.isoformat(), "ders_sn": 80 * DK})
        self.assertEqual(gunler[0]["ders_sn"], 0)

    def test_saatlik_dagilim_birlesik(self):
        self.ornek_kur()
        saatlik = {s["saat"]: s["ders_sn"] for s in self.depo.saatlik_dagilim(self.bugun, self.bugun)}
        self.assertEqual(saatlik[10], 60 * DK)
        self.assertEqual(saatlik[11], 20 * DK)
        self.assertEqual(sum(saatlik.values()), 80 * DK)

    def test_uygulama_dokumunde_cakisma_bilgisayara_yazilir(self):
        self.ornek_kur()
        dokum = {d["ad"]: d["sure_sn"] for d in self.depo.uygulama_dokumu(self.gun_bas, self.gun_bit)}
        self.assertEqual(dokum, {"Code.exe": 60 * DK, "com.samsung.android.app.notes": 20 * DK})

    def test_proje_dokumu_ve_gunluk_proje_sureleri(self):
        oid = self.pc_ekle(self.saat(10), self.saat(11))
        self.depo.oturum_proje_guncelle(oid, "Fizik")
        self.tablet_ekle("b" * 64, self.saat(10, 40), self.saat(11, 20))
        toplam = sum(p["sure_sn"] for p in self.depo.proje_dokumu(self.gun_bas, self.gun_bit))
        self.assertEqual(toplam, 80 * DK)
        gunluk = self.depo.gunluk_proje_sureleri(self.bugun, self.bugun)[self.bugun.isoformat()]
        self.assertEqual(sum(gunluk.values()), 80 * DK)
        self.assertEqual(gunluk["Fizik"], 60 * DK)

    def test_en_uzun_blok_cihazlar_arasi_birlesir(self):
        self.ornek_kur()
        self.assertEqual(self.depo.en_uzun_ders_blogu(self.gun_bas, self.gun_bit), 80 * DK)

    def test_tekrar_ice_aktarma_kopya_acmaz_duzeltmeyi_korur(self):
        self.tablet_ekle("c" * 64, self.saat(9), self.saat(9, 10))
        [oturum] = self.depo.oturumlari_getir(self.gun_bas, self.gun_bit)
        self.depo.oturum_duzelt(oturum["id"], "ders_degil")   # Kullanıcı "çalışma değil" dedi
        self.depo.oturum_proje_guncelle(oturum["id"], "Matematik")
        # Süren oturum: aynı kimlik daha uzun bitişle yeniden gelir
        self.tablet_ekle("c" * 64, self.saat(9), self.saat(9, 30))
        oturumlar = self.depo.oturumlari_getir(self.gun_bas, self.gun_bit)
        self.assertEqual(len(oturumlar), 1)
        self.assertEqual(oturumlar[0]["bitis"], self.saat(9, 30))
        self.assertEqual(oturumlar[0]["duzeltme"], "ders_degil")
        self.assertEqual(oturumlar[0]["proje"], "Matematik")
        self.assertEqual(oturumlar[0]["kaynak"], "tablet")
        self.assertIsNone(oturumlar[0]["baslik"])
        # Düzeltilmiş tablet oturumu süreye girmez
        self.assertEqual(self.depo.ders_suresi(self.gun_bas, self.gun_bit), 0)

    def test_eski_kopya_bitisi_geri_almaz(self):
        # Aynı toplu istekte (ya da gecikmeli eşitlemede) kısa bitişli eski kopya sonra gelirse
        self.depo.mobil_oturum_yaz([
            {"dis_kimlik": "9" * 64, "kaynak": "tablet", "uygulama": "x.y", "baslangic": self.saat(8),
             "bitis": self.saat(8, 40)},
            {"dis_kimlik": "9" * 64, "kaynak": "tablet", "uygulama": "x.y", "baslangic": self.saat(8),
             "bitis": self.saat(8, 10)},
        ])
        [oturum] = self.depo.oturumlari_getir(self.gun_bas, self.gun_bit)
        self.assertEqual(oturum["bitis"], self.saat(8, 40))
        self.assertEqual(self.depo.ders_suresi(self.gun_bas, self.gun_bit), 40 * DK)

    def test_gecersiz_mobil_oturum_reddedilir(self):
        for bozuk in ({"kaynak": "pencere"}, {"dis_kimlik": ""}, {"bitis": self.saat(8)},
                      {"bitis": float("inf")}, {"baslangic": float("-inf")}, {"bitis": float("nan")},
                      {"bitis": self.saat(8) + 6 * 3600 + 1}):
            kayit = {"dis_kimlik": "d" * 64, "kaynak": "tablet", "uygulama": "x.y",
                     "baslangic": self.saat(8), "bitis": self.saat(9), **bozuk}
            with self.assertRaises(ValueError):
                self.depo.mobil_oturum_yaz([kayit])
        self.assertEqual(self.depo.oturumlari_getir(self.gun_bas, self.gun_bit), [])
        self.assertEqual(self.depo.mobil_oturum_yaz([]), 0)

    def test_uzun_odak_bildirimi_tableti_saymaz(self):
        self.tablet_ekle("e" * 64, self.saat(8), self.saat(9))
        self.assertIsNone(self.depo.son_tamamlanan_ders_blogu(self.bugun))
        self.pc_ekle(self.saat(10), self.saat(10, 30))
        blok = self.depo.son_tamamlanan_ders_blogu(self.bugun)
        self.assertEqual(blok["sure_sn"], 30 * DK)

    def test_tablet_checkpaper_a_pc_kullanimi_diye_gitmez(self):
        self.tablet_ekle("f" * 64, self.saat(8), self.saat(9))
        self.tablet_ekle("0" * 64, self.saat(9), self.saat(9, 5), kaynak="telefon")
        satirlar = self.depo.checkpaper_oturumlari(0)
        self.assertEqual(len(satirlar), 2)
        self.assertFalse(any(aktif_pc_mi(s) for s in satirlar))


class SemaV9Testi(unittest.TestCase):
    """oturumlar.dis_kimlik taşıması: v7, v8 (main) ve v8 (eski mobil dal) veritabanları."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.db = Path(gecici.name) / "eski.db"
        self.yedekler = Path(gecici.name) / "yedek"

    def oturum_ekle(self):
        with closing(sqlite3.connect(self.db)) as vt:
            vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak) VALUES (1, 2, 'ders', 'pencere')")
            vt.commit()

    def guncel_mi(self):
        with closing(sqlite3.connect(self.db)) as vt:
            self.assertEqual(surumu_oku(vt), GUNCEL_SURUM)
            sutunlar = {s[1] for s in vt.execute("PRAGMA table_info(oturumlar)")}
            self.assertIn("dis_kimlik", sutunlar)
            self.assertEqual(vt.execute("SELECT COUNT(*) FROM oturumlar").fetchone()[0], 1)
            # Bilgisayar oturumlarında NULL: birden çok NULL dizine takılmaz
            vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak) VALUES (3, 4, 'ders', 'pencere')")
            vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, dis_kimlik)"
                       " VALUES (5, 6, 'ders', 'tablet', 'k1')")
            with self.assertRaises(sqlite3.IntegrityError):
                vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, dis_kimlik)"
                           " VALUES (7, 8, 'ders', 'tablet', 'k1')")
        self.assertEqual(semayi_guncelle(self.db), [])   # İkinci açılışta hiçbir taşıma çalışmaz

    def test_v7_den_gecis(self):
        semayi_guncelle(self.db, gocler=GOCLER[:7])
        self.oturum_ekle()
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), list(range(8, GUNCEL_SURUM + 1)))
        self.guncel_mi()

    def test_main_v8_den_gecis_sutunu_ekler(self):
        semayi_guncelle(self.db, gocler=GOCLER[:8])   # main'deki v8 adımı boştu: sütun yok
        self.oturum_ekle()
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), list(range(9, GUNCEL_SURUM + 1)))
        self.guncel_mi()

    def test_mobil_dal_v8_den_gecis_hata_vermez(self):
        # Eski mobil dal sütunu ve dizini "8" numarasıyla eklemişti
        semayi_guncelle(self.db, gocler=GOCLER[:7])
        with closing(sqlite3.connect(self.db)) as vt:
            vt.execute("ALTER TABLE oturumlar ADD COLUMN dis_kimlik TEXT")
            vt.execute("CREATE UNIQUE INDEX oturumlar_dis_kimlik"
                       " ON oturumlar (dis_kimlik) WHERE dis_kimlik IS NOT NULL")
            vt.execute("PRAGMA user_version = 8")
            vt.commit()
        self.oturum_ekle()
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), list(range(9, GUNCEL_SURUM + 1)))
        self.guncel_mi()


if __name__ == "__main__":
    unittest.main()
