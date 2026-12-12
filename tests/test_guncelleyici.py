"""GitHub otomatik güncelleyici ve veri güvenliği testleri (ağ erişimi olmadan, mock ile)."""

from contextlib import closing
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.error

from heatmap.depo import Depo
from heatmap.guncelleyici import (
    KAPANIS_BEKLEME_SN,
    Guncelleyici,
    degistirici_betik_metni,
    eski_guncelleme_artiklarini_temizle,
    guncelleme_oncesi_yedekle,
    guvenilir_indirme_adresi_mi,
    surum_ayristir,
    yeni_surum_var_mi,
)
from heatmap.motor import Durum


class _SahteYanit:
    def __init__(self, veri: bytes):
        self._tampon = io.BytesIO(veri)

    def read(self, boyut: int = -1) -> bytes:
        return self._tampon.read(boyut)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GuncelleyiciTesti(unittest.TestCase):
    def test_surum_karsilastirma(self):
        self.assertEqual(surum_ayristir("v0.8.0"), (0, 8))
        self.assertEqual(surum_ayristir("0.8.2-beta1"), (0, 8, 2))
        self.assertTrue(yeni_surum_var_mi("0.7.0", "v0.8.0"))
        self.assertTrue(yeni_surum_var_mi("0.8.2", "0.8.10"))
        self.assertFalse(yeni_surum_var_mi("0.8.0", "v0.8.0"))
        self.assertFalse(yeni_surum_var_mi("0.8.0", "v0.7.9"))
        self.assertFalse(yeni_surum_var_mi("0.8.0", ""))

    def test_guvenilir_indirme_adresi_dogrulamasi(self):
        self.assertTrue(guvenilir_indirme_adresi_mi(
            "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.8.0/Heatmap.exe"
        ))
        self.assertTrue(guvenilir_indirme_adresi_mi(
            "https://objects.githubusercontent.com/github-production-release-asset/Heatmap.exe"
        ))
        # HTTP veya yabancı alan adları kesinlikle reddedilmeli
        self.assertFalse(guvenilir_indirme_adresi_mi("http://github.com/Mswindler-Mert/Heatmap/Heatmap.exe"))
        self.assertFalse(guvenilir_indirme_adresi_mi("https://sahte-github.com/Heatmap.exe"))
        self.assertFalse(guvenilir_indirme_adresi_mi("https://evil.example/github.com/Heatmap.exe"))

    def test_guncelleme_oncesi_veritabani_ve_ayar_yedegi(self):
        with tempfile.TemporaryDirectory() as gecici:
            kok = Path(gecici)
            db_yolu = kok / "data" / "heatmap.db"
            db_yolu.parent.mkdir(parents=True)
            ayar_yolu = kok / "config" / "config.toml"
            ayar_yolu.parent.mkdir(parents=True)
            ayar_yolu.write_text('[hedef]\ngunluk_dk = 180\n', encoding="utf-8")

            depo = Depo(db_yolu)
            oid = depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe", "main.py"), 1000.0)
            depo.oturum_bitisini_guncelle(oid, 2800.0)

            yedek_klasoru = kok / "data" / "yedek"
            yedekler = guncelleme_oncesi_yedekle(db_yolu, ayar_yolu, yedek_klasoru, "v0.7.0")
            self.assertIn("heatmap-guncelleme-oncesi-v0.7.0.db", yedekler)
            self.assertIn("config-guncelleme-oncesi-v0.7.0.toml", yedekler)

            # Yedeklenen veritabanında kullanıcının oturumu eksiksiz duruyor mu?
            with closing(sqlite3.connect(yedek_klasoru / "heatmap-guncelleme-oncesi-v0.7.0.db")) as vt:
                sayi = vt.execute("SELECT COUNT(*) FROM oturumlar").fetchone()[0]
            self.assertEqual(sayi, 1)

    def test_eski_guncelleme_artiklari_temizlenir(self):
        with tempfile.TemporaryDirectory() as gecici:
            kok = Path(gecici)
            exe = kok / "Heatmap.exe"
            eski = kok / "Heatmap.eski.exe"
            yarim = kok / "Heatmap.yeni.exe.indiriliyor"
            veri = kok / "data"
            veri.mkdir()
            betik = veri / "guncelle_uygula.bat"
            for dosya in (exe, eski, yarim, betik):
                dosya.write_bytes(b"test")

            silinen = eski_guncelleme_artiklarini_temizle(exe, veri)
            self.assertTrue(exe.exists())
            self.assertFalse(eski.exists())
            self.assertFalse(yarim.exists())
            self.assertFalse(betik.exists())
            self.assertEqual(len(silinen), 3)

    def test_kontrol_yeni_surum_ve_cevrimdisi_dayaniklilik(self):
        yanit_json = json.dumps({
            "tag_name": "v0.9.0",
            "name": "Heatmap v0.9.0",
            "body": "- Yeni ozellikler",
            "published_at": "2026-12-07T20:00:00Z",
            "html_url": "https://github.com/Mswindler-Mert/Heatmap/releases/tag/v0.9.0",
            "assets": [
                {
                    "name": "Heatmap.exe",
                    "size": 4096,
                    "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe",
                },
                {
                    "name": "Heatmap.exe.sha256",
                    "size": 80,
                    "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe.sha256",
                },
            ],
        }).encode("utf-8")

        g = Guncelleyici(
            mevcut_surum="0.8.0",
            paketli=False,
            veri_klasoru=None,
            ayar_dosyasi=None,
            http_acici=lambda istek, timeout=10: _SahteYanit(yanit_json),
        )
        durum = g.kontrol_et(simdi=1_700_000_000.0)
        self.assertTrue(durum["yeni_surum_var"])
        self.assertEqual(durum["uzak_surum"], "0.9.0")
        self.assertFalse(durum["otomatik_uygulanabilir"])  # Kaynak modunda (.exe değil)

        # Kaynak modunda indir_ve_uygula dosyaya dokunmaz, indirme bağlantısı döndürür
        uygula = g.indir_ve_uygula()
        self.assertTrue(uygula["tamam"])
        self.assertEqual(uygula["kip"], "baglanti")
        self.assertIn("Heatmap.exe", uygula["hedef_url"])

        # Çevrimdışı durumda hata fırlatmadan temiz mesaj döndürmeli
        def ag_hatasi(istek, timeout=10):
            raise urllib.error.URLError("ag yok")

        cevrimdisi = Guncelleyici(mevcut_surum="0.8.0", paketli=False, veri_klasoru=None, ayar_dosyasi=None, http_acici=ag_hatasi)
        d2 = cevrimdisi.kontrol_et()
        self.assertTrue(d2["kontrol_edildi"])
        self.assertIsNotNone(d2["hata"])

    def test_paketli_otomatik_indir_dogrula_ve_yedekle(self):
        with tempfile.TemporaryDirectory() as gecici:
            kok = Path(gecici)
            exe_yolu = kok / "Heatmap.exe"
            exe_yolu.write_bytes(b"MZ" + b"E" * 2048)
            veri_klasoru = kok / "data"
            veri_klasoru.mkdir()
            ayar_yolu = kok / "config" / "config.toml"
            ayar_yolu.parent.mkdir()
            ayar_yolu.write_text('[hedef]\ngunluk_dk = 120\n', encoding="utf-8")
            Depo(veri_klasoru / "heatmap.db")

            sahte_yeni_exe = b"MZ" + b"Y" * 4094
            beklenen_sha = hashlib.sha256(sahte_yeni_exe).hexdigest()

            surum_yaniti = json.dumps({
                "tag_name": "v0.9.0",
                "name": "v0.9.0",
                "body": "Guncelleme notu",
                "html_url": "https://github.com/Mswindler-Mert/Heatmap/releases/tag/v0.9.0",
                "assets": [
                    {
                        "name": "Heatmap.exe",
                        "size": len(sahte_yeni_exe),
                        "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe",
                    },
                    {
                        "name": "Heatmap.exe.sha256",
                        "size": 80,
                        "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe.sha256",
                    },
                ],
            }).encode("utf-8")

            def sahte_http(istek, timeout=10):
                url = istek.full_url
                if url.endswith("/releases/latest"):
                    return _SahteYanit(surum_yaniti)
                if url.endswith(".sha256"):
                    return _SahteYanit(f"{beklenen_sha}  Heatmap.exe\n".encode("utf-8"))
                return _SahteYanit(sahte_yeni_exe)

            baslatilan_betikler: list[Path] = []
            kapanis_cagrildi = threading_bayrak = []

            g = Guncelleyici(
                mevcut_surum="0.8.0",
                paketli=True,
                platform_adi="win32",
                exe_yolu=exe_yolu,
                veri_klasoru=veri_klasoru,
                ayar_dosyasi=ayar_yolu,
                http_acici=sahte_http,
                betik_baslatici=lambda yol: baslatilan_betikler.append(yol),
                kapanis_tetikleyici=lambda: kapanis_cagrildi.append(True),
                en_kucuk_exe_bayt=1024,
            )

            durum = g.kontrol_et()
            self.assertTrue(durum["otomatik_uygulanabilir"])

            sonuc = g.indir_ve_uygula()
            self.assertTrue(sonuc["tamam"], sonuc)
            self.assertEqual(sonuc["kip"], "otomatik")
            self.assertTrue((kok / "Heatmap.yeni.exe").exists())
            self.assertEqual((kok / "Heatmap.yeni.exe").read_bytes(), sahte_yeni_exe)
            self.assertTrue((veri_klasoru / "yedek" / "heatmap-guncelleme-oncesi-v0.8.0.db").exists())
            self.assertTrue((veri_klasoru / "yedek" / "config-guncelleme-oncesi-v0.8.0.toml").exists())
            self.assertEqual(len(baslatilan_betikler), 1)
            betik_icerik = baslatilan_betikler[0].read_bytes()
            self.assertIn(b"\r\n", betik_icerik)
            self.assertIn(b"chcp 65001", betik_icerik)
            _ = threading_bayrak

    def test_bozuk_sha256_reddedilir(self):
        with tempfile.TemporaryDirectory() as gecici:
            kok = Path(gecici)
            exe_yolu = kok / "Heatmap.exe"
            exe_yolu.write_bytes(b"MZ" + b"E" * 2048)
            sahte_yeni_exe = b"MZ" + b"X" * 2048

            surum_yaniti = json.dumps({
                "tag_name": "v0.9.0",
                "html_url": "https://github.com/Mswindler-Mert/Heatmap/releases/tag/v0.9.0",
                "assets": [
                    {
                        "name": "Heatmap.exe",
                        "size": len(sahte_yeni_exe),
                        "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe",
                    },
                    {
                        "name": "Heatmap.exe.sha256",
                        "size": 80,
                        "browser_download_url": "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe.sha256",
                    },
                ],
            }).encode("utf-8")

            def sahte_http(istek, timeout=10):
                if istek.full_url.endswith("/releases/latest"):
                    return _SahteYanit(surum_yaniti)
                if istek.full_url.endswith(".sha256"):
                    return _SahteYanit(("0" * 64 + "  Heatmap.exe").encode("utf-8"))
                return _SahteYanit(sahte_yeni_exe)

            g = Guncelleyici(
                mevcut_surum="0.8.0",
                paketli=True,
                platform_adi="win32",
                exe_yolu=exe_yolu,
                veri_klasoru=kok / "data",
                ayar_dosyasi=None,
                http_acici=sahte_http,
                betik_baslatici=lambda yol: None,
                en_kucuk_exe_bayt=1024,
            )
            g.kontrol_et()
            sonuc = g.indir_ve_uygula()
            self.assertFalse(sonuc["tamam"])
            self.assertIn("SHA-256", sonuc["mesaj"])
            self.assertFalse((kok / "Heatmap.yeni.exe").exists())
            self.assertFalse((kok / "Heatmap.yeni.exe.indiriliyor").exists())

    def test_degistirici_betik_geri_alma_icermeli(self):
        metin = degistirici_betik_metni(
            Path(r"C:\Masaüstü\Heatmap.exe"),
            Path(r"C:\Masaüstü\Heatmap.yeni.exe"),
            Path(r"C:\Masaüstü\Heatmap.eski.exe"),
            pid=4321,
        )
        self.assertIn('PID eq 4321', metin)
        self.assertIn('move /Y "%ESKI%" "%HEDEF%"', metin)


