"""Gün sınırı: "bir gün" ne zaman başlar ve biter? (tek tanım)

Varsayılan olarak gün gece yarısı (00:00) başlar. Gece geç saate kadar çalışanlar için
`[hedef] gun_baslangici = "04:00"` yapılırsa gece 02:30'daki çalışma ÖNCEKİ günün sayılır:
"gün" 04:00'te başlayıp ertesi gün 04:00'te biter.

Bu dosyadaki işlevler SAFTIR: şu anki saati kendileri okumaz, hep parametre olarak alırlar
(testler günün hangi saatinde çalışırsa çalışsın aynı sonucu versin diye). Programın geri kalanı
"gün" kavramını yalnızca buradan (ve onu saran `Depo.gun_araligi` / `Depo.bugun`) öğrenir;
başka yerde `date.today()` ya da "00:00'da böl" gibi elle gün hesabı yapılmamalı
(bunu tests/test_gun.py içindeki bekçi test denetler).

Gece taşması (`[hedef] gece_tasmasi_baslangic`, varsayılan kapalı): 04:00'ü kesintisiz geçen çalışma
bloğu başladığı güne yazılır. Oturumlara gün etiketi konmaz; yalnızca o gecenin ÇALIŞMA SINIRI
kayar: sınırdan önce başlayan ders, en çok 45 dk aralarla sürüyorsa sınır zincirin sonuna, en geç
07:00'ye gider. Dünün çalışması orada biter, bugününki orada başlar; hiçbir dakika kaybolmaz.
Aynı kural CheckPaper'da da var (packages/core/src/tasma.ts, Android GeceTasmasi.kt); üçü de
tests/tasma_vakalari.json ile sınanır. Kural değişirse üçü ve vaka dosyası birlikte değişir.

Saat dilimi: sistemin yerel saati (naive datetime) kullanılır.
"""

import math
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta

GUN_BASLANGICI_VARSAYILAN = "00:00"
GUN_BASLANGICI_EN_GEC = time(12, 0)   # Gün sınırı en fazla öğlen 12:00 olabilir

TASMA_EN_COK_ARA_DK = 45       # İki ders arasında bloğu koparmayan en uzun boşluk (dahil)
TASMA_TAVANI = time(7, 0)      # Çalışma sınırının kayabileceği en geç duvar saati
# Taşan gecede CheckPaper'a açık oturumu gönderme penceresinin iki yanındaki pay (bkz. gece_penceresine_kalan_sn)
TASMA_GONDERIM_PAYI_SN = 15 * 60

_SAAT_BICIMI = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def gun_baslangici_coz(deger: "str | time") -> time:
    """"04:00" (ya da `time`) -> gün sınırı. Biçim yanlışsa ya da 00:00-12:00 dışındaysa ValueError."""
    if isinstance(deger, time):
        sonuc = deger.replace(second=0, microsecond=0, tzinfo=None)
    else:
        eslesme = _SAAT_BICIMI.fullmatch(str(deger).strip())
        if not eslesme:
            raise ValueError("Gün başlangıcı SS:DD biçiminde olmalı (örn. 04:00).")
        sonuc = time(int(eslesme.group(1)), int(eslesme.group(2)))
    if sonuc > GUN_BASLANGICI_EN_GEC:
        raise ValueError("Gün başlangıcı 00:00 ile 12:00 arasında olmalı.")
    return sonuc


def gun_baslangici_metni(gb: time) -> str:
    """time(4, 0) -> "04:00" (arayüz ve ayar dosyası için)."""
    return f"{gb.hour:02d}:{gb.minute:02d}"


def gun_baslangici_dk(gb: time) -> int:
    """Gün sınırı, gece yarısından itibaren dakika olarak (04:00 -> 240). Arayüzdeki zaman şeridi kullanır."""
    return gb.hour * 60 + gb.minute


def gun_anahtari(zaman: datetime, gb: time) -> date:
    """Bu anın ait olduğu "gün". gb = 04:00 ise 02:30 -> bir önceki günün tarihi, 04:30 -> aynı gün."""
    return (zaman - timedelta(hours=gb.hour, minutes=gb.minute)).date()


def bugunun_gunu(simdi: "float | datetime", gb: time) -> date:
    """Şu anın (epoch saniyesi ya da datetime) ait olduğu gün."""
    an = simdi if isinstance(simdi, datetime) else datetime.fromtimestamp(simdi)
    return gun_anahtari(an, gb)


def takvim_gunu(simdi: "float | datetime") -> date:
    """Gün sınırı ayarından BAĞIMSIZ takvim günü (00:00'da değişir).

    Yalnızca bulutun ortak tanımı için kullanılır: arkadaşların gun_baslangici ayarı farklı olabileceğinden
    buluta giden günlük özetler ve yarış pencereleri herkes için takvim gece yarısına göre hesaplanır.
    """
    return bugunun_gunu(simdi, time(0, 0))


