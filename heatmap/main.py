"""Programın giriş noktası: bütün parçaları kurar ve birbirine bağlar.

Çalıştırma:
    py -m heatmap              -> tepsi ikonuyla (normal kullanım)
    py -m heatmap --tepsisiz   -> tepsi ikonu olmadan; terminalde Ctrl+C ile kapanır
    py -m heatmap --sessiz     -> açılışta tarayıcıyı açma
"""

import socket
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

import uvicorn

from heatmap import geri_yukleme, otomatik_baslatma
from heatmap.ayarlar import KISISEL_DOSYA, UYARILAR, VERI_KLASORU, ayarlari_yukle
from heatmap.bildirim import BildirimYoneticisi
from heatmap.bulut import BulutIstemci, BulutSenkronlayici
from heatmap.dedektorler.baslik import BaslikDedektoru
from heatmap.dedektorler.bosta import BostaDedektoru
from heatmap.dedektorler.kamera import KameraDedektoru
from heatmap.dedektorler.pencere import PencereDedektoru
from heatmap.dedektorler.tarayici import TarayiciDedektoru
from heatmap.depo import Depo
from heatmap.guncelleyici import Guncelleyici
from heatmap.gun import ayardan_oku as gun_ayardan_oku, ayardan_tasma_oku
from heatmap.mini_sayac import MiniSayac
from heatmap.motor import KararMotoru
from heatmap.odak_oturumu import OdakOturumuYoneticisi
from heatmap.tahmin import Tahminci
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from heatmap.yedek import YedekZamanlayici
from heatmap.zincir import zincir_durumu


GUNLUK_DOSYASI = VERI_KLASORU / "heatmap.log"


def _ciktiyi_dosyaya_yonlendir() -> None:
    """Konsolsuz (pythonw.exe ile) çalışırken print çıktıları kaybolmasın, dosyaya gitsin."""
    if sys.stdout is not None:
        return  # Normal terminalde çalışıyoruz, dokunma
    gunluk = GUNLUK_DOSYASI
    # Dosya çok büyüdüyse baştan başla.
    if gunluk.exists() and gunluk.stat().st_size > 1_000_000:
        gunluk.unlink()
    dosya = open(gunluk, "a", encoding="utf-8", buffering=1)
    sys.stdout = dosya
    sys.stderr = dosya


VERITABANI_ADI = "heatmap.db"
ESKI_VERITABANI_ADI = "ders_takip.db"  # Proje "Ders Takip" adındayken kullanılan dosya


def eski_veritabanini_tasi(klasor: Path) -> bool:
    """Proje adı değişmeden önceki veritabanını (ders_takip.db) yeni adına taşır.

    Sadece yeni dosya henüz YOKSA taşır; böylece hiçbir veri üzerine yazılmaz.
    SQLite'ın yan dosyaları (-wal, -shm, -journal) varsa onlar da birlikte taşınır.
    Taşıma yapıldıysa True döndürür.
    """
    eski = klasor / ESKI_VERITABANI_ADI
    yeni = klasor / VERITABANI_ADI
    if not eski.exists() or yeni.exists():
        return False
    for ek in ("", "-wal", "-shm", "-journal"):
        eski_dosya = klasor / (ESKI_VERITABANI_ADI + ek)
        if eski_dosya.exists():
            eski_dosya.rename(klasor / (VERITABANI_ADI + ek))
    return True