# ----------------------------------------------------------------------------------------------
#  TEST_PLANI.md: eşzamanlılık, betik hata dalları, artık temizliği, bütünlük ve sürüm kenarları
# ----------------------------------------------------------------------------------------------
SAYFA = "https://github.com/Mswindler-Mert/Heatmap/releases/tag/v0.9.0"
EXE_URL = "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/Heatmap.exe"
SHA_URL = EXE_URL + ".sha256"
SUMS_URL = "https://github.com/Mswindler-Mert/Heatmap/releases/download/v0.9.0/SHA256SUMS.txt"
YENI_EXE = b"MZ" + b"Y" * 4094
YENI_EXE_BOYUT = len(YENI_EXE)


def _surum_yaniti(varliklar: list[dict], etiket: str = "v0.9.0") -> bytes:
    return json.dumps({"tag_name": etiket, "name": etiket, "html_url": SAYFA, "assets": varliklar}).encode("utf-8")


def _exe_varligi(boyut=YENI_EXE_BOYUT) -> dict:
    return {"name": "Heatmap.exe", "size": boyut, "browser_download_url": EXE_URL}


def _zaman_asimli(islev, sure: float = 2.0):
    """İşi daemon thread'de çalıştırır; (bitti_mi, sonuç) döndürür. Ana thread asla sonsuza dek beklemez."""
    sonuc: list = []
    is_parcacigi = threading.Thread(target=lambda: sonuc.append(islev()), daemon=True)
    is_parcacigi.start()
    is_parcacigi.join(timeout=sure)
    return (not is_parcacigi.is_alive()), (sonuc[0] if sonuc else None)


