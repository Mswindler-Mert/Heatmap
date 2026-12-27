"""CheckPaper: gönderildikten sonra yapılan düzeltmelerin buluta yansıması.

Ağ kullanılmaz; `sessions` tablosunu taklit eden bellek içi sunucu ve sabit saat kullanılır.
"""

from __future__ import annotations

from pathlib import Path
import random
import tempfile
import threading
import unittest
from unittest import mock

from heatmap import checkpaper
from heatmap.bulut import BulutIstemci
from heatmap.checkpaper import CheckPaperSenkron, gonderilecek_bloklar, oturum_satiri
from heatmap.depo import Depo
from heatmap.sinyal import DERS, DERS_DEGIL
from tests.test_bulut import ORNEK_ANON, ORNEK_URL
from tests.test_checkpaper import CIHAZ_UUID_1, CIHAZ_UUID_2, _CheckPaperSunucu, _oturum_ekle
from tests.test_gun import D18, an


class DuzeltmeYansitmaTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(kok / "t.db", saat=lambda: self.simdi)
        self.sunucu = _CheckPaperSunucu()
        self.istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, kok / "oturum.json",
                                    http_acici=self.sunucu, saat_kaynagi=lambda: self.simdi)
        self.istemci.giris_yap("mert@ornek.com", "dogrusifre")
        self.cp = CheckPaperSenkron(self.istemci, self.depo, kok / "cp.json", pc_adi="PC")

    # --- yardımcılar ---
    def _esitle(self, acik: int | None = None) -> list[str]:
        """Bir tur eşitler, başarılı olduğunu doğrular ve `sessions` isteklerinin yöntemlerini döndürür."""
        self.sunucu.istekler.clear()
        self.assertTrue(self.cp.esitle(self.simdi, acik)["tamam"])
        return self._yontemler()

    def _yontemler(self) -> list[str]:
        return [i["yontem"] for i in self.sunucu.istekler if "/rest/v1/sessions" in i["url"]]

    def _bulut(self) -> list[tuple[str, str, str]]:
        """Buluttaki satırlar: (kategori, başlangıç, bitiş), zaman sırasıyla."""
        return sorted(((s["kategori"], s["baslangic"], s["bitis"]) for s in self.sunucu.cp_tablo().values()),
                      key=lambda s: s[1:])

    def _satir(self, kategori: str, bas: float, bit: float) -> tuple[str, str, str]:
        return kategori, checkpaper._iso(bas), checkpaper._iso(bit)

    def _ekle(self, bas: tuple[int, int], bit: tuple[int, int], hukum: str = DERS, **ek) -> int:
        return _oturum_ekle(self.depo, an(D18, *bas), an(D18, *bit), hukum=hukum, **ek)

    def _cihaz_kimligi_yaz(self, cihaz: str, bas: float, bit: float) -> None:
        self.sunucu.cp_oturumlar.append(oturum_satiri(cihaz, checkpaper.Blok("ders", None, bas, bit)))

    # --- testler ---
    def test_duzeltilen_blok_yeni_kategoriyle_yazilir_eskisi_sonra_silinir(self):
        oid = self._ekle((9, 0), (10, 0))
        self._ekle((11, 0), (12, 0))
        self._esitle()
        ders_11 = self._satir("ders", an(D18, 11, 0), an(D18, 12, 0))
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 9, 0), an(D18, 10, 0)), ders_11])

        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        yontemler = self._esitle()
        self.assertEqual(self._bulut(), [self._satir("diger", an(D18, 9, 0), an(D18, 10, 0)), ders_11])
        self.assertLess(yontemler.index("POST"), yontemler.index("DELETE"))

        self.depo.oturum_duzelt(oid, None)   # Düzeltme geri alınınca eski hâline döner
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 9, 0), an(D18, 10, 0)), ders_11])

    def test_duzeltme_bloklari_birlestirir_ve_boler(self):
        self._ekle((9, 0), (10, 0))
        orta = self._ekle((10, 0), (10, 20), DERS_DEGIL)
        self._ekle((10, 20), (11, 0))
        self._esitle()
        ayri = self._bulut()
        self.assertEqual([s[0] for s in ayri], ["ders", "diger", "ders"])

        self.depo.oturum_duzelt(orta, DERS)
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 9, 0), an(D18, 11, 0))])

        self.depo.oturum_duzelt(orta, None)
        self._esitle()
        self.assertEqual(self._bulut(), ayri)

    def test_geriye_birlesen_duzeltme_sonrasi_cift_satir_olmaz(self):
        self._ekle((8, 0), (8, 30))
        orta = self._ekle((8, 30), (9, 0), DERS_DEGIL)
        self._ekle((9, 0), (10, 0))
        self._esitle()

        self.depo.oturum_duzelt(orta, DERS)
        self._esitle()
        self._ekle((10, 0), (10, 30))
        self._esitle()
        self.assertEqual(self._esitle(), [])
        self.assertEqual(self._esitle(), [])
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 8, 0), an(D18, 10, 30))])

    def test_tek_kayit_kamera_ders_degil_yapilinca_buluttan_silinir(self):
        kamera = self._ekle((11, 0), (12, 0), kaynak="kamera", uygulama="")
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 11, 0), an(D18, 12, 0))])

        self.depo.oturum_duzelt(kamera, DERS_DEGIL)
        self._esitle()
        self.assertEqual(self._bulut(), [])
        self.assertEqual(self._esitle(), [])

        self.depo.oturum_duzelt(kamera, None)
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 11, 0), an(D18, 12, 0))])

    def test_yerel_veritabani_bossa_buluta_dokunulmaz(self):
        self._ekle((11, 0), (12, 0), kaynak="kamera", uygulama="")
        self._esitle()
        once = self._bulut()
        bos_depo = Depo(Path(self.depo.yol).with_name("bos.db"), saat=lambda: self.simdi)
        cp_bos = CheckPaperSenkron(self.istemci, bos_depo, self.cp.durum_deposu.dosya, pc_adi="PC")
        self.sunucu.istekler.clear()
        self.assertTrue(cp_bos.esitle(self.simdi)["tamam"])
        self.assertEqual(self._yontemler(), [])
        self.assertEqual(self._bulut(), once)

    def test_tek_kamera_silinirken_suren_oturum_korunur(self):
        kamera = self._ekle((11, 0), (12, 0), kaynak="kamera", uygulama="")
        self._esitle()
        acik = self._ekle((13, 0), (13, 15))
        self.depo.oturum_duzelt(kamera, DERS_DEGIL)
        self._esitle(acik)
        self.assertEqual(self._bulut(), [])
        self.depo.oturum_bitisini_guncelle(acik, an(D18, 13, 30))
        self.assertEqual(self._esitle(), ["POST"])
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 13, 0), an(D18, 13, 30))])

    def test_esitle_surerken_yeniden_bagla_bekler_ve_kaydi_sifirlar(self):
        self._ekle((9, 0), (10, 0))
        gonderimde = threading.Event()
        devam = threading.Event()
        asil_gonder = self.cp._toplu_gonder

        def yavas_gonder(satirlar):
            gonderimde.set()
            devam.wait(timeout=5)
            asil_gonder(satirlar)

        with mock.patch.object(self.cp, "_toplu_gonder", side_effect=yavas_gonder):
            t_esitle = threading.Thread(target=self.cp.esitle, args=(self.simdi,))
            t_esitle.start()
            self.assertTrue(gonderimde.wait(timeout=5))

            bagla_basladi = threading.Event()
            bagla_bitti = threading.Event()

            def bagla():
                bagla_basladi.set()
                self.cp.yeniden_bagla()
                bagla_bitti.set()

            t_bagla = threading.Thread(target=bagla)
            t_bagla.start()
            self.assertTrue(bagla_basladi.wait(timeout=5))
            # Kilit esitle bitene kadar yeniden_bagla'yı bekletmeli; yoksa esitle eski kaydı geri yazar.
            self.assertFalse(bagla_bitti.wait(timeout=0.05))
            devam.set()
            t_esitle.join(timeout=5)
            t_bagla.join(timeout=5)

        self.assertFalse(t_esitle.is_alive())
        self.assertFalse(t_bagla.is_alive())
        self.assertEqual(self.cp.durum_deposu.getir(self.istemci.kullanici_id()), {})

    def test_calisma_degil_denen_kamera_kaydi_buluttan_silinir(self):
        self._ekle((9, 0), (10, 0))
        kamera = self._ekle((11, 0), (12, 0), kaynak="kamera", uygulama="")
        self._esitle()
        self.assertEqual(len(self._bulut()), 2)
        self.depo.oturum_duzelt(kamera, DERS_DEGIL)
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 9, 0), an(D18, 10, 0))])

    def test_degisiklik_yoksa_buluttan_okuma_yapilmaz(self):
        self._ekle((9, 0), (10, 0))
        self._esitle()
        self.assertEqual(self._esitle(), [])
        # Yeni blok yalnızca gönderilir
        self._ekle((10, 30), (11, 0))
        self.assertEqual(self._esitle(), ["POST"])
        # Gönderilmiş son bloğun uzaması da düzeltme değildir
        self._ekle((11, 0), (11, 30))
        self.assertEqual(self._esitle(), ["POST"])
        self.assertEqual(self._bulut()[-1], self._satir("ders", an(D18, 10, 30), an(D18, 11, 30)))
        self.assertEqual(self._esitle(), [])
        # Günler geçip pencere kayınca da okuma gerekmez
        self.simdi += 13 * 86_400
        self.assertEqual(self._esitle(), [])

    def test_guncellemeden_onceki_duzeltmeler_de_yansir(self):
        oid = self._ekle((9, 0), (10, 0))
        self._esitle()
        # Eski sürümün durum dosyasında `fark` yoktur
        uid = self.istemci.kullanici_id()
        kayit = self.cp.durum_deposu.getir(uid)
        del kayit["fark"]
        self.cp.durum_deposu.yaz(uid, kayit)
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("diger", an(D18, 9, 0), an(D18, 10, 0))])

    def test_baska_cihaz_ve_pencere_disi_satirlara_dokunulmaz(self):
        sinir = self.simdi - 14 * 86_400
        # Sınırın iki yanına taşan kullanım: hiçbir parçası karşılaştırılmaz
        _oturum_ekle(self.depo, sinir - 3600, sinir + 600)
        sinirdaki = _oturum_ekle(self.depo, sinir + 600, sinir + 1200, hukum=DERS_DEGIL)
        oid = self._ekle((9, 0), (10, 0))
        self._cihaz_kimligi_yaz(CIHAZ_UUID_2, an(D18, 9, 0), an(D18, 10, 0))
        self._esitle()
        once = set(self._bulut())

        self.depo.oturum_duzelt(sinirdaki, DERS)
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        self._esitle()
        tablo = self.sunucu.cp_tablo()
        self.assertEqual([s["kategori"] for (cihaz, _), s in tablo.items() if cihaz == CIHAZ_UUID_2], ["ders"])
        self.assertEqual({s for s in self._bulut() if s[1] < checkpaper._iso(sinir + 7200)},
                         {s for s in once if s[1] < checkpaper._iso(sinir + 7200)})
        self.assertIn(self._satir("diger", an(D18, 9, 0), an(D18, 10, 0)), self._bulut())

    def test_suren_bloga_katilan_parca_blok_kapaninca_duzelir(self):
        ilk = self._ekle((12, 0), (13, 0), DERS_DEGIL)
        self._ekle((13, 0), (13, 30))
        self._esitle()
        acik = self._ekle((13, 30), (14, 0))
        self.depo.oturum_duzelt(ilk, DERS)
        once = self._bulut()
        self.assertEqual(self._esitle(acik), [])   # 12:00'den beri süren tek blok: bekle
        self.assertEqual(self._bulut(), once)

        self.depo.oturum_bitisini_guncelle(acik, an(D18, 14, 20))
        self._esitle()
        self.assertEqual(self._bulut(), [self._satir("ders", an(D18, 12, 0), an(D18, 14, 20))])

    def test_yerelde_izi_olmayan_satir_silinmez(self):
        oid = self._ekle((9, 0), (10, 0))
        self._ekle((11, 0), (12, 0))
        self._esitle()
        self._cihaz_kimligi_yaz(CIHAZ_UUID_1, an(D18, 13, 0), an(D18, 13, 30))
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        self._esitle()
        self.assertEqual(self._bulut(), [
            self._satir("diger", an(D18, 9, 0), an(D18, 10, 0)),
            self._satir("ders", an(D18, 11, 0), an(D18, 12, 0)),
            self._satir("ders", an(D18, 13, 0), an(D18, 13, 30)),
        ])

    def test_cogu_satirin_izi_yoksa_hicbir_sey_degismez(self):
        oid = self._ekle((9, 0), (10, 0))
        self._esitle()
        for dk in (0, 10, 20):
            self._cihaz_kimligi_yaz(CIHAZ_UUID_1, an(D18, 12, dk), an(D18, 12, dk + 5))
        once = self._bulut()
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        with self.assertLogs("heatmap.checkpaper", "WARNING"):
            yontemler = self._esitle()
        self.assertEqual(set(yontemler), {"GET"})
        self.assertEqual(self._bulut(), once)
        self.assertEqual(self._esitle(), [])   # Her turda yeniden okumaz

    def test_yarida_kesilirse_veri_kaybolmaz_ve_sonraki_turda_tamamlanir(self):
        oid = self._ekle((9, 0), (10, 0))
        self._esitle()
        eski, yeni = (self._satir(k, an(D18, 9, 0), an(D18, 10, 0)) for k in ("ders", "diger"))
        self.depo.oturum_duzelt(oid, DERS_DEGIL)

        self.sunucu.cp_sessions_hatasi = (500, {"code": "XX000", "message": "yazilamadi"})
        self.assertFalse(self.cp.esitle(self.simdi)["tamam"])
        self.assertEqual(self._bulut(), [eski])   # Yazma başarısızsa silme hiç denenmez
        self.assertTrue(self.cp.durum()["son_hata"])

        self.sunucu.cp_sessions_hatasi = None
        self.sunucu.cp_silme_hatasi = True
        self.assertFalse(self.cp.esitle(self.simdi)["tamam"])
        self.assertCountEqual(self._bulut(), [eski, yeni])

        self.sunucu.cp_silme_hatasi = False
        self._esitle()
        self.assertEqual(self._bulut(), [yeni])
        self.assertEqual(self.cp.durum()["son_hata"], "")

    def test_sayfalama_ve_silme_gruplari(self):
        idler = [self._ekle((9, dk), (9, dk + 3)) for dk in range(0, 50, 5)]
        self._esitle()
        for oid in idler[:7]:
            self.depo.oturum_duzelt(oid, DERS_DEGIL)
        with mock.patch.object(checkpaper, "OKUMA_SAYFASI", 3), mock.patch.object(checkpaper, "EN_COK_SILME", 2):
            yontemler = self._esitle()
        self.assertEqual(yontemler, ["GET"] * 5 + ["POST"] + ["DELETE"] * 4)
        self.assertEqual([s[0] for s in self._bulut()], ["diger"] * 7 + ["ders"] * 3)

    def test_istekler_yalnizca_kimlik_ve_zaman_tasir(self):
        oid = self._ekle((9, 0), (10, 0))
        self._esitle()
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        self._esitle()
        for istek in self.sunucu.istekler:
            self.assertEqual(istek["basliklar"].get("accept-profile"), "checkpaper")
            for yasak in ("GIZLI", "GizliTez", "Code.exe"):
                self.assertNotIn(yasak, istek["url"] + istek["ham"])
            if istek["yontem"] == "DELETE":
                self.assertIn(f"cihaz_id=eq.{CIHAZ_UUID_1}", istek["url"])
                self.assertIn("kaynak_oturum_id=in.(", istek["url"])

    def test_rastgele_duzeltmelerden_sonra_bulut_yerelle_ayni(self):
        """Rastgele kullanım, düzeltme ve ağ hatalarından sonra bulut, baştan gönderilmiş gibi olmalı."""
        for tohum in range(12):
            with self.subTest(tohum=tohum):
                self.setUp()
                zar = random.Random(tohum)
                self.simdi = an(D18, 9, 0)
                idler: list[int] = []
                acik: int | None = None
                for _ in range(60):
                    if acik is None or zar.random() < 0.6:   # Yeni oturum: çoğu öncekine bitişik
                        bas = self.simdi + zar.choice((0, 0, 0, 1, 400))
                        self.simdi = bas + zar.randint(20, 1500)
                        kaynak = zar.choice(("pencere", "pencere", "kamera", "bosta"))
                        acik = _oturum_ekle(self.depo, bas, self.simdi, hukum=zar.choice((DERS, DERS_DEGIL)),
                                            kaynak=kaynak)
                        idler.append(acik)
                    else:                                    # Süren oturum uzar
                        self.simdi += zar.randint(5, 900)
                        self.depo.oturum_bitisini_guncelle(acik, self.simdi)
                    if zar.random() < 0.35:
                        self.depo.oturum_duzelt(zar.choice(idler), zar.choice((DERS, DERS_DEGIL, None)))
                    self.sunucu.cp_silme_hatasi = zar.random() < 0.15
                    self.cp.esitle(self.simdi, zar.choice((acik, acik, acik, None)))
                self.sunucu.cp_silme_hatasi = False
                self._esitle()
                beklenen = [oturum_satiri(CIHAZ_UUID_1, b)
                            for b in gonderilecek_bloklar(self.depo.checkpaper_oturumlari(0), self.simdi)]
                self.assertEqual({k: s["bitis"] for (_, k), s in self.sunucu.cp_tablo().items()},
                                 {s["kaynak_oturum_id"]: s["bitis"] for s in beklenen})


if __name__ == "__main__":
    unittest.main()
