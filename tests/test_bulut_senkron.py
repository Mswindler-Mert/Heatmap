"""BulutSenkronlayici testleri (TEST_PLANI.md: T-S1 ... T-S5, T-S8).

Ağ yok: `tests/test_bulut.py::_SahteSupabase` bellekte çalışır. Saat her yerde parametredir
(`Depo(saat=...)`, `BulutIstemci(saat_kaynagi=...)`, `BulutSenkronlayici(saat=...)`); bekleme için
`time.sleep` yerine `threading.Event` / `Condition` kullanılır ve her bekleme sınırlıdır.

`@unittest.expectedFailure` işaretli testler henüz düzeltilmemiş bir hatayı belgeler (bulgu kimlikleri
MIMARI_RAPORU.md'de). Düzeltme gelince test "beklenmeyen başarı" verir; işareti o zaman kaldır.
"""

from datetime import date, timedelta
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error

from heatmap.bulut import (
    AG_ZAMAN_ASIMI_SN,
    GECMIS_YUKLEME_GUN_SAYISI,
    BulutIstemci,
    BulutSenkronlayici,
)
from heatmap.depo import Depo
from heatmap.motor import KararMotoru
from heatmap.sinyal import DERS_DEGIL
from heatmap.takipci import Takipci
from tests.test_bulut import KULLANICI_UUID, ORNEK_ANON, ORNEK_URL, _JsonYanit, _SahteSupabase
from tests.test_gun import D17, D18, D19, D20, an, oturum_ekle

GUNLUK_DK = 60


class _SenkronSunucu(_SahteSupabase):
    """`_SahteSupabase` + boş yarış listesi + ilk günlük özet POST'unu bir Event ile bekletme kapısı."""

    def __init__(self):
        super().__init__(baslangic_rolu="user")
        self.kapi: threading.Event | None = None      # Doluysa ilk günlük özet POST'u bunu bekler
        self.kapiya_girdi = threading.Event()
        self._kapi_kullanildi = False
        self.gecmis_sorgulari = 0                       # GET daily_summaries?...total_seconds=gt.0 sayısı

    def __call__(self, istek, timeout=10):
        yol = istek.full_url[len(ORNEK_URL):]
        if yol.startswith("/rest/v1/competitions") and istek.get_method() == "GET":
            self.istekler.append({"yontem": "GET", "url": istek.full_url, "govde": None})
            return _JsonYanit([])
        if yol.startswith("/rest/v1/daily_summaries"):
            if istek.get_method() == "GET" and "total_seconds=gt.0" in yol:
                self.gecmis_sorgulari += 1
            if (istek.get_method() == "POST" and self.kapi is not None and not self._kapi_kullanildi):
                self._kapi_kullanildi = True
                self.kapiya_girdi.set()
                self.kapi.wait(timeout=10)   # Sınırlı: test düşse bile thread sonsuza dek takılmaz
        return super().__call__(istek, timeout)

    def gonderilen_satirlar(self) -> list[dict]:
        """Sunucuya giden bütün günlük özet satırları (tekil ve toplu POST'lar), sırasıyla."""
        satirlar: list[dict] = []
        for govde in self.gunluk_ozetler:
            satirlar.extend(govde if isinstance(govde, list) else [govde])
        return satirlar

    def son_deger(self, gun: date) -> dict | None:
        """Sunucuda `gun` için EN SON yazılan satır (merge-duplicates: sonraki yazı öncekini ezer)."""
        uygun = [s for s in self.gonderilen_satirlar() if s["day"] == gun.isoformat()]
        return uygun[-1] if uygun else None


class _SahteTakipci:
    """Canlı süresi testten ayarlanan takipçi (aralik_ders_ozeti canlı saniyeleri verir)."""

    def __init__(self):
        self.canli_sn = 0
        self.durum_cagrilari = 0
        self.hata_firlat: Exception | None = None
        self._kosul = threading.Condition()

    def durum(self) -> dict:
        with self._kosul:
            self.durum_cagrilari += 1
            self._kosul.notify_all()
        if self.hata_firlat is not None:
            raise self.hata_firlat
        return {"calisiyor": False, "duraklatildi": False}

    def aralik_ders_ozeti(self, baslangic, bitis, simdi=None):
        return self.canli_sn, (1 if self.canli_sn else 0)

    def cagri_bekle(self, sayi: int, sure: float = 2.0) -> bool:
        with self._kosul:
            return self._kosul.wait_for(lambda: self.durum_cagrilari >= sayi, timeout=sure)