class GuncelleyiciEszamanlilikTesti(unittest.TestCase):
    """T-G1 (K1): sürmekte olan bir kontrol varken ikinci çağrı kilitlenmemeli."""

    def _asili_guncelleyici(self):
        girdi, birak = threading.Event(), threading.Event()
        self.addCleanup(birak.set)   # Test düşse bile asılı thread'ler serbest kalır

        def asili_http(istek, timeout=10):
            girdi.set()
            birak.wait(timeout=10)   # Sınırlı bekleme: hiçbir thread sonsuza dek takılmaz
            return _SahteYanit(_surum_yaniti([_exe_varligi()]))

        g = Guncelleyici(mevcut_surum="0.8.0", paketli=False, veri_klasoru=None, ayar_dosyasi=None,
                         http_acici=asili_http)
        a = threading.Thread(target=g.kontrol_et, daemon=True)
        a.start()
        self.assertTrue(girdi.wait(timeout=2), "A thread'i HTTP açıcıya girmedi")
        return g, a, birak

    def test_esanli_kontrol_et_kilitlenmez(self):
        g, a, birak = self._asili_guncelleyici()
        bitti, durum_b = _zaman_asimli(g.kontrol_et)
        self.assertTrue(bitti, "İkinci kontrol_et çağrısı kilitlendi")
        self.assertTrue(durum_b["kontrol_suruyor"])

        birak.set()
        a.join(timeout=2)
        self.assertFalse(a.is_alive())
        bitti, durum = _zaman_asimli(g.durum)
        self.assertTrue(bitti, "durum() kilitlendi")
        self.assertFalse(durum["kontrol_suruyor"])

    def test_kontrol_surerken_indir_ve_uygula_kilitlenmez(self):
        g, _a, _birak = self._asili_guncelleyici()
        bitti, sonuc = _zaman_asimli(g.indir_ve_uygula)
        self.assertTrue(bitti, "indir_ve_uygula kontrol sürerken kilitlendi")
        self.assertFalse(sonuc["tamam"])
        self.assertEqual(sonuc["kip"], "mesgul")


