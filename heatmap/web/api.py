"""FastAPI uygulaması: JSON API + arayüz dosyaları.

Bütün veri uçları /api/ altında ve JSON döndürür. İleride Windows
dashboard'u ya da Health Connect birleştirmesi de aynı uçları okuyabilir.
Otomatik API dokümantasyonu: http://127.0.0.1:8765/api/docs
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import secrets
import string
import sys
import threading
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from heatmap import __version__, geri_yukleme, otomatik_baslatma
from heatmap.ayar_duzenleyici import (
    AyarDosyasiHatasi, alanlar_ve_degerler, degisenleri_bul, dogrula, dosyaya_yaz,
    editor_ad_degisikligi, editor_kategori_degisikligi, editor_kural_degisikligi,
    editor_kurallari_getir, tablolar_ve_degerler,
)
from heatmap.ayarlar import ORNEK_DOSYA, PAKETLI, UYARILAR, ayarlari_yukle
from heatmap.bulut import (
    BulutHatasi, BulutIstemci, BulutSenkronlayici, BulutYetkiHatasi,
    canli_takvim_gunu_sn, yaris_araligi_hesapla,
)
from heatmap.dedektorler.kamera import KameraDedektoru
from heatmap.disa_aktar import gunluk_csv, oturumlar_csv, ozet_markdown
from heatmap.dedektorler.tarayici import TarayiciDedektoru
from heatmap.depo import Depo
from heatmap.esnek_zincir import depo_esnek_zincir
from heatmap.gun import ayardan_oku as gun_ayardan_oku, ayardan_tasma_oku
from heatmap.guncelleyici import Guncelleyici
from heatmap.kart import kart_ciz, kart_verisi
from heatmap.odak import gunluk_odak_hesapla
from heatmap.odak_oturumu import EN_UZUN_HEDEF_DK, RITIMLER, OdakHatasi, OdakOturumuYoneticisi
from heatmap.odak_uyum import OdakZamanlayiciUyumu
from heatmap.ozet import (
    BILGISAYAR_DISI, GUN_ADLARI, Adlandirici, haftalik_kiyaslama, isi_haritasi, proje_hedef_ozeti,
    saat_gun_matrisi, seri_ozeti, verimli_saatler, zaman_cizelgesi,
)
from heatmap.proje import PROJE_EN_UZUN, proje_temizle
from heatmap.sinyal import GIZLI
from heatmap.takipci import Takipci
from heatmap.zincir import halka_tak_dogrula, zincir_durumu

STATIK_KLASOR = Path(__file__).parent / "static"
ONERI_ESIGI = 0.6  # Düzeltme ekranında öneri gösterilmesi için modelin en az bu kadar emin olması


# --- İstek gövdeleri (FastAPI gelen JSON'u bu kalıplara göre doğrular) ---
class DuzeltmeIstegi(BaseModel):
    hukum: Literal["ders", "ders_degil"]
    ogren: bool = True                 # Bu uygulama/başlık için kalıcı kural da oluşturulsun mu
    kelime: str | None = Field(default=None, max_length=80)  # İsteğe bağlı anahtar kelime
    site_ogren: bool = False           # Oturumun sitesini (eklentiden gelen alan adı) hep böyle say


class DuraklatIstegi(BaseModel):
    duraklat: bool


class OtomatikBaslatmaIstegi(BaseModel):
    acik: bool


class AyarDegisikligi(BaseModel):
    """Arayüzden kaydedilen ayarlar: {"hedef.gunluk_dk": 90, "pencere.ders_surecleri": [...]}"""
    degisiklikler: dict[str, Any]


class TopluKarar(BaseModel):
    """Karar bekleyen bir başlığın/uygulamanın BÜTÜN belirsiz oturumlarına tek seferde karar."""
    tur: Literal["baslik", "uygulama"]
    deger: str = Field(min_length=1, max_length=2000)
    hukum: Literal["ders", "ders_degil"]
    ogren: bool = True   # Kalıcı kural da oluşturulsun (aynı başlık/uygulama bir dahaki sefere tanınsın)


class GeriYukleIstegi(BaseModel):
    ad: str = Field(min_length=1, max_length=200)   # Yalnızca yedek klasöründeki bir dosya adı
    onay: bool = False                              # Arayüzdeki ayrı "Evet, geri yükle" adımı


class KararGeriAl(BaseModel):
    """Son verilen karar(lar)dan birini geri alma isteği; jeton karar yanıtındaki "geri_al" alanıdır."""
    jeton: str = Field(min_length=8, max_length=64)


class TahminTopluUygulaIstegi(BaseModel):
    """Yüksek güvenli tahminleri tek seferlik toplu uygulama isteği."""
    esik_yuzde: int = Field(default=90, ge=50, le=99)
    imza: str = Field(min_length=1, max_length=128)


class KameraIstegi(BaseModel):
    acik: bool


class ZincirHalkaIstegi(BaseModel):
    """Zincire elle halka takma (tam, bronz kurtarma ya da gümüş kalkan)."""
    tarih: date
    tur: Literal["tam", "kurtarma", "kalkan"]


class SaglikKaydi(BaseModel):
    """Elle girilen günlük sağlık verisi. Boş bırakılan (null) alan değişmez."""
    tarih: date
    adim: int | None = Field(default=None, ge=0, le=200_000)
    egzersiz_dk: int | None = Field(default=None, ge=0, le=1440)
    uyku_dk: int | None = Field(default=None, ge=0, le=1440)


class TarayiciRaporu(BaseModel):
    """Tarayıcı eklentisinin gönderdiği rapor (bkz. eklenti/arkaplan.js)."""
    alan_adi: str = Field(default="", max_length=253)
    sesli: bool = False
    odakta: bool = True


class MiniSayacIstegi(BaseModel):
    acik: bool


class ProjeSecimIstegi(BaseModel):
    """Aktif manuel ders/proje etiketini seçme veya kapatma (null/boş = otomatik IDE modu)."""
    proje: str | None = Field(default=None, max_length=PROJE_EN_UZUN)
    kaydet: bool = True


class OturumProjeIstegi(BaseModel):
    """Geçmiş bir oturumun ders/proje etiketini sonradan güncelleme (null/boş = kaldır)."""
    proje: str | None = Field(default=None, max_length=PROJE_EN_UZUN)
    listeye_ekle: bool = True


class ManuelOturumIstegi(BaseModel):
    """Bilgisayar dışı (manuel) çalışma oturumu ekleme isteği."""
    tarih: date
    sure_dk: int = Field(ge=1, le=1440)
    proje: str | None = Field(default=None, max_length=PROJE_EN_UZUN)
    not_metni: str = Field(default="", max_length=240)
    baslangic_saat: str | None = Field(default=None, max_length=5)
    baslangic_zamani: float | None = Field(default=None, ge=0, le=4_000_000_000)   # Verilirse saatten önceliklidir


class ProjeHedefIstegi(BaseModel):
    """Kayıtlı bir ders/proje etiketi için haftalık hedef (dk) ve sınav/teslim tarihi."""
    ad: str = Field(min_length=1, max_length=PROJE_EN_UZUN)
    haftalik_hedef_dk: int | None = Field(default=None, ge=0, le=7 * 24 * 60)
    teslim_tarihi: date | None = None


class OdakIstegi(BaseModel):
    """Eski odak zamanlayıcısı komutları (Odak Oturumu motoruna çevrilir, bkz. odak_uyum.py)."""
    islem: Literal["baslat", "duraklat", "devam", "sifirla", "ayarla", "atla"]
    mod: Literal["25_5", "50_10", "ozel"] | None = None
    odak_dk: int | None = Field(default=None, ge=1, le=240)
    mola_dk: int | None = Field(default=None, ge=0, le=120)
    proje: str | None = Field(default=None, max_length=PROJE_EN_UZUN)


class OdakOturumuIstegi(BaseModel):
    """Odak Oturumu komutu. tur / hedef_dk / ritim / proje yalnızca "baslat"ta kullanılır."""
    islem: Literal["baslat", "mola", "devam", "bitir"]
    tur: Literal["hedefli", "acik"] = "acik"
    hedef_dk: int | None = Field(default=None, ge=1, le=EN_UZUN_HEDEF_DK)
    ritim: Literal["25_5", "50_10"] | None = None
    proje: str | None = Field(default=None, max_length=PROJE_EN_UZUN)


class EditorAdIstegi(BaseModel):
    """Görsel editör: süreç adı -> okunabilir ad eşlemesi."""
    surec: str = Field(min_length=1, max_length=200)
    ad: str = Field(min_length=1, max_length=200)


class EditorKategoriIstegi(BaseModel):
    """Görsel editör: kategoriye uygulama/site etiketi ekleme veya çıkarma."""
    kategori: str = Field(min_length=1, max_length=200)
    uygulama: str = Field(min_length=1, max_length=200)
    islem: Literal["ekle", "cikar"] = "ekle"


class EditorKuralIstegi(BaseModel):
    """Görsel editör: çalışma / hariç kural listesine öğe ekleme veya silme."""
    liste: Literal[
        "ders_surecleri",
        "ders_degil_surecleri",
        "ders_kelimeleri",
        "ders_degil_kelimeleri",
        "ders_alanlari",
        "ders_degil_alanlari",
    ]
    deger: str = Field(min_length=1, max_length=200)


class BulutKayitIstegi(BaseModel):
    """Yeni bulut hesabı oluşturma isteği."""
    eposta: str = Field(min_length=5, max_length=160)
    sifre: str = Field(min_length=6, max_length=160)
    kullanici_adi: str = Field(min_length=3, max_length=30)
    gorunen_ad: str = Field(default="", max_length=60)


class BulutGirisIstegi(BaseModel):
    """Mevcut bulut hesabına giriş isteği."""
    eposta: str = Field(min_length=3, max_length=160)
    sifre: str = Field(min_length=1, max_length=160)


class BulutProfilIstegi(BaseModel):
    """Profil görünen adı ve canlı çalışma durumu paylaşımı tercihi."""
    gorunen_ad: str | None = Field(default=None, max_length=60)
    canli_durum_paylas: bool | None = None


class CheckPaperYenidenBaglaIstegi(BaseModel):
    """CheckPaper iptal kilidini kaldırma isteği: yalnızca kullanıcının AÇIK onayıyla (`onay: true`)."""
    onay: bool = False


class GeriBildirimEkleIstegi(BaseModel):
    """Yetkili (`tester` / `admin`) kullanıcı geri bildirim gönderme isteği."""
    kategori: Literal["hata", "tasarim", "fikir"]
    baslik: str | None = Field(default=None, max_length=140)
    aciklama: str = Field(min_length=5, max_length=4000)
    aktif_sekme: str = Field(default="", max_length=40)
    tema: str = Field(default="", max_length=40)


class GeriBildirimYonetIstegi(BaseModel):
    """Yalnızca `admin` rolü için geri bildirim durum ve not güncelleme isteği."""
    durum: Literal["yeni", "inceleniyor", "yapildi", "reddedildi"]
    admin_notu: str = Field(default="", max_length=2000)


class ArkadasEkleIstegi(BaseModel):
    """Benzersiz arkadaş kodu (örn. MERT-4821) ile arkadaşlık isteği gönderme."""
    arkadas_kodu: str = Field(min_length=4, max_length=24)


class ArkadasYanitIstegi(BaseModel):
    """Gelen arkadaşlık isteğini kabul veya reddetme."""
    kabul: bool


class YarisKurIstegi(BaseModel):
    """Yeni süreli odak yarışı (1 saat / 2 saat / Bugün / Bu Hafta) kurma isteği."""
    baslik: str = Field(min_length=2, max_length=100)
    sure_secimi: Literal["1h", "2h", "today", "week"] = "1h"


class YarisaKatilIstegi(BaseModel):
    """Davet koduyla (örn. ODAK-7K4M9) yarışa katılma isteği."""
    davet_kodu: str = Field(min_length=4, max_length=24)


def _saat(epoch: float) -> str:
    """Epoch saniyesini okunur ISO metnine çevirir: 2026-11-16T14:05:00"""
    return datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _gorunen_ad(kayit: dict, adlandirici: Adlandirici) -> str:
    """Bir oturumun ya da anlık durumun ekranda görünecek adı (asla pencere başlığı değil)."""
    kaynak = kayit.get("kaynak")
    if kaynak in ("pencere", "baslik", GIZLI):
        return adlandirici.etiket(kayit)[0]
    if kaynak == "bosta":
        return "Bilgisayar başında değil"
    if kaynak == "manuel":
        return BILGISAYAR_DISI
    return adlandirici.uygulama_adi(kayit.get("uygulama") or "")


def _durum_json(durum: dict, adlandirici: Adlandirici) -> dict:
    """Takipçi durumunu pencere başlıkları olmadan döndürür; anlık pencere için görünen adı ekler."""
    sonuc = {k: v for k, v in durum.items() if k != "baslik"}
    if "anlik" in durum:
        anlik = durum["anlik"]
        sonuc["anlik"] = {k: v for k, v in anlik.items() if k != "baslik"}
        sonuc["anlik"]["gorunen_ad"] = _gorunen_ad(anlik, adlandirici)
    return sonuc


def _oturum_json(oturum: dict, acik_oturum_id, adlandirici: Adlandirici | None = None) -> dict:
    """GİZLİLİK: pencere/sekme başlığı DÖNMEZ; yalnızca görünen ad."""
    gorunen_ad = oturum.get("uygulama") or ""
    kategori = ""
    if adlandirici is not None:
        gorunen_ad = _gorunen_ad(oturum, adlandirici)
        if oturum.get("kaynak") != "bosta":
            kategori = adlandirici.kategori(gorunen_ad)
    return {
        "id": oturum["id"],
        "baslangic": _saat(oturum["baslangic"]),
        "bitis": _saat(oturum["bitis"]),
        "sure_sn": round(oturum["bitis"] - oturum["baslangic"]),
        "hukum": oturum["hukum"],                              # programın kararı
        "duzeltme": oturum["duzeltme"],                        # senin düzeltmen (yoksa null)
        "etkin_hukum": oturum["duzeltme"] or oturum["hukum"],  # geçerli olan
        "kaynak": oturum["kaynak"],
        "aciklama": oturum["aciklama"],
        "uygulama": oturum["uygulama"],
        "gorunen_ad": gorunen_ad,
        "kategori": kategori,
        "suruyor": oturum["id"] == acik_oturum_id,
        "alan_adi": oturum.get("alan_adi") or "",  # eklenti kuruluysa site adı
        "proje": oturum.get("proje") or "",
    }


class Ortam:
    """API'nin kullandığı, AYARLARA BAĞLI nesneler. Ayarlar arayüzden değişince yenilenir.

    Uçlar bu nesneleri doğrudan değil hep `ortam.` üzerinden okur; böylece "Kaydet"ten sonra
    yeniden başlatmaya gerek kalmadan yeni ayarlarla çalışırlar.
    """

    def __init__(self, ayarlar: dict, tarayici=None, kamera=None):
        self.guncelle(ayarlar, tarayici, kamera)

    def guncelle(self, ayarlar: dict, tarayici=None, kamera=None) -> None:
        self.ayarlar = ayarlar
        self.adlandirici = Adlandirici(ayarlar)  # Süreç adı / sekme başlığı -> okunabilir ad
        self.hedef_sn = int(ayarlar.get("hedef", {}).get("gunluk_dk", 0) * 60)  # Günlük hedef (saniye)
        self.tarayici = tarayici  # Eklenti raporlarının bırakılacağı dedektör (modül kapalıysa None)
        self.kamera = kamera      # Aç/kapat ve kalibrasyon için kamera dedektörü (kapalıysa None)


# SQLite LOWER() yalnızca A-Z küçültür. Aynı başlık sayılanlar ona göre belirlenmeli; yoksa
# "Çalışma" ve "çalışma" önizlemede tek sayılıp toplu işaretlemede biri atlanırdı.
_ASCII_KUCULT = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _sql_kucult(metin: str) -> str:
    return metin.translate(_ASCII_KUCULT)


def uygulama_olustur(takipci: Takipci, depo: Depo, ayarlar: dict,
                     tarayici: TarayiciDedektoru | None = None,
                     kamera: KameraDedektoru | None = None,
                     ayar_dosyasi: Path | None = None,
                     yedek_klasoru: Path | None = None,
                     yeniden_yukleyici: Callable | None = None,
                     tahminci=None,
                     mini_sayac=None,
                     odak_oturumu: OdakOturumuYoneticisi | None = None,
                     guncelleyici: Guncelleyici | None = None,
                     bulut_istemci: BulutIstemci | None = None,
                     bulut_senkron: BulutSenkronlayici | None = None,
                     paketli: bool | None = None) -> FastAPI:
    """Web uygulamasını kurar.

    ayar_dosyasi     : arayüzden kaydedilen ayarların yazılacağı config.toml. None ise (testler)
                       ayarlar arayüzden KAYDEDİLEMEZ; böylece testler gerçek dosyaya dokunamaz.
    yedek_klasoru    : kaydetmeden önce eski config.toml'un kopyalanacağı klasör.
    yeniden_yukleyici: kaydettikten sonra çağrılır; ayarları takipçiye/tepsiye uygular ve
                       (yeni ayarlar, tarayıcı dedektörü, kamera dedektörü) döndürür (bkz. main.py).
    tahminci         : heatmap.tahmin.Tahminci; öneriler için. Düzeltme yapılınca yeniden eğitilir.
    """
    ortam = Ortam(ayarlar, tarayici, kamera)
    # Eşzamanlı ayar/editör yazımlarının birbirinin değişikliğini ezmesini önler.
    ayar_kilidi = threading.RLock()
    odak_yonetici = odak_oturumu if odak_oturumu is not None else OdakOturumuYoneticisi(
        depo, takipci, lambda: ortam.ayarlar, lambda: ortam.adlandirici)
    odak = OdakZamanlayiciUyumu(odak_yonetici)
    guncel = guncelleyici if guncelleyici is not None else Guncelleyici(
        paketli=False,
        veri_klasoru=None,
        ayar_dosyasi=None,
        yedek_klasoru=None,
    )
    bulut_baslangic = ayarlar.get("bulut", {})
    bulut = bulut_istemci if bulut_istemci is not None else BulutIstemci(
        supabase_url=bulut_baslangic.get("supabase_url", ""),
        supabase_anon_key=bulut_baslangic.get("supabase_anon_key", ""),
        oturum_dosyasi=None,
    )
    senkron = bulut_senkron if bulut_senkron is not None else BulutSenkronlayici(
        bulut,
        depo,
        takipci,
        lambda: ortam.ayarlar,
        saat=depo.simdi,
    )

    def oneri(baslik: str | None, alan_adi: str | None) -> dict | None:
        """Belirsiz bir tarayıcı oturumu için modelin önerisi (yeterince eminse)."""
        if tahminci is None or not ortam.ayarlar.get("tahmin", {}).get("etkin", True) or not baslik:
            return None
        t = tahminci.tahmin_et(baslik, alan_adi or "")
        return t if t and t["olasilik"] >= ONERI_ESIGI else None

    def modeli_guncelle() -> None:
        if tahminci is not None:
            tahminci.yeniden_egit()

    paketli_mod = PAKETLI if paketli is None else paketli
    # Paketli (.exe) sürümde /api/docs ve OpenAPI uçlarını kapat: aynı origin'de
    # dış CDN'den Swagger betiği yüklenmesini engeller. Geliştirme modunda açık kalır.
    # Başlık "Takip Paneli" ile başlıyor ki API dokümantasyon sekmesi de yok sayılsın.
    app = FastAPI(
        title="Takip Paneli API",
        version=__version__,
        docs_url=None if paketli_mod else "/api/docs",
        openapi_url=None if paketli_mod else "/api/openapi.json",
    )

    # Güvenlik: sadece bu bilgisayardan, 127.0.0.1/localhost adresiyle gelen
    # istekleri kabul et. (Kötü niyetli bir web sitesinin tarayıcın üzerinden
    # bu API'ye ulaşmasını zorlaştırır.)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    # Güvenlik: veri DEĞİŞTİREN istekler "X-Heatmap" başlığı taşımak zorunda.
    # Neden? Açtığın herhangi bir web sitesi, tarayıcın üzerinden 127.0.0.1'e
    # gizlice form/istek gönderebilir. Ama özel bir başlık eklemeye çalışırsa
    # tarayıcı önce izin sorar (CORS) ve bu sunucu izin vermediği için istek
    # hiç gönderilmez. Kendi arayüzümüz ve eklentimiz bu başlığı ekler.
    @app.middleware("http")
    async def degistiren_istekleri_koru(istek, sonraki):
        if istek.method not in ("GET", "HEAD", "OPTIONS") and istek.headers.get("x-heatmap") != "1":
            return JSONResponse({"detail": "X-Heatmap başlığı eksik"}, status_code=403)
        yanit = await sonraki(istek)
        # Arayüz dosyaları: tarayıcı saklasın ama her açılışta "değişti mi?" diye sorsun.
        # Yoksa güncellemeden sonra eski uygulama.js yeni index.html ile karışıp sayfa bozuluyor.
        if not istek.url.path.startswith("/api/"):
            yanit.headers.setdefault("Cache-Control", "no-cache")
        return yanit

    # ------------------------------------------------------------------
    #  Okuma uçları
    # ------------------------------------------------------------------
    @app.get("/api/durum")
    def durum():
        """Şu an ne algılanıyor, sayaç çalışıyor mu, bugünkü toplam (pencere başlığı dönmez)."""
        return _durum_json(takipci.durum(), ortam.adlandirici)

    @app.get("/api/surum")
    def surum():
        """Çalışan Heatmap sürümü (CHANGELOG.md'deki numara)."""
        return {"surum": __version__}

    @app.get("/api/ayar-uyarilari")
    def ayar_uyarilari():
        """Ayar dosyasında yazım hatası ya da yanlış türde değer varsa açıklamaları (yoksa boş liste)."""
        return ortam.ayarlar.get(UYARILAR, [])

    @app.get("/api/ayarlar")
    def ayarlari_getir():
        """Arayüzden düzenlenebilen ayarlar (gruplar, tablolar, alanlar, şu anki değerler)."""
        return {
            "gruplar": alanlar_ve_degerler(ortam.ayarlar),
            "tablolar": tablolar_ve_degerler(ortam.ayarlar),
            "kaydedilebilir": ayar_dosyasi is not None,
            "uyarilar": ortam.ayarlar.get(UYARILAR, []),
        }

    def _ayar_degisikligini_kaydet_ve_uygula(degisen: dict) -> dict:
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            if not degisen:
                return {"tamam": True, "degisen": [], "uyarilar": ortam.ayarlar.get(UYARILAR, [])}
            try:
                dosyaya_yaz(ayar_dosyasi, degisen, yedek_klasoru)
            except AyarDosyasiHatasi as hata:
                raise HTTPException(409, str(hata)) from hata

            if yeniden_yukleyici is not None:
                yeni, yeni_tarayici, yeni_kamera = yeniden_yukleyici()
            else:  # Testler: dosyadan oku, dedektörler aynı kalsın ama proje ve bulut ayarları yenilensin
                yeni = ayarlari_yukle(ORNEK_DOSYA, ayar_dosyasi)
                yeni_tarayici, yeni_kamera = ortam.tarayici, ortam.kamera
                depo.gun_baslangicini_ayarla(gun_ayardan_oku(yeni))
                depo.gece_tasmasini_ayarla(ayardan_tasma_oku(yeni))
                takipci.ayarlari_uygula(yeni, takipci.dedektorler)
                yeni_bulut = yeni.get("bulut", {})
                bulut.ayarlari_guncelle(
                    yeni_bulut.get("supabase_url", ""),
                    yeni_bulut.get("supabase_anon_key", ""),
                )
            ortam.guncelle(yeni, yeni_tarayici, yeni_kamera)
            return {"tamam": True, "degisen": sorted(degisen), "uyarilar": yeni.get(UYARILAR, [])}

    @app.post("/api/ayarlar")
    def ayarlari_kaydet(istek: AyarDegisikligi):
        """Ayarları doğrular, config.toml'a yorumları koruyarak yazar ve YENİDEN BAŞLATMADAN uygular.

        Hatalı değer varsa hiçbir şey yazılmaz: 400 {"detail": {"hatalar": {anahtar: mesaj}}}.
        """
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            temiz, hatalar = dogrula(istek.degisiklikler)
            if hatalar:
                raise HTTPException(400, {"hatalar": hatalar})
            degisen = degisenleri_bul(ortam.ayarlar, temiz)
            return _ayar_degisikligini_kaydet_ve_uygula(degisen)

    @app.get("/api/editor/kurallar")
    def editor_kurallari():
        """Görsel Kural & Kategori Editörü için güncel adlar, kategoriler ve kural listeleri."""
        return {
            **editor_kurallari_getir(ortam.ayarlar),
            "kaydedilebilir": ayar_dosyasi is not None,
        }

    @app.post("/api/editor/ad")
    def editor_ad_kaydet(istek: EditorAdIstegi):
        """[adlar] tablosuna süreç -> okunabilir ad eşlemesi ekler/günceller."""
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            temiz, hata = editor_ad_degisikligi(ortam.ayarlar, istek.surec, istek.ad)
            if hata or temiz is None:
                raise HTTPException(400, hata or "Geçersiz uygulama adı eşlemesi")
            sonuc = _ayar_degisikligini_kaydet_ve_uygula(degisenleri_bul(ortam.ayarlar, temiz))
            return {**sonuc, "editor": editor_kurallari_getir(ortam.ayarlar)}

    @app.post("/api/editor/kategori")
    def editor_kategori_guncelle(istek: EditorKategoriIstegi):
        """[kategoriler] tablosunda bir kategoriye uygulama/site etiketi ekler veya çıkarır."""
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            temiz, hata = editor_kategori_degisikligi(ortam.ayarlar, istek.kategori, istek.uygulama, istek.islem)
            if hata or temiz is None:
                raise HTTPException(400, hata or "Geçersiz kategori güncellemesi")
            sonuc = _ayar_degisikligini_kaydet_ve_uygula(degisenleri_bul(ortam.ayarlar, temiz))
            return {**sonuc, "editor": editor_kurallari_getir(ortam.ayarlar)}

    @app.post("/api/editor/kural")
    def editor_kural_ekle(istek: EditorKuralIstegi):
        """Çalışma veya çalışma dışı süreç/kelime/site kuralı ekler."""
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            temiz, hata = editor_kural_degisikligi(ortam.ayarlar, istek.liste, istek.deger, islem="ekle")
            if hata or temiz is None:
                raise HTTPException(400, hata or "Geçersiz kural")
            sonuc = _ayar_degisikligini_kaydet_ve_uygula(degisenleri_bul(ortam.ayarlar, temiz))
            return {**sonuc, "editor": editor_kurallari_getir(ortam.ayarlar)}

    @app.delete("/api/editor/kural")
    def editor_kural_sil(istek: EditorKuralIstegi):
        """Çalışma veya çalışma dışı süreç/kelime/site kuralını siler."""
        if ayar_dosyasi is None:
            raise HTTPException(503, "Bu çalıştırmada ayarlar arayüzden kaydedilemez")
        with ayar_kilidi:
            temiz, hata = editor_kural_degisikligi(ortam.ayarlar, istek.liste, istek.deger, islem="sil")
            if hata or temiz is None:
                raise HTTPException(400, hata or "Kural silinemedi")
            sonuc = _ayar_degisikligini_kaydet_ve_uygula(degisenleri_bul(ortam.ayarlar, temiz))
            return {**sonuc, "editor": editor_kurallari_getir(ortam.ayarlar)}

    def _odak_analitigi(secili_gun: date) -> dict:
        simdi = depo.simdi()
        return gunluk_odak_hesapla(depo, secili_gun, adlandirici=ortam.adlandirici, simdi=simdi)

    def _esnek_zincir_ozeti() -> dict:
        kurtarma_sn, _otomatik_tak = _zincir_ayarlari()
        return depo_esnek_zincir(
            depo,
            hedef_sn=ortam.hedef_sn,
            bugun=depo.bugun(),
            kurtarma_sn=kurtarma_sn,
            simdi=depo.simdi(),
        )

    @app.get("/api/ozet")
    def ozet_genel(tarih: date | None = None):
        """Günün toplam süresiyle birlikte Odak Puanı analitiği ve Esnek Zincir özeti."""
        secili = tarih or depo.bugun()
        gun_kaydi = depo.gunluk_sureler(secili, secili)[0]
        return {
            **gun_kaydi,
            "odak": _odak_analitigi(secili),
            "esnek_zincir": _esnek_zincir_ozeti(),
        }

    @app.get("/api/ozet/bugun")
    def ozet_bugun():
        bugun = depo.bugun()
        return depo.gunluk_sureler(bugun, bugun)[0]

    @app.get("/api/ozet/hafta")
    def ozet_hafta():
        """Bu haftanın (Pazartesi-Pazar) gün gün ders süreleri."""
        bugun = depo.bugun()
        pazartesi = bugun - timedelta(days=bugun.weekday())
        gunler = depo.gunluk_birlesik(pazartesi, pazartesi + timedelta(days=6))
        for sira, gun in enumerate(gunler):
            gun["gun_adi"] = GUN_ADLARI[sira]
            gun["bugun"] = gun["tarih"] == bugun.isoformat()
        return {"gunler": gunler, "toplam_sn": sum(g["ders_sn"] for g in gunler)}

    @app.get("/api/ozet/kiyaslama")
    def ozet_kiyaslama():
        """Geçen hafta ile bu haftanın toplam süre, en uzun odak bloğu ve en aktif proje kıyası."""
        return haftalik_kiyaslama(depo, depo.bugun())

    @app.get("/api/gunluk")
    def gunluk(baslangic: date, bitis: date):
        """Tarih aralığı için gün gün çalışma süresi + sağlık verisi (adım, egzersiz, uyku).

        Örn: /api/gunluk?baslangic=2026-11-01&bitis=2026-11-30
        Sağlık alanları o gün için kayıt yoksa null'dır.
        """
        if bitis < baslangic:
            raise HTTPException(400, "bitis, baslangic tarihinden önce olamaz")
        if (bitis - baslangic).days > 366:
            raise HTTPException(400, "En fazla 366 günlük aralık istenebilir")
        return depo.gunluk_birlesik(baslangic, bitis)

    @app.get("/api/saglik")
    def saglik_listesi(baslangic: date | None = None, bitis: date | None = None):
        """Kayıtlı sağlık verisi (varsayılan: bu hafta). Yalnızca kaydı olan günler döner."""
        bugun = depo.bugun()
        ilk = baslangic or bugun - timedelta(days=bugun.weekday())
        son = bitis or ilk + timedelta(days=6)
        if son < ilk:
            raise HTTPException(400, "bitis, baslangic tarihinden önce olamaz")
        return sorted(depo.saglik_getir(ilk, son).values(), key=lambda k: k["tarih"])

    @app.post("/api/saglik")
    def saglik_kaydet(kayit: SaglikKaydi):
        """Bir günün adım / egzersiz / uyku verisini elle kaydeder."""
        if kayit.tarih > depo.bugun():
            raise HTTPException(400, "Gelecekteki bir gün için veri girilemez")
        if kayit.adim is None and kayit.egzersiz_dk is None and kayit.uyku_dk is None:
            raise HTTPException(400, "En az bir değer girilmeli")
        depo.saglik_kaydet(kayit.tarih, kayit.adim, kayit.egzersiz_dk, kayit.uyku_dk, kaynak="elle")
        return depo.saglik_getir(kayit.tarih, kayit.tarih)[kayit.tarih.isoformat()]

    @app.delete("/api/saglik/{tarih}")
    def saglik_sil(tarih: date):
        if not depo.saglik_sil(tarih):
            raise HTTPException(404, "Bu gün için sağlık kaydı yok")
        return {"tamam": True}

    @app.get("/api/dokum")
    def dokum(baslangic: date | None = None, bitis: date | None = None,
              gruplama: Literal["uygulama", "kategori", "proje"] = "uygulama"):
        """Çalışma süresinin uygulamalara/sitelere, kategorilere ya da ders/projelere dağılımı.

        Tarih verilmezse bugün; iki tarih de dahildir.
        Örn: /api/dokum?baslangic=2026-11-16&bitis=2026-11-22&gruplama=proje
        """
        ilk = baslangic or depo.bugun()
        son = bitis or ilk
        if son < ilk:
            raise HTTPException(400, "bitis, baslangic tarihinden önce olamaz")
        bas, _ = depo.gun_araligi(ilk)
        _, bit = depo.gun_araligi(son)
        if gruplama == "proje":
            uygulamalar = depo.proje_dokumu(bas, bit)
        else:
            uygulamalar = depo.uygulama_dokumu(bas, bit, ortam.adlandirici.etiket)
            if gruplama == "kategori":
                uygulamalar = ortam.adlandirici.kategorilere_grupla(uygulamalar)
        toplam = sum(u["sure_sn"] for u in uygulamalar)
        for u in uygulamalar:
            u["oran"] = round(u["sure_sn"] / toplam, 3) if toplam else 0  # 0-1 arası pay
        return {
            "baslangic": ilk.isoformat(),
            "bitis": son.isoformat(),
            "toplam_sn": toplam,
            "uygulamalar": uygulamalar,
        }

    @app.get("/api/dashboard")
    def dashboard_verisi():
        """Masaüstü dashboard'u için tek seferde özet. Pencere/sekme BAŞLIĞI İÇERMEZ.

        Dashboard ekranda sürekli açık durduğu (ekran paylaşımında, ekran görüntülerinde
        görünebileceği) için yalnızca okunabilir uygulama/site adları, ders/proje etiketleri
        ve sayılar döner.
        """
        d = takipci.durum()
        if d.get("kaynak") in ("pencere", "baslik", GIZLI):
            simdiki, _ = ortam.adlandirici.etiket({k: d.get(k) for k in ("kaynak", "uygulama", "baslik", "alan_adi")})
        elif d.get("kaynak") == "bosta":
            simdiki = "Bilgisayar başında değil"
        elif d.get("kaynak") == "kamera":
            simdiki = "Masa başı çalışma"
        else:
            simdiki = ""
        if d.get("kaynak") == "bosta":
            aktif_proje = ""
            proje_kaynagi = ""
        else:
            aktif_proje = d.get("proje") or d.get("aktif_manuel_proje") or ""
            proje_kaynagi = d.get("proje_kaynagi") or ("manuel" if d.get("aktif_manuel_proje") else "")
        bugun = depo.bugun()
        bas, bit = depo.gun_araligi(bugun)
        dokum = depo.uygulama_dokumu(bas, bit, ortam.adlandirici.etiket)
        toplam = sum(u["sure_sn"] for u in dokum) or 1
        proje_dokum = [p for p in depo.proje_dokumu(bas, bit) if p["ad"] != "Etiketsiz"]
        proje_toplam = sum(p["sure_sn"] for p in proje_dokum) or 1
        isi = isi_haritasi(depo, ortam.hedef_sn, bugun, 20)
        hafta_verisi = ozet_hafta()
        hafta_toplam_sn = hafta_verisi["toplam_sn"]
        haftalik_hedef_sn = ortam.hedef_sn * 7 if ortam.hedef_sn > 0 else 0
        oturum = odak_yonetici.durum()
        odak_durum = odak.durum()
        if not odak_durum["proje"] and odak_durum["durum"] == "hazir":
            odak_durum["proje"] = aktif_proje
        proje_hedefler = [
            {
                "ad": h["ad"],
                "bu_hafta_sn": h["bu_hafta_sn"],
                "haftalik_hedef_sn": h["haftalik_hedef_sn"],
                "ilerleme_orani": h["ilerleme_orani"],
                "hedef_tamam": h["hedef_tamam"],
                "teslim_tarihi": h["teslim_tarihi"],
                "kalan_gun": h["kalan_gun"],
            }
            for h in proje_hedef_ozeti(depo, bugun)
            if (h["haftalik_hedef_sn"] and h["haftalik_hedef_sn"] > 0) or h["teslim_tarihi"]
        ][:4]
        return {
            "calisiyor": d["calisiyor"],
            "duraklatildi": d["duraklatildi"],
            "durum": "duraklatildi" if d["duraklatildi"] else "calisiyor" if d["calisiyor"]
                     else "belirsiz" if d.get("hukum") == "belirsiz" else "durdu",
            "simdiki": simdiki,
            "proje": aktif_proje,
            "proje_kaynagi": proje_kaynagi,
            "bugun_sn": d["bugun_ders_sn"],
            "hedef_sn": ortam.hedef_sn,
            "hafta_toplam_sn": hafta_toplam_sn,
            "haftalik_hedef_sn": haftalik_hedef_sn,
            "seri_gun": isi["simdiki_seri"],
            "hafta": hafta_verisi["gunler"],
            "isi": [{"tarih": g["tarih"], "seviye": g["seviye"], "gelecek": g["gelecek"]} for g in isi["gunler"]],
            "en_cok": [{"ad": u["ad"], "sure_sn": u["sure_sn"], "oran": round(u["sure_sn"] / toplam, 3)}
                       for u in dokum[:3]],
            "projeler": [{"ad": p["ad"], "sure_sn": p["sure_sn"], "oran": round(p["sure_sn"] / proje_toplam, 3)}
                         for p in proje_dokum[:3]],
            "odak": {
                "durum": odak_durum["durum"],
                "asama": odak_durum["asama"],
                "mod": odak_durum["mod"],
                "kalan_sn": odak_durum["kalan_sn"],
                "toplam_sn": odak_durum["toplam_sn"],
                "tamamlanan_tur": odak_durum["tamamlanan_tur"],
                "proje": odak_durum["proje"],
                # Odak Oturumu'nun kendi değerleri (panel bunları çizer); oturum yoksa None
                "oturum": None if oturum["durum"] == "bosta" else {
                    "durum": oturum["durum"],
                    "net_odak_sn": oturum["karne"]["net_odak_sn"],
                    "distraction_sn": oturum["karne"]["distraction_sn"],
                    "hedef_sn": oturum["karne"]["hedef_sn"],
                    "hedef_orani": oturum["karne"]["hedef_orani"],
                    "mola_sn": oturum["mola"]["sure_sn"] if oturum["mola"] else 0,
                    "suren_sapma": oturum["suren_sapma"],
                },
            },
            "proje_hedefler": proje_hedefler,
        }

    @app.get("/api/seri")
    def seri():
        """Günlük hedef, mevcut seri, en uzun seri ve bu ay hedeflenen/tamamlanan gün oranı."""
        return seri_ozeti(depo, ortam.hedef_sn, depo.bugun())

    @app.get("/api/isi-haritasi")
    def isi_haritasi_ucu(bitis: date | None = None, hafta: int = 53):
        """GitHub katkı grafiği gibi ısı haritası: Pazartesi'den başlayan `hafta` hafta.

        Her gün için {tarih, ders_sn, seviye (0-4), gelecek} ve aralığın özeti döner.
        """
        if not 1 <= hafta <= 106:
            raise HTTPException(400, "hafta 1 ile 106 arasında olmalı")
        return isi_haritasi(depo, ortam.hedef_sn, bitis or depo.bugun(), hafta)

    def _zincir_ayarlari() -> tuple[int, bool]:
        z = ortam.ayarlar.get("zincir", {})
        return int(z.get("kurtarma_dk", 30) * 60), bool(z.get("otomatik_tak", False))

    @app.get("/api/zincir")
    def zincir_ucu():
        """Zinciri Kırma: son 14 günün halkaları, bekleyen halka, kalkan hakkı ve kilometre taşı."""
        kurtarma_sn, otomatik_tak = _zincir_ayarlari()
        return zincir_durumu(depo, ortam.hedef_sn, kurtarma_sn, otomatik_tak, depo.bugun())

    @app.get("/api/esnek-zincir")
    def esnek_zincir_ucu():
        """Esnek Zincir: Tam / Bronz / Gümüş Kalkan durumu ve kilometre taşı."""
        return _esnek_zincir_ozeti()

    @app.post("/api/zincir/halka")
    def zincir_halka_tak(istek: ZincirHalkaIstegi):
        """Günlük hedefe (veya kurtarma/kalkan şartına) ulaşıldığında halkayı zincire takar."""
        bugun = depo.bugun()
        kurtarma_sn, otomatik_tak = _zincir_ayarlari()
        durum = zincir_durumu(depo, ortam.hedef_sn, kurtarma_sn, otomatik_tak, bugun)
        hata = halka_tak_dogrula(durum, istek.tarih, istek.tur, bugun)
        if hata:
            raise HTTPException(400, hata)
        depo.zincir_halkasi_kaydet(istek.tarih, istek.tur)
        return zincir_durumu(depo, ortam.hedef_sn, kurtarma_sn, otomatik_tak, bugun)

    @app.get("/api/verimli-saatler")
    def verimli_saatler_ucu(gun: int = 30):
        """Son N günde çalışma süresinin günün 24 saatine (00..23) dağılımı."""
        if not 1 <= gun <= 365:
            raise HTTPException(400, "gun 1 ile 365 arasında olmalı")
        return verimli_saatler(depo, depo.bugun(), gun)

    @app.get("/api/saat-gun-matrisi")
    def saat_gun_matrisi_ucu(gun: int = 30):
        """Son N günde haftanın günleri (Pzt..Paz) × 2'şer saatlik dilimler odak yoğunluğu matrisi."""
        if not 1 <= gun <= 365:
            raise HTTPException(400, "gun 1 ile 365 arasında olmalı")
        return saat_gun_matrisi(depo, depo.bugun(), gun)

    @app.get("/api/kart")
    def kart(tur: Literal["gunluk", "haftalik", "aylik", "yillik"] = "gunluk",
             tarih: date | None = None, indir: bool = False, uygulamalar: bool = True,
             liste: Literal["uygulama", "kategori", "proje", "yok"] = "uygulama",
             tema: Literal["sehir", "gece", "kagit", "orman", "karbon", "gruvbox"] = "gece"):
        """Paylaşım kartı: 1080x1920 PNG. `indir=true` verilirse tarayıcı dosya olarak kaydeder.

        `tarih`: kartın ait olduğu gün (varsayılan bugün; geçmiş bir gün de olabilir).
        `uygulamalar=false`: "en çok zaman geçenler" listesi kartta yer almaz.
        `tema`: mevcut 6 temadan biri (sehir, gece, kagit, orman, karbon, gruvbox).
        Kartta pencere/sekme başlığı bulunmaz; yalnızca uygulama, site veya ders/proje adları (bkz. kart.py).
        """
        bugun = depo.bugun()
        tarih = tarih or bugun
        if tarih > bugun:
            raise HTTPException(400, "Gelecekteki bir gün için kart oluşturulamaz")
        # liste: kartın altındaki liste uygulamalardan mı, kategorilerden mi, projelerden mi oluşsun.
        # (uygulamalar=false eski adres biçimi; liste=yok ile aynı anlama gelir.)
        goster = uygulamalar and liste != "yok"
        veri = kart_verisi(
            depo,
            ortam.adlandirici,
            ortam.hedef_sn,
            tur,
            tarih,
            bugun,
            goster,
            kategoriye_gore=liste == "kategori",
            projeye_gore=liste == "proje",
        )
        veri["ust_metin"] = ortam.ayarlar.get("kart", {}).get("ust_metin", "Heatmap")
        veri["tema"] = tema
        png = kart_ciz(veri, tema=tema)
        basliklar = {"Cache-Control": "no-store"}  # Her istekte güncel kart üretilsin
        if indir:
            basliklar["Content-Disposition"] = f'attachment; filename="heatmap-{tur}-{tarih.isoformat()}.png"'
        return Response(png, media_type="image/png", headers=basliklar)

    def _csv_yaniti(metin: str, dosya_adi: str) -> Response:
        return Response(metin.encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{dosya_adi}"'})

    def _aktarma_araligi(baslangic: date | None, bitis: date | None) -> tuple[date, date]:
        son = bitis or depo.bugun()
        ilk = baslangic or son - timedelta(days=364)  # Varsayılan: son 365 gün
        if son < ilk:
            raise HTTPException(400, "bitis, baslangic tarihinden önce olamaz")
        if (son - ilk).days > 3660:
            raise HTTPException(400, "En fazla 10 yıllık aralık dışa aktarılabilir")
        return ilk, son

    @app.get("/api/disa-aktar/gunluk.csv")
    def gunluk_disa_aktar(baslangic: date | None = None, bitis: date | None = None):
        """Gün gün çalışma süresi + sağlık verisi (CSV, Excel'de açılır). Varsayılan: son 365 gün."""
        ilk, son = _aktarma_araligi(baslangic, bitis)
        return _csv_yaniti(gunluk_csv(depo, ilk, son), f"heatmap-gunluk-{ilk}-{son}.csv")

    @app.get("/api/disa-aktar/oturumlar.csv")
    def oturumlar_disa_aktar(baslangic: date | None = None, bitis: date | None = None, basliklar: bool = False):
        """Bütün oturumlar (CSV). Pencere başlıkları yalnızca `basliklar=true` ile eklenir."""
        ilk, son = _aktarma_araligi(baslangic, bitis)
        return _csv_yaniti(oturumlar_csv(depo, ortam.adlandirici, ilk, son, basliklar),
                           f"heatmap-oturumlar-{ilk}-{son}.csv")

    @app.get("/api/disa-aktar/ozet.md")
    def markdown_disa_aktar(baslangic: date | None = None, bitis: date | None = None):
        """Seçili tarih aralığı için Markdown formatında özet raporu (pencere başlıkları yok)."""
        ilk, son = _aktarma_araligi(baslangic, bitis)
        metin = ozet_markdown(depo, ortam.adlandirici, ilk, son)
        return Response(
            metin.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="heatmap-ozet-{ilk}-{son}.md"'},
        )

    @app.get("/api/zaman-cizelgesi")
    def zaman_cizelgesi_ucu(tarih: date | None = None):
        """Günün saat saat şeridi: oturum parçaları (dakika cinsinden), hüküm ve okunabilir ad."""
        return zaman_cizelgesi(depo, ortam.adlandirici, tarih or depo.bugun())

    @app.get("/api/oturumlar")
    def oturumlar(tarih: date | None = None):
        """Bir güne ait oturumlar (varsayılan: bugün), yeniden eskiye. Pencere başlığı dönmez."""
        bas, bit = depo.gun_araligi(tarih or depo.bugun())
        acik = takipci.durum().get("oturum_id")
        sonuc = []
        for o in depo.oturumlari_getir(bas, bit):
            satir = _oturum_json(o, acik, ortam.adlandirici)
            if satir["etkin_hukum"] == "belirsiz" and o["kaynak"] == "baslik":
                satir["oneri"] = oneri(o["baslik"], o.get("alan_adi"))
            sonuc.append(satir)
        return sonuc

    @app.get("/api/ekransiz-araliklar")
    def ekransiz_araliklar():
        """Bugün ekran başından kalkılıp dönülen uzun aralar ("defterden mi çalıştın?"), yeniden eskiye.

        `baslangic_saat` ve `sure_dk` doğrudan /api/oturumlar/manuel'e verilebilir (tam dakikaya kırpılmış).
        """
        if not ortam.ayarlar.get("bosta", {}).get("donuste_sor", True):
            return {"araliklar": []}
        araliklar = []
        gun = depo.bugun()
        for a in depo.ekransiz_araliklar(gun):
            bas = math.ceil(a["baslangic"] / 60) * 60
            araliklar.append({
                "tarih": gun.isoformat(),
                "baslangic_zamani": bas,
                "baslangic": _saat(a["baslangic"]),
                "bitis": _saat(a["bitis"]),
                "baslangic_saat": datetime.fromtimestamp(bas).strftime("%H:%M"),
                "sure_dk": max(1, int((a["bitis"] - bas) // 60)),
            })
        return {"araliklar": araliklar}

    @app.post("/api/oturumlar/manuel")
    def manuel_oturum_ekle(istek: ManuelOturumIstegi):
        """Bilgisayar dışı (manuel) çalışma oturumunu veritabanına ekler."""
        if istek.tarih > depo.bugun():
            raise HTTPException(400, "Gelecekteki bir gün için manuel çalışma eklenemez")
        try:
            kayit = depo.manuel_oturum_ekle(
                gun=istek.tarih,
                sure_dk=istek.sure_dk,
                proje=istek.proje,
                not_metni=istek.not_metni,
                baslangic_saat=istek.baslangic_saat,
                simdi=depo.simdi(),
                baslangic_zamani=istek.baslangic_zamani,
            )
        except ValueError as hata:
            raise HTTPException(400, str(hata)) from hata
        acik = takipci.durum().get("oturum_id")
        return {"tamam": True, "oturum": _oturum_json(kayit, acik, ortam.adlandirici)}

    @app.delete("/api/oturumlar/{oturum_id}")
    def manuel_oturum_sil(oturum_id: int):
        """Yalnızca manuel eklenen bir çalışma oturumunu siler."""
        oturum = depo.oturum_getir(oturum_id)
        if oturum is None:
            raise HTTPException(404, "Oturum bulunamadı")
        if oturum["kaynak"] != "manuel":
            raise HTTPException(400, "Yalnızca manuel eklenen oturumlar silinebilir")
        depo.manuel_oturum_sil(oturum_id)
        return {"tamam": True}

    @app.get("/api/tahmin")
    def tahmin_bilgisi():
        """Öğrenen modelin durumu: kaç örnekten öğrendi, hazır mı, çapraz doğrulama doğruluğu, kapsam ve sıcaklık."""
        if tahminci is None:
            return {"etkin": False}
        return {"etkin": ortam.ayarlar.get("tahmin", {}).get("etkin", True), **tahminci.bilgi}

    @app.get("/api/karar-bekleyenler")
    def karar_bekleyenler(sirala: Literal["oncelik", "sure"] = "oncelik"):
        """BÜTÜN günlerde hâlâ belirsiz olan başlıklar/uygulamalar, öneriler ve belirsizlik.

        Varsayılan sıralama ("oncelik") aktif öğrenme önceliğidir: sure_sn * (0.5 + belirsizlik).
        Böylece uzun süreli ve modelin kararsız kaldığı başlıklar üstte görünür; tamamen emin
        ama çok uzun olanlar da kaybolmaz. "sure" seçilirse yalnızca toplam süreye göre sıralanır.
        """
        tahmin_etkin = tahminci is not None and ortam.ayarlar.get("tahmin", {}).get("etkin", True)
        sonuc = []
        for k in depo.karar_bekleyenler():
            sure_sn = round(k["sure_sn"])
            if k["tur"] == "baslik":
                ad, _ = ortam.adlandirici.etiket({"kaynak": "baslik", "baslik": k["deger"], "alan_adi": k["alan_adi"]})
                # Eşiksiz ham (kalibre) tahmin: belirsizlik hesabı ve "kararsız" rozeti için
                ham_tahmin = (
                    tahminci.tahmin_et(k["deger"], k["alan_adi"] or "")
                    if tahmin_etkin and k["deger"]
                    else None
                )
                satir_oneri = ham_tahmin if ham_tahmin and ham_tahmin["olasilik"] >= ONERI_ESIGI else None
                if ham_tahmin is None:
                    # Model hiç tahmin yürütemediyse en belirsiz durumdadır (1.0).
                    belirsizlik = 1.0
                else:
                    # p: kalibre DERS olasılığı; 0.5'e yaklaştıkça belirsizlik 1'e yaklaşır.
                    p_ders = ham_tahmin["olasilik"] if ham_tahmin["hukum"] == "ders" else 1.0 - ham_tahmin["olasilik"]
                    belirsizlik = round(max(0.0, min(1.0, 1.0 - abs(p_ders - 0.5) * 2.0)), 3)
            else:
                ad = ortam.adlandirici.uygulama_adi(k["deger"])
                ham_tahmin = None
                satir_oneri = None
                belirsizlik = 1.0
            sonuc.append({
                "tur": k["tur"], "deger": k["deger"], "ad": ad, "alan_adi": k["alan_adi"] or "",
                "oturum_sayisi": k["oturum_sayisi"], "sure_sn": sure_sn,
                "son_gorulme": _saat(k["son"]),
                "oneri": satir_oneri,
                "tahmin": ham_tahmin,
                "belirsizlik": belirsizlik,
            })
        if sirala == "sure":
            sonuc.sort(key=lambda s: s["sure_sn"], reverse=True)
        else:
            sonuc.sort(key=lambda s: (s["sure_sn"] * (0.5 + s["belirsizlik"]), s["sure_sn"]), reverse=True)
        return sonuc

    @app.get("/api/karar-bekleyenler/sayi")
    def karar_bekleyen_sayisi():
        """Bekleyenlerin GERÇEK sayısı ve toplam süresi (liste ucu en uzun 300 kayıtla sınırlıdır)."""
        hepsi = depo.karar_bekleyenler(en_fazla=None)
        return {"toplam": len(hepsi), "toplam_sure_sn": round(sum(k["sure_sn"] for k in hepsi))}

    # "Geri al" için son kararlar. Yalnızca bellekte durur: Heatmap yeniden başlayınca silinir.
    karar_gecmisi: dict[str, dict] = {}
    karar_kilidi = threading.Lock()

    def _karari_hatirla(degisenler: list[tuple[int, str]], kural: dict | None = None) -> str:
        """Bir kararın geri alınması için gerekenleri saklar, jetonunu döndürür (en yeni 20 karar)."""
        jeton = secrets.token_hex(8)
        with karar_kilidi:
            karar_gecmisi[jeton] = {"degisenler": degisenler, "kural": kural}
            while len(karar_gecmisi) > 20:
                karar_gecmisi.pop(next(iter(karar_gecmisi)))
        return jeton

    def _kurali_bul(tur: str, desen: str) -> dict | None:
        return next((k for k in depo.ogrenilen_kurallar() if k["tur"] == tur and k["desen"] == desen), None)

    @app.post("/api/karar-bekleyenler/geri-al")
    def karari_geri_al(istek: KararGeriAl):
        """Son kararlardan birini geri alır: oturumlar yine karar bekler, o kararla eklenen kural silinir."""
        with karar_kilidi:
            kayit = karar_gecmisi.pop(istek.jeton, None)
        if kayit is None:
            raise HTTPException(404, "Bu karar artık geri alınamıyor.")
        geri_donen = depo.duzeltmeleri_geri_al(kayit["degisenler"])
        kural = kayit["kural"]
        if kural:
            simdiki = _kurali_bul(kural["tur"], kural["desen"])
            # Kural bu karardan sonra başka yerden değiştiyse kullanıcının yeni seçimi kalır.
            if simdiki and simdiki["hukum"] == kural["hukum"]:
                if kural["onceki_hukum"]:
                    depo.kural_ekle(kural["tur"], kural["desen"], kural["onceki_hukum"])
                else:
                    depo.kural_sil(simdiki["id"])
        modeli_guncelle()
        return {"tamam": True, "geri_donen": geri_donen}

    @app.post("/api/karar-bekleyenler")
    def toplu_karar(istek: TopluKarar):
        """Bir başlığın ya da uygulamanın bütün belirsiz oturumlarını tek seferde düzeltir."""
        kaynak = "baslik" if istek.tur == "baslik" else "pencere"
        anahtar = "baslik" if istek.tur == "baslik" else "uygulama"
        idler = depo.benzerleri_duzelt_kimlikli({"kaynak": kaynak, anahtar: istek.deger}, istek.hukum)
        kural = None
        if istek.ogren:
            kural_turu = "baslik" if istek.tur == "baslik" else "surec"
            onceki = _kurali_bul(kural_turu, istek.deger)
            kural = {"tur": kural_turu, "desen": istek.deger, "hukum": istek.hukum,
                     "onceki_hukum": onceki["hukum"] if onceki else None}
            depo.kural_ekle(kural_turu, istek.deger, istek.hukum)
        modeli_guncelle()
        geri_al = _karari_hatirla([(i, istek.hukum) for i in idler], kural)
        return {"tamam": True, "duzeltilen": len(idler), "geri_al": geri_al}

    def _tahmin_adaylari(esik_yuzde: int) -> dict:
        """Verilen kalibre güven eşiğini geçen bekleyen tarayıcı başlıklarını ve durum imzasını hesaplar."""
        bekleyenler = depo.karar_bekleyenler(en_fazla=None)  # "Hepsi" gerçekten hepsi olsun
        tahmin_etkin = tahminci is not None and ortam.ayarlar.get("tahmin", {}).get("etkin", True)
        esik = esik_yuzde / 100.0
        adaylar: list[dict] = []
        gorulen_baslik: set[str] = set()
        ham_imza: list = []

        for k in bekleyenler:
            ham_imza.append([k["tur"], k["deger"].lower(), k["alan_adi"] or "", k["oturum_sayisi"], round(k["sure_sn"])])
            if k["tur"] != "baslik" or not tahmin_etkin:
                continue
            kucuk = _sql_kucult(k["deger"])
            if kucuk in gorulen_baslik:
                continue
            t = tahminci.tahmin_et(k["deger"], k["alan_adi"] or "")
            if t and t["olasilik"] >= esik:
                gorulen_baslik.add(kucuk)
                ad, _ = ortam.adlandirici.etiket({"kaynak": "baslik", "baslik": k["deger"], "alan_adi": k["alan_adi"]})
                adaylar.append({
                    "deger": k["deger"],
                    "ad": ad,
                    "alan_adi": k["alan_adi"] or "",
                    "hukum": t["hukum"],
                    "olasilik": t["olasilik"],
                    "oturum_sayisi": k["oturum_sayisi"],
                    "sure_sn": round(k["sure_sn"]),
                })

        # Çift sayımı önlemek için aynı başlığın diğer alan adı satırlarının oturum sayılarını topla
        baslik_oturumlari: dict[str, tuple[int, int]] = {}
        for k in bekleyenler:
            if k["tur"] == "baslik":
                kucuk = _sql_kucult(k["deger"])
                onceki_sayi, onceki_sure = baslik_oturumlari.get(kucuk, (0, 0))
                baslik_oturumlari[kucuk] = (onceki_sayi + k["oturum_sayisi"], onceki_sure + round(k["sure_sn"]))
        for a in adaylar:
            toplam_sayi, toplam_sure = baslik_oturumlari.get(_sql_kucult(a["deger"]), (a["oturum_sayisi"], a["sure_sn"]))
            a["oturum_sayisi"] = toplam_sayi
            a["sure_sn"] = toplam_sure

        imza_verisi = {
            "esik": esik_yuzde,
            "bekleyenler": ham_imza,
            "adaylar": [(a["deger"].lower(), a["hukum"], a["olasilik"]) for a in adaylar],
        }
        imza = hashlib.sha256(json.dumps(imza_verisi, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        return {
            "esik_yuzde": esik_yuzde,
            "imza": imza,
            "baslik_sayisi": len(adaylar),
            "oturum_sayisi": sum(a["oturum_sayisi"] for a in adaylar),
            "toplam_sure_sn": sum(a["sure_sn"] for a in adaylar),
            "ders_baslik_sayisi": sum(1 for a in adaylar if a["hukum"] == "ders"),
            "ders_degil_baslik_sayisi": sum(1 for a in adaylar if a["hukum"] == "ders_degil"),
            "adaylar": adaylar,
        }

    @app.get("/api/karar-bekleyenler/tahmin-onizleme")
    def tahmin_onizleme(esik_yuzde: int = Query(default=90, ge=50, le=99)):
        """Yüksek güvenli tahminlerin toplu uygulanması öncesi etkilenecek kayıt özetini döndürür."""
        veri = _tahmin_adaylari(esik_yuzde)
        return {
            "esik_yuzde": veri["esik_yuzde"],
            "imza": veri["imza"],
            "baslik_sayisi": veri["baslik_sayisi"],
            "oturum_sayisi": veri["oturum_sayisi"],
            "toplam_sure_sn": veri["toplam_sure_sn"],
            "ders_baslik_sayisi": veri["ders_baslik_sayisi"],
            "ders_degil_baslik_sayisi": veri["ders_degil_baslik_sayisi"],
            "ders_sure_sn": sum(a["sure_sn"] for a in veri["adaylar"] if a["hukum"] == "ders"),
            "ornekler": veri["adaylar"][:5],
            # İki taraftan da en uzunlar: ekranda yalnızca "çalışma" örnekleri görünüp yanıltmasın
            "karisik_ornekler": [a for hukum, adet in (("ders", 1), ("ders_degil", 2))
                                 for a in [x for x in veri["adaylar"] if x["hukum"] == hukum][:adet]],
        }

    @app.post("/api/karar-bekleyenler/tahmin-uygula")
    def tahmin_toplu_uygula(istek: TahminTopluUygulaIstegi):
        """Eşiği geçen tahminleri TEK SEFERLİK uygular (kalıcı kural eklemez).

        Önizleme ile uygulama arasında bekleyenler listesi değiştiyse 409 Conflict döndürür.
        """
        veri = _tahmin_adaylari(istek.esik_yuzde)
        if veri["imza"] != istek.imza:
            raise HTTPException(409, "Bekleyenler listesi değişti; lütfen önizlemeyi yeniden aç.")
        degisenler: list[tuple[int, str]] = []
        for a in veri["adaylar"]:
            idler = depo.benzerleri_duzelt_kimlikli({"kaynak": "baslik", "baslik": a["deger"]}, a["hukum"])
            degisenler.extend((i, a["hukum"]) for i in idler)
        if veri["adaylar"]:
            modeli_guncelle()
        return {"tamam": True, "baslik_sayisi": veri["baslik_sayisi"], "duzeltilen": len(degisenler),
                "geri_al": _karari_hatirla(degisenler)}

    @app.get("/api/kurallar")
    def kurallar():
        """Düzeltmelerinden öğrenilen kurallar."""
        return depo.ogrenilen_kurallar()

    def _proje_ozeti() -> dict:
        d = takipci.durum()
        return {
            "aktif_proje": takipci.aktif_proje() or "",
            "algilanan_proje": d.get("proje") or "",
            "proje_kaynagi": d.get("proje_kaynagi") or "",
            "etiketler": depo.proje_etiketleri(),
            "hedefler": proje_hedef_ozeti(depo, depo.bugun()),
        }

    @app.get("/api/proje")
    def proje_durumu():
        """Aktif manuel ders/proje etiketi, IDE'den algılanan proje, hızlı etiket ve hedefler."""
        return _proje_ozeti()

    @app.post("/api/proje")
    def proje_ayarla(istek: ProjeSecimIstegi):
        """Aktif manuel ders/proje etiketini seçer, ekler ya da kapatır (boş = otomatik IDE)."""
        simdi = depo.simdi()
        temiz = proje_temizle(istek.proje)
        if temiz and istek.kaydet:
            temiz = depo.proje_etiketi_ekle(temiz, zaman=simdi)
        secilen = takipci.aktif_projeyi_ayarla(temiz, simdi)
        odak.proje_bagla(secilen)
        return _proje_ozeti()

    @app.get("/api/proje/hedefler")
    def proje_hedefleri_getir():
        """Kayıtlı ders/proje etiketlerinin haftalık hedef ilerlemesi ve sınav/teslim geri sayımı."""
        bugun = depo.bugun()
        pazartesi = bugun - timedelta(days=bugun.weekday())
        return {
            "hafta_baslangic": pazartesi.isoformat(),
            "hafta_bitis": (pazartesi + timedelta(days=6)).isoformat(),
            "projeler": proje_hedef_ozeti(depo, bugun),
        }

    @app.post("/api/proje/hedef")
    def proje_hedef_kaydet(istek: ProjeHedefIstegi):
        """Kayıtlı bir ders/proje etiketi için haftalık hedef (dk) ve yaklaşan tarih kaydeder."""
        tarih_metni = istek.teslim_tarihi.isoformat() if istek.teslim_tarihi else None
        guncel = depo.proje_hedef_guncelle(istek.ad, istek.haftalik_hedef_dk, tarih_metni)
        if guncel is None:
            raise HTTPException(404, "Ders/proje etiketi kayıtlı listede bulunamadı")
        return _proje_ozeti()

    @app.get("/api/odak")
    def odak_durumu(tarih: date | None = None):
        """Süren odak oturumu (eski zamanlayıcı alan adlarıyla) + seçilen günün Rize tarzı Odak Puanı analitiği."""
        sonuc = odak.durum()
        if not sonuc["proje"] and sonuc["durum"] == "hazir":
            sonuc["proje"] = takipci.aktif_proje() or takipci.durum().get("proje") or ""
        sonuc["analitik"] = _odak_analitigi(tarih or depo.bugun())
        return sonuc

    @app.get("/api/odak/analitik")
    def odak_analitik_ucu(tarih: date | None = None):
        """Seçilen günün Rize tarzı Odak Puanı (0–100) ve Derin Çalışma analitiği."""
        return _odak_analitigi(tarih or depo.bugun())

    @app.post("/api/odak")
    def odak_kontrol(istek: OdakIstegi):
        """Eski zamanlayıcı komutları: başlat, duraklat (mola), devam, sıfırla (bitir), ayarla, atla."""
        try:
            return _eski_odak_islemi(istek)
        except OdakHatasi as hata:
            raise HTTPException(409, str(hata)) from hata

    def _eski_odak_islemi(istek: OdakIstegi) -> dict:
        simdi = depo.simdi()
        proje = istek.proje
        if istek.islem == "baslat":
            odak_yonetici.baslatilabilir_olmali(simdi)   # Başlamayacaksa proje de değişmesin
        if proje is not None:
            temiz = proje_temizle(proje)
            if temiz:
                temiz = depo.proje_etiketi_ekle(temiz, zaman=simdi)
            takipci.aktif_projeyi_ayarla(temiz, simdi)
            proje = temiz or ""
        elif istek.islem == "baslat":
            proje = takipci.aktif_proje() or takipci.durum().get("proje") or ""

        if istek.islem == "baslat":
            return odak.baslat(mod=istek.mod, odak_dk=istek.odak_dk, mola_dk=istek.mola_dk, proje=proje)
        if istek.islem == "duraklat":
            return odak.duraklat()
        if istek.islem == "devam":
            return odak.devam()
        if istek.islem == "sifirla":
            return odak.sifirla(mod=istek.mod, odak_dk=istek.odak_dk, mola_dk=istek.mola_dk)
        if istek.islem == "atla":
            return odak.atla()
        return odak.ayarla(mod=istek.mod, odak_dk=istek.odak_dk, mola_dk=istek.mola_dk, proje=proje)

    # ------------------------------------------------------------------
    #  Odak Oturumu + karne (yanıtlarda pencere başlığı yoktur, yalnızca görünen adlar)
    # ------------------------------------------------------------------
    @app.get("/api/odak-oturumu")
    def odak_oturumu_durumu():
        """Süren oturumun canlı karnesi; oturum yoksa {"durum": "bosta"}."""
        return odak_yonetici.durum()

    @app.post("/api/odak-oturumu")
    def odak_oturumu_islemi(istek: OdakOturumuIstegi):
        """Oturumu başlatır, molaya alır, sürdürür ya da bitirir. "bitir" karneyi de döndürür."""
        simdi = depo.simdi()
        if istek.islem == "baslat" and istek.tur == "hedefli" and istek.hedef_dk is None:
            raise HTTPException(400, "Hedefli oturum için hedef_dk gerekli")
        try:
            if istek.islem == "mola":
                return odak_yonetici.mola_ver(simdi)
            if istek.islem == "devam":
                return odak_yonetici.devam_et(simdi)
            if istek.islem == "bitir":
                return {"durum": "bosta", "biten": odak_yonetici.bitir(simdi)}
            odak_yonetici.baslatilabilir_olmali(simdi)   # Başlamayacaksa proje de değişmesin
            if istek.proje is not None:
                temiz = proje_temizle(istek.proje)
                if temiz:
                    temiz = depo.proje_etiketi_ekle(temiz, zaman=simdi)
                takipci.aktif_projeyi_ayarla(temiz, simdi)
            proje = takipci.aktif_proje() or takipci.durum().get("proje")
            return odak_yonetici.baslat(istek.tur, istek.hedef_dk, RITIMLER.get(istek.ritim), proje, simdi)
        except OdakHatasi as hata:
            raise HTTPException(409, str(hata)) from hata

    @app.get("/api/odak-oturumlari")
    def odak_oturumu_gecmisi():
        """Son 30 çalışma gününün bitmiş odak oturumları ve karneleri, yeniden eskiye."""
        ilk_an = depo.gun_araligi(depo.bugun() - timedelta(days=29))[0]
        return {"oturumlar": odak_yonetici.gecmis(ilk_an, depo.simdi() + 1)}

    @app.delete("/api/odak-oturumlari/{odak_id}")
    def odak_oturumu_sil(odak_id: int):
        """Bitmiş bir oturumun karnesini siler; o saatlerin takip kayıtları olduğu gibi kalır."""
        if not depo.odak_oturumu_sil(odak_id):
            raise HTTPException(404, "Bitmiş odak oturumu bulunamadı")
        return {"silindi": odak_id}

    @app.delete("/api/proje/etiketler/{ad}")
    def proje_etiketi_sil(ad: str):
        """Hızlı seçim listesinden bir ders/proje etiketini siler (geçmiş oturumları bozmaz)."""
        if not depo.proje_etiketi_sil(ad):
            raise HTTPException(404, "Etiket bulunamadı")
        return {"tamam": True, "etiketler": depo.proje_etiketleri()}

    @app.post("/api/oturumlar/{oturum_id}/proje")
    def oturum_proje_guncelle_ucu(oturum_id: int, istek: OturumProjeIstegi):
        """Geçmiş (veya süren) bir oturumun ders/proje etiketini sonradan değiştirir."""
        oturum = depo.oturum_getir(oturum_id)
        if oturum is None:
            raise HTTPException(404, "Oturum bulunamadı")
        temiz = proje_temizle(istek.proje)
        if temiz and istek.listeye_ekle:
            temiz = depo.proje_etiketi_ekle(temiz)
        depo.oturum_proje_guncelle(oturum_id, temiz)
        return {"tamam": True, "proje": temiz or ""}

    # ------------------------------------------------------------------
    #  Değiştiren uçlar
    # ------------------------------------------------------------------
    @app.post("/api/oturumlar/{oturum_id}/duzelt")
    def oturum_duzelt(oturum_id: int, istek: DuzeltmeIstegi):
        """Bir oturumu "dersti" / "ders değildi" diye düzeltir ve istenirse kural öğrenir."""
        oturum = depo.oturum_getir(oturum_id)
        if oturum is None:
            raise HTTPException(404, "Oturum bulunamadı")

        depo.oturum_duzelt(oturum_id, istek.hukum)

        ogrenilenler = []
        benzer_sayisi = 0
        if istek.ogren:
            # Tarayıcı oturumuysa başlığın tamamını, uygulamaysa süreç adını öğren.
            if oturum["kaynak"] == "baslik" and oturum["baslik"]:
                depo.kural_ekle("baslik", oturum["baslik"], istek.hukum)
                ogrenilenler.append({"tur": "baslik"})  # Başlığın kendisi yanıta yazılmaz
            elif oturum["kaynak"] == "pencere" and oturum["uygulama"]:
                depo.kural_ekle("surec", oturum["uygulama"], istek.hukum)
                ogrenilenler.append({"tur": "surec", "desen": oturum["uygulama"]})
            # Aynı şeye ait diğer belirsiz oturumları da tek seferde düzelt.
            benzer_sayisi = depo.benzerleri_duzelt(oturum, istek.hukum)

        if istek.site_ogren and oturum.get("alan_adi"):
            depo.kural_ekle("alan", oturum["alan_adi"], istek.hukum)
            ogrenilenler.append({"tur": "alan", "desen": oturum["alan_adi"]})

        kelime = (istek.kelime or "").strip()
        if len(kelime) >= 2:
            depo.kural_ekle("kelime", kelime, istek.hukum)
            ogrenilenler.append({"tur": "kelime", "desen": kelime})

        modeli_guncelle()
        return {"tamam": True, "ogrenilenler": ogrenilenler, "benzer_duzeltilen": benzer_sayisi}

    @app.delete("/api/oturumlar/{oturum_id}/duzelt")
    def duzeltmeyi_geri_al(oturum_id: int):
        """Oturumdaki düzeltmeyi kaldırır; oturum yine programın kararıyla sayılır.

        Düzeltme sırasında öğrenilen kurallar SİLİNMEZ (onlar "Öğrenilen kurallar" listesinden silinir).
        """
        oturum = depo.oturum_getir(oturum_id)
        if oturum is None:
            raise HTTPException(404, "Oturum bulunamadı")
        depo.oturum_duzelt(oturum_id, None)
        modeli_guncelle()
        return {"tamam": True, "hukum": oturum["hukum"]}

    @app.delete("/api/kurallar/{kural_id}")
    def kural_sil(kural_id: int):
        if not depo.kural_sil(kural_id):
            raise HTTPException(404, "Kural bulunamadı")
        return {"tamam": True}

    @app.post("/api/tarayici")
    def tarayici_raporu(rapor: TarayiciRaporu):
        """Tarayıcı eklentisi buraya öndeki sekmenin site adını ve ses durumunu bildirir."""
        if ortam.tarayici is None:
            return {"tamam": False, "neden": "Tarayıcı modülü ayarlardan kapatılmış"}
        ortam.tarayici.rapor_al(rapor.alan_adi, rapor.sesli, rapor.odakta)
        return {"tamam": True}

    @app.get("/api/kamera")
    def kamera_durumu():
        """Kamera modülü açık mı, kalibrasyon, canlı kafa açısı (açı kaydedilmez)."""
        if ortam.kamera is None:
            return {"etkin": False}
        return {"etkin": True, **ortam.kamera.durum_bilgisi()}

    @app.post("/api/kamera")
    def kamera_ac_kapat(istek: KameraIstegi):
        """Kamerayı geçici olarak kapatır/açar (kapalıyken işçi durur, kamera ışığı söner)."""
        if ortam.kamera is None:
            raise HTTPException(400, "Kamera modülü ayarlardan kapalı ([kamera] etkin = false)")
        ortam.kamera.ayarla_acik(istek.acik)
        return {"acik": ortam.kamera.acik}

    @app.post("/api/kamera/kalibre")
    def kamera_kalibre():
        """~6 sn boyunca kafa açısını ölçer ve "ekrana bakma açısı" olarak kaydeder.
        Bu sırada kullanıcı ekrana normal bakmalı. (Normal def: FastAPI bunu ayrı bir
        thread'de çalıştırır, beklerken diğer istekler etkilenmez.)"""
        if ortam.kamera is None:
            raise HTTPException(400, "Kamera modülü ayarlardan kapalı ([kamera] etkin = false)")
        try:
            return {"ekran_pitch": ortam.kamera.kalibre_et()}
        except ValueError as hata:
            raise HTTPException(400, str(hata)) from hata

    @app.post("/api/duraklat")
    def duraklat(istek: DuraklatIstegi):
        """Takibi elle duraklat / devam ettir."""
        takipci.duraklat(istek.duraklat)
        return {"duraklatildi": takipci.duraklatildi}

    @app.get("/api/mini-sayac")
    def mini_sayac_durumu():
        """Masaüstündeki kayan mini sayaç penceresi kullanılabilir ve açık mı?"""
        return {"etkin": mini_sayac is not None, "acik": bool(mini_sayac and mini_sayac.acik)}

    @app.post("/api/mini-sayac")
    def mini_sayac_ayarla(istek: MiniSayacIstegi):
        """Masaüstündeki kayan mini sayaç penceresini açar ya da kapatır."""
        if mini_sayac is None:
            raise HTTPException(503, "Bu çalıştırmada mini sayaç kullanılamıyor")
        durum_acik = mini_sayac.ac() if istek.acik else mini_sayac.kapat()
        return {"etkin": True, "acik": durum_acik}

    @app.get("/api/otomatik-baslatma")
    def otomatik_baslatma_durumu():
        """Windows açılışında otomatik başlatma açık mı?"""
        return {"acik": otomatik_baslatma.acik_mi()}

    @app.post("/api/otomatik-baslatma")
    def otomatik_baslatma_ayarla(istek: OtomatikBaslatmaIstegi):
        """Windows açılışında otomatik başlatmayı açar/kapatır (kullanıcının kayıt defteri)."""
        return {"acik": otomatik_baslatma.ayarla(istek.acik)}

    # ------------------------------------------------------------------
    #  GitHub Otomatik Güncelleyici
    # ------------------------------------------------------------------
    @app.get("/api/guncelleme")
    def guncelleme_durumu():
        """Çalışan sürüm, yeni sürüm bildirimi ve veri güvenliği durumu."""
        return guncel.durum()

    @app.post("/api/guncelleme/kontrol")
    def guncelleme_kontrol():
        """GitHub Releases API üzerinden yeni sürüm var mı anlık kontrol eder."""
        return guncel.kontrol_et()

    @app.post("/api/guncelleme/uygula")
    def guncelleme_uygula():
        """Verileri yedekleyip yeni sürümü indirir ve günceller (kaynak modunda bağlantı döndürür)."""
        return guncel.indir_ve_uygula()

    # ------------------------------------------------------------------
    #  Yedekten geri yükleme (yanıtlarda yalnızca dosya adı, tarih ve sayılar vardır)
    # ------------------------------------------------------------------
    geri_kilidi = threading.Lock()   # Aynı anda iki hazırlık birbirinin dosyasını ezmesin

    def _yedek_klasoru_gerekli() -> Path:
        if yedek_klasoru is None:
            raise HTTPException(503, "Bu çalıştırmada yedekten geri yükleme yok")
        return Path(yedek_klasoru)

    def _geri_yukleme_hatasi(hata: geri_yukleme.GeriYuklemeHatasi) -> HTTPException:
        kod = 404 if isinstance(hata, geri_yukleme.YedekBulunamadi) else 422
        return HTTPException(kod, str(hata))

    @app.get("/api/yedek")
    def yedekler():
        """Geri yüklenebilecek yedekler, bekleyen istek ve son bir haftadaki sonuç."""
        if yedek_klasoru is None:
            return {"kullanilabilir": False, "yedekler": [], "bekleyen": None, "sonuc": None}
        sonuc = geri_yukleme.son_sonuc(depo.yol)
        if sonuc and depo.simdi() - sonuc.get("uygulandi", 0) > 7 * 86_400:
            sonuc = None
        return {"kullanilabilir": True, "yedekler": geri_yukleme.listele(yedek_klasoru),
                "bekleyen": geri_yukleme.bekleyen(depo.yol), "sonuc": sonuc}

    @app.get("/api/yedek/onizleme")
    def yedek_onizleme(ad: str = Query(max_length=200)):
        """Bu yedeğe dönülürse ne olur: yedekteki son kayıt ve kaç günün kaydının eksileceği."""
        klasor = _yedek_klasoru_gerekli()
        try:
            return geri_yukleme.onizle(depo.yol, klasor, ad, depo.gun_baslangici)
        except geri_yukleme.GeriYuklemeHatasi as hata:
            raise _geri_yukleme_hatasi(hata) from hata

    @app.post("/api/yedek/geri-yukle")
    def yedek_geri_yukle(istek: GeriYukleIstegi):
        """Yedeği denetleyip sıraya koyar; veritabanı ancak program yeniden açılınca değişir."""
        klasor = _yedek_klasoru_gerekli()
        if not istek.onay:
            raise HTTPException(400, "Geri yükleme için onay gerekli")
        with geri_kilidi:
            try:
                return geri_yukleme.hazirla(depo.yol, klasor, istek.ad, depo.simdi())
            except geri_yukleme.GeriYuklemeHatasi as hata:
                raise _geri_yukleme_hatasi(hata) from hata

    @app.delete("/api/yedek/geri-yukle")
    def yedek_geri_yukle_iptal():
        """Henüz uygulanmamış geri yükleme isteğini kaldırır."""
        _yedek_klasoru_gerekli()
        with geri_kilidi:
            geri_yukleme.iptal(depo.yol)
        return {"tamam": True}

    # ------------------------------------------------------------------
    #  Bulut Hesabı, Günlük Özet Eşitleme ve Yetkili Geri Bildirim
    # ------------------------------------------------------------------
    def _bulut_hatasini_yukselt(hata: Exception) -> None:
        if isinstance(hata, ValueError):
            raise HTTPException(400, str(hata)) from hata
        if isinstance(hata, BulutYetkiHatasi):
            kod = hata.durum_kodu if hata.durum_kodu in (401, 403) else 403
            raise HTTPException(kod, str(hata)) from hata
        if isinstance(hata, BulutHatasi):
            kod = hata.durum_kodu if (hata.durum_kodu and 400 <= hata.durum_kodu < 500) else 502
            raise HTTPException(kod, str(hata)) from hata
        raise hata

    def _hemen_esitle(tam_gecmis: bool = False) -> dict:
        return senkron.simdi_esitle(tam_gecmis=tam_gecmis)

    def _bulut_durum_ozeti() -> dict:
        return {**bulut.durum(), "checkpaper": senkron.checkpaper_durumu(), "mobil": senkron.mobil_durumu()}

    @app.get("/api/bulut/durum")
    def bulut_durumu():
        """Supabase bağlantı durumu, giriş yapılan hesap, rol ve son senkron zamanı."""
        return _bulut_durum_ozeti()

    @app.post("/api/bulut/checkpaper/yeniden-bagla")
    def checkpaper_yeniden_bagla(istek: CheckPaperYenidenBaglaIstegi):
        """İptal edilmiş CheckPaper cihaz kilidini yalnızca kullanıcının açık onayıyla sıfırlar."""
        if not istek.onay:
            raise HTTPException(400, "Yeniden bağlamak için açık onay (onay: true) gerekir.")
        if not bulut.giris_yapildi_mi() or senkron.checkpaper is None:
            raise HTTPException(400, "Önce bulut hesabına giriş yap.")
        senkron.checkpaper.yeniden_bagla()
        return {"tamam": True, "checkpaper": senkron.checkpaper_durumu(), "durum": _bulut_durum_ozeti()}

    @app.post("/api/bulut/kayit")
    def bulut_kayit(istek: BulutKayitIstegi):
        """Yeni bulut hesabı açar; otomatik giriş yapıldıysa ilk özeti eşitler."""
        try:
            sonuc = bulut.kayit_ol(
                eposta=istek.eposta,
                sifre=istek.sifre,
                kullanici_adi=istek.kullanici_adi,
                gorunen_ad=istek.gorunen_ad,
            )
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)
        if bulut.giris_yapildi_mi():
            _hemen_esitle(tam_gecmis=True)
            sonuc["durum"] = _bulut_durum_ozeti()
        return sonuc

    @app.post("/api/bulut/giris")
    def bulut_giris(istek: BulutGirisIstegi):
        """Bulut hesabına giriş yapar ve günlük özeti (geçmiş yükleme açıksa son 30 günü) eşitler."""
        try:
            sonuc = bulut.giris_yap(eposta=istek.eposta, sifre=istek.sifre)
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)
        _hemen_esitle(tam_gecmis=True)
        sonuc["durum"] = _bulut_durum_ozeti()
        return sonuc

    @app.post("/api/bulut/cikis")
    def bulut_cikis():
        """Bulut hesabından çıkış yapar ve yerel jetonu siler."""
        sonuc = bulut.cikis_yap()
        sonuc["durum"] = _bulut_durum_ozeti()
        return sonuc

    @app.post("/api/bulut/profil")
    def bulut_profil_guncelle(istek: BulutProfilIstegi):
        """Görünen adı ve canlı çalışma durumu paylaşım tercihini günceller."""
        try:
            durum_yeni = bulut.profil_guncelle(
                gorunen_ad=istek.gorunen_ad,
                canli_durum_paylas=istek.canli_durum_paylas,
            )
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)
        _hemen_esitle()
        return {"tamam": True, "durum": _bulut_durum_ozeti() or durum_yeni}

    @app.post("/api/bulut/senkron")
    def bulut_simdi_senkron():
        """Günlük çalışma özetini (geçmiş yükleme açıksa son 30 günü) ve profil rolünü hemen şimdi eşitler."""
        if not bulut.yapilandirildi_mi():
            raise HTTPException(400, "Önce Supabase bağlantısını yapılandır.")
        if not bulut.giris_yapildi_mi():
            raise HTTPException(401, "Önce bulut hesabına giriş yap.")
        sonuc = _hemen_esitle(tam_gecmis=True)
        return {**sonuc, "durum": _bulut_durum_ozeti()}

    @app.post("/api/bulut/proje-adlarini-temizle")
    def bulut_proje_adlarini_temizle():
        """Kullanıcının buluttaki kendi tüm günlük özet satırlarında ders/proje adlarını ({}) temizler."""
        if not bulut.yapilandirildi_mi():
            raise HTTPException(400, "Önce Supabase bağlantısını yapılandır.")
        if not bulut.giris_yapildi_mi():
            raise HTTPException(401, "Önce bulut hesabına giriş yap.")
        try:
            return bulut.bulut_proje_adlarini_temizle()
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.get("/api/geri-bildirim")
    def geri_bildirim_listesi():
        """`tester` için kendi kayıtlarını, `admin` için tüm gelen kutusunu döndürür."""
        try:
            return bulut.geri_bildirim_listele()
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/geri-bildirim")
    def geri_bildirim_olustur(istek: GeriBildirimEkleIstegi):
        """Yeni geri bildirim kaydı ekler (`tester` ve `admin`)."""
        try:
            return bulut.geri_bildirim_gonder(
                kategori=istek.kategori,
                aciklama=istek.aciklama,
                baslik=istek.baslik,
                baglam={
                    "aktif_sekme": istek.aktif_sekme,
                    "tema": istek.tema,
                    "platform": sys.platform,
                },
                surum=__version__,
            )
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/geri-bildirim/{bildirim_id}/yonet")
    def geri_bildirim_yonet_ucu(bildirim_id: str, istek: GeriBildirimYonetIstegi):
        """Geri bildirimin durumunu ve admin notunu günceller (yalnızca `admin`)."""
        try:
            return bulut.geri_bildirim_yonet(
                bildirim_id=bildirim_id,
                yeni_durum=istek.durum,
                admin_notu=istek.admin_notu,
            )
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    # ------------------------------------------------------------------
    #  Sosyal: Arkadaşlar, Profil Isı Haritası ve Süreli Odak Yarışları
    # ------------------------------------------------------------------
    def _yaris_aralik_hesapla(bas_epoch: float, bit_epoch: float) -> tuple[int, int]:
        return takipci.aralik_ders_ozeti(bas_epoch, bit_epoch, simdi=depo.simdi())

    @app.get("/api/sosyal/arkadaslar")
    def sosyal_arkadas_listesi():
        """Arkadaş kodu, kabul edilmiş arkadaş listesi (canlı durum + bugün süresi) ve bekleyen istekler."""
        try:
            return bulut.arkadas_listesi_getir()
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/sosyal/arkadaslar/istek")
    def sosyal_arkadas_ekle(istek: ArkadasEkleIstegi):
        """Benzersiz arkadaş koduyla (örn. MERT-4821) arkadaşlık isteği gönderir."""
        try:
            return bulut.arkadas_istegi_gonder(istek.arkadas_kodu)
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/sosyal/arkadaslar/istek/{istek_id}/yanitla")
    def sosyal_arkadas_yanitla(istek_id: str, istek: ArkadasYanitIstegi):
        """Gelen arkadaşlık isteğini kabul eder veya reddeder."""
        try:
            return bulut.arkadas_istegi_yanitla(istek_id, istek.kabul)
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.delete("/api/sosyal/arkadaslar/{arkadas_id}")
    def sosyal_arkadas_cikar(arkadas_id: str):
        """Arkadaşı listeden çıkarır veya gönderilmiş bekleyen isteği geri çeker."""
        try:
            return bulut.arkadas_sil(arkadas_id)
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.get("/api/sosyal/arkadaslar/{arkadas_id}/profil")
    def sosyal_arkadas_profili(arkadas_id: str):
        """Arkadaşın yıllık ısı haritası, mevcut/en uzun serisi ve haftalık Sen vs Arkadaşın kıyası."""
        try:
            canli_bugun = canli_takvim_gunu_sn(depo, takipci, depo.simdi())  # Bulutla aynı takvim günü
            return bulut.arkadas_profil_detayi(
                arkadas_id=arkadas_id,
                yerel_depo=depo,
                hedef_sn=ortam.hedef_sn,
                canli_bugun_sn=canli_bugun,
            )
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.get("/api/sosyal/yarislar")
    def sosyal_yaris_listesi():
        """Aktif odak yarışlarını (canlı skor + geri sayım) ve tamamlanan yarış sonuç kartlarını döndürür."""
        try:
            veri = bulut.yarislari_listele_ve_guncelle(aralik_hesaplayici=_yaris_aralik_hesapla)
            senkron.aktif_yaris_bildir(bool(veri.get("aktif_yarislar")))
            return veri
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/sosyal/yarislar")
    def sosyal_yaris_kur(istek: YarisKurIstegi):
        """Yeni bir süreli odak yarışı (1 saat / 2 saat / Bugün / Bu Hafta) kurar."""
        try:
            simdi_epoch = depo.simdi()
            bas_dt, bit_dt = yaris_araligi_hesapla(istek.sure_secimi, simdi_epoch)
            etkin_bit = min(bit_dt.timestamp(), simdi_epoch)
            odak_sn, oturum_sayisi = (
                takipci.aralik_ders_ozeti(bas_dt.timestamp(), etkin_bit, simdi=simdi_epoch)
                if etkin_bit > bas_dt.timestamp()
                else (0, 0)
            )
            kurulan = bulut.yaris_kur(
                baslik=istek.baslik,
                sure_secimi=istek.sure_secimi,
                baslangic_odak_sn=odak_sn,
                baslangic_oturum=oturum_sayisi,
                simdi=simdi_epoch,
            )
            senkron.aktif_yaris_bildir(True)
            liste = bulut.yarislari_listele_ve_guncelle(aralik_hesaplayici=_yaris_aralik_hesapla, simdi=simdi_epoch)
            return {**kurulan, **liste}
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    @app.post("/api/sosyal/yarislar/katil")
    def sosyal_yarisa_katil(istek: YarisaKatilIstegi):
        """Davet koduyla aktif bir odak yarışına katılır ve skoru hemen eşitler."""
        try:
            katilim = bulut.yarisa_katil(istek.davet_kodu)
            senkron.aktif_yaris_bildir(True)
            liste = bulut.yarislari_listele_ve_guncelle(aralik_hesaplayici=_yaris_aralik_hesapla)
            return {**katilim, **liste}
        except (ValueError, BulutHatasi) as hata:
            _bulut_hatasini_yukselt(hata)

    # ------------------------------------------------------------------
    #  Arayüz (HTML/CSS/JS dosyaları)
    # ------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def ana_sayfa():
        return FileResponse(STATIK_KLASOR / "index.html")

    @app.get("/dashboard", include_in_schema=False)
    def dashboard():
        """Masaüstü dashboard'u: duvar kâğıdı aracında (örn. Lively Wallpaper) bu adres açılır.
        ?saydam=1 eklenirse zemin saydam olur."""
        return FileResponse(STATIK_KLASOR / "dashboard.html")

    app.mount("/static", StaticFiles(directory=STATIK_KLASOR), name="static")
    return app