def gun_araligi(gun: date, gb: time) -> tuple[float, float]:
    """`gun` gününün [başlangıç, bitiş) aralığı, epoch saniyesi olarak.

    Sınır, takvim günü eklenerek bulunur (24 saat eklenerek değil); böylece yaz/kış saati
    geçişi olan ülkelerde de gün sınırı hep aynı duvar saatine denk gelir.
    """
    bas = datetime.combine(gun, gb)
    bit = datetime.combine(gun + timedelta(days=1), gb)
    return bas.timestamp(), bit.timestamp()


def gunlere_bol(bas: float, bit: float, gb: time,
                kaymalar: "Mapping[date, float] | None" = None) -> list[tuple[date, float, float]]:
    """[bas, bit) aralığını günlere böler: [(gün, parça_başı, parça_sonu), ...] (eskiden yeniye).

    kaymalar: gece taşmasıyla sınırı ileri kayan günler (bkz. tasma_kaymalari); yoksa saat sınırı.
    """
    kaymalar = kaymalar or {}
    parcalar: list[tuple[date, float, float]] = []
    if bit <= bas:
        return parcalar
    gun = gun_anahtari(datetime.fromtimestamp(bas), gb)
    if gun in kaymalar and bas < kaymalar[gun]:
        gun -= timedelta(days=1)   # Saate göre yeni gün, ama dünün gece bloğu hâlâ sürüyordu
    while bas < bit:
        gun_sonu = calisma_siniri(gun + timedelta(days=1), gb, kaymalar)
        parca_sonu = min(bit, gun_sonu)
        parcalar.append((gun, bas, parca_sonu))
        bas = parca_sonu
        gun += timedelta(days=1)
    return parcalar


def duvar_saati_zamani(gun: date, saat: int, dakika: int, gb: time) -> float:
    """`gun` gününün içinde duvar saati SS:DD'nin epoch karşılığı.

    Gün sınırından ÖNCEKİ saatler günün ertesi takvim gününe düşer: gb = 04:00 iken 14 Aralık günü için
    "02:30", 15 Aralık 02:30'dur (o gece hâlâ 14 Aralık günüdür).
    """
    takvim = gun + timedelta(days=1) if time(saat, dakika) < gb else gun
    return datetime.combine(takvim, time(saat, dakika)).timestamp()


# ---------------------------------------------------------------------------
#  Gece taşması (saf işlevler; dersler = [(başlangıç, bitiş), ...] epoch saniyesi)
# ---------------------------------------------------------------------------
def tasma_tarihi_coz(deger: "str | date | None") -> "date | None":
    """"2026-12-28" -> date; boş ya da None -> None (kural kapalı). Biçim yanlışsa ValueError."""
    if deger is None or (isinstance(deger, str) and not deger.strip()):
        return None
    if isinstance(deger, datetime):
        return deger.date()
    if isinstance(deger, date):   # TOML'da tırnaksız yazılmış tarih
        return deger
    metin = str(deger).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", metin):
        raise ValueError("Tarih YYYY-AA-GG biçiminde olmalı (örn. 2026-12-28).")
    try:
        return date.fromisoformat(metin)
    except ValueError as hata:
        raise ValueError("Geçerli bir tarih olmalı (örn. 2026-12-28).") from hata


def tasma_etkin_mi(gun: date, gb: time, tasma_baslangic: "date | None") -> bool:
    """Kural `gun` gününün gecesinde geçerli mi? 00:00 sınırında (takvim günü) hiçbir zaman değil."""
    return tasma_baslangic is not None and gun >= tasma_baslangic and time(0, 0) < gb < TASMA_TAVANI


def tasma_arama_penceresi(gun: date, gb: time) -> tuple[float, float]:
    """`gun` gününün sınırını etkileyebilecek dersler: bitişi ilk değerden sonra, başı ikinciden önce."""
    sinir = datetime.combine(gun, gb).timestamp()
    return sinir - (TASMA_EN_COK_ARA_DK + 1) * 60, datetime.combine(gun, TASMA_TAVANI).timestamp()


def _ara_kisa_mi(onceki_bitis: float, sonraki_baslangic: float) -> bool:
    """Boşluk en çok 45 dk mı? CheckPaper'a tam saniye gittiği için burada da tam saniyeyle ölçülür."""
    ara = math.floor(sonraki_baslangic + 0.5) - math.floor(onceki_bitis + 0.5)
    return ara <= TASMA_EN_COK_ARA_DK * 60


