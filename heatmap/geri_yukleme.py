"""Yedekten geri yükleme.

Geri yükleme iki adımdır ve veritabanı yalnızca ikincisinde değişir:

  1. hazirla()  (program çalışırken): seçilen yedek kenara kopyalanır, denetlenir, eski şemaysa
                 güncellenir ve "bekleyen" olarak durur.
  2. uygula()   (bir sonraki açılışta, henüz hiçbir bağlantı yokken): şimdiki veritabanının
                 güvenlik yedeği alınır ve bekleyen dosya tek adımda (os.replace) yerine geçer.

Neden çalışırken değiştirmiyoruz? Takipçi açık oturumun veritabanı numarasını bellekte tutar;
veriler altından değişirse o numara başka bir oturuma denk gelebilir ve sessizce üzerine
yazılır. Odak oturumu, tahmin modeli, kural önbelleği ve bulut eşitlemesi de eski veriyi
hatırlar. Açılışta ise hiçbiri henüz kurulmamıştır.

Bu dosyadaki işlevler zamanı parametre olarak alır (epoch saniyesi).
"""

import json
import os
import re
import sqlite3
from datetime import date, datetime, time as dt_time
from pathlib import Path

from heatmap import gun as gun_modulu
from heatmap.sema import (
    GOCLER, GUNCEL_SURUM, SemaHatasi, _sutunlar, _tablolar, eski_surumu_tani, semayi_guncelle, surumu_oku,
)

# Yedek klasöründe geri yüklenebilen dosyalar: (tür, ad kalıbı). Başka hiçbir ad kabul edilmez.
# "geri_yukleme_oncesi" yedekleri günlük kalıba uymadığı için otomatik temizlik onları silmez.
_TURLER = (
    ("gunluk", re.compile(r"heatmap-(?P<gun>\d{4}-\d{2}-\d{2})\.db")),
    ("geri_yukleme_oncesi",
     re.compile(r"heatmap-geri-yukleme-oncesi-(?P<gun>\d{4}-\d{2}-\d{2})-(?P<saat>\d{6})\.db")),
    ("guncelleme_oncesi", re.compile(r"heatmap-guncelleme-oncesi-v[0-9A-Za-z._-]+\.db")),
    ("gocmeden_once", re.compile(r"heatmap-gocmeden-once-v\d+-(?P<gun>\d{4}-\d{2}-\d{2})\.db")),
)

# Veritabanının yanında (data/ içinde) duran dosyalar.
BEKLEYEN_DB = "heatmap-geri-yukleme-bekliyor.db"
BEKLEYEN_BILGI = "geri-yukleme.json"
SONUC = "geri-yukleme-sonuc.json"


class GeriYuklemeHatasi(Exception):
    """Yedek geri yüklenemez; mesaj kullanıcıya gösterilir."""


class YedekBulunamadi(GeriYuklemeHatasi):
    """İstenen ad yedek klasöründeki yedeklerden biri değil."""


# ======================================================================
#  Yedekleri bulma
# ======================================================================
def _tur(ad: str):
    """Ad bir yedek adıysa (tür, eşleşme), değilse None."""
    for tur, kalip in _TURLER:
        eslesme = kalip.fullmatch(ad)
        if eslesme:
            return tur, eslesme
    return None


def _zaman(eslesme, degisme: float) -> float:
    """Yedeğin tarihi: adında yazıyorsa o, yoksa dosyanın değiştirilme zamanı."""
    parcalar = eslesme.groupdict()
    if not parcalar.get("gun"):
        return degisme
    try:
        gun = date.fromisoformat(parcalar["gun"])
        saat = parcalar.get("saat")
        an = datetime.strptime(saat, "%H%M%S").time() if saat else dt_time()
        return datetime.combine(gun, an).timestamp()
    except ValueError:
        return degisme


def _bilgi(yol: Path) -> dict:
    tur, eslesme = _tur(yol.name)
    durum = yol.stat()
    return {"ad": yol.name, "tur": tur, "zaman": _zaman(eslesme, durum.st_mtime), "boyut": durum.st_size}