def _port_dolu_mu(port: int) -> bool:
    """Bu portu dinleyen biri var mı? (Varsa program zaten açık demektir.)"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as soket:
        soket.settimeout(0.5)
        return soket.connect_ex(("127.0.0.1", port)) == 0


def dedektorleri_kur(ayarlar: dict, depo: Depo, onceki: list | None = None,
                     onceki_ayarlar: dict | None = None, tahminci=None) -> list:
    """Ayar dosyasında etkin olan modülleri oluşturur.

    SIRA ÖNEMLİ: başlık dedektörü hem pencere dedektörünün okuduğu başlığı hem de
    tarayıcı dedektörünün (eklentiden gelen) site adını kullanır; ikisinden sonra gelmeli.
    Yeni bir modül eklemek için buraya bir satır eklemen yeterli.

    onceki / onceki_ayarlar: ayarlar çalışırken değişince verilir. Tarayıcı dedektörü (son
    eklenti raporunu tutar) ve ayarı değişmediyse kamera dedektörü (işçi süreci, ışık yanıp
    sönmesin) YENİDEN KURULMAZ, eskisi kullanılır. Diğerleri ucuz; her seferinde yenilenir.
    """
    onceki = onceki or []
    eski_tarayici = next((d for d in onceki if isinstance(d, TarayiciDedektoru)), None)
    eski_kamera = next((d for d in onceki if isinstance(d, KameraDedektoru)), None)
    kamera_ayari_ayni = onceki_ayarlar is not None and onceki_ayarlar.get("kamera") == ayarlar.get("kamera")

    dedektorler = []
    if ayarlar["pencere"]["etkin"]:
        dedektorler.append(PencereDedektoru(ayarlar, depo.ogrenilen_kurallar))
    if ayarlar.get("tarayici", {}).get("etkin", True):
        dedektorler.append(eski_tarayici or TarayiciDedektoru())
    if ayarlar["baslik"]["etkin"]:
        dedektorler.append(BaslikDedektoru(ayarlar, depo.ogrenilen_kurallar, tahminci))
    if ayarlar["bosta"]["etkin"]:
        dedektorler.append(BostaDedektoru(ayarlar))
    if ayarlar["kamera"]["etkin"]:
        dedektorler.append(eski_kamera if (eski_kamera and kamera_ayari_ayni) else KameraDedektoru(ayarlar))
    return dedektorler


def hata_penceresi(mesaj: str) -> None:
    """Windows uyarı penceresi gösterir (konsolsuz çalışırken kullanıcı hatayı görsün diye)."""
    if sys.platform != "win32":
        print(mesaj, file=sys.stderr)
        return
    import ctypes
    MB_ICONERROR, MB_TOPMOST = 0x10, 0x40000
    ctypes.windll.user32.MessageBoxW(None, mesaj, "Heatmap", MB_ICONERROR | MB_TOPMOST)


def calistir(ana=None, pencere=hata_penceresi, gunluk=None) -> None:
    """main()'i çalıştırır. Beklenmeyen bir hata olursa programı sessizce kapatmak yerine:
    hatayı günlük dosyasına yazar ve konsolsuz çalışıyorsa bir uyarı penceresi gösterir.

    ana / pencere / gunluk parametreleri testler içindir.
    """
    ana = ana or main
    gunluk = gunluk or GUNLUK_DOSYASI
    konsolsuz = sys.stdout is None or getattr(sys.stdout, "name", "") == str(gunluk)
    try:
        ana()
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as hata:  # Programın en dış katmanı: her türlü hatayı yakala
        ayrinti = traceback.format_exc()
        try:
            gunluk.parent.mkdir(parents=True, exist_ok=True)
            with open(gunluk, "a", encoding="utf-8") as dosya:
                dosya.write(f"\n=== ÇÖKME {datetime.now():%Y-%m-%d %H:%M:%S} ===\n{ayrinti}\n")
        except OSError:
            pass
        if konsolsuz or sys.stdout is None:
            pencere(f"Heatmap başlatılamadı ya da beklenmedik biçimde kapandı.\n\n"
                    f"{type(hata).__name__}: {hata}\n\nAyrıntılar: {gunluk}")
        else:
            print(ayrinti, file=sys.stderr)
        raise SystemExit(1) from hata


def main() -> None:
    VERI_KLASORU.mkdir(exist_ok=True)
    _ciktiyi_dosyaya_yonlendir()

    ayarlar = ayarlari_yukle()
    for uyari in ayarlar.get(UYARILAR, []):  # Arayüz de bunları sayfanın üstünde gösterir
        print(f"AYAR UYARISI: {uyari}", flush=True)
    port = ayarlar["genel"]["port"]
    adres = f"http://127.0.0.1:{port}"

    # Program zaten açıksa ikincisini başlatma, sadece arayüzü göster.
    if _port_dolu_mu(port):
        # --sessiz ile (örn. Windows açılışında) gelindiyse tarayıcı da açma, sessizce çık.
        if "--sessiz" not in sys.argv:
            print("Heatmap zaten çalışıyor, arayüz açılıyor.")
            webbrowser.open(adres)
        return

    # Eski adla biriken veriyi koru. (Eski sürüm hâlâ açıkken buraya gelinmez:
    # port dolu olduğu için yukarıda çıkılır, yani dosya kullanımdayken taşınmaz.)
    try:
        if eski_veritabanini_tasi(VERI_KLASORU):
            print(f"Eski veritabanı {ESKI_VERITABANI_ADI} -> {VERITABANI_ADI} olarak taşındı.", flush=True)
    except OSError as hata:
        print(f"UYARI: eski veritabanı taşınamadı ({hata}); yeni bir veritabanıyla devam ediliyor.", flush=True)

    # Otomatik başlatma açıksa ve proje klasörü taşındıysa kayıtlı komutu düzelt.
    if "--gecici" not in sys.argv:
        try:
            if otomatik_baslatma.guncel_tut():
                print("Otomatik başlatma komutu yeni klasöre göre güncellendi.", flush=True)
        except OSError as hata:
            print(f"UYARI: otomatik başlatma kontrol edilemedi ({hata}).", flush=True)

    # Arayüzden istenen "yedekten geri yükle" burada uygulanır: veritabanını henüz kimse açmadı.
    geri = geri_yukleme.uygula(VERI_KLASORU / VERITABANI_ADI, VERI_KLASORU / "yedek", time.time(),
                               mobil_durum_dosyasi=VERI_KLASORU / "mobil_senkron.json")
    if geri:
        print("Yedek geri yüklendi." if geri["tamam"]
              else f"UYARI: yedek geri yüklenemedi, veriler aynen duruyor ({geri['hata']})", flush=True)

    # --- Parçaları kur ---
    depo =Depo(VERI_KLASORU / VERITABANI_ADI, yedek_klasoru=VERI_KLASORU / "yedek",
                gun_baslangici=gun_ayardan_oku(ayarlar), tasma_baslangic=ayardan_tasma_oku(ayarlar))
    if depo.uygulanan_gocler:
        print(f"Veritabanı şeması güncellendi (taşımalar: {depo.uygulanan_gocler}); "
              f"öncesinin yedeği data/yedek/ içinde.", flush=True)

    # Günlük otomatik yedek (data/yedek/). Açılışta ve sonra saatte bir kontrol edilir.
    yedek_ayari = ayarlar.get("yedek", {})
    yedekci = None
    if yedek_ayari.get("etkin", True):
        yedekci = YedekZamanlayici(VERI_KLASORU / VERITABANI_ADI, VERI_KLASORU / "yedek",
                                   saklanacak=yedek_ayari.get("saklanacak_gun", 7))
        yedekci.baslat()
    motor = KararMotoru(ayarlar["tolerans"]["baslatma_sn"], ayarlar["tolerans"]["durdurma_sn"])
    # Düzeltmelerden öğrenen model (heatmap/tahmin.py); düzeltme yapıldıkça API yeniden eğitir.
    tahminci = Tahminci(depo)
    bilgi = tahminci.yeniden_egit()
    print(f"Tahmin modeli: {bilgi['ornek_sayisi']} örnek, hazır: {bilgi['hazir']}", flush=True)
    dedektorler = dedektorleri_kur(ayarlar, depo, tahminci=tahminci)
    takipci = Takipci(ayarlar, depo, dedektorler, motor)
    # Eklenti raporlarını web sunucusu bu dedektöre bırakır (modül kapalıysa None).
    tarayici = next((d for d in dedektorler if isinstance(d, TarayiciDedektoru)), None)
    kamera = next((d for d in dedektorler if isinstance(d, KameraDedektoru)), None)

    # --- Ayarlar arayüzden değişince: yeniden başlatmadan uygula ---
    calisan = {"ayarlar": ayarlar, "tepsi": None}  # Değişebilen parçalar (tepsi aşağıda kurulur)
    cikis_istendi = threading.Event()

    # Odak Oturumu: yarıda kalmış oturum varsa veritabanından sürer. Takip döngüsü her taramadan
    # sonra tik() çağırır; bu yüzden takip bundan SONRA başlatılır.
    odak_oturumu = OdakOturumuYoneticisi(depo, takipci, lambda: calisan["ayarlar"])
    takipci.tik_kancasi = odak_oturumu.tik
    takipci.baslat()

    def uygulamayi_kapat() -> None:
        """Otomatik güncelleyici yeni .exe'yi yerleştirmeden önce uygulamayı düzgünce kapatır."""
        cikis_istendi.set()
        tepsi_nesnesi = calisan.get("tepsi")
        if tepsi_nesnesi is not None:
            try:
                tepsi_nesnesi._cikis()
            except Exception:
                pass

    # --- Bulut istemcisi ve arka plan özet eşitleyicisi (hesapsız/çevrimdışı %100 uyumlu) ---
    bulut_ayari = ayarlar.get("bulut", {})
    bulut_istemci = BulutIstemci(
        supabase_url=bulut_ayari.get("supabase_url", ""),
        supabase_anon_key=bulut_ayari.get("supabase_anon_key", ""),
        oturum_dosyasi=VERI_KLASORU / "bulut_oturum.json",
    )
    bulut_senkron = BulutSenkronlayici(
        istemci=bulut_istemci,
        depo=depo,
        takipci=takipci,
        ayarlar_kaynagi=lambda: calisan["ayarlar"],
        checkpaper_durum_dosyasi=VERI_KLASORU / "checkpaper_senkron.json",   # Yalnızca ayar açıksa kullanılır
        mobil_durum_dosyasi=VERI_KLASORU / "mobil_senkron.json",             # Yalnızca ayar açıksa kullanılır
    )
    takipci.oturum_bitis_kancasi = bulut_senkron.oturum_kapandi_bildir
    bulut_senkron.baslat()

    # --- GitHub otomatik sürüm kontrolü ve veri güvenli güncelleyici ---
    guncelleyici = Guncelleyici(
        veri_klasoru=VERI_KLASORU,
        ayar_dosyasi=KISISEL_DOSYA,
        yedek_klasoru=VERI_KLASORU / "yedek",
        kapanis_tetikleyici=uygulamayi_kapat,
    )
    if ayarlar.get("guncelleme", {}).get("acilista_kontrol", True):
        guncelleyici.arka_planda_kontrol_baslat()

    def gunluk_hedef_sn() -> int:
        return int(calisan["ayarlar"].get("hedef", {}).get("gunluk_dk", 0) * 60)

    def mini_proje_sec(ad: str | None) -> None:
        takipci.aktif_projeyi_ayarla(ad, time.time())

    # Kayan mini masaüstü sayacı (kullanıcı istediği zaman tepsiden/arayüzden açar)
    mini_sayac = MiniSayac(
        takipci,
        gunluk_hedef_sn,
        adres,
        proje_secici=mini_proje_sec,
        etiket_kaynagi=depo.proje_etiketleri,
        odak_oturumu=odak_oturumu,
    )
    bildirimci = BildirimYoneticisi()
    son_gunluk_bildirim_kontrol = {"zaman": 0.0}

    def bildirimleri_kontrol_et() -> list[tuple[str, str]]:
        simdi_mono = time.monotonic()
        bildirimler = odak_oturumu.bildirimleri_al()
        if simdi_mono - son_gunluk_bildirim_kontrol["zaman"] >= 15.0:
            son_gunluk_bildirim_kontrol["zaman"] = simdi_mono
            simdi_dt = datetime.now()
            bugun = depo.bugun()   # Mantıksal gün: gece 02:30'da gun_baslangici 04:00 ise dün
            hedef = gunluk_hedef_sn()
            z_ayar = calisan["ayarlar"].get("zincir", {})
            kurtarma = int(z_ayar.get("kurtarma_dk", 30) * 60)
            otomatik = bool(z_ayar.get("otomatik_tak", False))
            z = zincir_durumu(depo, hedef, kurtarma, otomatik, bugun, gorunen_gun=1)
            durum = takipci.durum()
            tamamlanan_blok = depo.son_tamamlanan_ders_blogu(
                bugun,
                acik_oturum_id=durum.get("oturum_id"),
                calisiyor=bool(durum.get("calisiyor")),
            )
            # Odak oturumunun kendi mola ritmi var; o sürerken ayrıca hatırlatma.
            suren_blok = (depo.suren_ders_blogu(time.time())
                          if durum.get("calisiyor") and odak_oturumu.durum()["durum"] == "bosta" else None)
            bildirimler.extend(bildirimci.kontrol_et(
                simdi_dt, durum["bugun_ders_sn"], hedef,
                z["zincir_uzunlugu"], calisan["ayarlar"],
                tamamlanan_blok=tamamlanan_blok, bugun=bugun, suren_blok=suren_blok,
            ))
        return bildirimler

    def ayarlari_yeniden_yukle():
        """config.toml'u yeniden okur ve takipçiye, tepsiye, yedekçiye uygular.
        Web arayüzü (api.py) "Kaydet"ten sonra bunu çağırır."""
        yeni = ayarlari_yukle()
        eski_dedektorler = takipci.dedektorler
        yeni_dedektorler = dedektorleri_kur(yeni, depo, eski_dedektorler, calisan["ayarlar"], tahminci)
        takipci.ayarlari_uygula(yeni, yeni_dedektorler)
        for dedektor in eski_dedektorler:  # Artık kullanılmayanları kapat (örn. kamera işçisi)
            if dedektor not in yeni_dedektorler:
                dedektor.kapat()
        if yedekci:
            yedekci.saklanacak = yeni.get("yedek", {}).get("saklanacak_gun", 7)
        yeni_tarayici = next((d for d in yeni_dedektorler if isinstance(d, TarayiciDedektoru)), None)
        yeni_kamera = next((d for d in yeni_dedektorler if isinstance(d, KameraDedektoru)), None)
        if calisan["tepsi"] is not None:
            calisan["tepsi"].kamera = yeni_kamera
        yeni_bulut = yeni.get("bulut", {})
        bulut_istemci.ayarlari_guncelle(
            yeni_bulut.get("supabase_url", ""),
            yeni_bulut.get("supabase_anon_key", ""),
        )
        depo.gun_baslangicini_ayarla(gun_ayardan_oku(yeni))  # Gün sınırı da yeniden başlatmadan değişir
        depo.gece_tasmasini_ayarla(ayardan_tasma_oku(yeni))
        calisan["ayarlar"] = yeni
        print("Ayarlar arayüzden değişti ve uygulandı.", flush=True)
        for uyari in yeni.get(UYARILAR, []):
            print(f"AYAR UYARISI: {uyari}", flush=True)
        return yeni, yeni_tarayici, yeni_kamera

    # --- Web sunucusu (ayrı thread'de) ---
    # host="127.0.0.1": sadece bu bilgisayardan erişilebilir, ağdaki diğer cihazlardan değil.
    sunucu = uvicorn.Server(uvicorn.Config(
        uygulama_olustur(takipci, depo, ayarlar, tarayici, kamera,
                         ayar_dosyasi=KISISEL_DOSYA, yedek_klasoru=VERI_KLASORU / "yedek", tahminci=tahminci,
                         yeniden_yukleyici=ayarlari_yeniden_yukle, mini_sayac=mini_sayac,
                         odak_oturumu=odak_oturumu, guncelleyici=guncelleyici,
                         bulut_istemci=bulut_istemci, bulut_senkron=bulut_senkron),
        host="127.0.0.1", port=port, log_level="warning",
    ))
    sunucu_thread = threading.Thread(target=sunucu.run, name="web", daemon=True)
    sunucu_thread.start()

    print(f"Heatmap çalışıyor: {adres}", flush=True)
    if ayarlar["genel"]["acilista_arayuzu_ac"] and "--sessiz" not in sys.argv:
        webbrowser.open(adres)
    if ayarlar["genel"].get("acilista_mini_sayac", False):
        mini_sayac.ac()

    # --- Ana thread: tepsi ikonu (ya da Ctrl+C bekle) ---
    try:
        if "--tepsisiz" in sys.argv:
            while not cikis_istendi.wait(1):
                pass
        else:
            from heatmap.tepsi import Tepsi  # pystray'i sadece gerekince yükle
            calisan["tepsi"] = Tepsi(takipci, adres, kamera, mini_sayac=mini_sayac,
                                     bildirim_kontrol=bildirimleri_kontrol_et)
            calisan["tepsi"].calistir()
    except KeyboardInterrupt:
        pass
    finally:
        # --- Düzgün kapanış: açık oturumu veritabanına yaz ve son bulut özetini gönder ---
        mini_sayac.sonlandir()
        takipci.durdur()
        odak_oturumu.kapat(time.time())   # Oturum bitmez; açılışta kaldığı yerden sürer
        bulut_senkron.durdur()
        if yedekci:
            yedekci.durdur()
        sunucu.should_exit = True
        sunucu_thread.join(timeout=5)
        print("Heatmap kapandı.", flush=True)