def _zincir_sonu(dersler: Iterable[tuple[float, float]], sinir: float,
                 simdi: float = math.inf) -> "float | None":
    """Sınırdan önce başlamış derse kısa aralarla bağlanan zincirin sonu; öyle bir ders yoksa None."""
    son: float | None = None
    for bas, bit in sorted(dersler):
        if bas >= simdi:
            break
        if bas < sinir:
            son = max(son if son is not None else -math.inf, min(bit, simdi))
        elif son is None or not _ara_kisa_mi(son, bas):
            break
        else:
            son = max(son, min(bit, simdi))
    return son


def tasma_kaymalari(dersler: Iterable[tuple[float, float]], ilk_gun: date, son_gun: date, gb: time,
                    tasma_baslangic: "date | None") -> dict[date, float]:
    """[ilk_gun, son_gun] içinde çalışma sınırı ileri kayan günler: {gün: kaymış sınır (epoch)}."""
    gunluk: dict[date, list[tuple[float, float]]] = {}
    for bas, bit in dersler:
        if bit <= bas:
            continue
        # Bir ders en fazla değdiği takvim günlerinin (ve 45 dk sonrasının) sınırını etkiler.
        gun = max(ilk_gun, datetime.fromtimestamp(bas).date())
        son = min(son_gun, datetime.fromtimestamp(bit + (TASMA_EN_COK_ARA_DK + 1) * 60).date())
        while gun <= son:
            en_erken_bitis, en_gec_bas = tasma_arama_penceresi(gun, gb)
            if bit > en_erken_bitis and bas < en_gec_bas and tasma_etkin_mi(gun - timedelta(days=1), gb, tasma_baslangic):
                gunluk.setdefault(gun, []).append((bas, bit))
            gun += timedelta(days=1)

    kaymalar: dict[date, float] = {}
    for gun, gunun_dersleri in gunluk.items():
        sinir = datetime.combine(gun, gb).timestamp()
        son_an = _zincir_sonu(gunun_dersleri, sinir)
        if son_an is not None and son_an > sinir:
            kaymalar[gun] = min(son_an, datetime.combine(gun, TASMA_TAVANI).timestamp())
    return kaymalar


def calisma_siniri(gun: date, gb: time, kaymalar: "Mapping[date, float]") -> float:
    """`gun` gününün çalışma başlangıcı = bir önceki günün çalışma bitişi."""
    return kaymalar[gun] if gun in kaymalar else datetime.combine(gun, gb).timestamp()


def aktif_gun(simdi: float, gb: time, dersler: Iterable[tuple[float, float]],
              tasma_baslangic: "date | None") -> date:
    """Ekranın gösterdiği gün: gece bloğu sürüyorsa (son dersten beri <= 45 dk, saat < 07:00) hâlâ dün."""
    saat_gunu = bugunun_gunu(simdi, gb)
    dun = saat_gunu - timedelta(days=1)
    if not tasma_etkin_mi(dun, gb, tasma_baslangic):
        return saat_gunu
    if simdi >= datetime.combine(saat_gunu, TASMA_TAVANI).timestamp():
        return saat_gunu
    son = _zincir_sonu(dersler, datetime.combine(saat_gunu, gb).timestamp(), simdi)
    return dun if son is not None and _ara_kisa_mi(son, simdi) else saat_gunu


def gece_penceresine_kalan_sn(simdi: float, gb: time, tasma_baslangic: "date | None") -> "float | None":
    """Taşma gecesinin gönderim penceresine (gün sınırı - 15 dk .. 07:00 + 15 dk) kalan süre.

    0 = şu an penceredeyiz; None = kural kapalı ya da sıradaki gecede geçerli değil. Bu pencerede
    açık çalışma bloğu CheckPaper'a kapanması beklenmeden gönderilir (bkz. checkpaper.py).
    """
    gun = takvim_gunu(simdi + TASMA_GONDERIM_PAYI_SN)
    if simdi >= datetime.combine(gun, TASMA_TAVANI).timestamp() + TASMA_GONDERIM_PAYI_SN:
        gun += timedelta(days=1)
    if not tasma_etkin_mi(gun - timedelta(days=1), gb, tasma_baslangic):
        return None
    return max(0.0, datetime.combine(gun, gb).timestamp() - TASMA_GONDERIM_PAYI_SN - simdi)


def ayardan_tasma_oku(ayarlar: dict) -> "date | None":
    """[hedef] gece_tasmasi_baslangic; yoksa, boşsa ya da geçersizse None (kapalı)."""
    try:
        return tasma_tarihi_coz(ayarlar.get("hedef", {}).get("gece_tasmasi_baslangic"))
    except ValueError:
        return None


def ayardan_oku(ayarlar: dict) -> time:
    """Ayar sözlüğündeki [hedef] gun_baslangici değerini okur; yoksa ya da geçersizse 00:00 (eski davranış)."""
    try:
        return gun_baslangici_coz(ayarlar.get("hedef", {}).get("gun_baslangici", GUN_BASLANGICI_VARSAYILAN))
    except ValueError:
        return time(0, 0)
