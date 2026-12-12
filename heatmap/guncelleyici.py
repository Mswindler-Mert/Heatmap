"""GitHub Releases üzerinden sürüm kontrolü ve veri güvenli otomatik güncelleyici.

Veri güvenliği mimarisi:
  1. Tek dosya .exe (PyInstaller) çalışırken program kodları geçici `_MEIPASS` klasöründedir;
     kullanıcının veritabanı (`data/heatmap.db`) ve ayarları (`config/config.toml`) ise
     `.exe` dosyasının YANINDAKİ klasörlerde durur (`heatmap/ayarlar.py: kok_klasorleri`).
     Yani `Heatmap.exe` yenisiyle değiştirildiğinde kullanıcı verisine hiç dokunulmaz.
  2. Ek güvence olarak, otomatik güncelleme uygulanmadan hemen önce veritabanının tutarlı
     bir SQLite anlık yedeği (`data/yedek/heatmap-guncelleme-oncesi-vX.Y.Z.db`) ve ayar
     dosyasının yedeği (`data/yedek/config-guncelleme-oncesi-vX.Y.Z.toml`) alınır.
  3. İndirilen yeni `.exe` önce `.indiriliyor` uzantısıyla yazılır; Windows çalıştırılabilir
     dosya imzası (`MZ`), dosya boyutu ve zorunlu SHA-256 özeti doğrulandıktan sonra devreye
     alınır. Değiştirme sırasında bir sorun çıkarsa eski `.exe` otomatik geri yüklenir ve
     yeniden başlatılır.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from heatmap import __version__
from heatmap.ayarlar import KISISEL_DOSYA, KOK, PAKETLI, VERI_KLASORU

DEPO_YOLU = "Mswindler-Mert/Heatmap"
SURUM_API_URL = f"https://api.github.com/repos/{DEPO_YOLU}/releases/latest"
SURUM_SAYFASI_URL = f"https://github.com/{DEPO_YOLU}/releases/latest"

# Yalnızca resmi GitHub alan adlarından HTTPS üzerinden güncelleme indirilebilir.
GUVENILIR_ALAN_SONEKLERI = (
    "github.com",
    "githubusercontent.com",
)

AG_ZAMAN_ASIMI_SN = 10
INDIRME_ZAMAN_ASIMI_SN = 120
# Kapanışta takipçi, bulut eşitleme, yedekçi ve web sunucusu durdurma toplamı 25 sn'yi
# aşabildiği için betik en çok bu kadar saniye bekler (süreç erken kapanırsa hemen devam eder).
KAPANIS_BEKLEME_SN = 90
EN_KUCUK_EXE_BAYT = 100_000          # Bozuk/boş yanıtları reddetmek için alt sınır (gerçek .exe ~23 MB)
EN_BUYUK_EXE_BAYT = 200 * 1024 * 1024  # Sınırsız/bozuk akışta diskin dolmasını önleyen üst sınır (200 MB)


def surum_temizle(metin: str) -> str:
    """'v0.8.0' -> '0.8.0'."""
    return (metin or "").strip().lstrip("vV").strip()


def surum_ayristir(metin: str) -> tuple[int, ...]:
    """Sürüm metnini karşılaştırılabilir tam sayı demetine çevirir: 'v0.8.0-beta1' -> (0, 8, 0)."""
    temiz = surum_temizle(metin).split("-", 1)[0].split("+", 1)[0]
    if not temiz:
        return (0,)
    parcalar: list[int] = []
    for parca in temiz.split("."):
        eslesme = re.match(r"^(\d+)", parca.strip())
        parcalar.append(int(eslesme.group(1)) if eslesme else 0)
    while len(parcalar) > 1 and parcalar[-1] == 0:
        parcalar.pop()
    return tuple(parcalar) or (0,)


def yeni_surum_var_mi(mevcut_surum: str, uzak_surum: str) -> bool:
    """Uzak sürüm numarası mevcut sürümden kesin olarak büyükse True döndürür."""
    if not surum_temizle(uzak_surum):
        return False
    return surum_ayristir(uzak_surum) > surum_ayristir(mevcut_surum)


def guvenilir_indirme_adresi_mi(url: str) -> bool:
    """İndirme bağlantısının HTTPS ve resmi GitHub alan adına ait olduğunu doğrular."""
    if not url or not isinstance(url, str):
        return False
    ayrisim = urllib.parse.urlparse(url.strip())
    if ayrisim.scheme.lower() != "https":
        return False
    alan = (ayrisim.hostname or "").lower().rstrip(".")
    if not alan:
        return False
    return any(alan == ek or alan.endswith(f".{ek}") for ek in GUVENILIR_ALAN_SONEKLERI)


def _dosya_etiketi_temizle(surum: str) -> str:
    temiz = re.sub(r"[^0-9A-Za-z._-]+", "-", surum_temizle(surum) or "bilinmiyor")
    return temiz.strip("-") or "bilinmiyor"


def guncelleme_oncesi_yedekle(
    db_yolu: Path | None,
    ayar_dosyasi: Path | None,
    yedek_klasoru: Path | None,
    mevcut_surum: str,
) -> list[str]:
    """Güncelleme uygulanmadan önce veritabanı ve config.toml yedeği alır.

    Alınan yedek dosyalarının adlarını döndürür.
    """
    if yedek_klasoru is None:
        return []
    yedek_klasoru = Path(yedek_klasoru)
    yedek_klasoru.mkdir(parents=True, exist_ok=True)
    etiket = _dosya_etiketi_temizle(mevcut_surum)
    alinanlar: list[str] = []

    if db_yolu is not None and Path(db_yolu).exists():
        hedef_db = yedek_klasoru / f"heatmap-guncelleme-oncesi-v{etiket}.db"
        gecici_db = hedef_db.with_suffix(".db.yaziliyor")
        kaynak = sqlite3.connect(db_yolu, timeout=5)
        try:
            hedef_vt = sqlite3.connect(gecici_db)
            try:
                kaynak.backup(hedef_vt)
            finally:
                hedef_vt.close()
        finally:
            kaynak.close()
        gecici_db.replace(hedef_db)
        alinanlar.append(hedef_db.name)

    if ayar_dosyasi is not None and Path(ayar_dosyasi).exists():
        hedef_ayar = yedek_klasoru / f"config-guncelleme-oncesi-v{etiket}.toml"
        shutil.copyfile(ayar_dosyasi, hedef_ayar)
        alinanlar.append(hedef_ayar.name)

    return alinanlar


def eski_guncelleme_artiklarini_temizle(exe_yolu: Path, veri_klasoru: Path | None = None) -> list[str]:
    """Tamamlanmış ya da yarıda kalmış bir güncellemeden kalan geçici dosyaları açılışta temizler."""
    exe_yolu = Path(exe_yolu)
    adaylar = [
        exe_yolu.with_name(f"{exe_yolu.stem}.eski{exe_yolu.suffix}"),
        exe_yolu.with_name(f"{exe_yolu.stem}.yeni{exe_yolu.suffix}"),
        exe_yolu.with_name(f"{exe_yolu.stem}.yeni{exe_yolu.suffix}.indiriliyor"),
    ]
    if veri_klasoru is not None:
        adaylar.append(Path(veri_klasoru) / "guncelle_uygula.bat")

    silinenler: list[str] = []
    for yol in adaylar:
        if not yol.exists():
            continue
        try:
            yol.unlink()
            silinenler.append(yol.name)
        except OSError:
            pass
    return silinenler


def _bat_degeri_kacisla(deger: Path | str) -> str:
    """Windows .bat dosyasında `%` işaretini değişken açılımından korumak için `%%` yapar."""
    return str(deger).replace("%", "%%")


def degistirici_betik_metni(
    hedef_exe: Path,
    yeni_exe: Path,
    eski_exe: Path,
    pid: int,
    kapanis_bekleme_sn: int = KAPANIS_BEKLEME_SN,
) -> str:
    """Çalışan .exe kapandıktan sonra dosyayı güvenle değiştiren Windows .bat betiği üretir.

    İlk iki satır saf ASCII'dir ve UTF-8 kod sayfasını (`chcp 65001`) etkinleştirir;
    böylece Türkçe karakter içeren kullanıcı klasörlerinde de güvenle çalışır.
    Yeni dosya taşınamazsa eski `.exe` geri yüklenir ve her hata dalında uygulama
    yeniden başlatılır (kullanıcı takipsiz ve kapalı kalmaz).
    """
    pid_int = int(pid)
    bekleme_adimi = max(1, int(kapanis_bekleme_sn))
    hedef_metin = _bat_degeri_kacisla(hedef_exe)
    yeni_metin = _bat_degeri_kacisla(yeni_exe)
    eski_metin = _bat_degeri_kacisla(eski_exe)

    satirlar = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f'set "HEDEF={hedef_metin}"',
        f'set "YENI={yeni_metin}"',
        f'set "ESKI={eski_metin}"',
        f"for /L %%I in (1,1,{bekleme_adimi}) do (",
        f'    tasklist /FI "PID eq {pid_int}" 2>nul | find "{pid_int}" >nul',
        "    if errorlevel 1 goto tasi",
        "    ping 127.0.0.1 -n 2 >nul",
        ")",
        ":tasi",
        'if exist "%ESKI%" del /F /Q "%ESKI%" >nul 2>&1',
        "for /L %%J in (1,1,10) do (",
        '    move /Y "%HEDEF%" "%ESKI%" >nul 2>&1',
        "    if not errorlevel 1 goto yerlestir",
        "    ping 127.0.0.1 -n 2 >nul",
        ")",
        f'tasklist /FI "PID eq {pid_int}" 2>nul | find "{pid_int}" >nul',
        'if errorlevel 1 if exist "%HEDEF%" start "" "%HEDEF%"',
        'del /F /Q "%~f0" >nul 2>&1',
        "exit /b 1",
        ":yerlestir",
        'move /Y "%YENI%" "%HEDEF%" >nul 2>&1',
        "if errorlevel 1 goto geri_yukle",
        'del /F /Q "%ESKI%" >nul 2>&1',
        'start "" "%HEDEF%"',
        'del /F /Q "%~f0" >nul 2>&1',
        "exit /b 0",
        ":geri_yukle",
        'move /Y "%ESKI%" "%HEDEF%" >nul 2>&1',
        'if exist "%HEDEF%" start "" "%HEDEF%"',
        'if not exist "%HEDEF%" if exist "%ESKI%" start "" "%ESKI%"',
        'del /F /Q "%~f0" >nul 2>&1',
        "exit /b 1",
        "",
    ]
    return "\r\n".join(satirlar)


def _sha256_ayristir(metin: str, dosya_adi: str = "Heatmap.exe") -> str | None:
    """`Heatmap.exe.sha256` veya `SHA256SUMS.txt` içeriğinden hedef dosyanın 64 haneli özetini ayıklar."""
    hedef_ad = Path(dosya_adi.replace("\\", "/")).name.lower() if dosya_adi else ""
    eslesmeler: list[tuple[str, str]] = []
    for satir in (metin or "").lstrip("\ufeff").splitlines():
        eslesme = re.match(r"^\s*([a-fA-F0-9]{64})(?:\s+\*?(.+?))?\s*$", satir)
        if not eslesme:
            continue
        ozet = eslesme.group(1).lower()
        ham_ad = (eslesme.group(2) or "").strip()
        ad = Path(ham_ad.replace("\\", "/")).name.lower() if ham_ad else ""
        eslesmeler.append((ozet, ad))

    if not eslesmeler:
        return None
    if hedef_ad:
        for ozet, ad in eslesmeler:
            if ad == hedef_ad:
                return ozet
    # Tek satırlık yalın özet dosyası (dosya adı belirtilmemiş `.sha256`)
    if len(eslesmeler) == 1 and not eslesmeler[0][1]:
        return eslesmeler[0][0]
    return None


class Guncelleyici:
    """GitHub Releases API üzerinden yeni sürüm kontrolü ve güvenli güncelleme yöneticisi."""

    def __init__(
        self,
        mevcut_surum: str = __version__,
        paketli: bool = PAKETLI,
        exe_yolu: Path | None = None,
        veri_klasoru: Path | None = VERI_KLASORU,
        ayar_dosyasi: Path | None = KISISEL_DOSYA,
        yedek_klasoru: Path | None = None,
        kapanis_tetikleyici: Callable[[], None] | None = None,
        http_acici: Callable[..., object] | None = None,
        betik_baslatici: Callable[[Path], None] | None = None,
        platform_adi: str | None = None,
        en_kucuk_exe_bayt: int = EN_KUCUK_EXE_BAYT,
        en_buyuk_exe_bayt: int = EN_BUYUK_EXE_BAYT,
    ):
        self.mevcut_surum = surum_temizle(mevcut_surum) or __version__
        self.paketli = bool(paketli)
        self.platform_adi = platform_adi or sys.platform
        self.exe_yolu = Path(exe_yolu) if exe_yolu is not None else (
            Path(sys.executable).resolve() if self.paketli else (KOK / "Heatmap.exe")
        )
        self.veri_klasoru = Path(veri_klasoru) if veri_klasoru is not None else None
        self.ayar_dosyasi = Path(ayar_dosyasi) if ayar_dosyasi is not None else None
        self.yedek_klasoru = (
            Path(yedek_klasoru)
            if yedek_klasoru is not None
            else (self.veri_klasoru / "yedek" if self.veri_klasoru is not None else None)
        )
        self.kapanis_tetikleyici = kapanis_tetikleyici
        self._http_acici = http_acici or urllib.request.urlopen
        self._betik_baslatici = betik_baslatici or self._varsayilan_betik_baslat
        self.en_kucuk_exe_bayt = en_kucuk_exe_bayt
        self.en_buyuk_exe_bayt = en_buyuk_exe_bayt

        self._kilit = threading.Lock()
        self._kontrol_edildi = False
        self._kontrol_suruyor = False
        self._indiriliyor = False
        self._kontrol_zamani: str | None = None
        self._uzak_surum = ""
        self._baslik = ""
        self._notlar = ""
        self._yayin_tarihi = ""
        self._sayfa_url = SURUM_SAYFASI_URL
        self._indir_url = ""
        self._indir_dosya_adi = "Heatmap.exe"
        self._sha256_url = ""
        self._boyut_bayt = 0
        self._yeni_var = False
        self._hata: str | None = None
        self._son_mesaj = ""

    @staticmethod
    def _varsayilan_betik_baslat(betik_yolu: Path) -> None:
        bayraklar = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["cmd.exe", "/c", str(betik_yolu)],
            cwd=str(betik_yolu.parent),
            creationflags=bayraklar,
            close_fds=True,
        )

    def _otomatik_uygulanabilir_mi(self, indir_url: str) -> bool:
        return (
            self.paketli
            and self.platform_adi == "win32"
            and bool(indir_url)
            and guvenilir_indirme_adresi_mi(indir_url)
        )

    def _durum_kilitsiz(self) -> dict:
        """`self._kilit` tutuluyorken durum sözlüğü üretir (kilit yeniden girişini önlemek için)."""
        indir_url = self._indir_url
        otomatik = self._otomatik_uygulanabilir_mi(indir_url)
        return {
            "mevcut_surum": self.mevcut_surum,
            "paketli": self.paketli,
            "kontrol_edildi": self._kontrol_edildi,
            "kontrol_suruyor": self._kontrol_suruyor,
            "indiriliyor": self._indiriliyor,
            "kontrol_zamani": self._kontrol_zamani,
            "yeni_surum_var": self._yeni_var,
            "uzak_surum": self._uzak_surum,
            "baslik": self._baslik,
            "notlar": self._notlar,
            "yayin_tarihi": self._yayin_tarihi,
            "sayfa_url": self._sayfa_url,
            "indir_url": indir_url,
            "boyut_bayt": self._boyut_bayt,
            "otomatik_uygulanabilir": otomatik,
            "veri_klasoru": str(self.veri_klasoru) if self.veri_klasoru else "",
            "veri_guvencesi": (
                "Verilerin data/ ve config/ klasörlerinde ayrı tutulur; "
                "güncelleme öncesi otomatik yedek alınır ve hiçbir kaydın silinmez."
            ),
            "hata": self._hata,
            "son_mesaj": self._son_mesaj,
        }

    def durum(self) -> dict:
        """Arayüzün üst bildirim çubuğu ve Ayarlar sekmesi için anlık güncelleme durumu."""
        with self._kilit:
            return self._durum_kilitsiz()

    def _istek_yap(self, url: str, kabul: str = "application/vnd.github+json", sure: int = AG_ZAMAN_ASIMI_SN) -> bytes:
        istek = urllib.request.Request(
            url,
            headers={
                "Accept": kabul,
                "User-Agent": f"Heatmap/{self.mevcut_surum}",
            },
        )
        with self._http_acici(istek, timeout=sure) as yanit:  # type: ignore[attr-defined]
            return yanit.read()

    def kontrol_et(self, simdi: float | None = None) -> dict:
        """GitHub Releases API üzerinden en son yayınlanan sürümü kontrol eder."""
        with self._kilit:
            if self._kontrol_suruyor:
                # Kilit tutulurken `durum()` çağırmak yeniden girilemeyen kilitte deadlock yaratır.
                return self._durum_kilitsiz()
            self._kontrol_suruyor = True

        zaman_metni = datetime.fromtimestamp(simdi if simdi is not None else time.time()).isoformat(timespec="seconds")
        try:
            ham = self._istek_yap(SURUM_API_URL)
            veri = json.loads(ham.decode("utf-8"))
            if not isinstance(veri, dict):
                raise ValueError("Geçersiz sürüm yanıtı")

            etiket = surum_temizle(str(veri.get("tag_name") or ""))
            baslik = str(veri.get("name") or (f"v{etiket}" if etiket else "")).strip()
            notlar = str(veri.get("body") or "").strip()[:3000]
            yayin_tarihi = str(veri.get("published_at") or "").strip()
            sayfa_url = str(veri.get("html_url") or SURUM_SAYFASI_URL).strip()
            if not guvenilir_indirme_adresi_mi(sayfa_url):
                sayfa_url = SURUM_SAYFASI_URL

            indir_url = ""
            indir_dosya_adi = ""
            sha256_url = ""
            boyut_bayt = 0
            for varlik in veri.get("assets") or []:
                if not isinstance(varlik, dict):
                    continue
                ad = str(varlik.get("name") or "").strip()
                baglanti = str(varlik.get("browser_download_url") or "").strip()
                if not guvenilir_indirme_adresi_mi(baglanti):
                    continue
                ad_kucuk = ad.lower()
                if ad_kucuk.endswith(".exe.sha256") or ad_kucuk == "sha256sums.txt":
                    sha256_url = baglanti
                elif ad_kucuk == "heatmap.exe" or (not indir_url and ad_kucuk.endswith(".exe")):
                    indir_url = baglanti
                    indir_dosya_adi = ad
                    try:
                        boyut_bayt = max(0, int(varlik.get("size") or 0))
                    except (TypeError, ValueError):
                        boyut_bayt = 0

            yeni_var = yeni_surum_var_mi(self.mevcut_surum, etiket)
            with self._kilit:
                self._kontrol_edildi = True
                self._kontrol_zamani = zaman_metni
                self._uzak_surum = etiket
                self._baslik = baslik
                self._notlar = notlar
                self._yayin_tarihi = yayin_tarihi
                self._sayfa_url = sayfa_url
                self._indir_url = indir_url
                self._indir_dosya_adi = indir_dosya_adi or "Heatmap.exe"
                self._sha256_url = sha256_url
                self._boyut_bayt = boyut_bayt
                self._yeni_var = yeni_var
                self._hata = None
                self._son_mesaj = (
                    f"Yeni sürüm bulundu: v{etiket}"
                    if yeni_var
                    else f"En güncel sürümdesin (v{self.mevcut_surum})."
                )
        except urllib.error.HTTPError as hata:
            with self._kilit:
                self._kontrol_edildi = True
                self._kontrol_zamani = zaman_metni
                if hata.code == 404:
                    # GitHub deposunda henüz yayınlanmış bir Release yoksa bunu hata sayma;
                    # önceki kontrolden kalan sürüm/indirme alanlarını da temizle.
                    self._yeni_var = False
                    self._uzak_surum = ""
                    self._baslik = ""
                    self._notlar = ""
                    self._yayin_tarihi = ""
                    self._sayfa_url = SURUM_SAYFASI_URL
                    self._indir_url = ""
                    self._indir_dosya_adi = "Heatmap.exe"
                    self._sha256_url = ""
                    self._boyut_bayt = 0
                    self._hata = None
                    self._son_mesaj = "GitHub üzerinde henüz yayınlanmış bir sürüm bulunmuyor."
                elif hata.code == 403:
                    self._hata = "GitHub API istek sınırına ulaşıldı; biraz sonra tekrar dene."
                else:
                    self._hata = f"Sürüm kontrolü yapılamadı (HTTP {hata.code})."
        except (urllib.error.URLError, TimeoutError, OSError):
            with self._kilit:
                self._kontrol_edildi = True
                self._kontrol_zamani = zaman_metni
                self._hata = "İnternet bağlantısı yok veya GitHub'a şu an ulaşılamıyor."
        except (ValueError, json.JSONDecodeError):
            with self._kilit:
                self._kontrol_edildi = True
                self._kontrol_zamani = zaman_metni
                self._hata = "GitHub sürüm yanıtı beklenmeyen biçimde geldi."
        finally:
            with self._kilit:
                self._kontrol_suruyor = False

        return self.durum()

    def arka_planda_kontrol_baslat(self) -> None:
        """Uygulama açılışını bekletmeden arka planda tek seferlik yeni sürüm kontrolü başlatır."""
        if self.veri_klasoru is not None:
            eski_guncelleme_artiklarini_temizle(self.exe_yolu, self.veri_klasoru)
        is_parcacigi = threading.Thread(target=self.kontrol_et, name="guncelleme-kontrol", daemon=True)
        is_parcacigi.start()

    def _beklenen_sha256_getir(self, sha256_url: str, dosya_adi: str = "Heatmap.exe") -> str | None:
        if not sha256_url or not guvenilir_indirme_adresi_mi(sha256_url):
            return None
        try:
            icerik = self._istek_yap(sha256_url, kabul="application/octet-stream", sure=AG_ZAMAN_ASIMI_SN)
            return _sha256_ayristir(icerik.decode("utf-8", errors="ignore"), dosya_adi=dosya_adi)
        except (urllib.error.URLError, TimeoutError, OSError):
            return None

    def indir_ve_uygula(self) -> dict:
        """Yeni sürümü güvenli biçimde indirip günceller (veya kaynak modunda indirme adresini döndürür)."""
        durum_anlik = self.durum()
        if not durum_anlik["kontrol_edildi"]:
            durum_anlik = self.kontrol_et()
        if durum_anlik["kontrol_suruyor"]:
            return {
                "tamam": False,
                "kip": "mesgul",
                "mesaj": "Sürüm kontrolü sürüyor, lütfen biraz bekle.",
                "sayfa_url": durum_anlik["sayfa_url"],
                "indir_url": durum_anlik["indir_url"],
            }

        if not durum_anlik["yeni_surum_var"]:
            return {
                "tamam": False,
                "kip": "guncel",
                "mesaj": f"Zaten en güncel sürümdesin (v{self.mevcut_surum}).",
                "sayfa_url": durum_anlik["sayfa_url"],
                "indir_url": durum_anlik["indir_url"],
            }

        indir_url = durum_anlik["indir_url"]
        sayfa_url = durum_anlik["sayfa_url"]

        # Kaynak koddan (Python/.venv) çalışırken .exe üzerine yazmak yerine indirme bağlantısı verilir.
        if not self._otomatik_uygulanabilir_mi(indir_url):
            hedef_baglanti = indir_url or sayfa_url
            mesaj = (
                "Kaynak koddan çalıştığın için otomatik .exe değişimi yapılmadı; "
                "GitHub sürüm sayfasından indirebilir veya `git pull` yapabilirsin."
                if not self.paketli
                else "Bu sürümde doğrudan indirilebilir .exe bulunamadı; sürüm sayfası açılabilir."
            )
            return {
                "tamam": True,
                "kip": "baglanti",
                "mesaj": mesaj,
                "hedef_url": hedef_baglanti,
                "sayfa_url": sayfa_url,
                "indir_url": indir_url,
            }

        with self._kilit:
            if self._indiriliyor:
                return {
                    "tamam": False,
                    "kip": "mesgul",
                    "mesaj": "Güncelleme zaten indiriliyor, lütfen bekle.",
                    "sayfa_url": self._sayfa_url,
                    "indir_url": self._indir_url,
                }
            if not self._yeni_var or not self._otomatik_uygulanabilir_mi(self._indir_url):
                return {
                    "tamam": False,
                    "kip": "guncel",
                    "mesaj": f"Zaten en güncel sürümdesin (v{self.mevcut_surum}).",
                    "sayfa_url": self._sayfa_url,
                    "indir_url": self._indir_url,
                }
            # URL, özet ve boyut bilgisini aynı kilit bölgesinde oku (tutarlı sürüm üçlüsü).
            self._indiriliyor = True
            self._hata = None
            indir_url = self._indir_url
            indir_dosya_adi = self._indir_dosya_adi
            sayfa_url = self._sayfa_url
            uzak_surum = self._uzak_surum
            sha256_url = self._sha256_url
            beklenen_boyut = self._boyut_bayt

        gecici_dosya = self.exe_yolu.with_name(f"{self.exe_yolu.stem}.yeni{self.exe_yolu.suffix}.indiriliyor")
        yeni_exe = self.exe_yolu.with_name(f"{self.exe_yolu.stem}.yeni{self.exe_yolu.suffix}")
        eski_exe = self.exe_yolu.with_name(f"{self.exe_yolu.stem}.eski{self.exe_yolu.suffix}")

        try:
            # 1) Önce zorunlu SHA-256 doğrulama özetini getir (yoksa veya indirilemezse reddet).
            beklenen_sha256 = self._beklenen_sha256_getir(sha256_url, dosya_adi=indir_dosya_adi)
            if not beklenen_sha256:
                raise ValueError(
                    "Sürüm için geçerli SHA-256 doğrulama özeti bulunamadı veya indirilemedi; "
                    "güvenlik nedeniyle otomatik güncelleme yapılmadı."
                )

            # 2) Kullanıcı verisinin güncelleme öncesi yedeğini al.
            db_yolu = (self.veri_klasoru / "heatmap.db") if self.veri_klasoru is not None else None
            yedekler = guncelleme_oncesi_yedekle(
                db_yolu=db_yolu,
                ayar_dosyasi=self.ayar_dosyasi,
                yedek_klasoru=self.yedek_klasoru,
                mevcut_surum=self.mevcut_surum,
            )

            # 3) Yeni .exe dosyasını geçici adla indir ve bütünlüğünü doğrula.
            if beklenen_boyut > self.en_buyuk_exe_bayt:
                raise ValueError("İndirilecek güncelleme dosyası izin verilen boyut üst sınırını aşıyor.")
            istek = urllib.request.Request(
                indir_url,
                headers={"User-Agent": f"Heatmap/{self.mevcut_surum}"},
            )
            ozetleyici = hashlib.sha256()
            toplam_bayt = 0
            ilk_baytlar = b""

            gecici_dosya.parent.mkdir(parents=True, exist_ok=True)
            with self._http_acici(istek, timeout=INDIRME_ZAMAN_ASIMI_SN) as yanit:  # type: ignore[attr-defined]
                with open(gecici_dosya, "wb") as cikti:
                    while True:
                        parca = yanit.read(65_536)
                        if not parca:
                            break
                        toplam_bayt += len(parca)
                        if toplam_bayt > self.en_buyuk_exe_bayt:
                            raise ValueError("İndirilen dosya izin verilen boyut üst sınırını aştı.")
                        if len(ilk_baytlar) < 2:
                            ilk_baytlar += parca[: 2 - len(ilk_baytlar)]
                        cikti.write(parca)
                        ozetleyici.update(parca)

            if ilk_baytlar != b"MZ" or toplam_bayt < self.en_kucuk_exe_bayt:
                raise ValueError("İndirilen dosya geçerli bir Windows uygulaması (.exe) değil.")
            if beklenen_boyut > 0 and toplam_bayt != beklenen_boyut:
                raise ValueError("İndirilen dosya boyutu beklenenle eşleşmiyor (indirme yarım kalmış olabilir).")
            if ozetleyici.hexdigest().lower() != beklenen_sha256:
                raise ValueError("İndirilen dosyanın SHA-256 güvenlik özeti eşleşmedi.")

            gecici_dosya.replace(yeni_exe)

            # 4) Yardımcı değiştirici betiği hazırla ve başlat.
            betik_klasoru = self.veri_klasoru if self.veri_klasoru is not None else self.exe_yolu.parent
            betik_klasoru.mkdir(parents=True, exist_ok=True)
            betik_yolu = betik_klasoru / "guncelle_uygula.bat"
            betik_metni = degistirici_betik_metni(
                hedef_exe=self.exe_yolu,
                yeni_exe=yeni_exe,
                eski_exe=eski_exe,
                pid=os.getpid(),
            )
            with open(betik_yolu, "wb") as betik_dosya:
                betik_dosya.write(betik_metni.encode("utf-8"))

            self._betik_baslatici(betik_yolu)

            mesaj = (
                f"v{uzak_surum} indirildi ve verilerin yedeklendi. "
                "Heatmap şimdi kapanıp yeni sürümle kendiliğinden yeniden açılacak."
            )
            with self._kilit:
                self._son_mesaj = mesaj

            # Yanıt tarayıcıya ulaştıktan hemen sonra uygulamayı düzgünce kapat.
            if self.kapanis_tetikleyici is not None:
                zamanlayici = threading.Timer(0.5, self.kapanis_tetikleyici)
                zamanlayici.daemon = True
                zamanlayici.start()

            return {
                "tamam": True,
                "kip": "otomatik",
                "uzak_surum": uzak_surum,
                "yedekler": yedekler,
                "mesaj": mesaj,
            }
        except Exception as hata:
            gecici_dosya.unlink(missing_ok=True)
            yeni_exe.unlink(missing_ok=True)
            hata_mesaji = f"Otomatik güncelleme tamamlanamadı: {hata}"
            with self._kilit:
                self._hata = hata_mesaji
            return {
                "tamam": False,
                "kip": "hata",
                "mesaj": hata_mesaji,
                "sayfa_url": sayfa_url,
                "indir_url": indir_url,
            }
        finally:
            with self._kilit:
                self._indiriliyor = False