class GuncelleyiciBetikVeArtikTesti(unittest.TestCase):
    HEDEF = Path(r"C:\Uygulama\Heatmap.exe")
    YENI = Path(r"C:\Uygulama\Heatmap.yeni.exe")
    ESKI = Path(r"C:\Uygulama\Heatmap.eski.exe")

    def _betik(self, hedef=None) -> str:
        return degistirici_betik_metni(hedef or self.HEDEF, self.YENI, self.ESKI, pid=4321)

    def test_betik_ascii_yolda_tamamen_ascii_ve_crlf(self):
        metin = self._betik()
        metin.encode("ascii")   # ASCII değilse UnicodeEncodeError
        self.assertTrue(metin.endswith("\r\n"))
        self.assertNotIn("\n", metin.replace("\r\n", ""), "Yalın LF satır sonu var")

    def test_betik_ilk_iki_satir_turkce_yolda_da_ascii(self):
        metin = degistirici_betik_metni(
            Path(r"C:\Masaüstü\Heatmap.exe"), Path(r"C:\Masaüstü\Heatmap.yeni.exe"),
            Path(r"C:\Masaüstü\Heatmap.eski.exe"), pid=1,
        )
        for satir in metin.split("\r\n")[:2]:
            satir.encode("ascii")
        self.assertEqual(metin.split("\r\n")[1], "chcp 65001 >nul")

    def test_betik_hata_dallarinda_uygulamayi_yeniden_baslatir(self):
        satirlar = self._betik().split("\r\n")
        cikislar = [i for i, satir in enumerate(satirlar) if satir.strip() == "exit /b 1"]
        self.assertEqual(len(cikislar), 2, "Beklenen iki hata dalı bulunamadı (betik değişmiş olabilir)")
        for i in cikislar:
            onceki = satirlar[max(0, i - 4):i]
            self.assertTrue(
                any(re.search(r'start "" "%(HEDEF|ESKI)%"', s) for s in onceki),
                f"{i + 1}. satırdaki exit /b 1 öncesinde uygulamayı başlatan satır yok",
            )

    def test_betik_kapanis_bekleme_suresi_yeterli(self):
        self.assertGreaterEqual(KAPANIS_BEKLEME_SN, 60)
        metin = self._betik()
        eslesme = re.search(r"for /L %%I in \(1,1,(\d+)\) do \(", metin)
        self.assertIsNotNone(eslesme)
        self.assertGreaterEqual(int(eslesme.group(1)), 60)

        ozel = degistirici_betik_metni(self.HEDEF, self.YENI, self.ESKI, pid=4321, kapanis_bekleme_sn=120)
        self.assertIn("for /L %%I in (1,1,120) do (", ozel)

    def test_betik_yuzde_isaretini_kacislar(self):
        metin = degistirici_betik_metni(
            Path(r"C:\Yuzde100%\Heatmap.exe"),
            Path(r"C:\Yuzde100%\Heatmap.yeni.exe"),
            Path(r"C:\Yuzde100%\Heatmap.eski.exe"),
            pid=4321,
        )
        self.assertIn(r'set "HEDEF=C:\Yuzde100%%\Heatmap.exe"', metin)
        self.assertIn(r'set "YENI=C:\Yuzde100%%\Heatmap.yeni.exe"', metin)
        self.assertIn(r'set "ESKI=C:\Yuzde100%%\Heatmap.eski.exe"', metin)

    def test_acilis_temizligi_heatmap_yeni_exe_dosyasini_da_siler(self):
        with tempfile.TemporaryDirectory() as gecici:
            kok = Path(gecici)
            exe, yeni = kok / "Heatmap.exe", kok / "Heatmap.yeni.exe"
            for dosya in (exe, yeni):
                dosya.write_bytes(b"test")
            eski_guncelleme_artiklarini_temizle(exe, kok / "data")
            self.assertTrue(exe.exists())
            self.assertFalse(yeni.exists())