class SenkronTemeli(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(self.kok / "t.db", saat=lambda: self.simdi)
        self.sahte = _SenkronSunucu()
        self.ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": GUNLUK_DK}, "bulut": {}}

    def gercek_takipci(self) -> Takipci:
        return Takipci(self.ayarlar, self.depo, [], KararMotoru(5, 15))

    def senkronlayici(self, takipci=None, http=None):
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json",
                               http_acici=http or self.sahte, saat_kaynagi=lambda: self.simdi)
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        return istemci, BulutSenkronlayici(
            istemci, self.depo, takipci or self.gercek_takipci(), lambda: self.ayarlar,
            saat=lambda: self.simdi,
        )


class BosYerelVeritabaniTesti(SenkronTemeli):
    """T-S1 / T-S2: ilk eşitlemede geçmiş yüklemesi."""

    def bulut_dolu(self, gunler: list[date]):
        self.sahte.bulut_satirlari = [{"day": g.isoformat()} for g in gunler]

    def test_bos_yerel_veritabani_bulut_gecmisini_sifirlamaz(self):
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        bulut_gunleri = [D18 - timedelta(days=g) for g in range(1, 21)]   # Bugünden önceki 20 gün
        self.bulut_dolu(bulut_gunleri)
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()   # İlk çağrı: ilk_kez=True
        sifirlananlar = [
            s for s in self.sahte.gonderilen_satirlar()
            if s["total_seconds"] == 0 and s["day"] in {g.isoformat() for g in bulut_gunleri}
        ]
        self.assertEqual(sifirlananlar, [], f"{len(sifirlananlar)} dolu bulut günü sıfırlandı")

    def test_yalniz_yerelde_kaydi_olan_gunler_sifirlanir(self):
        # YORUM (plandaki varyantın okunuşu): yerelde son 3 gün dolu, D10'da yalnızca "çalışma değil"
        # oturumu var (kayıt var ama süre 0), bulutta ise 30 gün dolu. Yalnızca D10 sıfırlanmalı;
        # yerelde hiç kaydı olmayan bulut günleri (veri başka cihazdan gelmiş olabilir) korunmalı.
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        for gun in (D17, D18 - timedelta(days=2), D18):
            oturum_ekle(self.depo, an(gun, 9), an(gun, 10))
        d10 = date(2026, 11, 10)
        oturum_ekle(self.depo, an(d10, 9), an(d10, 10), hukum=DERS_DEGIL)
        self.bulut_dolu([D18 - timedelta(days=g) for g in range(1, 31)])
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        sifirlanan = {s["day"] for s in self.sahte.gonderilen_satirlar() if s["total_seconds"] == 0}
        yerelde_dolu = {g.isoformat() for g in (D17, D18 - timedelta(days=2), D18)}
        self.assertEqual(sifirlanan - yerelde_dolu - {D18.isoformat()}, {d10.isoformat()})

    def test_yerel_gunler_buluta_yazilir_ve_sifirlama_sorgusu_kendi_satirlariyla_sinirli(self):
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        oturum_ekle(self.depo, an(D17, 9), an(D17, 10))
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D17)["total_seconds"], 3600)
        sorgu = next(i for i in self.sahte.istekler if i["yontem"] == "GET" and "total_seconds=gt.0" in i["url"])
        self.assertIn(f"user_id=eq.{KULLANICI_UUID}", sorgu["url"])

    def test_iki_surec_acilisinda_gecmis_sorgusu_iki_kez_gelir(self):
        # T-S2, BELGELENEN mevcut davranış: gecmis_yukle=True iken "ilk kez" bilgisi yalnızca bellekte
        # tutuluyor; her süreç açılışı geçmişi yeniden yükler (2 sorgu).
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        istemci, birinci = self.senkronlayici()
        ikinci = BulutSenkronlayici(istemci, self.depo, self.gercek_takipci(), lambda: self.ayarlar,
                                    saat=lambda: self.simdi)
        birinci.simdi_esitle()
        ikinci.simdi_esitle()
        self.assertEqual(self.sahte.gecmis_sorgulari, 2)

    def test_ayni_surecte_gecmis_yalniz_ilk_eslemede_yuklenir(self):
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        senk.simdi_esitle()
        self.assertEqual(self.sahte.gecmis_sorgulari, 1)
        senk.simdi_esitle(tam_gecmis=True)   # Elle tam eşitleme yeniden yükler
        self.assertEqual(self.sahte.gecmis_sorgulari, 2)

    def test_gecmis_yukle_kapaliyken_ilk_giriste_gecmis_yuklenmez_seri_dogru_kalir(self):
        # Varsayılan (gecmis_yukle=False): geçmiş günler gönderilmez, yalnızca bugün ve doğru yerel seri gider.
        for fark in range(5):
            gun = D18 - timedelta(days=fark)
            oturum_ekle(self.depo, an(gun, 9), an(gun, 10))
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        senk.simdi_esitle(tam_gecmis=True)
        self.assertEqual(self.sahte.gecmis_sorgulari, 0)
        gonderilen_gunler = {s["day"] for s in self.sahte.gonderilen_satirlar()}
        self.assertEqual(gonderilen_gunler, {D18.isoformat()})
        self.assertEqual(self.sahte.son_deger(D18)["streak_days"], 5)

    def test_gecmis_yukle_acikken_en_fazla_30_gun_yuklenir_ve_temizlik_pencereyle_tutarli(self):
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        gun_40 = D18 - timedelta(days=40)
        gun_30 = D18 - timedelta(days=30)
        gun_29 = D18 - timedelta(days=29)   # 30 günlük pencerenin ilk günü (D18 dahil)
        gun_10 = D18 - timedelta(days=10)
        gun_35 = D18 - timedelta(days=35)
        for gun in (gun_40, gun_30, gun_29, D18):
            oturum_ekle(self.depo, an(gun, 9), an(gun, 10))
        oturum_ekle(self.depo, an(gun_10, 9), an(gun_10, 10), hukum=DERS_DEGIL)
        oturum_ekle(self.depo, an(gun_35, 9), an(gun_35, 10), hukum=DERS_DEGIL)
        self.bulut_dolu([gun_10, gun_35])

        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()

        dolu_gonderilen = {s["day"] for s in self.sahte.gonderilen_satirlar() if s["total_seconds"] > 0}
        self.assertIn(gun_29.isoformat(), dolu_gonderilen)
        self.assertIn(D18.isoformat(), dolu_gonderilen)
        self.assertNotIn(gun_30.isoformat(), dolu_gonderilen)
        self.assertNotIn(gun_40.isoformat(), dolu_gonderilen)

        sifirlanan = {s["day"] for s in self.sahte.gonderilen_satirlar() if s["total_seconds"] == 0}
        self.assertIn(gun_10.isoformat(), sifirlanan)
        self.assertNotIn(gun_35.isoformat(), sifirlanan)

        sorgu = next(i for i in self.sahte.istekler if i["yontem"] == "GET" and "total_seconds=gt.0" in i["url"])
        self.assertIn(f"day.gte.{gun_29.isoformat()}", sorgu["url"])
        self.assertIn(f"day.lte.{D18.isoformat()}", sorgu["url"])


