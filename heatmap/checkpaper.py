"""CheckPaper (M2 Faz E): isteğe bağlı bulut OTURUM eşitlemesi.

Heatmap'in yerel oturumlarını, kullanıcının CheckPaper PostgREST şemasına (`checkpaper`) yollar.
Varsayılan KAPALI (`[bulut] checkpaper_senkron = false`); açıkça açılmadıkça hiçbir istek atılmaz.

Gizlilik: buluta YALNIZCA şu alanlar gider: cihaz_id, kaynak_oturum_id (SHA-256), kategori
("ders" | "satranc" | "sosyal" | "diger"), uygulama (izinli 9 site adından biri ya da boş),
baslangic, bitis. Ham pencere/sekme başlığı, exe adı, proje adı ve URL ASLA gönderilmez.

Tasarım:
  - Genel (public) Heatmap eşitlemesinden tamamen ayrıdır: ayrı istek yolu, ayrı hata yönetimi,
    `Accept-Profile` / `Content-Profile` başlıkları YALNIZCA buradaki isteklere eklenir.
  - Zaman hep parametredir (`esitle(simdi=...)`); modül içinde `time.time()` yoktur.
  - Durum (`data/checkpaper_senkron.json`) kullanıcı bazlı ve atomik yazılır; SQLite şeması değişmez.
  - Açık (süren) bloğun gönderimi kapanana kadar bekler. TEK istisna gece taşması penceresidir
    (gün sınırından 15 dk önce .. 07:15, `[hedef] gece_tasmasi_baslangic` açıksa): süren ders bloğu
    her turda GEÇİCİ bitişle gönderilir ki CheckPaper 04:00'te bloğu görüp erken gün kapatmasın.
    Geçici satır ilerleme işaretini oynatmaz; blok kapanınca aynı kimlikle kesin bitiş üzerine yazılır.
  - Sonradan yapılan düzeltmeler: kategori satır kimliğinin parçası olduğundan düzeltilen blok yeni kimlik
    alır. Gönderilmiş blokların özeti yerelde tutulur; özet değişince son 14 gün buluttakiyle karşılaştırılır,
    eksik/farklı satırlar yazılır, SONRA karşılığı kalmayan eski satırlar silinir (bkz. `_duzeltmeleri_yansit`).
  - Sunucuya yazım idempotenttir (`kaynak_oturum_id` deterministik, `merge-duplicates`): yarıda kesilen
    bir gönderim ya da yeniden gönderilen blok kopya üretmez.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import platform
import re
import threading
import urllib.parse

from heatmap.bulut import _UUID_RE, BulutHatasi
from heatmap.dedektorler.baslik import basligi_temizle
from heatmap.dedektorler.tarayici import CHESS_COACH_ALANI, alan_adini_temizle
from heatmap.sinyal import GIZLI

_gunluk = logging.getLogger("heatmap.checkpaper")

# --- Sözleşme sabitleri -------------------------------------------------------------------
SEMA = "checkpaper"
ISTEK_BASLIKLARI = {"Accept-Profile": SEMA, "Content-Profile": SEMA}   # YALNIZCA CheckPaper istekleri
CIHAZ_TURU = "heatmap"
KATEGORILER = ("ders", "satranc", "sosyal", "diger")
SATRANC_SITELERI = ("chess.com", "lichess.org")                      # + chess-coach (yol ile)
SOSYAL_SITELERI = ("instagram.com", "x.com", "tiktok.com", "youtube.com", "reddit.com", "twitch.tv")
IZINLI_UYGULAMALAR = frozenset(("chess-coach", *SATRANC_SITELERI, *SOSYAL_SITELERI))
BIRLESTIRME_BOSLUGU_SN = 2.0          # Bu kadar boşluğa kadar aynı (kategori, uygulama) blokları birleşir
EN_UZUN_BLOK_SN = 86_400              # Sunucu kuralı: 0 < süre <= 24 saat
GELECEK_PAYI_SN = 15 * 60             # bitis <= simdi + 15 dk
GECICI_PAY_SN = 120                   # Süren bloğun geçici bitişi bu kadar geriden gönderilir (boşta eşiği kadar)
ILK_GERIYE_GUN = 14                   # İlk açılışta geriye dönük aktarılacak gün sayısı
EN_COK_TOPLU = 200                    # Tek istekte en çok satır
EN_COK_SILME = 50                     # Tek istekte silinecek en çok satır (kimlikler URL'de gider)
OKUMA_SAYFASI = 1000                  # Buluttaki satırları okurken sayfa boyutu
IPTAL_HATA_KODU = "23514"
IPTAL_MESAJI = "Iptal edilmis cihaza oturum yazilamaz"
IPTAL_UYARISI = (
    "Bu bilgisayarın CheckPaper cihazı iptal edilmiş; oturum gönderimi durduruldu. "
    "Yeniden bağlamak için CheckPaper cihazını yeniden bağla (yeni cihaz oluşturulur)."
)
CIHAZ_ADI_EN_UZUN = 60
_KIMLIK_RE = re.compile(r"[0-9a-f]{64}")
# tablet / telefon: Heatmap Mobil'den gelen oturumlar PC kullanımı DEĞİLDİR (bkz. depo.MOBIL_KAYNAKLARI).
# gizli: kullanıcının gizli listesindeki pencereler; süreleri de buluta gitmez.
_AKTIF_OLMAYAN_KAYNAKLAR = ("bosta", "manuel", "tablet", "telefon", GIZLI)
_KILIT_EKRANI = frozenset(("lockapp.exe", "logonui.exe"))

# Eski kayıtlarda alan_adi boş olabilir; yalnızca başlığın SONUNDAKİ kesin site eki yedek sayılır.
# (Başlıkta "youtube" geçmesi yetmez: " - YouTube" ile BİTMELİ → yanlış pozitif üretmez.)
_ESKI_BASLIK_SONEKLERI = (
    (" - youtube", "youtube.com"),
    (" / x", "x.com"),
    (" • instagram photos and videos", "instagram.com"),
    (" | tiktok", "tiktok.com"),
    (" - twitch", "twitch.tv"),
    (" - chess.com", "chess.com"),
    (" • lichess.org", "lichess.org"),
    (" - lichess.org", "lichess.org"),
)


# =====================================================================
#  Sınıflandırma (saf işlevler)
# =====================================================================
def _kok_eslesir(alan: str, kok: str) -> bool:
    """Nokta sınırlı kök alan eşleşmesi: "music.youtube.com" ve "youtube.com" evet, "notyoutube.com" hayır."""
    return alan == kok or alan.endswith("." + kok)


def site_uygulamasi(alan_adi: str) -> tuple[str, str] | None:
    """Normalleştirilmiş site adı izinli bir siteyse (grup, uygulama): grup "satranc" | "sosyal"."""
    alan = alan_adini_temizle(alan_adi)
    if not alan:
        return None
    if alan == CHESS_COACH_ALANI:
        return "satranc", "chess-coach"
    for kok in SATRANC_SITELERI:
        if _kok_eslesir(alan, kok):
            return "satranc", kok
    for kok in SOSYAL_SITELERI:
        if _kok_eslesir(alan, kok):
            return "sosyal", kok
    return None


def _eski_baslik_alani(baslik: str | None) -> str:
    """alan_adi boş eski kayıtlar için SIKI yedek: başlığın sonundaki bilinen site ekinden site adı.

    Ham başlık yalnızca burada, yerelde, sınıflandırma için okunur; hiçbir yere kopyalanmaz.
    """
    temiz = basligi_temizle(baslik or "").lower().rstrip()
    for sonek, alan in _ESKI_BASLIK_SONEKLERI:
        if temiz.endswith(sonek):
            return alan
    return ""


def aktif_pc_mi(satir: dict) -> bool:
    """Bu oturum satırı gerçek bir PC kullanımı mı? (Boşta, elle girilen, kamera "çalışma değil",
    kilit ekranı ve ekran koruyucu elenir.)"""
    if float(satir.get("bitis") or 0) <= float(satir.get("baslangic") or 0):
        return False
    kaynak = satir.get("kaynak") or ""
    if kaynak in _AKTIF_OLMAYAN_KAYNAKLAR:
        return False
    etkin_hukum = satir.get("duzeltme") or satir.get("hukum")
    if kaynak == "kamera" and etkin_hukum == "ders_degil":
        return False
    uygulama = (satir.get("uygulama") or "").strip().lower()
    return not (uygulama in _KILIT_EKRANI or uygulama.endswith(".scr"))


def oturum_siniflandir(satir: dict) -> tuple[str, str | None]:
    """Aktif bir PC satırı için (kategori, uygulama).

    Öncelik: 1) tarayıcıda izinli satranç sitesi  2) hüküm "ders"  3) tarayıcıda izinli sosyal site
    4) diğer. Böylece Heatmap'in ders saydığı YouTube videosu "ders" olur, sosyal medya cezası yazmaz.
    """
    tarayici = (satir.get("kaynak") or "") == "baslik"
    site = None
    if tarayici:
        alan = alan_adini_temizle(satir.get("alan_adi") or "")
        if not alan:
            alan = _eski_baslik_alani(satir.get("baslik"))
        site = site_uygulamasi(alan)
    if site is not None and site[0] == "satranc":
        return "satranc", site[1]
    if (satir.get("duzeltme") or satir.get("hukum")) == "ders":
        return "ders", None
    if site is not None and site[0] == "sosyal":
        return "sosyal", site[1]
    return "diger", None


# =====================================================================
#  Bloklar: birleştirme, bölme, açık oturumu bekletme
# =====================================================================
@dataclass
class Blok:
    kategori: str
    uygulama: str | None
    baslangic: float
    bitis: float
    kaynak_baslangic: float = 0.0      # Bölünmeden önceki bloğun başı (ilerleme işareti bununla tutulur)
    satir_idleri: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not self.kaynak_baslangic:
            self.kaynak_baslangic = self.baslangic


def _iso(epoch: float) -> str:
    """UTC ISO-8601, tam saniye ("2026-11-18T11:30:00+00:00")."""
    return datetime.fromtimestamp(round(epoch), timezone.utc).isoformat(timespec="seconds")


def kaynak_oturum_id(baslangic_iso: str, kategori: str, uygulama: str | None) -> str:
    """Deterministik 64 karakter küçük harf SHA-256 (sunucu kuralı: ^[0-9a-f]{32,64}$)."""
    ham = f"cp-v1|{baslangic_iso}|{kategori}|{uygulama or ''}"
    return hashlib.sha256(ham.encode()).hexdigest()


def bloklari_olustur(satirlar: list[dict]) -> list[Blok]:
    """Aktif PC satırlarını sınıflandırıp zaman sırasıyla birleştirir.

    Yalnızca AYNI (kategori, uygulama) ve sonraki.baslangic <= mevcut.bitis + 2 sn ise birleşir;
    2 saniyeden büyük boşluklar kapatılmaz.
    """
    bloklar: list[Blok] = []
    for satir in sorted(satirlar, key=lambda s: (s["baslangic"], s.get("id") or 0)):
        if not aktif_pc_mi(satir):
            continue
        kategori, uygulama = oturum_siniflandir(satir)
        bas, bit = float(satir["baslangic"]), float(satir["bitis"])
        son = bloklar[-1] if bloklar else None
        if (son is not None and son.kategori == kategori and son.uygulama == uygulama
                and bas <= son.bitis + BIRLESTIRME_BOSLUGU_SN):
            son.bitis = max(son.bitis, bit)
            son.satir_idleri.add(satir.get("id"))
            continue
        bloklar.append(Blok(kategori, uygulama, bas, bit, satir_idleri={satir.get("id")}))
    return bloklar


def gonderilecek_bloklar(satirlar: list[dict], simdi: float, acik_oturum_id: int | None = None) -> list[Blok]:
    """Birleştir, süre/gelecek sınırlarını uygula, 24 saatten uzunları böl, açık bloğu beklet."""
    bloklar = bloklari_olustur(satirlar)

    # Takipçide hâlâ açık oturumu içeren (en sondaki) blok kapanana kadar bekler: karar motoru geçişi
    # geriye çekebildiği için süren oturumun bitişi kısalabilir → yetim/yanlış satır olmasın.
    if acik_oturum_id is not None:
        for sira, blok in enumerate(bloklar):
            if acik_oturum_id in blok.satir_idleri:
                bloklar = bloklar[:sira]
                break

    sonuc: list[Blok] = []
    tavan = simdi + GELECEK_PAYI_SN
    for blok in bloklar:
        bitis = min(blok.bitis, tavan)
        bas = blok.baslangic
        while bas < bitis:
            parca_bit = min(bitis, bas + EN_UZUN_BLOK_SN)
            # Saniyeye yuvarlanmış hâliyle 0 < süre <= 86400 olmalı
            if 0 < round(parca_bit) - round(bas) <= EN_UZUN_BLOK_SN:
                sonuc.append(Blok(blok.kategori, blok.uygulama, bas, parca_bit,
                                  kaynak_baslangic=blok.kaynak_baslangic, satir_idleri=blok.satir_idleri))
            bas = parca_bit
    return sonuc


def dolu_araliklar(satirlar: list[dict]) -> list[tuple[float, float]]:
    """PC'nin kullanıldığı, aralarında 2 saniyeden uzun boşluk olan zaman aralıkları (eskiden yeniye).

    Düzeltmelerden BAĞIMSIZDIR: "çalışma değildi" denen kamera kaydı da sayılır. Bu yüzden bir aralığın
    başı, hiçbir düzeltmenin (eski ya da yeni) ortasından geçmediği güvenli bir sınırdır.
    """
    araliklar: list[tuple[float, float]] = []
    for satir in sorted(satirlar, key=lambda s: s["baslangic"]):
        if not aktif_pc_mi({**satir, "duzeltme": "ders"}):
            continue
        bas, bit = float(satir["baslangic"]), float(satir["bitis"])
        if araliklar and bas <= araliklar[-1][1] + BIRLESTIRME_BOSLUGU_SN:
            araliklar[-1] = (araliklar[-1][0], max(araliklar[-1][1], bit))
        else:
            araliklar.append((bas, bit))
    return araliklar


def bloklarin_ozeti(bloklar: list[Blok], baslangic: float, bitis: float) -> str:
    """[baslangic, bitis) içinde başlayan blokların özeti; sonradan uzayan son blok özeti değiştirmez."""
    satirlar = (oturum_satiri("-", Blok(b.kategori, b.uygulama, b.baslangic, min(b.bitis, bitis)))
                for b in bloklar if baslangic <= b.baslangic < bitis)
    ham = "\n".join(f"{s['kaynak_oturum_id']}|{s['bitis']}" for s in satirlar)
    return hashlib.sha256(ham.encode()).hexdigest()


def gecici_blok(satirlar: list[dict], simdi: float, acik_oturum_id: int | None) -> Blok | None:
    """Süren DERS bloğunun şimdiye kadarki, güvenli payla kısaltılmış hâli; yoksa None.

    Pay, motorun geçişi geriye çektiği olağan durumda (boşta kalma) gönderilen bitişin sonradan
    kısalmasını önler. Daha uzun geri çekmeler (video) blok kapanınca kesin bitişle düzelir.
    """
    if acik_oturum_id is None:
        return None
    for blok in reversed(bloklari_olustur(satirlar)):
        if acik_oturum_id not in blok.satir_idleri:
            continue
        bitis = min(blok.bitis, simdi) - GECICI_PAY_SN
        if blok.kategori != "ders" or not 0 < round(bitis) - round(blok.baslangic) <= EN_UZUN_BLOK_SN:
            return None
        return Blok(blok.kategori, blok.uygulama, blok.baslangic, bitis, satir_idleri=blok.satir_idleri)
    return None


def oturum_satiri(cihaz_id: str, blok: Blok) -> dict:
    """Sunucuya gidecek tek satır (yalnızca sözleşmedeki 6 alan)."""
    kategori = blok.kategori if blok.kategori in KATEGORILER else "diger"
    uygulama = blok.uygulama if blok.uygulama in IZINLI_UYGULAMALAR else None
    bas_iso = _iso(blok.baslangic)
    return {
        "cihaz_id": cihaz_id,
        "kaynak_oturum_id": kaynak_oturum_id(bas_iso, kategori, uygulama),
        "kategori": kategori,
        "uygulama": uygulama,
        "baslangic": bas_iso,
        "bitis": _iso(blok.bitis),
    }


def iptal_hatasi_mi(hata: Exception) -> bool:
    """YALNIZCA PostgREST 400 + PostgreSQL 23514 + "Iptal edilmis cihaza oturum yazilamaz".

    401/JWT yenileme ve diğer tüm hatalar iptal sayılmaz.
    """
    return (
        isinstance(hata, BulutHatasi)
        and hata.durum_kodu == 400
        and hata.hata_kodu == IPTAL_HATA_KODU
        and IPTAL_MESAJI in (hata.ham_mesaj or "")
    )


def cihaz_adi_olustur(pc_adi: str | None = None) -> str:
    """"Heatmap (<PC>)", toplam en çok 60 karakter (en az 1)."""
    pc = re.sub(r"[\x00-\x1f\x7f]", "", (pc_adi if pc_adi is not None else platform.node()) or "").strip() or "PC"
    pc = pc[:CIHAZ_ADI_EN_UZUN - len("Heatmap ()")] or "PC"
    return f"Heatmap ({pc})"[:CIHAZ_ADI_EN_UZUN]


# =====================================================================
#  Durum dosyası (kullanıcı bazlı, atomik)
# =====================================================================
class DurumDeposu:
    """`data/checkpaper_senkron.json`: {"surum": 1, "kullanicilar": {uid: {...}}}."""

    def __init__(self, dosya: Path):
        self.dosya = Path(dosya)
        self._kilit = threading.Lock()

    def _oku(self) -> dict:
        try:
            veri = json.loads(self.dosya.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"surum": 1, "kullanicilar": {}}
        if not isinstance(veri, dict) or not isinstance(veri.get("kullanicilar"), dict):
            return {"surum": 1, "kullanicilar": {}}
        return veri

    def getir(self, uid: str) -> dict:
        with self._kilit:
            kayit = self._oku()["kullanicilar"].get(uid)
            return dict(kayit) if isinstance(kayit, dict) else {}

    def yaz(self, uid: str, kayit: dict) -> None:
        """Kullanıcının kaydını değiştirir; başkalarına dokunmaz. Geçici dosya + replace = atomik."""
        with self._kilit:
            veri = self._oku()
            veri["kullanicilar"][uid] = kayit
            gecici = self.dosya.with_suffix(".json.yaziliyor")
            try:
                self.dosya.parent.mkdir(parents=True, exist_ok=True)
                gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
                gecici.replace(self.dosya)
            except OSError:
                try:
                    gecici.unlink(missing_ok=True)
                except OSError:
                    pass
                _gunluk.warning("CheckPaper durum dosyası yazılamadı: %s", self.dosya)


# =====================================================================
#  Eşitleyici
# =====================================================================
class CheckPaperSenkron:
    """Yerel oturumları CheckPaper'a gönderir. `esitle(simdi, acik_oturum_id)` her turda çağrılır."""

    def __init__(self, istemci, depo, durum_dosyasi: Path, pc_adi: str | None = None):
        self.istemci = istemci
        self.depo = depo
        self.durum_deposu = DurumDeposu(durum_dosyasi)
        self.cihaz_adi = cihaz_adi_olustur(pc_adi)
        self._kilit = threading.Lock()

    # --- arayüz için ---
    def durum(self) -> dict:
        uid = self.istemci.kullanici_id()
        kayit = self.durum_deposu.getir(uid) if uid else {}
        return {
            "iptal_edildi": bool(kayit.get("iptal_edildi")),
            "uyari": IPTAL_UYARISI if kayit.get("iptal_edildi") else "",
            "cihaz_bagli": bool(kayit.get("cihaz_id")),
            "son_senkron": kayit.get("son_senkron"),
            "son_hata": kayit.get("son_hata") or "",
        }

    def yeniden_bagla(self) -> dict:
        """Kullanıcının AÇIK onayıyla iptal kilidini ve eski cihazı sıfırlar (yeni cihaz oluşturulur)."""
        with self._kilit:
            uid = self.istemci.kullanici_id()
            if not uid:
                return self.durum()
            self.durum_deposu.yaz(uid, {})   # cihaz, kilit, ilerleme işareti: hepsi sıfırlanır → son 14 gün yeniden
            return self.durum()

    # --- sunucu istekleri ---
    def _cihaz_bul_veya_olustur(self) -> str:
        sorgu = (
            "/rest/v1/devices?select=id,ad,tur,iptal_edildi,olusturuldu,son_gorulme"   # select=* YASAK (anahtar_hash)
            f"&tur=eq.{CIHAZ_TURU}&iptal_edildi=is.null&ad=eq.{urllib.parse.quote(self.cihaz_adi, safe='')}"
        )
        yanit = self.istemci.yetkili_istek("GET", sorgu, ek_basliklar=ISTEK_BASLIKLARI)
        adaylar = [
            s for s in (yanit if isinstance(yanit, list) else [])
            if isinstance(s, dict) and s.get("iptal_edildi") is None
            and _UUID_RE.fullmatch(str(s.get("id") or ""))
            and s.get("tur", CIHAZ_TURU) == CIHAZ_TURU and s.get("ad", self.cihaz_adi) == self.cihaz_adi
        ]
        if adaylar:
            return str(max(adaylar, key=lambda s: str(s.get("olusturuldu") or ""))["id"])

        yanit = self.istemci.yetkili_istek(
            "POST", "/rest/v1/rpc/cihaz_olustur",
            govde={"p_ad": self.cihaz_adi, "p_tur": CIHAZ_TURU}, ek_basliklar=ISTEK_BASLIKLARI,
        )
        satir = yanit[0] if isinstance(yanit, list) and yanit else yanit
        cihaz_id = str((satir or {}).get("cihaz_id") or "") if isinstance(satir, dict) else ""
        if not _UUID_RE.fullmatch(cihaz_id):
            raise BulutHatasi("CheckPaper cihaz oluşturma yanıtı okunamadı.")
        return cihaz_id

    def _toplu_gonder(self, satirlar: list[dict]) -> None:
        self.istemci.yetkili_istek(
            "POST", "/rest/v1/sessions?on_conflict=cihaz_id,kaynak_oturum_id", govde=satirlar,
            ek_basliklar={**ISTEK_BASLIKLARI, "Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def _satirlari_sil(self, cihaz_id: str, kimlikler: list[str]) -> None:
        for sira in range(0, len(kimlikler), EN_COK_SILME):
            self.istemci.yetkili_istek(
                "DELETE",
                f"/rest/v1/sessions?cihaz_id=eq.{cihaz_id}"
                f"&kaynak_oturum_id=in.({','.join(kimlikler[sira:sira + EN_COK_SILME])})",
                ek_basliklar={**ISTEK_BASLIKLARI, "Prefer": "return=minimal"},
            )

    def _buluttaki_satirlar(self, cihaz_id: str, baslangic: float, ust_sinir: float | None) -> dict[str, tuple[float, float]]:
        """YALNIZCA bu cihazın [baslangic, ust_sinir) içinde başlayan satırları: {kimlik: (baslangic, bitis)}."""
        def zaman(epoch: float) -> str:
            return urllib.parse.quote(_iso(epoch), safe="")

        sorgu = (
            f"/rest/v1/sessions?select=kaynak_oturum_id,baslangic,bitis&cihaz_id=eq.{cihaz_id}"
            f"&baslangic=gte.{zaman(baslangic)}"
        )
        if ust_sinir is not None:
            sorgu += f"&baslangic=lt.{zaman(ust_sinir)}"
        sorgu += f"&order=kaynak_oturum_id&limit={OKUMA_SAYFASI}"

        sonuc: dict[str, tuple[float, float]] = {}
        son = ""
        while True:   # Sunucu sayfayı kısa kesebilir: boş sayfa gelene kadar son kimlikten devam edilir.
            yanit = self.istemci.yetkili_istek(
                "GET", sorgu + (f"&kaynak_oturum_id=gt.{son}" if son else ""), ek_basliklar=ISTEK_BASLIKLARI)
            if yanit == []:
                return sonuc
            try:
                for s in yanit:
                    kimlik = s["kaynak_oturum_id"]
                    if not _KIMLIK_RE.fullmatch(kimlik) or kimlik <= son:
                        raise ValueError("beklenmeyen kimlik")
                    sonuc[kimlik] = tuple(datetime.fromisoformat(s[a]).timestamp() for a in ("baslangic", "bitis"))
                    son = kimlik
            except (KeyError, TypeError, ValueError) as hata:
                raise BulutHatasi("CheckPaper oturumları okunamadı.") from hata

    def _duzeltmeleri_yansit(self, kayit: dict, uid: str, cihaz_id: str, satirlar: list[dict],
                             simdi: float, acik_oturum_id: int | None) -> int:
        """Gönderilmiş bloklar yerelde değiştiyse buluttaki karşılıklarını düzeltir; değişen satır sayısı döner.

        `kayit["fark"]`: en son eşitlenen aralık ve özeti. Özet aynıysa hiçbir ağ isteği atılmaz.
        """
        onceki = kayit.get("fark") or {}
        # Süren blok kapanana kadar bekler. Daha önce gönderilmiş bir parça ona katıldıysa (ör. "çalışmaydı"
        # düzeltmesi) son hâli henüz belli değildir: özet yenilenmez, blok kapanınca karşılaştırılır.
        ust_sinir = None if acik_oturum_id is None else next(
            (b.baslangic for b in bloklari_olustur(satirlar) if acik_oturum_id in b.satir_idleri), None)
        if ust_sinir is not None and (kayit.get("son_gonderilen_bitis") or 0) > ust_sinir + BIRLESTIRME_BOSLUGU_SN:
            return 0

        araliklar = dolu_araliklar(satirlar)
        sinir = simdi - ILK_GERIYE_GUN * 86_400 + BIRLESTIRME_BOSLUGU_SN
        baslangic = next((bas for bas, _ in araliklar if bas >= sinir), None)
        tum_bloklar = gonderilecek_bloklar(satirlar, simdi, acik_oturum_id)
        bloklar = [b for b in tum_bloklar if baslangic is not None and b.baslangic >= baslangic]
        if baslangic is None or (not bloklar and not onceki):
            return 0   # Yerelde karşılaştırılacak kayıt yok: buluta dokunma

        degisen = 0
        if not onceki or bloklarin_ozeti(tum_bloklar, onceki["baslangic"], onceki["bitis"]) != onceki["ozet"]:
            istenen = {s["kaynak_oturum_id"]: s for s in (oturum_satiri(cihaz_id, b) for b in bloklar)}
            uzak = self._buluttaki_satirlar(cihaz_id, baslangic, ust_sinir)
            yazilacak = [s for kimlik, s in istenen.items()
                         if kimlik not in uzak or _iso(uzak[kimlik][1]) != s["bitis"]]
            gecici_kimlik = (kayit.get("gecici") or {}).get("kaynak_oturum_id")
            fazla = [k for k in uzak if k not in istenen and k != gecici_kimlik]
            # Düzeltme oturumu silmez; o saatte yerelde hiç kayıt yoksa satır başka bir kurulumdan ya da
            # kaybolmuş bir veritabanından gelmiştir ve silinmez.
            silinecek = [k for k in fazla if any(bas < uzak[k][1] and uzak[k][0] < bit for bas, bit in araliklar)]
            izsiz = len(fazla) - len(silinecek)
            if izsiz * 2 > len(uzak):
                _gunluk.warning("CheckPaper düzeltmeleri yansıtılmadı: buluttaki %d satırın %d tanesi bu veritabanında yok.",
                                len(uzak), izsiz)
            else:
                # Önce yaz, sonra sil: yarıda kesilirse veri kaybolmaz, sonraki turda kaldığı yerden tamamlanır.
                for sira in range(0, len(yazilacak), EN_COK_TOPLU):
                    self._toplu_gonder(yazilacak[sira:sira + EN_COK_TOPLU])
                self._satirlari_sil(cihaz_id, silinecek)
                degisen = len(yazilacak) + len(silinecek)

        bitis = (max(b.bitis for b in bloklar) if bloklar
                 else (min(araliklar[-1][1], ust_sinir) if ust_sinir is not None else araliklar[-1][1]))
        yeni = {"baslangic": baslangic, "bitis": bitis, "ozet": bloklarin_ozeti(bloklar, baslangic, bitis)}
        if degisen:
            _gunluk.info("CheckPaper düzeltmeleri yansıtıldı: %d satır değişti.", degisen)
            kayit["son_senkron"] = _iso(simdi)
        if yeni != onceki:
            kayit["fark"] = yeni
            self.durum_deposu.yaz(uid, kayit)
        return degisen

    def _gecici_plan(self, kayit: dict, satirlar: list[dict], bloklar: list[Blok], gonderilecek: list,
                     simdi: float, acik_oturum_id: int | None) -> tuple[list[dict], str | None, dict]:
        """Gece penceresinde süren blok için (gönderilecek ek satırlar, silinecek kimlik, yeni `gecici`).

        `kayit["gecici"]`: buluta geçici bitişle yazılmış satır. Blok kapanınca kesin hâli ana akıştan aynı
        kimlikle gider; ana akış atladıysa burada güncellenir, blok yerelde kalmadıysa buluttan silinir.
        """
        onceki = kayit.get("gecici") or {}
        kalan = self.depo.gece_penceresine_kalan_sn(simdi)
        if not onceki and kalan != 0:
            return [], None, {}
        aday_blok = gecici_blok(satirlar, simdi, acik_oturum_id)
        aday = oturum_satiri("-", aday_blok) if aday_blok is not None else None

        ek: list[dict] = []
        silinecek: str | None = None
        yeni = onceki
        if onceki and (aday is None or aday["kaynak_oturum_id"] != onceki["kaynak_oturum_id"]):
            kimlik = onceki["kaynak_oturum_id"]
            kesin = next((s for s in (oturum_satiri("-", b) for b in bloklar) if s["kaynak_oturum_id"] == kimlik), None)
            if kesin is None:
                # Blok yerelde kalmadı (ör. düzeltildi ya da motor tümüyle geri çekti): buluttaki geçici satır silinir.
                silinecek = kimlik
            elif all(satir["kaynak_oturum_id"] != kimlik for _, satir in gonderilecek):
                ek.append(kesin)
            yeni = {}
        if kalan == 0 and aday is not None and aday["bitis"] != yeni.get("bitis"):
            son_blok = kayit.get("son_blok") or {}
            if aday["kaynak_oturum_id"] == son_blok.get("id") and aday["bitis"] <= son_blok.get("bitis", ""):
                return ek, silinecek, yeni   # Kesin gönderilmiş bloğun devamı: pay yüzünden bitişi geri çekme
            ek.append(aday)
            yeni = aday
        return ek, silinecek, yeni

    # --- ana akış ---
    def esitle(self, simdi: float, acik_oturum_id: int | None = None) -> dict:
        """Gönderilmemiş kapanmış blokları 200'lük gruplarla yollar. `simdi` dışarıdan verilir.

        Gece taşması penceresinde süren ders bloğu da geçici bitişle gönderilir (bkz. `_gecici_plan`).
        Ardından, gönderilmiş bloklara sonradan yapılan düzeltmeler yansıtılır (bkz. `_duzeltmeleri_yansit`).
        """
        with self._kilit:
            if not self.istemci.giris_yapildi_mi():
                return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmamış."}
            uid = self.istemci.kullanici_id()
            kayit = self.durum_deposu.getir(uid)
            if kayit.get("iptal_edildi"):
                return {"tamam": False, "atlandi": True, "neden": "Cihaz iptal edilmiş.", "iptal_edildi": True}

            # Tek okuma (gönderimden ÖNCE): hem yeni bloklar hem düzeltme karşılaştırması tam geçmişi
            # görür; geriye birleşen bir düzeltme sonrası yarım başlangıçlı blok ya da yanlış silme oluşmaz.
            pencere_bas = simdi - ILK_GERIYE_GUN * 86_400
            sinirlar = [pencere_bas]
            isaret = kayit.get("watermark")
            if isinstance(isaret, (int, float)):
                sinirlar.append(float(isaret))
            fark_bas = (kayit.get("fark") or {}).get("baslangic")
            if isinstance(fark_bas, (int, float)):
                sinirlar.append(float(fark_bas))
            satirlar = self.depo.checkpaper_oturumlari(min(sinirlar))

            son_bitis = kayit.get("son_gonderilen_bitis")
            son_bitis_f = float(son_bitis) if isinstance(son_bitis, (int, float)) else None
            bloklar = gonderilecek_bloklar(satirlar, simdi, acik_oturum_id)
            son_blok = kayit.get("son_blok") or {}
            gonderilecek = []
            for blok in bloklar:
                # Önceki başarılı gruplarda zaten gönderilen parçaları atla.
                if son_bitis_f is not None and blok.bitis <= son_bitis_f:
                    continue
                satir = oturum_satiri("-", blok)
                if (satir["kaynak_oturum_id"], satir["bitis"]) != (son_blok.get("id"), son_blok.get("bitis")):
                    gonderilecek.append((blok, satir))
            ek_satirlar, gecici_sil, gecici = self._gecici_plan(
                kayit, satirlar, bloklar, gonderilecek, simdi, acik_oturum_id)

            gonderilen = duzeltilen = 0
            try:
                cihaz_id = kayit.get("cihaz_id") or ""
                if not cihaz_id and (gonderilecek or ek_satirlar):
                    cihaz_id = self._cihaz_bul_veya_olustur()
                    kayit["cihaz_id"] = cihaz_id
                    self.durum_deposu.yaz(uid, kayit)

                # Aynı kimlikli iki satır tek istekte olursa PostgreSQL reddeder: sonuncuyu tut.
                tekil: dict[str, tuple[Blok, dict]] = {}
                for blok, satir in gonderilecek:
                    satir = {**satir, "cihaz_id": cihaz_id}
                    tekil[satir["kaynak_oturum_id"]] = (blok, satir)
                sirali = list(tekil.values())

                for bas in range(0, len(sirali), EN_COK_TOPLU):
                    grup = sirali[bas:bas + EN_COK_TOPLU]
                    self._toplu_gonder([satir for _, satir in grup])
                    gonderilen += len(grup)
                    son, son_satir = grup[-1]
                    # Her başarılı grup sonrası ilerleme işareti: yarıda kesilirse buradan devam edilir.
                    kayit["watermark"] = son.kaynak_baslangic
                    kayit["son_gonderilen_bitis"] = son.bitis
                    kayit["son_blok"] = {"id": son_satir["kaynak_oturum_id"], "bitis": son_satir["bitis"]}
                    kayit["son_senkron"] = _iso(simdi)
                    kayit["son_hata"] = ""
                    self.durum_deposu.yaz(uid, kayit)

                # Geçici satır EN SON gider ve ilerleme işaretine dokunmaz (kesin bitiş sonra gönderilecek).
                # Önce yazılacaklar gönderilir, sonra yerelde kalmayan geçici satır silinir; silme hata
                # verirse `kayit["gecici"]` eski hâliyle kalır ve sonraki turda yeniden denenir.
                if ek_satirlar:
                    self._toplu_gonder([{**satir, "cihaz_id": cihaz_id} for satir in ek_satirlar])
                    gonderilen += len(ek_satirlar)
                    kayit["son_senkron"] = _iso(simdi)
                    kayit["son_hata"] = ""
                if gecici_sil and cihaz_id:
                    self._satirlari_sil(cihaz_id, [gecici_sil])
                    kayit["son_senkron"] = _iso(simdi)
                    kayit["son_hata"] = ""
                if ek_satirlar or gecici_sil or gecici != (kayit.get("gecici") or {}):
                    kayit["gecici"] = gecici
                    self.durum_deposu.yaz(uid, kayit)

                if cihaz_id:
                    duzeltilen = self._duzeltmeleri_yansit(kayit, uid, cihaz_id, satirlar, simdi, acik_oturum_id)
            except BulutHatasi as hata:
                if iptal_hatasi_mi(hata):
                    kayit.update({"iptal_edildi": True, "son_hata": IPTAL_UYARISI})
                    _gunluk.warning("CheckPaper cihazı iptal edilmiş; gönderim durduruldu.")
                else:
                    kayit["son_hata"] = str(hata)[:300]
                self.durum_deposu.yaz(uid, kayit)
                return {"tamam": False, "gonderilen": gonderilen, "iptal_edildi": bool(kayit.get("iptal_edildi")),
                        "hata": kayit["son_hata"]}
            if kayit.get("son_hata"):   # Gönderilecek yeni blok yoksa da başarılı tur eski hatayı kapatır
                kayit["son_hata"] = ""
                self.durum_deposu.yaz(uid, kayit)
            return {"tamam": True, "gonderilen": gonderilen, "duzeltilen": duzeltilen}