class GuncelleyiciButunlukTesti(unittest.TestCase):
    """T-G4: indirme/bütünlük kenar durumları (ağ yok, geçici klasörde)."""

    def _kur(self, varliklar, http_hedefleri):
        """Paketli bir Guncelleyici kurar. `http_hedefleri`: url sonu -> yanıt (bytes ya da çağrılabilir)."""
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.exe = self.kok / "Heatmap.exe"
        self.exe.write_bytes(b"MZ" + b"E" * 2048)
        self.betikler: list[Path] = []

        def http(istek, timeout=10):
            url = istek.full_url
            if url.endswith("/releases/latest"):
                return _SahteYanit(_surum_yaniti(varliklar))
            for son, yanit in http_hedefleri.items():
                if url.endswith(son):
                    return yanit() if callable(yanit) else _SahteYanit(yanit)
            raise AssertionError(f"Beklenmeyen istek: {url}")

        g = Guncelleyici(
            mevcut_surum="0.8.0", paketli=True, platform_adi="win32", exe_yolu=self.exe,
            veri_klasoru=self.kok / "data", ayar_dosyasi=None, http_acici=http,
            betik_baslatici=self.betikler.append, en_kucuk_exe_bayt=1024,
        )
        g.kontrol_et()
        return g

    def test_sha256_dosyasi_yoksa_guncelleme_reddedilir(self):
        # Bulgu 5: .sha256 varlığı yoksa .exe bile indirilmeden güncelleme reddedilir.
        g = self._kur([_exe_varligi()], {})
        sonuc = g.indir_ve_uygula()
        self.assertFalse(sonuc["tamam"], sonuc)
        self.assertEqual(sonuc["kip"], "hata")
        self.assertIn("SHA-256", sonuc["mesaj"])
        self.assertEqual(self.betikler, [])
        self.assertFalse((self.kok / "Heatmap.yeni.exe").exists())

    def test_sha256_indirmesi_agdan_koparsa_guncelleme_reddedilir(self):
        def kopuk():
            raise urllib.error.URLError("ag yok")

        varliklar = [_exe_varligi(), {"name": "Heatmap.exe.sha256", "size": 80, "browser_download_url": SHA_URL}]
        g = self._kur(varliklar, {".sha256": kopuk})
        sonuc = g.indir_ve_uygula()
        self.assertFalse(sonuc["tamam"], sonuc)
        self.assertEqual(sonuc["kip"], "hata")
        self.assertIn("SHA-256", sonuc["mesaj"])
        self.assertEqual(self.betikler, [])
        self.assertFalse((self.kok / "Heatmap.yeni.exe").exists())

    def test_sha256sums_dosyasinda_heatmap_exe_satiri_secilir(self):
        gercek = hashlib.sha256(YENI_EXE).hexdigest()
        sums = (f"{'a' * 64}  Baska.zip\n{gercek}  Heatmap.exe\n").encode("utf-8")
        varliklar = [_exe_varligi(), {"name": "SHA256SUMS.txt", "size": 200, "browser_download_url": SUMS_URL}]
        g = self._kur(varliklar, {"SHA256SUMS.txt": sums, "Heatmap.exe": YENI_EXE})
        sonuc = g.indir_ve_uygula()
        self.assertTrue(sonuc["tamam"], sonuc)

    def test_sha256sums_dosyasinda_heatmap_exe_yoksa_reddedilir(self):
        sums = f"{'a' * 64}  Baska.zip\n".encode("utf-8")
        varliklar = [_exe_varligi(), {"name": "SHA256SUMS.txt", "size": 200, "browser_download_url": SUMS_URL}]
        g = self._kur(varliklar, {"SHA256SUMS.txt": sums})
        sonuc = g.indir_ve_uygula()
        self.assertFalse(sonuc["tamam"], sonuc)
        self.assertEqual(sonuc["kip"], "hata")
        self.assertIn("SHA-256", sonuc["mesaj"])
        self.assertEqual(self.betikler, [])

    def test_bozuk_size_alani_internet_yok_hatasi_vermez(self):
        g = self._kur([_exe_varligi(boyut="abc")], {})
        durum = g.durum()
        self.assertNotIn("İnternet", durum["hata"] or "")
        self.assertEqual(durum["boyut_bayt"], 0)
        self.assertTrue(durum["yeni_surum_var"])

    def test_size_sifir_ve_sonsuz_akis_ust_sinirda_durur(self):
        # T-G4 madde 5: size=0 ve sonsuz akış diski doldurmadan üst sınırda kesilmeli.
        okunan_parca = [0]

        class _SonsuzAkis:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, boyut: int = -1) -> bytes:
                okunan_parca[0] += 1
                if okunan_parca[0] == 1:
                    return b"MZ" + b"X" * 4094
                return b"X" * 4096

        gercek_sha = hashlib.sha256(YENI_EXE).hexdigest()
        varliklar = [_exe_varligi(boyut=0), {"name": "Heatmap.exe.sha256", "size": 80, "browser_download_url": SHA_URL}]
        g = self._kur(varliklar, {".sha256": f"{gercek_sha}  Heatmap.exe\n".encode("utf-8"), "Heatmap.exe": _SonsuzAkis})
        g.en_buyuk_exe_bayt = 12_000
        sonuc = g.indir_ve_uygula()
        self.assertFalse(sonuc["tamam"])
        self.assertEqual(sonuc["kip"], "hata")
        self.assertIn("üst sınır", sonuc["mesaj"])
        self.assertLessEqual(okunan_parca[0], 5)
        self.assertFalse((self.kok / "Heatmap.yeni.exe.indiriliyor").exists())
        self.assertFalse(g.durum()["indiriliyor"])

    def test_indirme_ortasinda_oserror_gecici_dosyayi_siler(self):
        okuma_sayaci = [0]

        class _YarimKalan(_SahteYanit):
            def __init__(self):
                super().__init__(YENI_EXE)

            def read(self, boyut: int = -1) -> bytes:
                okuma_sayaci[0] += 1
                if okuma_sayaci[0] == 2:
                    raise OSError("baglanti koptu")
                return super().read(1024)

        gercek_sha = hashlib.sha256(YENI_EXE).hexdigest()
        varliklar = [_exe_varligi(), {"name": "Heatmap.exe.sha256", "size": 80, "browser_download_url": SHA_URL}]
        g = self._kur(varliklar, {".sha256": f"{gercek_sha}  Heatmap.exe\n".encode("utf-8"), "Heatmap.exe": _YarimKalan})
        sonuc = g.indir_ve_uygula()
        self.assertEqual(okuma_sayaci[0], 2)   # İndirmeye gerçekten başlandığını doğrula
        self.assertFalse(sonuc["tamam"])
        self.assertEqual(sonuc["kip"], "hata")
        self.assertFalse((self.kok / "Heatmap.yeni.exe.indiriliyor").exists())
        self.assertFalse((self.kok / "Heatmap.yeni.exe").exists())
        self.assertFalse(g.durum()["indiriliyor"])
        self.assertEqual(self.betikler, [])
        self.assertEqual(self.exe.read_bytes()[:2], b"MZ")   # Çalışan exe'ye dokunulmadı

    def test_404_sonrasi_indir_url_bosalir(self):
        yanitlar = iter([_surum_yaniti([_exe_varligi()]), None])

        def http(istek, timeout=10):
            yanit = next(yanitlar)
            if yanit is None:
                hata = urllib.error.HTTPError(istek.full_url, 404, "Not Found", {}, io.BytesIO(b""))
                self.addCleanup(hata.close)
                raise hata
            return _SahteYanit(yanit)

        g = Guncelleyici(mevcut_surum="0.8.0", paketli=True, platform_adi="win32",
                         exe_yolu=Path("Heatmap.exe"), veri_klasoru=None, ayar_dosyasi=None, http_acici=http)
        self.assertTrue(g.kontrol_et()["indir_url"])
        durum = g.kontrol_et()
        self.assertFalse(durum["yeni_surum_var"])
        self.assertEqual(durum["indir_url"], "")


