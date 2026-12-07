"""GitHub otomatik güncelleyici ve veri güvenliği testleri (ağ erişimi olmadan, mock ile)."""

from contextlib import closing
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import urllib.error

from heatmap.depo import Depo
from heatmap.guncelleyici import (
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


if __name__ == "__main__":
    unittest.main()