class GeceYarisiTesti(SenkronTemeli):
    """T-S3: gece yarısı devrinde dünün son hâli buluta gitmeli."""

    def setUp(self):
        super().setUp()
        self.simdi = an(D18, 23, 55)

    def test_gece_yarisi_devrinde_dunun_son_hali_gonderilir(self):
        oid = oturum_ekle(self.depo, an(D18, 23, 0), an(D18, 23, 55))
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 55 * 60)

        self.depo.oturum_bitisini_guncelle(oid, an(D18, 23, 58))   # Oturum 23:58'e uzadı
        self.simdi = an(D19, 0, 3)
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 58 * 60)

    def test_gece_yarisini_asan_oturumun_bugunku_payi_dogru(self):
        # 23:30-00:30 oturumu: bugün (19'u) = 30 dk. (Bugünün payı bugün de doğru çıkıyor.)
        oturum_ekle(self.depo, an(D18, 23, 30), an(D19, 0, 30))
        self.simdi = an(D19, 0, 31)
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D19)["total_seconds"], 30 * 60)

    def test_gece_yarisini_asan_oturumun_dunku_payi_devirde_tamamlanir(self):
        oid = oturum_ekle(self.depo, an(D18, 23, 30), an(D18, 23, 50))
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()   # Dün için 20 dk gitti
        self.depo.oturum_bitisini_guncelle(oid, an(D19, 0, 30))
        self.simdi = an(D19, 0, 31)
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 30 * 60)
        self.assertEqual(self.sahte.son_deger(D19)["total_seconds"], 30 * 60)

    def test_gece_devrinde_dun_hata_verirse_sonraki_turda_dunun_son_degeri_gonderilir(self):
        oid = oturum_ekle(self.depo, an(D18, 23, 0), an(D18, 23, 50))
        hatali_gunler: set[str] = set()

        def http(istek, timeout=10):
            yol = istek.full_url[len(ORNEK_URL):]
            if yol.startswith("/rest/v1/daily_summaries") and istek.get_method() == "POST":
                govde = json.loads(istek.data.decode("utf-8"))
                if isinstance(govde, dict) and govde.get("day") in hatali_gunler:
                    raise urllib.error.HTTPError(
                        istek.full_url, 500, "Server Error", {},
                        io.BytesIO(b'{"message":"gecici ag hatasi"}'),
                    )
            return self.sahte(istek, timeout)

        _istemci, senk = self.senkronlayici(http=http)
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 50 * 60)

        self.depo.oturum_bitisini_guncelle(oid, an(D18, 23, 58))
        self.simdi = an(D19, 0, 5)
        hatali_gunler.add(D18.isoformat())
        sonuc = senk.simdi_esitle()
        self.assertTrue(sonuc["tamam"])
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 50 * 60)

        # Sonraki turda hata kalkar: _son_esitlenen_gun D18'de kaldığı için dünün son değeri gider.
        hatali_gunler.clear()
        self.simdi = an(D19, 0, 10)
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 58 * 60)

    def test_iki_gunluk_kesintide_aradaki_gunler_de_gonderilir(self):
        oid = oturum_ekle(self.depo, an(D17, 10, 0), an(D17, 10, 30))
        self.simdi = an(D17, 20, 0)
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D17)["total_seconds"], 30 * 60)

        # Bilgisayar 2 tam gün çevrimdışı kaldı; yerelde D17 sonradan uzadı, D18 ve D19 doldu.
        self.depo.oturum_bitisini_guncelle(oid, an(D17, 10, 40))
        oturum_ekle(self.depo, an(D18, 9, 0), an(D18, 9, 45))
        oturum_ekle(self.depo, an(D19, 11, 0), an(D19, 12, 15))
        oturum_ekle(self.depo, an(D20, 8, 0), an(D20, 8, 20))
        self.simdi = an(D20, 10, 0)

        sonuc = senk.simdi_esitle()
        self.assertTrue(sonuc["tamam"])
        self.assertEqual(self.sahte.son_deger(D17)["total_seconds"], 40 * 60)
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 45 * 60)
        self.assertEqual(self.sahte.son_deger(D19)["total_seconds"], 75 * 60)
        self.assertEqual(self.sahte.son_deger(D20)["total_seconds"], 20 * 60)

    def test_coklu_gun_devrinde_ikinci_gun_hata_verirse_oradan_devam_eder(self):
        oturum_ekle(self.depo, an(D17, 10, 0), an(D17, 10, 30))
        self.simdi = an(D17, 20, 0)
        hatali_gunler: set[str] = {D19.isoformat()}

        def http(istek, timeout=10):
            yol = istek.full_url[len(ORNEK_URL):]
            if yol.startswith("/rest/v1/daily_summaries") and istek.get_method() == "POST":
                govde = json.loads(istek.data.decode("utf-8"))
                if isinstance(govde, dict) and govde.get("day") in hatali_gunler:
                    raise urllib.error.HTTPError(
                        istek.full_url, 500, "Server Error", {},
                        io.BytesIO(b'{"message":"gecici ag hatasi"}'),
                    )
            return self.sahte(istek, timeout)

        _istemci, senk = self.senkronlayici(http=http)
        senk.simdi_esitle()

        oturum_ekle(self.depo, an(D18, 9, 0), an(D18, 10, 0))
        oturum_ekle(self.depo, an(D19, 9, 0), an(D19, 10, 30))
        self.simdi = an(D20, 10, 0)
        senk.simdi_esitle()
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 60 * 60)
        self.assertIsNone(self.sahte.son_deger(D19))

        hatali_gunler.clear()
        onceki_sayim = len(self.sahte.gunluk_ozetler)
        self.simdi = an(D20, 10, 5)
        senk.simdi_esitle()
        yeni_gonderilen = [
            s["day"] for s in self.sahte.gunluk_ozetler[onceki_sayim:] if isinstance(s, dict)
        ]
        self.assertEqual(yeni_gonderilen, [D19.isoformat(), D20.isoformat()])

    def test_devir_penceresi_en_cok_gecmis_yukleme_gun_sayisi_kadar_geriye_gider(self):
        eski_gun = D20 - timedelta(days=GECMIS_YUKLEME_GUN_SAYISI + 5)
        sinir_gun = D20 - timedelta(days=GECMIS_YUKLEME_GUN_SAYISI)
        oturum_ekle(self.depo, an(eski_gun, 9, 0), an(eski_gun, 10, 0))
        oturum_ekle(self.depo, an(sinir_gun, 9, 0), an(sinir_gun, 10, 0))
        self.simdi = an(eski_gun, 18, 0)
        _istemci, senk = self.senkronlayici()
        senk.simdi_esitle()

        self.simdi = an(D20, 10, 0)
        onceki_sayim = len(self.sahte.gunluk_ozetler)
        senk.simdi_esitle()
        devir_gunleri = [
            s["day"] for s in self.sahte.gunluk_ozetler[onceki_sayim:] if isinstance(s, dict)
        ]
        self.assertEqual(devir_gunleri[0], sinir_gun.isoformat())
        self.assertNotIn(eski_gun.isoformat(), devir_gunleri)

    def test_gecmis_temizleme_hatasinda_sonraki_turda_yeniden_denenir(self):
        self.ayarlar["bulut"]["gecmis_yukle"] = True
        oturum_ekle(self.depo, an(D17, 9, 0), an(D17, 10, 0), hukum=DERS_DEGIL)
        oturum_ekle(self.depo, an(D18, 9, 0), an(D18, 10, 0))
        self.sahte.bulut_satirlari = [{"day": D17.isoformat()}]
        get_hatasi = {"acik": True}

        def http(istek, timeout=10):
            yol = istek.full_url[len(ORNEK_URL):]
            if yol.startswith("/rest/v1/daily_summaries") and istek.get_method() == "GET" and get_hatasi["acik"]:
                raise urllib.error.HTTPError(
                    istek.full_url, 500, "Server Error", {},
                    io.BytesIO(b'{"message":"temizlik sorgusu hatasi"}'),
                )
            return self.sahte(istek, timeout)

        _istemci, senk = self.senkronlayici(http=http)
        senk.simdi_esitle()
        # Temizlik hatası olduğu için _gecmis_aktarilan_kullanici atanmamalı, D17 henüz sıfırlanmamalı.
        self.assertEqual(senk._gecmis_aktarilan_kullanici, "")
        self.assertIsNone(self.sahte.son_deger(D17))
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 3600)

        # Sonraki turda GET düzelir: geçmiş yeniden denenir ve eski dolu gün sıfırlanır.
        get_hatasi["acik"] = False
        senk.simdi_esitle()
        self.assertEqual(senk._gecmis_aktarilan_kullanici, KULLANICI_UUID)
        self.assertEqual(self.sahte.son_deger(D17)["total_seconds"], 0)

        # Artık aktarım tamamlandığı için 3. turda yeni geçmiş sorgusu atılmaz.
        onceki_sorgu = self.sahte.gecmis_sorgulari
        senk.simdi_esitle()
        self.assertEqual(self.sahte.gecmis_sorgulari, onceki_sorgu)