def listele(yedek_klasoru: Path) -> list[dict]:
    """Geri yüklenebilecek yedekler, yeniden eskiye."""
    klasor = Path(yedek_klasoru)
    if not klasor.is_dir():
        return []
    yedekler = [_bilgi(yol) for yol in klasor.iterdir()
                if _tur(yol.name) and yol.is_file() and not yol.is_symlink()]
    return sorted(yedekler, key=lambda y: (y["zaman"], y["ad"]), reverse=True)


def yedek_dosyasi(yedek_klasoru: Path, ad: str) -> Path:
    """Yalnızca yedek klasörünün içindeki bir yedek adını yola çevirir (yol kaçışı olamaz:
    kalıpların hiçbiri klasör ayıracı içermez)."""
    if not _tur(ad):
        raise YedekBulunamadi("Böyle bir yedek yok.")
    yol = Path(yedek_klasoru) / ad
    if yol.is_symlink() or not yol.is_file():
        raise YedekBulunamadi("Böyle bir yedek yok.")
    return yol


# ======================================================================
#  Denetim ve kopyalama
# ======================================================================
def _salt_okunur(db_yolu: Path) -> sqlite3.Connection:
    return sqlite3.connect(Path(db_yolu).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def _beklenen_sema(surum: int) -> dict[str, set[str]]:
    """Bir şema sürümünde bulunması gereken tablolar ve sütunlar.

    Elle yazılmış bir liste yerine taşımalar boş bir veritabanında çalıştırılır; böylece yeni
    bir taşıma eklenince bu denetim kendiliğinden güncel kalır.
    """
    vt = sqlite3.connect(":memory:")
    try:
        for numara, _aciklama, tasima in GOCLER:
            if numara <= surum:
                tasima(vt)
        return {t: _sutunlar(vt, t) for t in _tablolar(vt) if not t.startswith("sqlite_")}
    finally:
        vt.close()


def denetle(db_yolu: Path) -> int:
    """Dosya sağlam ve tanıdığımız bir Heatmap veritabanıysa şema sürümünü döndürür."""
    try:
        vt = _salt_okunur(db_yolu)
        try:
            if vt.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise GeriYuklemeHatasi("Yedek dosyası bozuk.")
            surum = surumu_oku(vt) or eski_surumu_tani(vt)
            if surum > GUNCEL_SURUM:
                raise GeriYuklemeHatasi("Bu yedek Heatmap'in daha yeni bir sürümüyle alınmış. "
                                        "Önce Heatmap'i güncelle.")
            beklenen = _beklenen_sema(surum)
            if not beklenen or any(not sutunlar <= _sutunlar(vt, tablo) for tablo, sutunlar in beklenen.items()):
                raise GeriYuklemeHatasi("Bu dosya bir Heatmap yedeği değil.")
            return surum
        finally:
            vt.close()
    except sqlite3.Error as hata:
        raise GeriYuklemeHatasi("Yedek dosyası bozuk ya da okunamıyor.") from hata


def _kopyala(kaynak: sqlite3.Connection, hedef: Path) -> None:
    """Açık bağlantıdan SQLite'ın yedekleme yöntemiyle tutarlı bir kopya çıkarır, kaynağı kapatır."""
    try:
        hedef_vt = sqlite3.connect(hedef)
        try:
            kaynak.backup(hedef_vt)
        finally:
            hedef_vt.close()
    finally:
        kaynak.close()


def _araliklar(db_yolu: Path) -> set[tuple[float, float]]:
    """Veritabanındaki oturumların (başlangıç, bitiş) çiftleri (başlık gibi hiçbir metin okunmaz)."""
    vt = _salt_okunur(db_yolu)
    try:
        return set(vt.execute("SELECT baslangic, bitis FROM oturumlar").fetchall())
    finally:
        vt.close()


def onizle(db_yolu: Path, yedek_klasoru: Path, ad: str, gun_baslangici: dt_time) -> dict:
    """Bu yedeğe dönülürse ne olur: yedekteki son kayıt ve kaç günün kaydının eksileceği.

    Bir gün, şimdiki veride yedekte olmayan (ya da yedekten sonra uzamış) bir oturumu varsa sayılır.
    """
    yol = yedek_dosyasi(yedek_klasoru, ad)
    denetle(yol)
    try:
        yedekteki = _araliklar(yol)
        kaybolan = _araliklar(db_yolu) - yedekteki
    except sqlite3.Error as hata:
        raise GeriYuklemeHatasi("Kayıtlar karşılaştırılamadı; biraz sonra yeniden dene.") from hata
    gunler = {gun_modulu.bugunun_gunu(bas, gun_baslangici) for bas, _bit in kaybolan}
    return {
        **_bilgi(yol),
        "son_kayit": max((bit for _bas, bit in yedekteki), default=None),
        "kaybolacak_gun": len(gunler),
    }


# ======================================================================
#  1. adım: hazırla (program çalışırken)
# ======================================================================
def _json_yaz(dosya: Path, veri: dict) -> None:
    gecici = dosya.with_name(dosya.name + ".yaziliyor")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(gecici, dosya)


def _json_oku(dosya: Path) -> dict | None:
    try:
        veri = json.loads(dosya.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return veri if isinstance(veri, dict) else None


def bekleyen(db_yolu: Path) -> dict | None:
    """Yeniden başlatınca uygulanacak geri yükleme (yoksa None)."""
    klasor = Path(db_yolu).parent
    if not (klasor / BEKLEYEN_DB).is_file():
        return None
    return _json_oku(klasor / BEKLEYEN_BILGI)


def iptal(db_yolu: Path) -> None:
    """Bekleyen geri yüklemeyi kaldırır. Veritabanına ve yedeklere dokunmaz."""
    klasor = Path(db_yolu).parent
    (klasor / BEKLEYEN_BILGI).unlink(missing_ok=True)   # Önce bilgi: yarıda kalırsa "bekleyen yok" sayılır
    (klasor / BEKLEYEN_DB).unlink(missing_ok=True)


def son_sonuc(db_yolu: Path) -> dict | None:
    """Son açılışta yapılan geri yüklemenin sonucu."""
    return _json_oku(Path(db_yolu).parent / SONUC)


def hazirla(db_yolu: Path, yedek_klasoru: Path, ad: str, simdi: float) -> dict:
    """Seçilen yedeği denetleyip "bekleyen" olarak kenara koyar. Veritabanı DEĞİŞMEZ.

    Bir sorun çıkarsa GeriYuklemeHatasi. Yedek denetimden geçmezse önceden bekleyen istek de kalır.
    """
    kaynak = yedek_dosyasi(yedek_klasoru, ad)
    klasor = Path(db_yolu).parent
    gecici = klasor / (BEKLEYEN_DB + ".yaziliyor")
    try:
        gecici.unlink(missing_ok=True)
        denetle(kaynak)
        _kopyala(_salt_okunur(kaynak), gecici)
        semayi_guncelle(gecici)   # Eski şemalı yedek, mevcut taşımalarla burada güncellenir
        denetle(gecici)
        iptal(db_yolu)
        os.replace(gecici, klasor / BEKLEYEN_DB)
        istek = {**_bilgi(kaynak), "istek": simdi}
        _json_yaz(klasor / BEKLEYEN_BILGI, istek)
        return istek
    except (OSError, sqlite3.Error, SemaHatasi) as hata:
        raise GeriYuklemeHatasi("Yedek hazırlanamadı; hiçbir şey değişmedi.") from hata
    finally:
        gecici.unlink(missing_ok=True)


# ======================================================================
#  2. adım: uygula (açılışta, takip ve web sunucusu başlamadan önce)
# ======================================================================
def _guvenlik_yedegi(db_yolu: Path, yedek_klasoru: Path, simdi: float) -> Path | None:
    """Şimdiki veritabanını, otomatik temizliğin silmediği bir adla yedekler."""
    if not db_yolu.exists():
        return None
    # Başka biri yazıyorsa burada hata alırız. Yarım kalmış bir işlem varsa SQLite geri alır.
    vt = sqlite3.connect(db_yolu, timeout=5, isolation_level=None)
    try:
        vt.execute("BEGIN EXCLUSIVE")
        vt.execute("COMMIT")
    finally:
        vt.close()
    yedek_klasoru.mkdir(parents=True, exist_ok=True)
    hedef = yedek_klasoru / f"heatmap-geri-yukleme-oncesi-{datetime.fromtimestamp(simdi):%Y-%m-%d-%H%M%S}.db"
    gecici = hedef.with_name(hedef.name + ".yaziliyor")
    try:
        _kopyala(sqlite3.connect(db_yolu, timeout=5), gecici)
        os.replace(gecici, hedef)
    finally:
        gecici.unlink(missing_ok=True)
    # Eski veritabanından kalan SQLite yan dosyaları yeni dosyaya uygulanmasın.
    for ek in ("-journal", "-wal", "-shm"):
        db_yolu.with_name(db_yolu.name + ek).unlink(missing_ok=True)
    return hedef


def mobil_isaretini_geri_al(durum_dosyasi: Path, son_kayit: float | None) -> None:
    """Tablet/telefon eşitlemesinin "buraya kadar çektim" işaretini yedeğin son kaydına çeker.

    Yoksa yedekten sonra gelmiş tablet oturumları bir daha çekilmezdi. Aynı oturumu yeniden
    çekmek zararsızdır (bkz. heatmap/mobil.py).
    """
    veri = _json_oku(Path(durum_dosyasi))
    if not veri or not isinstance(veri.get("kullanicilar"), dict):
        return
    for kayit in veri["kullanicilar"].values():
        if not isinstance(kayit, dict) or not isinstance(kayit.get("isaret"), (int, float)):
            continue
        if son_kayit is None:
            del kayit["isaret"]
        else:
            kayit["isaret"] = min(kayit["isaret"], son_kayit)
    _json_yaz(Path(durum_dosyasi), veri)


def uygula(db_yolu: Path, yedek_klasoru: Path, simdi: float, mobil_durum_dosyasi: Path | None = None) -> dict | None:
    """Bekleyen geri yükleme varsa uygular ve sonucunu döndürür (yoksa None).

    Veritabanını değiştiren tek işlem en sondaki os.replace'tir; ondan önce ne olursa olsun
    eski veri yerinde kalır. Başarısız olursa istek iptal edilir (her açılışta yeniden denenmez).
    """
    db_yolu, yedek_klasoru = Path(db_yolu), Path(yedek_klasoru)
    istek = bekleyen(db_yolu)
    if istek is None:
        iptal(db_yolu)   # Yarıda kalmış artıklar
        return None
    hazir = db_yolu.parent / BEKLEYEN_DB
    sonuc = {"ad": istek.get("ad"), "tur": istek.get("tur"), "zaman": istek.get("zaman"), "uygulandi": simdi}
    try:
        denetle(hazir)
        _guvenlik_yedegi(db_yolu, yedek_klasoru, simdi)
        if mobil_durum_dosyasi is not None:
            son_kayit = max((bit for _bas, bit in _araliklar(hazir)), default=None)
            mobil_isaretini_geri_al(mobil_durum_dosyasi, son_kayit)
        os.replace(hazir, db_yolu)
        sonuc["tamam"] = True
    except (OSError, sqlite3.Error, GeriYuklemeHatasi) as hata:
        sonuc["tamam"] = False
        sonuc["hata"] = (str(hata) if isinstance(hata, GeriYuklemeHatasi)
                         else "Dosyalar yazılamadı ya da veritabanı başka bir program tarafından kullanılıyor.")
    try:
        iptal(db_yolu)
        _json_yaz(db_yolu.parent / SONUC, sonuc)
    except OSError as hata:
        print(f"UYARI: geri yükleme sonucu yazılamadı ({hata}).", flush=True)
    return sonuc
