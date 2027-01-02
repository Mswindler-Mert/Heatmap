"""Veritabanı katmanı (SQLite). SQL cümlelerinin tamamı bu dosyadadır.

Tablolar (tanımları ve sürümleri: heatmap/sema.py):
  oturumlar          : Aynı durumun kesintisiz sürdüğü zaman dilimleri.
  ogrenilen_kurallar : Senin düzeltmelerinden öğrenilen kurallar.
  saglik_gunluk      : Günlük adım / egzersiz / uyku.
  zincir_halkalari   : Zinciri Kırma halkaları (tam / kurtarma / kalkan).
  odak_oturumlari    : Odak Oturumu başlangıç/bitiş kayıtları (süreler oturumlar'dan hesaplanır).
  odak_molalari      : Odak oturumlarının molaları.

Zamanlar "epoch saniyesi" (1970'ten beri geçen saniye, time.time() çıktısı)
olarak saklanır; iki zamanı çıkarmak süreyi verdiği için hesap kolaydır.

Her işlemde bağlantı açılıp kapatılır. Bu en hızlı yöntem değil ama en
basit ve güvenli olanı: takip döngüsü ile web sunucusu ayrı thread'lerde
çalıştığı için ortak bir bağlantıyı paylaşmak sorun çıkarabilirdi.
"""

import bisect
import copy
import math
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path

from heatmap import gun as gun_modulu
from heatmap.motor import Durum
from heatmap.proje import ETIKETSIZ_PROJE, proje_temizle
from heatmap.sema import semayi_guncelle
from heatmap.sinyal import BELIRSIZ, DERS

# Tablo tanımları ve sürümlü taşımalar: heatmap/sema.py


# Geçerli hüküm: düzeltme varsa o, yoksa programın kararı.
_ETKIN_HUKUM = "COALESCE(duzeltme, hukum)"


# Heatmap Mobil'den (tablet / telefon) gelen oturumların `kaynak` değerleri.
MOBIL_KAYNAKLARI = ("tablet", "telefon")
EN_UZUN_MOBIL_OTURUM_SN = 6 * 3600   # Tabletteki OturumToplayici da tek oturumu en çok 6 saat sayar
_MOBIL_SQL = ", ".join(f"'{k}'" for k in MOBIL_KAYNAKLARI)   # SQL içinde: 'tablet', 'telefon'


# ======================================================================
#  Çift saymama: çalışma süresi = zaman aralıklarının BİRLEŞİMİ
# ======================================================================
# Bilgisayar oturumları kendi aralarında hiç çakışmaz (takipçi tek bir zaman çizgisi tutar).
# Ama tablet oturumu bilgisayar oturumuyla, elle girilen kayıt da ikisiyle çakışabilir.
# Aynı dakika iki cihazda da "çalışma" görünse bile bir kez sayılmalı.
#
# Kural: oturumlar ÖNCELİK sırasıyla dolaşılır (1. bilgisayar, 2. manuel, 3. tablet/telefon).
# Her oturumdan daha önce sayılmış dakikalar kesilir, yalnızca YENİ kalan parça(lar) sayılır.
# Böylece toplam her zaman birleşime eşittir; çakışan dakikalar da öncelikli kaynağa yazılır.
#
#   bilgisayar 14:00-15:00 + tablet 14:40-15:20  →  tablet parçası 15:00-15:20  →  toplam 80 dk
#   tablet 13:00-16:00 + bilgisayar 14:00-15:00  →  tablet parçaları 13-14 ve 15-16 →  toplam 180 dk
def _sure_onceligi(kaynak: str | None) -> int:
    """Küçük sayı önce sayılır."""
    if kaynak in MOBIL_KAYNAKLARI:
        return 2
    if kaynak == "manuel":
        return 1
    return 0   # Bilgisayarın kendi tespitleri (pencere, başlık, kamera...)


def _aralik_cikar(bas: float, bit: float, bas_listesi: list[float],
                  bit_listesi: list[float]) -> list[tuple[float, float]]:
    """[bas, bit] aralığından, sıralı ve ayrık kapsanan aralıkları çıkarır; kalan parçaları döndürür.

    bas_listesi / bit_listesi: kapsanan aralıkların başları ve sonları (ikisi de artan sırada).
    """
    parcalar = []
    imlec = bas
    # bit'i `bas`tan büyük olan ilk kapsanan aralık (öncekiler tamamen solda kalır).
    sira = bisect.bisect_right(bit_listesi, bas)
    while sira < len(bas_listesi) and bas_listesi[sira] < bit:
        if bas_listesi[sira] > imlec:
            parcalar.append((imlec, bas_listesi[sira]))
        imlec = max(imlec, bit_listesi[sira])
        sira += 1
    if bit > imlec:
        parcalar.append((imlec, bit))
    return parcalar