class EszamanliEsitlemeTesti(SenkronTemeli):
    """T-S4: eşzamanlı `simdi_esitle` çağrıları."""

    def test_eszamanli_esitleme_eski_degeri_son_yazmaz(self):
        takipci = _SahteTakipci()
        _istemci, senk = self.senkronlayici(takipci)
        senk.simdi_esitle()                    # "İlk kez" yüklemesini şimdiden tüket
        self.sahte.kapi = threading.Event()
        self.addCleanup(self.sahte.kapi.set)

        takipci.canli_sn = 100
        a = threading.Thread(target=senk.simdi_esitle, daemon=True)
        a.start()
        self.assertTrue(self.sahte.kapiya_girdi.wait(timeout=2), "A, POST'a ulaşmadı")

        takipci.canli_sn = 200
        b = threading.Thread(target=senk.simdi_esitle, daemon=True)
        b.start()
        b.join(timeout=2)
        self.assertFalse(b.is_alive(), "B takıldı")

        self.sahte.kapi.set()                  # A'nın (eski, 100 sn'lik) isteği B'den SONRA ulaşır
        a.join(timeout=2)
        self.assertFalse(a.is_alive(), "A takıldı")
        self.assertEqual(self.sahte.son_deger(D18)["total_seconds"], 200)