class SurumKarsilastirmaKenarTesti(unittest.TestCase):
    """T-G5: sürüm karşılaştırma kenarları."""

    def test_sayisal_siralama_sozluk_siralamasi_degil(self):
        self.assertTrue(yeni_surum_var_mi("0.9.0", "v0.10.0"))
        self.assertFalse(yeni_surum_var_mi("0.10.0", "0.9.0"))

    def test_sondaki_sifirlar_esdegerdir(self):
        self.assertFalse(yeni_surum_var_mi("0.9.0", "0.9"))
        self.assertFalse(yeni_surum_var_mi("0.9", "0.9.0"))

    def test_on_surum_eki_belgelenen_davranis(self):
        # Mevcut davranış: "-rc1" eki atılır, bu yüzden 0.9.0-rc1 -> 0.9.0 yükseltmesi "yeni sürüm" SAYILMAZ.
        self.assertFalse(yeni_surum_var_mi("0.9.0-rc1", "0.9.0"))

    def test_bos_ve_bozuk_girdiler_istisna_atmaz(self):
        self.assertFalse(yeni_surum_var_mi("0.9.0", ""))
        self.assertFalse(yeni_surum_var_mi("", "abc"))
        self.assertFalse(yeni_surum_var_mi("", ""))
        self.assertFalse(yeni_surum_var_mi(None, None))   # type: ignore[arg-type]
        self.assertFalse(yeni_surum_var_mi("0.9.0", "v"))


if __name__ == "__main__":
    unittest.main()