def _araliklari_birlestir(araliklar: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Çakışan ya da uç uca değen aralıkları birleştirir; sıralı ve ayrık liste döndürür."""
    birlesik: list[tuple[float, float]] = []
    for bas, bit in sorted(araliklar):
        if birlesik and bas <= birlesik[-1][1]:
            birlesik[-1] = (birlesik[-1][0], max(birlesik[-1][1], bit))
        else:
            birlesik.append((bas, bit))
    return birlesik


def ders_parcalari(satirlar: list[dict], aralik_bas: float, aralik_bit: float) -> list[tuple[dict, float, float]]:
    """Çalışma oturumlarını [aralik_bas, aralik_bit]'e kırpıp çakışmasız parçalara böler (saf fonksiyon).

    Dönen her öğe (satır, parça_baş, parça_bit). Bir satır birden çok parçaya bölünebilir ya da
    tamamen başka oturumların içinde kaldıysa hiç görünmeyebilir. Parçaların toplam uzunluğu,
    satırların zaman aralıklarının birleşimine eşittir. Sıra: önce öncelik, sonra başlangıç.
    Satırlarda en az "baslangic", "bitis" ve "kaynak" alanları olmalı.
    """
    seviyeler: dict[int, list[dict]] = {}
    for satir in satirlar:
        seviyeler.setdefault(_sure_onceligi(satir.get("kaynak")), []).append(satir)

    sonuc: list[tuple[dict, float, float]] = []
    kapsanan: list[tuple[float, float]] = []          # Daha öncelikli seviyelerin birleşimi
    for seviye in sorted(seviyeler):
        bas_listesi = [a[0] for a in kapsanan]
        bit_listesi = [a[1] for a in kapsanan]
        yeni: list[tuple[float, float]] = []
        imlec = aralik_bas                            # Bu seviyede şu ana kadar sayılan en geç an
        for satir in sorted(seviyeler[seviye], key=lambda s: (s["baslangic"], s.get("id") or 0)):
            # Aynı seviyede başlangıca göre sıralı gittiğimiz için, öncekilerle çakışan baş kısım
            # `imlec`e kadar kırpılır (örn. iki tablet aynı anda açıksa).
            bas = max(satir["baslangic"], aralik_bas, imlec)
            bit = min(satir["bitis"], aralik_bit)
            if bit <= bas:
                continue
            imlec = bit
            for parca_bas, parca_bit in _aralik_cikar(bas, bit, bas_listesi, bit_listesi):
                sonuc.append((satir, parca_bas, parca_bit))
                yeni.append((parca_bas, parca_bit))
        if yeni:
            kapsanan = _araliklari_birlestir(kapsanan + yeni)
    return sonuc


def _bos_aralik_bul(mesgul: list[tuple[float, float]], sinir_bas: float, sinir_bit: float,
                    sure_sn: float, sondan: bool = False) -> tuple[float, float] | None:
    """[sinir_bas, sinir_bit] içinde mevcut oturumlarla çakışmayan `sure_sn` uzunluğunda aralık bulur."""
    if sinir_bit - sinir_bas < sure_sn:
        return None
    birlesik: list[tuple[float, float]] = []
    for bas, bit in sorted(mesgul):
        bas = max(bas, sinir_bas)
        bit = min(bit, sinir_bit)
        if bit <= bas:
            continue
        if not birlesik or bas > birlesik[-1][1]:
            birlesik.append((bas, bit))
        else:
            birlesik[-1] = (birlesik[-1][0], max(birlesik[-1][1], bit))

    bosluklar: list[tuple[float, float]] = []
    imlec = sinir_bas
    for bas, bit in birlesik:
        if bas - imlec >= sure_sn:
            bosluklar.append((imlec, bas))
        imlec = max(imlec, bit)
    if sinir_bit - imlec >= sure_sn:
        bosluklar.append((imlec, sinir_bit))

    if not bosluklar:
        return None
    if sondan:
        secilen = bosluklar[-1]
        return secilen[1] - sure_sn, secilen[1]
    secilen = bosluklar[0]
    return secilen[0], secilen[0] + sure_sn


class Depo:
    def __init__(self, yol: Path | str, yedek_klasoru: Path | None = None,
                 gun_baslangici: "str | dt_time" = gun_modulu.GUN_BASLANGICI_VARSAYILAN,
                 saat=time.time, tasma_baslangic: "str | date | None" = None):
        """yol: veritabanı dosyası. yedek_klasoru: şema taşıması gerekirse önce yedeğin
        alınacağı klasör (program data/yedek verir; testler genelde vermez).

        gun_baslangici: "bir gün"ün başladığı saat (örn. "04:00"; bkz. heatmap/gun.py).
        tasma_baslangic: gece taşması kuralının ilk günü (None/boş = kapalı; bkz. heatmap/gun.py).
        saat: şu anki zamanı (epoch saniyesi) veren işlev; yalnızca `bugun()` kullanır.
              Testler sabit bir saat vererek günün hangi saatinde çalışırsa çalışsın aynı sonucu alır."""
        self.yol = str(yol)
        self._gun_baslangici = gun_modulu.gun_baslangici_coz(gun_baslangici)
        self._tasma_baslangic = gun_modulu.tasma_tarihi_coz(tasma_baslangic)
        self._saat = saat
        self._kural_kilidi = threading.Lock()
        self._kural_onbellegi: list[dict] | None = None
        # Dosya yoksa oluşturur, eskiyse sürüm sürüm günceller (bkz. heatmap/sema.py).
        self.uygulanan_gocler = semayi_guncelle(self.yol, yedek_klasoru)

    # ------------------------------------------------------------------
    #  Gün sınırı (tek tanım: heatmap/gun.py; burası yalnızca ayarı tutar)
    # ------------------------------------------------------------------
    @property
    def gun_baslangici(self) -> dt_time:
        return self._gun_baslangici

    @property
    def gun_baslangici_dk(self) -> int:
        """Gün sınırı, gece yarısından itibaren dakika (04:00 -> 240)."""
        return gun_modulu.gun_baslangici_dk(self._gun_baslangici)

    def gun_baslangicini_ayarla(self, deger: "str | dt_time") -> None:
        """Ayarlar arayüzden değişince çağrılır (yeniden başlatma gerekmez). Geçersizse ValueError."""
        self._gun_baslangici = gun_modulu.gun_baslangici_coz(deger)

    def gece_tasmasini_ayarla(self, deger: "str | date | None") -> None:
        """Gece taşmasının ilk günü (None/boş = kapalı). Geçersizse ValueError; eski değer kalır."""
        self._tasma_baslangic = gun_modulu.tasma_tarihi_coz(deger)

    def gun_baslangiciyla(self, deger: "str | dt_time") -> "Depo":
        """Aynı veritabanını başka bir gün sınırıyla gören bir görünüm döndürür (şemayı yeniden denetlemez).

        Bulut özetleri herkes için takvim gece yarısına göre hesaplandığından (bkz. gun.takvim_gunu)
        yerel ekranlar 04:00 kullansa bile buluta giden sayılar bununla üretilir. Gece taşması bu
        görünümde her zaman KAPALIDIR: arkadaş kıyasları ve yarışlar saf takvim gününü kullanır.
        """
        gorunum = copy.copy(self)
        gorunum._gun_baslangici = gun_modulu.gun_baslangici_coz(deger)
        gorunum._tasma_baslangic = None
        return gorunum

    def saat_araligi(self, gun: date) -> tuple[float, float]:
        """Günün yalnızca SAATE göre [başlangıç, bitiş) anı (gece taşması yok sayılır).

        Zaman şeridinin 0. dakikası ve elle kayıt eklerken seçilen günün sınırları için.
        """
        return gun_modulu.gun_araligi(gun, self._gun_baslangici)

    def gun_araligi(self, gun: date) -> tuple[float, float]:
        """Bir günün [başlangıç, bitiş) ÇALIŞMA aralığı, epoch saniyesi (gece taşması dahil)."""
        ertesi = gun + timedelta(days=1)
        kaymalar = self._tasma_kaymalari(gun, ertesi)
        return (gun_modulu.calisma_siniri(gun, self._gun_baslangici, kaymalar),
                gun_modulu.calisma_siniri(ertesi, self._gun_baslangici, kaymalar))

    def _tasma_kanitlari(self, bitis_sonrasi: float, baslangic_oncesi: float) -> list[tuple[float, float]]:
        """Gece bloğunu uzatabilen çalışma oturumlarının (başlangıç, bitiş) listesi.

        Satranç siteleri CheckPaper'da "satranc" sayıldığından burada da bloğu uzatmaz. Elle eklenen
        kayıtlar da uzatmaz: kullanıcı günü zaten kendisi seçer.
        """
        from heatmap.checkpaper import oturum_siniflandir   # Dairesel içe aktarmayı önlemek için burada

        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT baslangic, bitis, hukum, duzeltme, kaynak, baslik, alan_adi FROM oturumlar"
                f" WHERE {_ETKIN_HUKUM} = ? AND COALESCE(kaynak, '') != 'manuel'"
                " AND bitis > ? AND baslangic < ?",
                (DERS, bitis_sonrasi, baslangic_oncesi),
            ).fetchall()
        return [(s["baslangic"], s["bitis"]) for s in satirlar
                if s["kaynak"] != "baslik" or oturum_siniflandir(dict(s))[0] == "ders"]

    def _tasma_kaymalari(self, ilk_gun: date, son_gun: date) -> dict[date, float]:
        """[ilk_gun, son_gun] içinde sınırı gece taşmasıyla kayan günler (kapalıyken sorgu yapılmaz)."""
        if self._tasma_baslangic is None:
            return {}
        ilk_gun = max(ilk_gun, self._tasma_baslangic + timedelta(days=1))
        if ilk_gun > son_gun or not gun_modulu.tasma_etkin_mi(
                son_gun - timedelta(days=1), self._gun_baslangici, self._tasma_baslangic):
            return {}
        bitis_sonrasi, _ = gun_modulu.tasma_arama_penceresi(ilk_gun, self._gun_baslangici)
        _, baslangic_oncesi = gun_modulu.tasma_arama_penceresi(son_gun, self._gun_baslangici)
        return gun_modulu.tasma_kaymalari(
            self._tasma_kanitlari(bitis_sonrasi, baslangic_oncesi),
            ilk_gun, son_gun, self._gun_baslangici, self._tasma_baslangic)

    def gece_penceresine_kalan_sn(self, simdi: float) -> float | None:
        """Bkz. gun.gece_penceresine_kalan_sn (0 = penceredeyiz, None = gece taşması kapalı)."""
        return gun_modulu.gece_penceresine_kalan_sn(simdi, self._gun_baslangici, self._tasma_baslangic)

    def simdi(self) -> float:
        """Şu anki zaman (epoch). Testler `saat=` ile sabit bir saat vererek gerçek saatten bağımsız çalışır."""
        return self._saat()

    def bugun(self) -> date:
        """Şu anın ait olduğu gün (gece 02:30'da gun_baslangici 04:00 ise dünün tarihi).

        Gece taşması açıksa ve çalışma bloğu 04:00'ü aşarak sürüyorsa blok bitene kadar (en geç 07:00) dün.
        """
        simdi = self._saat()
        gun = gun_modulu.bugunun_gunu(simdi, self._gun_baslangici)
        if not gun_modulu.tasma_etkin_mi(gun - timedelta(days=1), self._gun_baslangici, self._tasma_baslangic):
            return gun
        bitis_sonrasi, baslangic_oncesi = gun_modulu.tasma_arama_penceresi(gun, self._gun_baslangici)
        if simdi >= baslangic_oncesi:   # 07:00 geçti: blok ne olursa olsun yeni gün
            return gun
        return gun_modulu.aktif_gun(simdi, self._gun_baslangici,
                                    self._tasma_kanitlari(bitis_sonrasi, simdi), self._tasma_baslangic)

    def anin_gunu(self, zaman: float) -> date:
        """Verilen anın ait olduğu ÇALIŞMA günü (gece taşması dahil; `gun_araligi` ile aynı sınırlar)."""
        gun = gun_modulu.bugunun_gunu(zaman, self._gun_baslangici)
        return gun - timedelta(days=1) if zaman < self.gun_araligi(gun)[0] else gun

    @contextmanager
    def _baglan(self):
        """Bağlantı aç, işi bitince kaydet (commit) ve kapat."""
        vt = sqlite3.connect(self.yol, timeout=5)
        vt.row_factory = sqlite3.Row  # Satırlara sütun adıyla erişebilmek için
        try:
            yield vt
            vt.commit()
        finally:
            vt.close()

    # ------------------------------------------------------------------
    #  Oturumlar
    # ------------------------------------------------------------------
    def oturum_baslat(self, durum: Durum, zaman: float) -> int:
        """Yeni oturum satırı ekler ve numarasını (id) döndürür."""
        with self._baglan() as vt:
            imlec = vt.execute(
                "INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, aciklama, uygulama, baslik, alan_adi, proje)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (zaman, zaman, durum.hukum, durum.kaynak, durum.aciklama, durum.uygulama, durum.baslik,
                 durum.alan_adi or None, durum.proje or None),
            )
            return imlec.lastrowid

    def oturum_proje_guncelle(self, oturum_id: int, proje: str | None) -> bool:
        """Geçmiş (veya süren) bir oturumun ders/proje etiketini günceller (None = etiketi kaldır)."""
        temiz = proje_temizle(proje)
        with self._baglan() as vt:
            imlec = vt.execute("UPDATE oturumlar SET proje = ? WHERE id = ?", (temiz, oturum_id))
        return imlec.rowcount > 0

    def manuel_oturum_ekle(
        self,
        gun: date,
        sure_dk: int,
        proje: str | None = None,
        not_metni: str = "",
        baslangic_saat: str | None = None,
        simdi: float | None = None,
        baslangic_zamani: float | None = None,
    ) -> dict:
        """Bilgisayar dışı (manuel) çalışma oturumunu seçilen güne güvenli biçimde ekler."""
        if not 1 <= sure_dk <= 1440:
            raise ValueError("Süre 1 ile 1440 dakika arasında olmalı.")
        sure_sn = float(sure_dk * 60)
        # Gece taşması varsa dünün sarkan bloğunun üstüne yazmamak için gerçek çalışma aralığını kullan.
        gun_bas, gun_bit = self.gun_araligi(gun)
        if sure_sn > gun_bit - gun_bas:
            raise ValueError("Seçilen süre bu günün toplam uzunluğunu aşıyor.")

        saat_metni = (baslangic_saat or "").strip()
        if baslangic_zamani is not None:
            # Kesin an (ör. "defterden mi çalıştın?"): SS:DD gün dönümünde ya da gece taşmasında
            # 24 saat kayabildiği için doğrudan bu kullanılır.
            bas = float(baslangic_zamani)
            bit = bas + sure_sn
            if bas < gun_bas or bit > gun_bit or (simdi is not None and bit > simdi + 60):
                raise ValueError("Bu aralık seçilen güne eklenemiyor.")
        elif saat_metni:
            eslesme = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", saat_metni)
            if not eslesme:
                raise ValueError("Başlangıç saati SS:DD biçiminde olmalı (örn. 14:30).")
            saat, dakika = int(eslesme.group(1)), int(eslesme.group(2))
            # Gün sınırından önceki saatler (örn. 04:00 sınırında 02:30) günün ertesi takvim gününe düşer.
            bas = gun_modulu.duvar_saati_zamani(gun, saat, dakika, self._gun_baslangici)
            bit = bas + sure_sn
            if bas < gun_bas or bit > gun_bit:
                raise ValueError("Başlangıç saati ve süre seçilen günün dışına taşıyor.")
        else:
            mevcut = [
                (max(o["baslangic"], gun_bas), min(o["bitis"], gun_bit))
                for o in self.oturumlari_getir(gun_bas, gun_bit)
            ]
            secilen = None
            if simdi is not None and gun_bas < simdi < gun_bit:
                secilen = _bos_aralik_bul(mevcut, gun_bas, simdi, sure_sn, sondan=True)
            if secilen is None:
                sabah_bas = max(gun_bas, min(gun_bit, gun_modulu.duvar_saati_zamani(gun, 9, 0, self._gun_baslangici)))
                secilen = _bos_aralik_bul(mevcut, sabah_bas, gun_bit, sure_sn, sondan=False)
            if secilen is None:
                secilen = _bos_aralik_bul(mevcut, gun_bas, gun_bit, sure_sn, sondan=False)
            if secilen is not None:
                bas, bit = secilen
            else:
                bas = gun_bas
                bit = min(gun_bit, gun_bas + sure_sn)

        temiz_proje = proje_temizle(proje)
        if temiz_proje:
            temiz_proje = self.proje_etiketi_ekle(temiz_proje, zaman=simdi)

        temiz_not = re.sub(r"\s+", " ", (not_metni or "").strip())[:240]
        aciklama = f"Manuel: {temiz_not}" if temiz_not else "Manuel çalışma kaydı"

        with self._baglan() as vt:
            imlec = vt.execute(
                "INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, aciklama, uygulama, baslik, alan_adi, proje)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (bas, bit, DERS, "manuel", aciklama, "", None, None, temiz_proje),
            )
            oid = imlec.lastrowid
        return self.oturum_getir(oid)

    def manuel_oturum_sil(self, oturum_id: int) -> bool:
        """Yalnızca `kaynak = 'manuel'` olan oturum kaydını siler."""
        with self._baglan() as vt:
            imlec = vt.execute("DELETE FROM oturumlar WHERE id = ? AND kaynak = 'manuel'", (oturum_id,))
        return imlec.rowcount > 0

    def mobil_oturum_yaz(self, kayitlar: list[dict]) -> int:
        """Heatmap Mobil'den (tablet / telefon) gelen ders oturumlarını yazar; yazılan satır sayısını döndürür.

        Her kayıt: dis_kimlik (buluttaki benzersiz kimlik), kaynak ("tablet" | "telefon"),
        uygulama (paket adı), cihaz_adi, baslangic, bitis (epoch saniyesi).
        Tekrar çalıştırılabilir: aynı `dis_kimlik` yeniden gelirse yeni satır açılmaz, yalnızca bitiş ve
        cihaz adı güncellenir. Kullanıcının düzeltmesi (duzeltme) ve proje etiketi KORUNUR.
        Biçim denetimi: sonlu zamanlar, 0 < süre <= 6 saat (Heatmap Mobil'in tek oturum üst sınırı).
        İçerik doğrulaması (yasaklı paketler, gelecekteki zamanlar vb.) çağıranın işidir.
        """
        satirlar = []
        for kayit in kayitlar:
            kimlik = str(kayit.get("dis_kimlik") or "").strip()
            kaynak = kayit.get("kaynak")
            bas, bit = float(kayit["baslangic"]), float(kayit["bitis"])
            # isfinite: "inf" bitişli tek bir satır, sonraki her günü 24 saat çalışma gösterirdi.
            gecerli_zaman = math.isfinite(bas) and math.isfinite(bit) and 0 < bit - bas <= EN_UZUN_MOBIL_OTURUM_SN
            if not kimlik or kaynak not in MOBIL_KAYNAKLARI or not gecerli_zaman:
                raise ValueError(f"Geçersiz mobil oturum: {kimlik or '(kimliksiz)'}")
            cihaz = re.sub(r"\s+", " ", str(kayit.get("cihaz_adi") or "")).strip()[:60]
            satirlar.append((bas, bit, DERS, kaynak, cihaz, str(kayit.get("uygulama") or ""), kimlik))
        if not satirlar:
            return 0
        with self._baglan() as vt:
            vt.executemany(
                "INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, aciklama, uygulama, dis_kimlik)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (dis_kimlik) WHERE dis_kimlik IS NOT NULL"
                # Bitiş yalnızca İLERİ gider: eski bir kopya (ya da aynı toplu istekte iki kez gelen
                # kimlik) süren oturumu kısaltamaz. Başlangıç da gelenle eşitlenir; böylece süre hep > 0.
                " DO UPDATE SET baslangic = excluded.baslangic,"
                " bitis = MAX(oturumlar.bitis, excluded.bitis), aciklama = excluded.aciklama",
                satirlar,
            )
        return len(satirlar)

    def oturum_bitisini_guncelle(self, oturum_id: int, bitis: float) -> None:
        """Süren oturumun bitiş anını ileri taşır (ya da geçişte kesin bitişi yazar)."""
        with self._baglan() as vt:
            # MAX: bitiş hiçbir zaman başlangıçtan önce olmasın.
            vt.execute("UPDATE oturumlar SET bitis = MAX(baslangic, ?) WHERE id = ?", (bitis, oturum_id))

    def oturum_getir(self, oturum_id: int) -> dict | None:
        with self._baglan() as vt:
            satir = vt.execute("SELECT * FROM oturumlar WHERE id = ?", (oturum_id,)).fetchone()
            return dict(satir) if satir else None

    def oturumlari_getir(self, baslangic: float, bitis: float) -> list[dict]:
        """Verilen zaman aralığına değen oturumlar, yeniden eskiye."""
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT * FROM oturumlar WHERE bitis > ? AND baslangic < ? ORDER BY baslangic DESC",
                (baslangic, bitis),
            ).fetchall()
            return [dict(s) for s in satirlar]

    def checkpaper_oturumlari(self, bitis_en_az: float) -> list[dict]:
        """CheckPaper eşitlemesi için: bitişi `bitis_en_az` ve sonrası olan oturumlar, eskiden yeniye.

        Yalnızca sınıflandırmaya yetecek alanlar döner (başlık yalnızca eski kayıtlar için YEREL
        yedek sınıflandırmada kullanılır; buluta asla gitmez).
        """
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT id, baslangic, bitis, hukum, duzeltme, kaynak, uygulama, baslik, alan_adi"
                " FROM oturumlar WHERE bitis >= ? ORDER BY baslangic, id",
                (bitis_en_az,),
            ).fetchall()
            return [dict(s) for s in satirlar]

    def oturum_duzelt(self, oturum_id: int, hukum: str | None) -> None:
        """Oturumun hükmünü düzeltir. hukum=None düzeltmeyi geri alır (programın kararına döner)."""
        with self._baglan() as vt:
            vt.execute("UPDATE oturumlar SET duzeltme = ? WHERE id = ?", (hukum, oturum_id))

    def benzerleri_duzelt(self, oturum: dict, hukum: str) -> int:
        """Aynı uygulama/başlığa sahip, henüz düzeltilmemiş BELİRSİZ oturumları da düzeltir.

        Kaç oturumun değiştiğini döndürür.
        """
        return len(self.benzerleri_duzelt_kimlikli(oturum, hukum))

    def benzerleri_duzelt_kimlikli(self, oturum: dict, hukum: str) -> list[int]:
        """benzerleri_duzelt ile aynı iş; değişen oturumların id'lerini döndürür ("Geri al" için)."""
        if oturum["kaynak"] == "baslik":
            sutun, deger = "baslik", oturum["baslik"]
        elif oturum["kaynak"] == "pencere":
            sutun, deger = "uygulama", oturum["uygulama"]
        else:
            return []
        with self._baglan() as vt:
            # `sutun` kullanıcıdan gelmiyor (yukarıda iki sabitten biri), o yüzden
            # sorguya doğrudan yazmak güvenli. Değerler ise her zaman "?" ile verilir.
            satirlar = vt.execute(
                f"UPDATE oturumlar SET duzeltme = ?"
                f" WHERE duzeltme IS NULL AND hukum = ? AND kaynak = ? AND LOWER({sutun}) = LOWER(?)"
                f" RETURNING id",
                (hukum, BELIRSIZ, oturum["kaynak"], deger),
            ).fetchall()
            return [satir["id"] for satir in satirlar]

    def duzeltmeleri_geri_al(self, degisenler: list[tuple[int, str]]) -> int:
        """(oturum id, verilen hüküm) çiftlerinin düzeltmesini kaldırır; kaç oturumun döndüğünü söyler.

        Arada elle başka bir hüküm verilmiş oturuma dokunmaz: yalnızca hâlâ aynı hükmü taşıyanlar döner.
        """
        geri_donen = 0
        with self._baglan() as vt:
            for oturum_id, hukum in degisenler:
                geri_donen += vt.execute(
                    "UPDATE oturumlar SET duzeltme = NULL WHERE id = ? AND duzeltme = ?", (oturum_id, hukum),
                ).rowcount
        return geri_donen

    def etiketli_tarayici_oturumlari(self) -> list[dict]:
        """Tahmin modelinin eğitim verisi: geçerli hükmü çalışma / çalışma değil olan tarayıcı oturumları.

        Dönen her satırda "hukum" GEÇERLİ hükümdür (düzeltme varsa o).
        """
        with self._baglan() as vt:
            satirlar = vt.execute(
                f"SELECT baslik, alan_adi, duzeltme, {_ETKIN_HUKUM} AS hukum FROM oturumlar"
                f" WHERE kaynak = 'baslik' AND baslik IS NOT NULL AND {_ETKIN_HUKUM} IN (?, ?)",
                (DERS, "ders_degil"),
            ).fetchall()
        return [dict(s) for s in satirlar]

    def karar_bekleyenler(self, en_fazla: int | None = 300) -> list[dict]:
        """Bütün günlerde hâlâ BELİRSİZ olan başlıklar ve uygulamalar, toplam süreye göre çoktan aza.

        tur "baslik": aynı sekme başlığı (+ site) bir satır; tur "uygulama": aynı süreç bir satır.
        en_fazla=None: sınır yok (gerçek toplam sayı ve toplu işaretleme için).
        """
        with self._baglan() as vt:
            basliklar = vt.execute(
                f"SELECT 'baslik' AS tur, MIN(baslik) AS deger, alan_adi, MIN(uygulama) AS uygulama,"
                f" COUNT(*) AS oturum_sayisi, SUM(bitis - baslangic) AS sure_sn, MAX(bitis) AS son"
                f" FROM oturumlar WHERE kaynak = 'baslik' AND {_ETKIN_HUKUM} = ? AND baslik IS NOT NULL"
                f" GROUP BY LOWER(baslik), COALESCE(alan_adi, '')", (BELIRSIZ,)).fetchall()
            uygulamalar = vt.execute(
                f"SELECT 'uygulama' AS tur, MIN(uygulama) AS deger, NULL AS alan_adi, MIN(uygulama) AS uygulama,"
                f" COUNT(*) AS oturum_sayisi, SUM(bitis - baslangic) AS sure_sn, MAX(bitis) AS son"
                f" FROM oturumlar WHERE kaynak = 'pencere' AND {_ETKIN_HUKUM} = ? AND uygulama IS NOT NULL"
                f" GROUP BY LOWER(uygulama)", (BELIRSIZ,)).fetchall()
        hepsi = sorted((dict(s) for s in basliklar + uygulamalar), key=lambda s: s["sure_sn"], reverse=True)
        return hepsi[:en_fazla]

    def ders_suresi(self, baslangic: float, bitis: float) -> float:
        """Verilen aralıktaki toplam ders süresi (saniye).

        Aralığın dışına taşan oturumlar (örn. gece yarısını geçen) kırpılır.
        """
        toplam, _ = self.aralik_ders_ozeti(baslangic, bitis)
        return toplam

    def _ders_parcalarini_getir(self, baslangic: float, bitis: float,
                                ek_sutunlar: tuple[str, ...] = ()) -> list[tuple[dict, float, float]]:
        """Aralığa değen çalışma oturumlarını çakışmasız parçalar olarak döndürür (bkz. ders_parcalari).

        Süre toplayan BÜTÜN fonksiyonlar bunu kullanmalı; böylece bilgisayar + tablet aynı dakikayı
        iki kez saymaz. ek_sutunlar: parçayla birlikte gereken sütunlar (yalnızca sabit adlar ver).
        """
        if bitis <= baslangic:
            return []
        sutunlar = ", ".join(("id", "kaynak", "baslangic", "bitis", *ek_sutunlar))
        with self._baglan() as vt:
            satirlar = vt.execute(
                f"SELECT {sutunlar} FROM oturumlar"
                f" WHERE {_ETKIN_HUKUM} = ? AND bitis > ? AND baslangic < ?",
                (DERS, baslangic, bitis),
            ).fetchall()
        return ders_parcalari([dict(s) for s in satirlar], baslangic, bitis)

    def aralik_ders_ozeti(self, baslangic: float, bitis: float) -> tuple[float, int]:
        """Verilen [baslangic, bitis] aralığındaki (toplam_ders_sn, oturum_sayisi) değerini döndürür.

        Süre, çalışma oturumlarının birleşimidir; oturum sayısı en az bir saniyesi sayılan oturumlardır.
        """
        toplam = 0.0
        sayilan: set = set()
        for satir, parca_bas, parca_bit in self._ders_parcalarini_getir(baslangic, bitis):
            toplam += parca_bit - parca_bas
            sayilan.add(satir["id"])
        return toplam, len(sayilan)

    def gunluk_proje_sureleri(self, ilk_gun: date, son_gun: date) -> dict[str, dict[str, int]]:
        """İki tarih arasındaki her gün için ders/proje süre dağılımını tek sorguda döndürür."""
        aralik_bas, _ = self.gun_araligi(ilk_gun)
        _, aralik_bit = self.gun_araligi(son_gun)

        kaymalar = self._tasma_kaymalari(ilk_gun, son_gun + timedelta(days=1))
        ham: dict[date, dict[str, float]] = {}
        for satir, bas, bit in self._ders_parcalarini_getir(aralik_bas, aralik_bit, ("proje",)):
            ad = (satir["proje"] or ETIKETSIZ_PROJE)[:80]
            for gun, parca_bas, parca_sonu in gun_modulu.gunlere_bol(bas, bit, self._gun_baslangici, kaymalar):
                gun_sozluk = ham.setdefault(gun, {})
                gun_sozluk[ad] = gun_sozluk.get(ad, 0.0) + (parca_sonu - parca_bas)

        sonuc: dict[str, dict[str, int]] = {}
        for gun, projeler in ham.items():
            temiz = {ad: round(sn) for ad, sn in projeler.items() if round(sn) > 0}
            if temiz:
                sonuc[gun.isoformat()] = temiz
        return sonuc

    def uygulama_dokumu(self, baslangic: float, bitis: float, etiketle=None) -> list[dict]:
        """Verilen aralıktaki ders süresinin uygulamalara/sitelere dağılımı, çoktan aza.

        `etiketle`: bir oturum satırını (görünen ad, tür) ikilisine çeviren fonksiyon
        (bkz. ozet.Adlandirici.etiket). Verilmezse süreç adı olduğu gibi kullanılır.

        Örn: [{"ad": "VS Code", "tur": "uygulama", "sure_sn": 5400},
              {"ad": "YouTube", "tur": "site", "sure_sn": 1800}]
        """
        if etiketle is None:
            etiketle = lambda oturum: (oturum["uygulama"] or "", "uygulama")  # noqa: E731

        # Çakışan dakikalar öncelikli kaynağa (bilgisayardaki uygulamaya) yazılır.
        toplamlar: dict[tuple[str, str], float] = {}
        etiketler: dict = {}   # Satır başına etiket bir kez hesaplansın (bölünen satır birden çok parça verir)
        parcalar = self._ders_parcalarini_getir(baslangic, bitis, ("uygulama", "baslik", "alan_adi"))
        for satir, parca_bas, parca_bit in parcalar:
            if satir["id"] not in etiketler:
                etiketler[satir["id"]] = etiketle(satir)   # (ad, tür): aynı ada sahip oturumlar toplanır
            anahtar = etiketler[satir["id"]]
            toplamlar[anahtar] = toplamlar.get(anahtar, 0.0) + (parca_bit - parca_bas)

        dokum = [{"ad": ad, "tur": tur, "sure_sn": round(sure)} for (ad, tur), sure in toplamlar.items()]
        dokum.sort(key=lambda kayit: kayit["sure_sn"], reverse=True)
        return dokum

    def proje_dokumu(self, baslangic: float, bitis: float) -> list[dict]:
        """Verilen aralıktaki ders süresinin ders/proje etiketlerine dağılımı, çoktan aza."""
        toplamlar: dict[str, float] = {}
        for satir, parca_bas, parca_bit in self._ders_parcalarini_getir(baslangic, bitis, ("proje",)):
            ad = satir["proje"] or ETIKETSIZ_PROJE
            toplamlar[ad] = toplamlar.get(ad, 0.0) + (parca_bit - parca_bas)

        dokum = [{"ad": ad, "tur": "proje", "sure_sn": round(sure)} for ad, sure in toplamlar.items()]
        dokum.sort(key=lambda kayit: (kayit["ad"] == ETIKETSIZ_PROJE, -kayit["sure_sn"]))
        return dokum

    # ------------------------------------------------------------------
    #  Hızlı ders / proje etiketleri
    # ------------------------------------------------------------------
    def proje_etiketleri(self) -> list[str]:
        """Kayıtlı hızlı ders/proje etiketlerini yeniden eskiye döndürür."""
        with self._baglan() as vt:
            satirlar = vt.execute("SELECT ad FROM proje_etiketleri ORDER BY olusturma DESC").fetchall()
        return [s["ad"] for s in satirlar]

    def proje_etiket_detaylari(self) -> list[dict]:
        """Kayıtlı ders/proje etiketlerini haftalık hedef ve sınav/teslim tarihleriyle döndürür."""
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT ad, olusturma, haftalik_hedef_dk, teslim_tarihi"
                " FROM proje_etiketleri ORDER BY olusturma DESC"
            ).fetchall()
        return [dict(s) for s in satirlar]

    def proje_etiketi_ekle(self, ad: str, zaman: float | None = None) -> str | None:
        """Etiketi hızlı listeye ekler (büyük/küçük harf aynıysa mevcut kaydı günceller)."""
        temiz = proje_temizle(ad)
        if not temiz:
            return None
        simdi = zaman if zaman is not None else time.time()
        with self._baglan() as vt:
            mevcut = vt.execute("SELECT ad FROM proje_etiketleri WHERE LOWER(ad) = LOWER(?)", (temiz,)).fetchone()
            if mevcut:
                vt.execute("UPDATE proje_etiketleri SET olusturma = ? WHERE ad = ?", (simdi, mevcut["ad"]))
                return mevcut["ad"]
            vt.execute("INSERT INTO proje_etiketleri (ad, olusturma) VALUES (?, ?)", (temiz, simdi))
        return temiz

    def proje_hedef_guncelle(self, ad: str, haftalik_hedef_dk: int | None,
                             teslim_tarihi: str | None) -> dict | None:
        """Kayıtlı bir ders/proje etiketi için haftalık hedef (dk) ve yaklaşan tarih kaydeder."""
        temiz = proje_temizle(ad)
        if not temiz:
            return None
        hedef = haftalik_hedef_dk if haftalik_hedef_dk and haftalik_hedef_dk > 0 else None
        tarih = teslim_tarihi.strip() if teslim_tarihi and teslim_tarihi.strip() else None
        with self._baglan() as vt:
            mevcut = vt.execute("SELECT ad FROM proje_etiketleri WHERE LOWER(ad) = LOWER(?)", (temiz,)).fetchone()
            if not mevcut:
                return None
            vt.execute(
                "UPDATE proje_etiketleri SET haftalik_hedef_dk = ?, teslim_tarihi = ? WHERE ad = ?",
                (hedef, tarih, mevcut["ad"]),
            )
            guncel = vt.execute(
                "SELECT ad, olusturma, haftalik_hedef_dk, teslim_tarihi FROM proje_etiketleri WHERE ad = ?",
                (mevcut["ad"],),
            ).fetchone()
        return dict(guncel) if guncel else None

    def proje_etiketi_sil(self, ad: str) -> bool:
        with self._baglan() as vt:
            imlec = vt.execute("DELETE FROM proje_etiketleri WHERE LOWER(ad) = LOWER(?)", (ad.strip(),))
        return imlec.rowcount > 0

    def en_uzun_ders_blogu(self, baslangic: float, bitis: float, bosluk_tolerans_sn: float = 2.0) -> int:
        """Verilen aralıktaki en uzun kesintisiz çalışma bloğu (saniye).

        Arka arkaya gelen (aradaki boşluk `bosluk_tolerans_sn`'yi geçmeyen) çalışma
        oturumları tek bir kesintisiz odak bloğu olarak birleştirilir.
        """
        with self._baglan() as vt:
            satirlar = vt.execute(
                f"SELECT baslangic, bitis FROM oturumlar"
                f" WHERE {_ETKIN_HUKUM} = ? AND bitis > ? AND baslangic < ?"
                f" ORDER BY baslangic ASC",
                (DERS, baslangic, bitis),
            ).fetchall()
        en_uzun = 0.0
        blok_bas: float | None = None
        blok_bit: float | None = None
        for satir in satirlar:
            bas = max(satir["baslangic"], baslangic)
            bit = min(satir["bitis"], bitis)
            if bit <= bas:
                continue
            if blok_bas is None:
                blok_bas, blok_bit = bas, bit
            elif bas <= blok_bit + bosluk_tolerans_sn:
                blok_bit = max(blok_bit, bit)
            else:
                en_uzun = max(en_uzun, blok_bit - blok_bas)
                blok_bas, blok_bit = bas, bit
        if blok_bas is not None and blok_bit is not None:
            en_uzun = max(en_uzun, blok_bit - blok_bas)
        return round(en_uzun)

    def son_tamamlanan_ders_blogu(
        self,
        gun: date,
        acik_oturum_id: int | None = None,
        calisiyor: bool = False,
        bosluk_tolerans_sn: float = 2.0,
    ) -> dict | None:
        """Bugün (gece yarısını geçenler dahil) en son tamamlanan kesintisiz bilgisayar odak bloğu.

        Bildirim kontrolü için kullanılır: `manuel` ve tablet/telefon kaynaklı oturumları kapsamaz ve
        hâlâ devam eden açık oturum bloğunu tamamlanmış saymaz.
        """
        baslangic, _ = self.gun_araligi(gun - timedelta(days=1))
        _, bitis = self.gun_araligi(gun)
        with self._baglan() as vt:
            satirlar = vt.execute(
                f"SELECT id, baslangic, bitis FROM oturumlar"
                f" WHERE {_ETKIN_HUKUM} = ? AND COALESCE(kaynak, '') NOT IN ('manuel', {_MOBIL_SQL})"
                f" AND bitis > ? AND baslangic < ?"
                f" ORDER BY baslangic ASC",
                (DERS, baslangic, bitis),
            ).fetchall()

        bloklar: list[dict] = []
        for satir in satirlar:
            bas = max(satir["baslangic"], baslangic)
            bit = min(satir["bitis"], bitis)
            # Yeni açılan satırın bitişi birkaç saniye başlangıcına eşittir; atlanırsa süren blok bitmiş görünür.
            if bit <= bas and satir["id"] != acik_oturum_id:
                continue
            if not bloklar or bas > bloklar[-1]["bitis"] + bosluk_tolerans_sn:
                bloklar.append({"baslangic": bas, "bitis": bit, "son_id": satir["id"]})
            else:
                bloklar[-1]["bitis"] = max(bloklar[-1]["bitis"], bit)
                bloklar[-1]["son_id"] = satir["id"]

        if not bloklar:
            return None
        son = bloklar[-1]
        if calisiyor and acik_oturum_id is not None and son["son_id"] == acik_oturum_id:
            secilen = bloklar[-2] if len(bloklar) >= 2 else None
        else:
            secilen = son
        if secilen is None:
            return None
        return {
            "baslangic": secilen["baslangic"],
            "bitis": secilen["bitis"],
            "sure_sn": round(secilen["bitis"] - secilen["baslangic"]),
        }

    def suren_ders_blogu(self, simdi: float, ara_tolerans_sn: float = 180.0) -> dict | None:
        """Şu an süren çalışma bloğu: `ara_tolerans_sn` ve daha kısa aralar bloğu bölmez.

        Mola hatırlatması için. Blok bitmişse (son çalışma o kadar süredir yoksa) None döner.
        Elle eklenen ve tablet/telefon oturumları sayılmaz: ekran başındaki süreyi ölçer.
        """
        with self._baglan() as vt:
            satirlar = vt.execute(
                f"SELECT baslangic, bitis FROM oturumlar"
                f" WHERE {_ETKIN_HUKUM} = ? AND COALESCE(kaynak, '') NOT IN ('manuel', {_MOBIL_SQL})"
                f" AND bitis > ? AND baslangic <= ? ORDER BY bitis DESC",
                (DERS, simdi - 24 * 3600, simdi),
            ).fetchall()
        baslangic = simdi
        for satir in satirlar:   # Yeniden eskiye: ara kısa kaldıkça blok geriye uzar
            if baslangic - satir["bitis"] > ara_tolerans_sn:
                break
            baslangic = min(baslangic, satir["baslangic"])
        if baslangic >= simdi:
            return None
        return {"baslangic": baslangic, "sure_sn": round(simdi - baslangic)}

    def ekransiz_araliklar(self, gun: date, en_az_sn: float = 15 * 60, en_cok_sn: float = 4 * 3600) -> list[dict]:
        """O gün ekran başından kalkılıp DÖNÜLEN uzun aralar, yeniden eskiye ("defterden mi çalıştın?").

        Boşta kalma, uyku ve kapalı program aynı şekilde ara sayılır. Henüz dönülmemiş ara ve elle
        eklenen ya da tabletten gelen çalışmayla dolmuş ara listeye girmez.
        """
        gun_bas, gun_bit = self.gun_araligi(gun)
        oturumlar = sorted(self.oturumlari_getir(gun_bas, gun_bit), key=lambda o: o["baslangic"])
        ekran, baska = [], []
        for o in oturumlar:
            hukum = o["duzeltme"] or o["hukum"]
            if o["kaynak"] == "manuel" or o["kaynak"] in MOBIL_KAYNAKLARI:
                baska.append(o)
            elif o["kaynak"] == "bosta" or (o["kaynak"] == "kamera" and hukum != DERS):
                continue   # Masada değil
            else:
                ekran.append(o)

        araliklar = []
        son_bitis = None
        for o in ekran:
            bas = max(o["baslangic"], gun_bas)
            if son_bitis is not None and en_az_sn <= bas - son_bitis <= en_cok_sn:
                dolu = sum(max(0.0, min(b["bitis"], bas) - max(b["baslangic"], son_bitis)) for b in baska)
                if dolu < 60:
                    araliklar.append({"baslangic": son_bitis, "bitis": bas})
            son_bitis = max(son_bitis or 0.0, min(o["bitis"], gun_bit))
        return araliklar[::-1]

    def gunluk_sureler(self, ilk_gun: date, son_gun: date) -> list[dict]:
        """İki tarih arasındaki (ikisi de dahil) her gün için ders süresi.

        Tek bir sorguyla aralıktaki bütün oturumları çeker ve her oturumu
        değdiği günlere böler (gece yarısını geçen bir oturum iki güne paylaşılır).
        Isı haritası bir yılı (365 gün) tek seferde istediği için gün başına
        ayrı sorgu atmak yerine böyle yapıyoruz.
        """
        aralik_bas, _ = self.gun_araligi(ilk_gun)
        _, aralik_bit = self.gun_araligi(son_gun)

        kaymalar = self._tasma_kaymalari(ilk_gun, son_gun + timedelta(days=1))
        gunluk: dict[date, float] = {}
        for _satir, bas, bit in self._ders_parcalarini_getir(aralik_bas, aralik_bit):
            for gun, parca_bas, parca_sonu in gun_modulu.gunlere_bol(bas, bit, self._gun_baslangici, kaymalar):
                gunluk[gun] = gunluk.get(gun, 0.0) + (parca_sonu - parca_bas)

        sonuc = []
        gun = ilk_gun
        while gun <= son_gun:
            sonuc.append({"tarih": gun.isoformat(), "ders_sn": round(gunluk.get(gun, 0.0))})
            gun += timedelta(days=1)
        return sonuc

    def kayitli_gunler(self, ilk_gun: date, son_gun: date) -> set[str]:
        """İki tarih arasında (ikisi de dahil) en az bir oturum kaydı bulunan günler (ISO tarih kümesi).

        Hükmünden bağımsız olarak (çalışma, çalışma değil, belirsiz) herhangi bir oturumun
        değdiği günleri döndürür. Bulut geçmiş eşitlemesinde "yerelde kayıt var ama çalışma
        süresi 0'a inmiş" günleri, yerelde hiç verisi olmayan günlerden ayırmak için kullanılır.
        """
        aralik_bas, _ = self.gun_araligi(ilk_gun)
        _, aralik_bit = self.gun_araligi(son_gun)
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT baslangic, bitis FROM oturumlar WHERE bitis > ? AND baslangic < ?",
                (aralik_bas, aralik_bit),
            ).fetchall()

        kaymalar = self._tasma_kaymalari(ilk_gun, son_gun + timedelta(days=1))
        gunler: set[str] = set()
        for satir in satirlar:
            bas = max(satir["baslangic"], aralik_bas)
            bit = min(satir["bitis"], aralik_bit)
            for gun, _parca_bas, _parca_sonu in gun_modulu.gunlere_bol(bas, bit, self._gun_baslangici, kaymalar):
                gunler.add(gun.isoformat())
        return gunler

    def _saatlik_matris_ham(self, ilk_gun: date, son_gun: date) -> list[list[float]]:
        """İki tarih arasındaki ders süresini gün (0=Pzt..6=Paz) × saat (0..23) ham saniye olarak böler.

        Satır MANTIKSAL günden (gun_baslangici'na göre), sütun duvar saatinden gelir: gün sınırı 04:00 iken
        Cuma gecesi 01:00'deki çalışma "Cuma" satırının "01" sütununa yazılır.
        """
        aralik_bas, _ = self.gun_araligi(ilk_gun)
        _, aralik_bit = self.gun_araligi(son_gun)

        kaymalar = self._tasma_kaymalari(ilk_gun, son_gun + timedelta(days=1))
        matris = [[0.0] * 24 for _ in range(7)]
        for _satir, oturum_bas, oturum_bit in self._ders_parcalarini_getir(aralik_bas, aralik_bit):
            # Önce günlere (gün sınırı saatin ortasına denk gelebilir, örn. 04:30), sonra saatlere böl.
            for gun, bas, bit in gun_modulu.gunlere_bol(oturum_bas, oturum_bit, self._gun_baslangici, kaymalar):
                while bas < bit:
                    dt = datetime.fromtimestamp(bas)
                    sonraki_saat = (dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()
                    parca_sonu = min(bit, sonraki_saat)
                    matris[gun.weekday()][dt.hour] += parca_sonu - bas
                    bas = parca_sonu
        return matris

    def saatlik_dagilim(self, ilk_gun: date, son_gun: date) -> list[dict]:
        """İki tarih arasındaki ders süresinin günün 24 saatine (0..23) dağılımı.

        Her oturum yerel saate göre geçtiği saat dilimlerine bölünür; örneğin
        14:40–15:20 oturumu 14. saate 20 dk, 15. saate 20 dk ekler.
        """
        matris = self._saatlik_matris_ham(ilk_gun, son_gun)
        return [{"saat": s, "ders_sn": round(sum(matris[g][s] for g in range(7)))} for s in range(24)]

    def gun_saat_matrisi(self, ilk_gun: date, son_gun: date) -> list[list[int]]:
        """İki tarih arasındaki ders süresinin haftanın günleri (0=Pzt..6=Paz) × 24 saat matrisi."""
        matris = self._saatlik_matris_ham(ilk_gun, son_gun)
        return [[round(s) for s in gun_satiri] for gun_satiri in matris]

    # ------------------------------------------------------------------
    #  Zinciri Kırma halkaları (tam / kurtarma / kalkan)
    # ------------------------------------------------------------------
    def zincir_halkasi_kaydet(self, gun: date, tur: str, zaman: float | None = None) -> None:
        """Bir günün zincir halkasını kaydeder (varsa türünü günceller, örn. kurtarma -> tam)."""
        with self._baglan() as vt:
            vt.execute(
                "INSERT INTO zincir_halkalari (tarih, tur, eklenme) VALUES (?, ?, ?)"
                " ON CONFLICT (tarih) DO UPDATE SET tur = excluded.tur, eklenme = excluded.eklenme",
                (gun.isoformat(), tur, zaman if zaman is not None else time.time()),
            )

    def zincir_halkasi_sil(self, gun: date) -> bool:
        with self._baglan() as vt:
            imlec = vt.execute("DELETE FROM zincir_halkalari WHERE tarih = ?", (gun.isoformat(),))
        return imlec.rowcount > 0

    def zincir_halkalari_getir(self, ilk_gun: date, son_gun: date) -> dict[str, str]:
        """İki tarih arasındaki kayıtlı zincir halkaları: {"2026-11-21": "tam", ...}."""
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT tarih, tur FROM zincir_halkalari WHERE tarih BETWEEN ? AND ?",
                (ilk_gun.isoformat(), son_gun.isoformat()),
            ).fetchall()
        return {s["tarih"]: s["tur"] for s in satirlar}

    # ------------------------------------------------------------------
    #  Odak oturumları ve molaları (durum mantığı: heatmap/odak_oturumu.py)
    # ------------------------------------------------------------------
    def odak_oturumu_baslat(self, zaman: float, tur: str, hedef_sn: int | None = None,
                            ritim_odak_dk: int | None = None, ritim_mola_dk: int | None = None,
                            proje: str | None = None) -> int:
        """Yeni odak oturumu açar. Zaten açık bir oturum varsa sqlite3.IntegrityError verir."""
        with self._baglan() as vt:
            return vt.execute(
                "INSERT INTO odak_oturumlari (tur, hedef_sn, ritim_odak_dk, ritim_mola_dk, proje, baslangic, son_nabiz)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tur, hedef_sn, ritim_odak_dk, ritim_mola_dk, proje_temizle(proje), zaman, zaman),
            ).lastrowid

    def acik_odak_oturumu(self) -> dict | None:
        with self._baglan() as vt:
            satir = vt.execute("SELECT * FROM odak_oturumlari WHERE bitis IS NULL").fetchone()
        return dict(satir) if satir else None

    def odak_oturumu_getir(self, odak_id: int) -> dict | None:
        with self._baglan() as vt:
            satir = vt.execute("SELECT * FROM odak_oturumlari WHERE id = ?", (odak_id,)).fetchone()
        return dict(satir) if satir else None

    def odak_oturumlari(self, baslangic: float, bitis: float) -> list[dict]:
        """[baslangic, bitis) içinde BAŞLAMIŞ ve bitmiş odak oturumları, yeniden eskiye."""
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT * FROM odak_oturumlari WHERE bitis IS NOT NULL AND baslangic >= ? AND baslangic < ?"
                " ORDER BY baslangic DESC", (baslangic, bitis)).fetchall()
        return [dict(s) for s in satirlar]

    def odak_molalari(self, odak_id: int) -> list[dict]:
        with self._baglan() as vt:
            satirlar = vt.execute("SELECT * FROM odak_molalari WHERE odak_oturum_id = ? ORDER BY baslangic, id",
                                  (odak_id,)).fetchall()
        return [dict(s) for s in satirlar]

    def odak_nabiz(self, odak_id: int, zaman: float) -> None:
        with self._baglan() as vt:
            vt.execute("UPDATE odak_oturumlari SET son_nabiz = MAX(son_nabiz, ?) WHERE id = ? AND bitis IS NULL",
                       (zaman, odak_id))

    def odak_hedef_bildirildi(self, odak_id: int, zaman: float) -> None:
        with self._baglan() as vt:
            vt.execute("UPDATE odak_oturumlari SET hedef_bildirildi = ? WHERE id = ?", (zaman, odak_id))

    def odak_mola_ekle(self, odak_id: int, baslangic: float, bitis: float | None, neden: str) -> None:
        """Mola ekler; bitis=None süren mola demektir."""
        with self._baglan() as vt:
            vt.execute("INSERT INTO odak_molalari (odak_oturum_id, baslangic, bitis, neden) VALUES (?, ?, ?, ?)",
                       (odak_id, baslangic, bitis, neden))

    def odak_mola_bitir(self, odak_id: int, zaman: float) -> None:
        with self._baglan() as vt:
            vt.execute("UPDATE odak_molalari SET bitis = MAX(baslangic, ?) WHERE odak_oturum_id = ? AND bitis IS NULL",
                       (zaman, odak_id))

    def odak_oturumu_bitir(self, odak_id: int, zaman: float, neden: str) -> None:
        """Oturumu (ve açık molasını) tek işlemde kapatır; bitişten sonra başlayan molaları atar."""
        with self._baglan() as vt:
            vt.execute("DELETE FROM odak_molalari WHERE odak_oturum_id = ? AND baslangic >= ?", (odak_id, zaman))
            vt.execute("UPDATE odak_molalari SET bitis = ? WHERE odak_oturum_id = ? AND (bitis IS NULL OR bitis > ?)",
                       (zaman, odak_id, zaman))
            vt.execute("UPDATE odak_oturumlari SET bitis = MAX(baslangic, ?), bitis_nedeni = ?"
                       " WHERE id = ? AND bitis IS NULL", (zaman, neden, odak_id))

    def odak_oturumu_sil(self, odak_id: int) -> bool:
        """Bitmiş bir odak oturumunun karnesini siler. Pasif kayıtlara (`oturumlar`) dokunmaz."""
        with self._baglan() as vt:
            silinen = vt.execute("DELETE FROM odak_oturumlari WHERE id = ? AND bitis IS NOT NULL", (odak_id,)).rowcount
            if silinen:
                vt.execute("DELETE FROM odak_molalari WHERE odak_oturum_id = ?", (odak_id,))
        return silinen > 0

    # ------------------------------------------------------------------
    #  Sağlık verisi (adım, egzersiz, uyku)
    # ------------------------------------------------------------------
    SAGLIK_ALANLARI = ("adim", "egzersiz_dk", "uyku_dk")

    def saglik_kaydet(self, gun: date, adim: int | None = None, egzersiz_dk: int | None = None,
                      uyku_dk: int | None = None, kaynak: str = "elle") -> None:
        """Bir günün sağlık verisini kaydeder.

        None verilen alan DEĞİŞMEZ (örn. yalnızca adımı girmek egzersizi silmez).
        Aynı gün tekrar kaydedilirse üzerine yazılır; yani içe aktarma tekrar
        çalıştırılabilir, veri çiftlenmez.
        """
        with self._baglan() as vt:
            vt.execute(
                "INSERT INTO saglik_gunluk (tarih, adim, egzersiz_dk, uyku_dk, kaynak, guncelleme)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (tarih) DO UPDATE SET"
                "  adim = COALESCE(excluded.adim, saglik_gunluk.adim),"
                "  egzersiz_dk = COALESCE(excluded.egzersiz_dk, saglik_gunluk.egzersiz_dk),"
                "  uyku_dk = COALESCE(excluded.uyku_dk, saglik_gunluk.uyku_dk),"
                "  kaynak = excluded.kaynak, guncelleme = excluded.guncelleme",
                (gun.isoformat(), adim, egzersiz_dk, uyku_dk, kaynak, time.time()),
            )

    def saglik_sil(self, gun: date) -> bool:
        with self._baglan() as vt:
            imlec = vt.execute("DELETE FROM saglik_gunluk WHERE tarih = ?", (gun.isoformat(),))
        return imlec.rowcount > 0

    def saglik_getir(self, ilk_gun: date, son_gun: date) -> dict[str, dict]:
        """İki tarih arasındaki (dahil) sağlık kayıtları: {"2026-11-21": {"adim": 8200, ...}}."""
        with self._baglan() as vt:
            satirlar = vt.execute(
                "SELECT * FROM saglik_gunluk WHERE tarih BETWEEN ? AND ?",
                (ilk_gun.isoformat(), son_gun.isoformat()),
            ).fetchall()
        return {s["tarih"]: dict(s) for s in satirlar}

    def gunluk_birlesik(self, ilk_gun: date, son_gun: date) -> list[dict]:
        """Gün gün çalışma süresi + sağlık verisi tek listede (dashboard / Health Connect için).

        Örn: {"tarih": "2026-11-21", "ders_sn": 7200, "adim": 8200, "egzersiz_dk": 30, "uyku_dk": null}
        """
        saglik = self.saglik_getir(ilk_gun, son_gun)
        sonuc = []
        for gun in self.gunluk_sureler(ilk_gun, son_gun):
            kayit = saglik.get(gun["tarih"], {})
            sonuc.append({**gun, **{alan: kayit.get(alan) for alan in self.SAGLIK_ALANLARI}})
        return sonuc

    # ------------------------------------------------------------------
    #  Öğrenilen kurallar
    # ------------------------------------------------------------------
    def ogrenilen_kurallar(self) -> list[dict]:
        """Bütün öğrenilen kurallar.

        Dedektörler bunu her saniye çağırdığı için sonuç bellekte tutulur;
        kural eklenince/silinince önbellek boşaltılır.
        """
        with self._kural_kilidi:
            if self._kural_onbellegi is None:
                with self._baglan() as vt:
                    satirlar = vt.execute("SELECT * FROM ogrenilen_kurallar ORDER BY olusturma DESC").fetchall()
                self._kural_onbellegi = [dict(s) for s in satirlar]
            return self._kural_onbellegi

    def kural_ekle(self, tur: str, desen: str, hukum: str) -> None:
        """Kural ekler; aynı (tür, desen) zaten varsa hükmünü günceller."""
        with self._baglan() as vt:
            vt.execute(
                "INSERT INTO ogrenilen_kurallar (tur, desen, hukum, olusturma) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (tur, desen) DO UPDATE SET hukum = excluded.hukum, olusturma = excluded.olusturma",
                (tur, desen, hukum, time.time()),
            )
        with self._kural_kilidi:
            self._kural_onbellegi = None

    def kural_sil(self, kural_id: int) -> bool:
        with self._baglan() as vt:
            imlec = vt.execute("DELETE FROM ogrenilen_kurallar WHERE id = ?", (kural_id,))
        with self._kural_kilidi:
            self._kural_onbellegi = None
        return imlec.rowcount > 0