class DurdurmaSuresiTesti(SenkronTemeli):
    """T-S5: durdur() en kötü durumda ne kadar bekletir (ağ koptuğunda her istek zaman aşımına uğrar)."""

    def test_durdur_toplam_zaman_asimi_sinirli(self):
        kopuk = {"acik": False}
        sureler: list[float] = []

        def http(istek, timeout=10):
            if kopuk["acik"]:
                sureler.append(timeout)   # Gerçekten beklemeden yalnızca istenen süreyi topla
                raise TimeoutError("zaman asimi")
            return self.sahte(istek, timeout)

        _istemci, senk = self.senkronlayici(http=http)   # Giriş ağ açıkken yapılır
        kopuk["acik"] = True
        senk.durdur()
        self.assertGreater(len(sureler), 0)
        self.assertEqual(set(sureler), {AG_ZAMAN_ASIMI_SN})
        self.assertLessEqual(sum(sureler), 10, f"durdur() en kötü {sum(sureler)} sn bekletebilir ({len(sureler)} istek)")


class DonguDayanikliligiTesti(SenkronTemeli):
    """T-S8: arka plan döngüsü hata yutma ve oturum kapanışı sınırı."""

    def _dongulu(self, takipci):
        _istemci, senk = self.senkronlayici(takipci)
        self.addCleanup(senk.durdur)
        return senk

    def test_dongu_hatadan_sonra_olmez(self):
        takipci = _SahteTakipci()
        takipci.hata_firlat = KeyError("beklenmeyen")
        senk = self._dongulu(takipci)
        # Kasıtlı hata günlüğe yazılır; assertLogs onu yakalar (test çıktısında gürültü yapmasın)
        with self.assertLogs("heatmap.bulut", level="ERROR"):
            senk.baslat()
            self.assertTrue(takipci.cagri_bekle(1), "Döngü ilk eşitlemeyi denemedi")
            senk.aktif_yaris_bildir(True)   # Döngüyü yeniden uyandırır (oturum kapanışı sınırına takılmaz)
            self.assertTrue(takipci.cagri_bekle(2), "Döngü ilk hatadan sonra öldü")
            self.assertTrue(senk._thread.is_alive())
            senk.durdur()   # Thread'in ikinci hatayı da günlüğe yazmasını bekler (join)

    def test_dongu_hatayi_gunluge_yazar(self):
        takipci = _SahteTakipci()
        takipci.hata_firlat = KeyError("beklenmeyen")
        senk = self._dongulu(takipci)
        with self.assertLogs("heatmap.bulut"):
            senk.baslat()
            self.assertTrue(takipci.cagri_bekle(1))
            senk.durdur()   # Thread'in hata işlemesini bitirmesini bekler (join)

    def test_ikinci_oturum_kapanisi_atlanir_ama_periyodik_esitlemede_gider(self):
        # BELGELENEN davranış: 20 sn içindeki ikinci oturum kapanışı tetiği atlanır; kaybolmaz, çünkü
        # bir sonraki periyodik eşitleme (varsayılan 5 dk) o zamana kadarki her şeyi gönderir.
        takipci = _SahteTakipci()
        senk = self._dongulu(takipci)
        senk.baslat()
        self.assertTrue(takipci.cagri_bekle(1), "Açılış eşitlemesi yapılmadı")

        senk.oturum_kapandi_bildir()
        self.assertFalse(takipci.cagri_bekle(2, sure=0.3), "20 sn içindeki kapanış tetiği atlanmalıydı")

        senk._aralik_sn = lambda: 0.2   # Periyodik eşitleme "geldi" (5 dk beklemeden)
        senk._uyandir.set()
        self.assertTrue(takipci.cagri_bekle(2), "Periyodik eşitleme atlanan değişikliği göndermedi")


if __name__ == "__main__":
    unittest.main()
