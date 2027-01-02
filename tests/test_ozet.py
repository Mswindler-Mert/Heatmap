"""Okunabilir adlar, site ayırma ve seri hesabı testleri."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta

from heatmap.bulut import gecmis_gunluk_ozetleri_hazirla, gunluk_ozet_verisi_hazirla
from heatmap.depo import Depo
from heatmap.motor import Durum
from heatmap.ozet import (
    BILGISAYAR_DISI, DIGER_WEB, Adlandirici, en_uzun_seri, haftalik_kiyaslama,
    isi_haritasi, proje_hedef_ozeti, saat_gun_matrisi, seri_hesapla, seri_ozeti, seviye,
    zaman_cizelgesi,
)

AYARLAR = {
    "adlar": {"Code.exe": "VS Code", "POWERPNT.EXE": "PowerPoint"},
    "siteler": {"YouTube": ["YouTube"], "GitHub": ["GitHub"], "claude.ai": ["Claude"]},
}


class AdTestleri(unittest.TestCase):
    def setUp(self):
        self.a = Adlandirici(AYARLAR)

    def test_eslesen_surec(self):
        self.assertEqual(self.a.uygulama_adi("code.exe"), "VS Code")   # harf duyarsız
        self.assertEqual(self.a.uygulama_adi("POWERPNT.EXE"), "PowerPoint")

    def test_eslesmeyen_surecte_exe_atilir(self):
        self.assertEqual(self.a.uygulama_adi("Discord.exe"), "Discord")

    def test_bos_surec(self):
        self.assertEqual(self.a.uygulama_adi(""), BILGISAYAR_DISI)

    def test_site_adi(self):
        self.assertEqual(self.a.site_adi("ML Lecture 5 - YouTube"), "YouTube")
        self.assertEqual(self.a.site_adi("Slayt özeti - Claude"), "claude.ai")
        self.assertEqual(self.a.site_adi("Rastgele bir sayfa"), DIGER_WEB)

    def test_birden_cok_site_kelimesinde_sondaki_kazanir(self):
        self.assertEqual(self.a.site_adi("GitHub Tutorial for Beginners - YouTube"), "YouTube")

    def test_etiket_tarayici_ve_uygulama(self):
        tarayici = {"kaynak": "baslik", "uygulama": "brave.exe", "baslik": "Gizli Video Adı - YouTube"}
        uygulama = {"kaynak": "pencere", "uygulama": "Code.exe", "baslik": "gizli_dosya.py"}
        self.assertEqual(self.a.etiket(tarayici), ("YouTube", "site"))
        self.assertEqual(self.a.etiket(uygulama), ("VS Code", "uygulama"))


class KategoriTestleri(unittest.TestCase):
    def test_kategorilere_grupla(self):
        a = Adlandirici({"kategoriler": {"Kod": ["VS Code", "GitHub"], "Video": ["youtube"]}})
        dokum = [{"ad": "VS Code", "sure_sn": 300}, {"ad": "YouTube", "sure_sn": 200},
                 {"ad": "GitHub", "sure_sn": 150}, {"ad": "Discord", "sure_sn": 50}]
        sonuc = a.kategorilere_grupla(dokum)
        self.assertEqual([(g["ad"], g["sure_sn"], g["icerik"]) for g in sonuc], [
            ("Kod", 450, ["VS Code", "GitHub"]),
            ("Video", 200, ["YouTube"]),        # büyük/küçük harf önemsiz
            ("Diğer", 50, ["Discord"]),
        ])

    def test_ornek_ayardaki_kategoriler_gecerli(self):
        from heatmap.ayarlar import ORNEK_DOSYA, _toml_oku
        a = Adlandirici(_toml_oku(ORNEK_DOSYA))
        self.assertEqual(a.kategori("VS Code"), "Kod")
        self.assertEqual(a.kategori("claude.ai"), "Yapay zekâ")
        self.assertEqual(a.kategori("Bilinmeyen Uygulama"), "Diğer")
        self.assertEqual(a.kategori(a.uygulama_adi("POWERPNT.EXE")), "Belge ve not")

    def test_ornek_ayardaki_mobil_ders_uygulamalari(self):
        from heatmap.ayarlar import ORNEK_DOSYA, _toml_oku
        a = Adlandirici(_toml_oku(ORNEK_DOSYA))
        self.assertEqual(a.uygulama_adi("com.samsung.android.app.notes"), "Samsung Notes")
        self.assertEqual(a.kategori("Samsung Notes"), "Belge ve not")
        for paket, beklenen_ad in [
            ("com.adobe.reader", "Adobe Reader"),
            ("com.microsoft.office.onenote", "OneNote"),
            ("md.obsidian", "Obsidian"),
            ("notion.id", "Notion"),
            ("com.goodnotes.android.app", "Goodnotes"),
            ("com.ichi2.anki", "AnkiDroid"),
            ("com.google.android.apps.docs", "Google Docs"),
            ("com.google.android.apps.docs.editors.docs", "Google Docs"),
        ]:
            self.assertEqual(a.uygulama_adi(paket), beklenen_ad)
            self.assertEqual(a.kategori(beklenen_ad), "Belge ve not")


class SeriTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.bugun = date(2026, 11, 16)

    def tearDown(self):
        self.klasor.cleanup()

    def calis(self, gun_once: int, dakika: int):
        """`gun_once` gün önce öğlen başlayan `dakika` dakikalık ders oturumu ekler."""
        bas = datetime.combine(self.bugun - timedelta(days=gun_once), datetime.min.time()).timestamp() + 12 * 3600
        oid = self.depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe", ""), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + dakika * 60)

    def test_ust_uste_gunler(self):
        for gun_once in (0, 1, 2):
            self.calis(gun_once, 130)
        self.calis(4, 130)                       # arada 3 gün önce boş: seri orada kesilir
        self.assertEqual(seri_hesapla(self.depo, 120 * 60, self.bugun), 3)

    def test_bugun_henuz_ulasilmadiysa_seri_bozulmaz(self):
        self.calis(0, 10)                        # bugün daha yolun başı
        self.calis(1, 130)
        self.calis(2, 130)
        self.assertEqual(seri_hesapla(self.depo, 120 * 60, self.bugun), 2)

    def test_hedef_tutmayan_gun_seriyi_keser(self):
        self.calis(1, 30)
        self.calis(2, 130)
        self.assertEqual(seri_hesapla(self.depo, 120 * 60, self.bugun), 0)

    def _tum_seri_hesaplari(self, hedef_sn: int) -> tuple[int, int, int, int]:
        """T-S6: 4 ayrı yerdeki seri hesabı aynı sabit veride birebir aynı sonucu vermeli."""
        return (
            seri_hesapla(self.depo, hedef_sn, self.bugun),
            seri_ozeti(self.depo, hedef_sn, self.bugun)["mevcut_seri"],
            gecmis_gunluk_ozetleri_hazirla(self.depo, hedef_sn, self.bugun)[-1]["streak_days"],
            gunluk_ozet_verisi_hazirla(self.depo, hedef_sn, self.bugun)["streak_days"],
        )

    def test_seri_tutarliligi_dort_yolda_ayni_sonuc(self):
        # T-S6: hedef=0, ara verilmiş seri, bugün hedefin altında ve 400 günlük kesintisiz seri.
        hedef = 3600
        # 1) Bugün hedefin altında (dün + önceki gün dolu -> seri 2)
        self.calis(1, 70)
        self.calis(2, 70)
        self.calis(4, 70)   # arada 3. gün boş
        self.assertEqual(self._tum_seri_hesaplari(hedef), (2, 2, 2, 2))
        # 2) Hedef = 0 -> hepsi 0
        self.assertEqual(self._tum_seri_hesaplari(0), (0, 0, 0, 0))

        # 3) 400 günlük kesintisiz seri (365/371 günlük pencereyi aşar; hepsi 400 vermeli)
        bas_tarih = self.bugun - timedelta(days=399)
        with self.depo._baglan() as vt:
            vt.execute("DELETE FROM oturumlar")
            satirlar = []
            for fark in range(400):
                bas = datetime.combine(bas_tarih + timedelta(days=fark), datetime.min.time()).timestamp() + 12 * 3600
                satirlar.append((bas, bas + 4000, "ders", "pencere", "", "Code.exe", "", None, None))
            vt.executemany(
                "INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, aciklama, uygulama, baslik, alan_adi, proje)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                satirlar,
            )
        self.assertEqual(self._tum_seri_hesaplari(hedef), (400, 400, 400, 400))


class IsiHaritasiTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.bugun = date(2026, 11, 19)  # Perşembe

    def tearDown(self):
        self.klasor.cleanup()

    def oturum(self, gun: date, saat: float, dakika: int):
        bas = datetime.combine(gun, datetime.min.time()).timestamp() + saat * 3600
        oid = self.depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe", ""), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + dakika * 60)

    def test_gece_yarisini_gecen_oturum_iki_gune_bolunur(self):
        dun = self.bugun - timedelta(days=1)
        self.oturum(dun, 23.5, 60)  # 23:30 - 00:30
        gunler = self.depo.gunluk_sureler(dun, self.bugun)
        self.assertEqual([g["ders_sn"] for g in gunler], [1800, 1800])

    def test_isi_haritasi_izgarasi(self):
        self.oturum(self.bugun, 10, 130)
        self.oturum(self.bugun - timedelta(days=1), 10, 125)
        self.oturum(self.bugun - timedelta(days=3), 10, 30)
        v = isi_haritasi(self.depo, 120 * 60, self.bugun)
        self.assertEqual(len(v["gunler"]), 53 * 7)                  # tam ızgara
        self.assertEqual(date.fromisoformat(v["baslangic"]).weekday(), 0)  # Pazartesi'den başlar
        self.assertEqual(sum(g["gelecek"] for g in v["gunler"]), 3)   # Cuma, Cmt, Paz
        self.assertEqual(v["aktif_gun"], 3)
        self.assertEqual(v["hedef_gunu"], 2)
        self.assertEqual(v["en_uzun_seri"], 2)
        bugun_kaydi = next(g for g in v["gunler"] if g["tarih"] == self.bugun.isoformat())
        self.assertEqual(bugun_kaydi["seviye"], 4)

    def test_seviyeler(self):
        self.assertEqual([seviye(s, 7200) for s in (0, 600, 3000, 6000, 7200)], [0, 1, 2, 3, 4])
        self.assertEqual([seviye(s, 0) for s in (0, 600, 3000, 6000, 9000)], [0, 1, 2, 3, 4])

    def test_en_uzun_seri(self):
        gunler = [{"ders_sn": s} for s in (100, 200, 200, 0, 200, 200, 200)]
        self.assertEqual(en_uzun_seri(gunler, 150), 3)


class HaftalikKiyaslamaTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.bugun = date(2026, 11, 19)  # Perşembe (bu hafta Pzt = 16, geçen hafta Pzt = 9)

    def ekle(self, gun: date, saat: float, dakika: int, hukum: str = "ders", proje: str = ""):
        bas = datetime.combine(gun, datetime.min.time()).timestamp() + saat * 3600
        oid = self.depo.oturum_baslat(Durum(hukum, "Code.exe", "pencere", "", "Code.exe", "", "", proje), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + dakika * 60)

    def test_bos_veride_sifir_kiyaslama(self):
        k = haftalik_kiyaslama(self.depo, self.bugun)
        self.assertEqual(k["fark_sn"], 0)
        self.assertEqual(k["degisim_yuzde"], 0)
        self.assertEqual(k["bu_hafta"]["en_uzun_blok_sn"], 0)
        self.assertIsNone(k["bu_hafta"]["en_aktif_proje"])

    def test_gecen_hafta_sifirsa_degisim_yuzde_none(self):
        self.ekle(date(2026, 11, 17), 10.0, 60, proje="Veri Yapıları")
        k = haftalik_kiyaslama(self.depo, self.bugun)
        self.assertIsNone(k["degisim_yuzde"])
        self.assertEqual(k["fark_sn"], 3600)
        self.assertEqual(k["bu_hafta"]["en_aktif_proje"], {"ad": "Veri Yapıları", "sure_sn": 3600})

    def test_kesintisiz_blok_birlesir_ve_yuzde_hesaplanir(self):
        # Geçen hafta: 100 dk toplam, en uzun blok 60 dk, en aktif proje Algoritmalar (60 dk)
        gecen_pzt = date(2026, 11, 9)
        self.ekle(gecen_pzt, 9.0, 60, proje="Algoritmalar")
        self.ekle(gecen_pzt + timedelta(days=1), 14.0, 40, proje="Web")

        # Bu hafta: 150 dk toplam (%50 artış), 30 + 60 dk bitişik blok = 90 dk kesintisiz odak!
        bu_pzt = date(2026, 11, 16)
        self.ekle(bu_pzt, 10.0, 30, proje="Veri Yapıları")
        self.ekle(bu_pzt, 10.5, 60, proje="Veri Yapıları")          # hemen ardışık -> 90 dk blok
        self.ekle(bu_pzt, 11.5, 10, hukum="ders_degil")             # ara veriliyor -> bloğu keser
        self.ekle(bu_pzt + timedelta(days=1), 15.0, 60, proje="")   # etiketsiz, en aktif seçilmemeli

        k = haftalik_kiyaslama(self.depo, self.bugun)
        self.assertEqual(k["gecen_hafta"]["toplam_sn"], 6000)
        self.assertEqual(k["bu_hafta"]["toplam_sn"], 9000)
        self.assertEqual(k["fark_sn"], 3000)
        self.assertEqual(k["degisim_yuzde"], 50)
        self.assertEqual(k["bu_hafta"]["en_uzun_blok_sn"], 5400)
        self.assertEqual(k["gecen_hafta"]["en_uzun_blok_sn"], 3600)
        self.assertEqual(k["blok_fark_sn"], 1800)
        self.assertEqual(k["bu_hafta"]["en_aktif_proje"], {"ad": "Veri Yapıları", "sure_sn": 5400})
        self.assertEqual(k["gecen_hafta"]["en_aktif_proje"], {"ad": "Algoritmalar", "sure_sn": 3600})

    def test_arayuz_kiyasi_ayni_gune_kadardir(self):
        self.ekle(date(2026, 11, 10), 10.0, 60)   # Geçen hafta salı
        self.ekle(date(2026, 11, 14), 10.0, 300)  # Geçen hafta cumartesi: bugün perşembe, sayılmamalı
        self.ekle(date(2026, 11, 17), 10.0, 90)
        k = haftalik_kiyaslama(self.depo, self.bugun)
        self.assertEqual((k["gecen_ayni_gun_sn"], k["ayni_gun_fark_sn"], k["ayni_gun_degisim_yuzde"]), (3600, 1800, 50))
        self.assertEqual(k["fark_sn"], 5400 - 21600)   # Eski alanın anlamı değişmedi


class SaatGunMatrisiTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.bugun = date(2026, 11, 19)  # Perşembe (weekday=3)

    def ekle(self, gun: date, saat: float, dakika: int, hukum: str = "ders"):
        bas = datetime.combine(gun, datetime.min.time()).timestamp() + saat * 3600
        oid = self.depo.oturum_baslat(Durum(hukum, "Code.exe", "pencere", "", "Code.exe", ""), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + dakika * 60)

    def test_bos_veride_matris_sifir(self):
        m = saat_gun_matrisi(self.depo, self.bugun, gun_sayisi=30)
        self.assertEqual(len(m["satirlar"]), 7)
        self.assertTrue(all(len(s["dilimler"]) == 12 for s in m["satirlar"]))
        self.assertIsNone(m["en_verimli_aralik"])
        self.assertIsNone(m["en_verimli_gun"])
        self.assertEqual(m["toplam_sn"], 0)

    def test_en_verimli_aralik_ve_saat_siniri_bolunmesi(self):
        # Salı (2026-11-17): 21:00–23:00 arası 110 dk odak + Perşembe 09:30–10:30 (iki dilime bölünür)
        sali = date(2026, 11, 17)
        self.ekle(sali, 21.0, 110)
        self.ekle(self.bugun, 9.5, 60)  # 09:30–10:30 -> 08–10 dilimine 30 dk, 10–12 dilimine 30 dk
        self.ekle(sali, 14.0, 45, hukum="ders_degil")  # çalışma dışı sayılmaz

        m = saat_gun_matrisi(self.depo, self.bugun, gun_sayisi=7)
        self.assertEqual(m["en_verimli_aralik"]["etiket"], "21:00–23:00")
        self.assertEqual(m["en_verimli_aralik"]["ders_sn"], 6600)
        self.assertEqual(m["en_verimli_gun"], "Sal")
        self.assertEqual(m["en_yogun_hucre"], {"gun_adi": "Sal", "aralik": "20:00–22:00", "ders_sn": 3600})

        per_satir = m["satirlar"][3]  # Perşembe
        self.assertEqual(per_satir["dilimler"][4]["ders_sn"], 1800)  # 08:00–10:00
        self.assertEqual(per_satir["dilimler"][5]["ders_sn"], 1800)  # 10:00–12:00
        self.assertEqual(m["satirlar"][1]["dilimler"][10]["seviye"], 4)  # Salı 20–22 maksimum


class SeriOzetiVeManuelCalismaTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.bugun = date(2026, 11, 16)  # Pazartesi; bu ay 16 gün geçti, Kasım 30 gün

    def test_seri_ozeti_ve_aylik_oran(self):
        # Geçmişte 3 günlük uzun seri
        for gun in (date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)):
            self.depo.manuel_oturum_ekle(gun, 130)
        # Güncel 2 günlük seri (dün + bugün)
        self.depo.manuel_oturum_ekle(date(2026, 11, 15), 120)
        self.depo.manuel_oturum_ekle(self.bugun, 125)

        o = seri_ozeti(self.depo, 120 * 60, self.bugun)
        self.assertEqual(o["mevcut_seri"], 2)
        self.assertEqual(o["en_uzun_seri"], 3)
        self.assertTrue(o["bugun_hedefe_ulasildi"])
        self.assertEqual(o["bu_ay"]["hedeflenen_gun"], 16)
        self.assertEqual(o["bu_ay"]["ay_toplam_gun"], 30)
        self.assertEqual(o["bu_ay"]["tamamlanan_gun"], 5)
        self.assertAlmostEqual(o["bu_ay"]["oran"], round(5 / 16, 3))

        kapali = seri_ozeti(self.depo, 0, self.bugun)
        self.assertEqual(kapali["mevcut_seri"], 0)
        self.assertEqual(kapali["bu_ay"]["oran"], 0.0)

    def test_manuel_oturum_tum_hesaplara_dahil_ve_cakismaz(self):
        # Bilgisayar oturumu 10:00–11:00
        bas = datetime(2026, 11, 16, 10, 0).timestamp()
        oid = self.depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe", ""), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + 3600)

        # Aynı güne iki manuel oturum (çakışmadan yerleşir ve gün sınırını aşmaz)
        m1 = self.depo.manuel_oturum_ekle(self.bugun, 60, proje="Veri Yapıları", not_metni="Kütüphane defter")
        m2 = self.depo.manuel_oturum_ekle(self.bugun, 30, proje="Veri Yapıları", baslangic_saat="14:00")
        gun_bas, gun_bit = self.depo.gun_araligi(self.bugun)
        for m in (m1, m2):
            self.assertEqual(m["kaynak"], "manuel")
            self.assertGreaterEqual(m["baslangic"], gun_bas)
            self.assertLessEqual(m["bitis"], gun_bit)
        self.assertTrue(m1["bitis"] <= bas or m1["baslangic"] >= bas + 3600)

        # Özet / ısı haritası / döküm / proje hedefi hesaplarına tam dahil olmalı
        self.assertEqual(self.depo.ders_suresi(gun_bas, gun_bit), (60 + 60 + 30) * 60)
        isi = isi_haritasi(self.depo, 120 * 60, self.bugun)
        self.assertEqual(isi["hedef_gunu"], 1)
        dokum = self.depo.uygulama_dokumu(gun_bas, gun_bit, Adlandirici({}).etiket)
        self.assertEqual({d["ad"]: d["sure_sn"] for d in dokum}[BILGISAYAR_DISI], 90 * 60)
        self.depo.proje_hedef_guncelle("Veri Yapıları", 120, None)
        hedefler = proje_hedef_ozeti(self.depo, self.bugun)
        self.assertEqual(hedefler[0]["bu_hafta_sn"], 90 * 60)

        # Yalnızca manuel oturum silinebilir
        self.assertFalse(self.depo.manuel_oturum_sil(oid))
        self.assertTrue(self.depo.manuel_oturum_sil(m2["id"]))
        self.assertEqual(self.depo.ders_suresi(gun_bas, gun_bit), 120 * 60)


class ZamanCizelgesiMobilTestleri(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.depo = Depo(os.path.join(self.klasor.name, "test.db"))
        self.gun = date(2026, 11, 20)
        self.adl = Adlandirici({
            "adlar": {
                "Code.exe": "VS Code",
                "com.samsung.android.app.notes": "Samsung Notes",
            },
        })

    def test_pc_ve_tablet_cakismasinda_birlesik_toplam_ve_alanlar(self):
        gizli_baslik = "COKGIZLI_DOSYA_ADI.py"
        # Bilgisayar: 14:00–15:00 (60 dk)
        pc_bas = datetime(2026, 11, 20, 14, 0).timestamp()
        pc_id = self.depo.oturum_baslat(
            Durum("ders", "Code.exe", "pencere", "Gizli masaüstü açıklaması", "Code.exe", gizli_baslik),
            pc_bas,
        )
        self.depo.oturum_bitisini_guncelle(pc_id, pc_bas + 60 * 60)

        # Tablet: 14:40–15:20 (40 dk) -> PC ile 20 dk çakışır, birleşim 80 dk (4800 sn) olmalı
        tab_bas = datetime(2026, 11, 20, 14, 40).timestamp()
        tab_bit = datetime(2026, 11, 20, 15, 20).timestamp()
        self.depo.mobil_oturum_yaz([{
            "dis_kimlik": "mobil:" + "a" * 64,
            "kaynak": "tablet",
            "uygulama": "com.samsung.android.app.notes",
            "cihaz_adi": "Galaxy Tab S9",
            "baslangic": tab_bas,
            "bitis": tab_bit,
        }])

        c = zaman_cizelgesi(self.depo, self.adl, self.gun)
        self.assertEqual(c["toplam_sn"]["ders"], 4800)
        self.assertNotIn(gizli_baslik, json.dumps(c, ensure_ascii=False))
        self.assertNotIn("Gizli masaüstü açıklaması", json.dumps(c, ensure_ascii=False))

        pc_parca = next(p for p in c["parcalar"] if p["kaynak"] == "pencere")
        tab_parca = next(p for p in c["parcalar"] if p["kaynak"] == "tablet")
        self.assertNotIn("cihaz", pc_parca)
        self.assertEqual(tab_parca["ad"], "Samsung Notes")
        self.assertEqual(tab_parca["cihaz"], "Galaxy Tab S9")
        self.assertEqual(tab_parca["hukum"], "ders")

        # Tablet oturumu "çalışma değil" olarak düzeltilirse toplam 60 dk'ya (3600 sn) düşer
        self.depo.oturum_duzelt(tab_parca["id"], "ders_degil")
        c2 = zaman_cizelgesi(self.depo, self.adl, self.gun)
        self.assertEqual(c2["toplam_sn"]["ders"], 3600)
        self.assertEqual(c2["toplam_sn"]["ders_degil"], 2400)
        tab_parca2 = next(p for p in c2["parcalar"] if p["kaynak"] == "tablet")
        self.assertEqual(tab_parca2["hukum"], "ders_degil")
        self.assertTrue(tab_parca2["duzeltildi"])

    def test_gun_baslangici_0400_ve_gece_gecen_oturumlar(self):
        depo_04 = Depo(os.path.join(self.klasor.name, "gun04.db"), gun_baslangici="04:00")
        gun = date(2026, 11, 20)
        onceki = date(2026, 11, 19)

        # Bilgisayar: 20 Kasım 03:30–04:30 (04:00 gün sınırını keser)
        pc_bas = datetime(2026, 11, 20, 3, 30).timestamp()
        pc_id = depo_04.oturum_baslat(
            Durum("ders", "Code.exe", "pencere", "", "Code.exe", "gizli.py"),
            pc_bas,
        )
        depo_04.oturum_bitisini_guncelle(pc_id, pc_bas + 60 * 60)

        # Tablet: 20 Kasım 04:10–04:40 (PC ile 04:10–04:30 arası 20 dk çakışır)
        depo_04.mobil_oturum_yaz([{
            "dis_kimlik": "mobil:" + "c" * 64,
            "kaynak": "tablet",
            "uygulama": "com.samsung.android.app.notes",
            "cihaz_adi": "Galaxy Tab S9",
            "baslangic": datetime(2026, 11, 20, 4, 10).timestamp(),
            "bitis": datetime(2026, 11, 20, 4, 40).timestamp(),
        }])

        # 20 Kasım (04:00–04:00): PC 04:00–04:30 + Tablet 04:10–04:40 -> birleşim 40 dk (2400 sn)
        c_gun = zaman_cizelgesi(depo_04, self.adl, gun)
        self.assertEqual(c_gun["gun_baslangici_dk"], 240)
        self.assertEqual(c_gun["toplam_sn"]["ders"], 2400)
        pc_parca = next(p for p in c_gun["parcalar"] if p["kaynak"] == "pencere")
        tab_parca = next(p for p in c_gun["parcalar"] if p["kaynak"] == "tablet")
        self.assertEqual((pc_parca["bas_dk"], pc_parca["bit_dk"]), (0.0, 30.0))
        self.assertEqual((tab_parca["bas_dk"], tab_parca["bit_dk"]), (10.0, 40.0))
        self.assertNotIn("cihaz", pc_parca)

        # 19 Kasım (04:00–04:00): yalnızca PC 03:30–04:00 (30 dk = 1800 sn)
        c_onceki = zaman_cizelgesi(depo_04, self.adl, onceki)
        self.assertEqual(c_onceki["toplam_sn"]["ders"], 1800)
        self.assertEqual(len(c_onceki["parcalar"]), 1)
        self.assertEqual(c_onceki["parcalar"][0]["kaynak"], "pencere")

    def test_yalnizca_tek_tablet_oturumu_ve_telefon_kaynagi(self):
        # Yalnızca 1 tane 20 dakikalık tablet oturumu (hiç PC oturumu yok)
        tab_bas = datetime(2026, 11, 20, 14, 10).timestamp()
        self.depo.mobil_oturum_yaz([{
            "dis_kimlik": "mobil:" + "d" * 64,
            "kaynak": "tablet",
            "uygulama": "com.samsung.android.app.notes",
            "cihaz_adi": "Galaxy Tab S9",
            "baslangic": tab_bas,
            "bitis": tab_bas + 20 * 60,
        }])

        c = zaman_cizelgesi(self.depo, self.adl, self.gun)
        self.assertEqual(len(c["parcalar"]), 1)
        self.assertEqual(c["toplam_sn"]["ders"], 1200)
        p = c["parcalar"][0]
        self.assertEqual(p["kaynak"], "tablet")
        self.assertEqual(p["cihaz"], "Galaxy Tab S9")
        self.assertEqual((p["bas_dk"], p["bit_dk"]), (14 * 60 + 10, 14 * 60 + 30))

        # Telefon kaynağı da `cihaz` alanıyla döner ve birleşik toplama katılır
        tel_bas = datetime(2026, 11, 21, 9, 0).timestamp()
        self.depo.mobil_oturum_yaz([{
            "dis_kimlik": "mobil:" + "e" * 64,
            "kaynak": "telefon",
            "uygulama": "com.ichi2.anki",
            "cihaz_adi": "Galaxy S24",
            "baslangic": tel_bas,
            "bitis": tel_bas + 15 * 60,
        }])
        c_tel = zaman_cizelgesi(self.depo, self.adl, date(2026, 11, 21))
        self.assertEqual(c_tel["toplam_sn"]["ders"], 900)
        self.assertEqual(c_tel["parcalar"][0]["kaynak"], "telefon")
        self.assertEqual(c_tel["parcalar"][0]["cihaz"], "Galaxy S24")


if __name__ == "__main__":
    unittest.main()
