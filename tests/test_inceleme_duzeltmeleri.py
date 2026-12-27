"""Manuel oturum gece taşması ve eşzamanlı ayar yazma kilidi testleri."""

from datetime import date, datetime
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru
from heatmap.sinyal import DERS
from heatmap.takipci import Takipci
import heatmap.web.api as api_modulu
from heatmap.web.api import uygulama_olustur

BASLIK = {"X-Heatmap": "1"}
GIZLI = "COKGIZLIBASLIK_TEST"
D23 = date(2026, 12, 23)
D24 = date(2026, 12, 24)
ACIK = "2026-12-01"


def an(gun: date, saat: int, dakika: int = 0) -> float:
    return datetime(gun.year, gun.month, gun.day, saat, dakika).timestamp()


def _oturum_ekle(depo: Depo, bas: float, bit: float) -> int:
    oid = depo.oturum_baslat(Durum(DERS, "Code.exe", "pencere", "", "Code.exe", GIZLI), bas)
    depo.oturum_bitisini_guncelle(oid, bit)
    return oid


class ManuelOturumGeceTasmasiTesti(unittest.TestCase):
    """C: Depo.manuel_oturum_ekle günün gerçek çalışma aralığını (gun_araligi) kullanır."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D23, 5, 45)
        self.depo = Depo(
            self.kok / "manuel.db",
            gun_baslangici="04:00",
            saat=lambda: self.simdi,
            tasma_baslangic=ACIK,
        )
        # 22 Aralık gecesi 03:00-04:15 ve 04:50-05:30 -> 23 Aralık 05:30'a taşar.
        _oturum_ekle(self.depo, an(D23, 3, 0), an(D23, 4, 15))
        _oturum_ekle(self.depo, an(D23, 4, 50), an(D23, 5, 30))

    def test_tasan_gunde_elle_kayit_tasma_sonrasina_konur(self):
        gun_bas, gun_bit = self.depo.gun_araligi(D23)
        self.assertEqual((gun_bas, gun_bit), (an(D23, 5, 30), an(D24, 4, 0)))

        # 05:30..05:45 aralığı 15 dk olduğu için 30 dk sığmaz -> yedek yol (09:00..09:30).
        kayit = self.depo.manuel_oturum_ekle(D23, 30, simdi=an(D23, 5, 45))
        self.assertGreaterEqual(kayit["baslangic"], gun_bas)
        self.assertLessEqual(kayit["bitis"], gun_bit)
        self.assertEqual((kayit["baslangic"], kayit["bitis"]), (an(D23, 9, 0), an(D23, 9, 30)))

        # Kısa (10 dk) kayıt 05:30..05:45 içine sığar ve 05:30'dan önceye konmaz.
        kisa = self.depo.manuel_oturum_ekle(D23, 10, simdi=an(D23, 5, 45))
        self.assertEqual((kisa["baslangic"], kisa["bitis"]), (an(D23, 5, 35), an(D23, 5, 45)))

    def test_sabah_doluysa_tasma_sonrasi_ilk_bosluga_konur(self):
        gun_bas, gun_bit = self.depo.gun_araligi(D23)
        # 09:00..04:00 arası tamamen dolu; yalnızca 05:30..06:30 arası boş.
        _oturum_ekle(self.depo, an(D23, 9, 0), an(D24, 4, 0))
        kayit = self.depo.manuel_oturum_ekle(D23, 30, simdi=an(D23, 5, 45))
        self.assertGreaterEqual(kayit["baslangic"], gun_bas)
        self.assertLessEqual(kayit["bitis"], gun_bit)
        self.assertEqual((kayit["baslangic"], kayit["bitis"]), (an(D23, 5, 30), an(D23, 6, 0)))

    def test_tasma_icindeki_baslangic_saati_reddedilir(self):
        with self.assertRaisesRegex(ValueError, "dışına taşıyor"):
            self.depo.manuel_oturum_ekle(D23, 30, baslangic_saat="04:20", simdi=an(D23, 5, 45))

    def test_api_uzerinden_tasma_siniri_korunur_ve_baslik_sizmaz(self):
        self.simdi = an(D23, 6, 30)   # Blok bitti (45 dk geçti): bugün artık 23 Aralık
        ayarlar = ayarlari_yukle(ORNEK_DOSYA, self.kok / "yok.toml")
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        with TestClient(uygulama_olustur(takipci, self.depo, ayarlar), base_url="http://127.0.0.1") as istemci:
            red = istemci.post(
                "/api/oturumlar/manuel",
                json={"tarih": D23.isoformat(), "sure_dk": 30, "baslangic_saat": "04:20"},
                headers=BASLIK,
            )
            self.assertEqual(red.status_code, 400)
            self.assertIn("dışına taşıyor", red.json()["detail"])

            ok = istemci.post(
                "/api/oturumlar/manuel",
                json={"tarih": D23.isoformat(), "sure_dk": 30},
                headers=BASLIK,
            )
            self.assertEqual(ok.status_code, 200)
            self.assertNotIn(GIZLI, ok.text)
            bas_iso = datetime.fromtimestamp(an(D23, 6, 0)).isoformat(timespec="seconds")
            self.assertEqual(ok.json()["oturum"]["baslangic"], bas_iso)


class AyarYazanUclarKilitTesti(unittest.TestCase):
    """D: Ayar yazan uçlar RLock ile korunur; eşzamanlı istekler birbirini ezmez."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.ayar_dosyasi = self.kok / "config.toml"
        self.ayar_dosyasi.write_text(
            '[hedef]\n'
            'gunluk_dk = 60\n\n'
            '[pencere]\n'
            'ders_surecleri = ["Code.exe"]\n\n'
            '[adlar]\n'
            '"Code.exe" = "VS Code"\n\n'
            '[kategoriler]\n'
            '"Kod" = ["VS Code"]\n',
            encoding="utf-8",
        )
        ayarlar = ayarlari_yukle(ORNEK_DOSYA, self.ayar_dosyasi)
        self.depo = Depo(self.kok / "api.db", saat=lambda: an(D23, 12, 0))
        _oturum_ekle(self.depo, an(D23, 10, 0), an(D23, 11, 0))
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        self.app = uygulama_olustur(
            takipci,
            self.depo,
            ayarlar,
            ayar_dosyasi=self.ayar_dosyasi,
            yedek_klasoru=self.kok / "yedek",
        )
        self.istemci = TestClient(self.app, base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)

    def _yarisli_calistir(self, istek1, istek2) -> tuple[object, object]:
        gercek_yaz = api_modulu.dosyaya_yaz
        birinci_yaziyor = threading.Event()
        ikinci_geldi = threading.Event()
        cagri_sayaci = {"n": 0}
        sayac_kilidi = threading.Lock()
        sonuclar: dict[str, object] = {}

        def sarilmis_yaz(*args, **kwargs):
            with sayac_kilidi:
                cagri_sayaci["n"] += 1
                sira = cagri_sayaci["n"]
            if sira == 1:
                birinci_yaziyor.set()
                ikinci_geldi.wait(timeout=0.3)
            else:
                ikinci_geldi.set()
            return gercek_yaz(*args, **kwargs)

        def calistir(anahtar: str, fonk):
            with TestClient(self.app, base_url="http://127.0.0.1") as istemci:
                sonuclar[anahtar] = fonk(istemci)

        with patch("heatmap.web.api.dosyaya_yaz", side_effect=sarilmis_yaz):
            t1 = threading.Thread(target=calistir, args=("birinci", istek1), daemon=True)
            t1.start()
            self.assertTrue(birinci_yaziyor.wait(timeout=2), "İlk yazma başlamadı")
            t2 = threading.Thread(target=calistir, args=("ikinci", istek2), daemon=True)
            t2.start()
            t1.join(timeout=3)
            t2.join(timeout=3)
            self.assertFalse(t1.is_alive())
            self.assertFalse(t2.is_alive())

        return sonuclar["birinci"], sonuclar["ikinci"]

    def test_eszamanli_editor_kural_eklemeleri_birbirini_ezmez(self):
        y1, y2 = self._yarisli_calistir(
            lambda c: c.post(
                "/api/editor/kural",
                json={"liste": "ders_surecleri", "deger": "Birinci.exe"},
                headers=BASLIK,
            ),
            lambda c: c.post(
                "/api/editor/kural",
                json={"liste": "ders_surecleri", "deger": "Ikinci.exe"},
                headers=BASLIK,
            ),
        )
        self.assertEqual((y1.status_code, y2.status_code), (200, 200))
        self.assertNotIn(GIZLI, y1.text)
        self.assertNotIn(GIZLI, y2.text)

        kurallar = self.istemci.get("/api/editor/kurallar").json()["kurallar"]["ders_surecleri"]["degerler"]
        self.assertIn("Birinci.exe", kurallar)
        self.assertIn("Ikinci.exe", kurallar)
        dosya_metni = self.ayar_dosyasi.read_text(encoding="utf-8")
        self.assertIn("Birinci.exe", dosya_metni)
        self.assertIn("Ikinci.exe", dosya_metni)

    def test_eszamanli_ayar_ad_kategori_ve_kural_sil_birbirini_ezmez(self):
        y1, y2 = self._yarisli_calistir(
            lambda c: c.post(
                "/api/ayarlar",
                json={"degisiklikler": {"hedef.gunluk_dk": 90}},
                headers=BASLIK,
            ),
            lambda c: c.post(
                "/api/editor/ad",
                json={"surec": "Cursor.exe", "ad": "Cursor"},
                headers=BASLIK,
            ),
        )
        self.assertEqual((y1.status_code, y2.status_code), (200, 200))
        self.assertNotIn(GIZLI, y1.text)
        self.assertNotIn(GIZLI, y2.text)

        y3, y4 = self._yarisli_calistir(
            lambda c: c.post(
                "/api/editor/kategori",
                json={"kategori": "Kod", "uygulama": "Cursor", "islem": "ekle"},
                headers=BASLIK,
            ),
            lambda c: c.request(
                "DELETE",
                "/api/editor/kural",
                json={"liste": "ders_surecleri", "deger": "Code.exe"},
                headers=BASLIK,
            ),
        )
        self.assertEqual((y3.status_code, y4.status_code), (200, 200))
        self.assertNotIn(GIZLI, y3.text)
        self.assertNotIn(GIZLI, y4.text)

        ayar_gruplari = self.istemci.get("/api/ayarlar").json()["gruplar"]
        hedef_dk = next(
            a["deger"] for g in ayar_gruplari for a in g["alanlar"] if a["anahtar"] == "hedef.gunluk_dk"
        )
        self.assertEqual(hedef_dk, 90)
        editor = self.istemci.get("/api/editor/kurallar").json()
        self.assertEqual(editor["adlar"]["Cursor.exe"], "Cursor")
        self.assertIn("Cursor", editor["kategoriler"]["Kod"])
        self.assertNotIn("Code.exe", editor["kurallar"]["ders_surecleri"]["degerler"])

    def test_baslik_kontrolu_ve_hata_kodlari_degismedi(self):
        self.assertEqual(
            self.istemci.post("/api/ayarlar", json={"degisiklikler": {"hedef.gunluk_dk": 90}}).status_code,
            403,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/ayarlar",
                json={"degisiklikler": {"hedef.gunluk_dk": -1}},
                headers=BASLIK,
            ).status_code,
            400,
        )


if __name__ == "__main__":
    unittest.main()
