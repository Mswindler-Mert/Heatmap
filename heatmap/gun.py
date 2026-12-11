"""Gün sınırı: "bir gün" ne zaman başlar ve biter? (tek tanım)

Varsayılan olarak gün gece yarısı (00:00) başlar. Gece geç saate kadar çalışanlar için
`[hedef] gun_baslangici = "04:00"` yapılırsa gece 02:30'daki çalışma ÖNCEKİ günün sayılır:
"gün" 04:00'te başlayıp ertesi gün 04:00'te biter.

Bu dosyadaki işlevler SAFTIR: şu anki saati kendileri okumaz, hep parametre olarak alırlar
(testler günün hangi saatinde çalışırsa çalışsın aynı sonucu versin diye). Programın geri kalanı
"gün" kavramını yalnızca buradan (ve onu saran `Depo.gun_araligi` / `Depo.bugun`) öğrenir;
başka yerde `date.today()` ya da "00:00'da böl" gibi elle gün hesabı yapılmamalı
(bunu tests/test_gun.py içindeki bekçi test denetler).

Saat dilimi: sistemin yerel saati (naive datetime) kullanılır.
"""

import re
from datetime import date, datetime, time, timedelta

GUN_BASLANGICI_VARSAYILAN = "00:00"
GUN_BASLANGICI_EN_GEC = time(12, 0)   # Gün sınırı en fazla öğlen 12:00 olabilir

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


def gunlere_bol(bas: float, bit: float, gb: time) -> list[tuple[date, float, float]]:
    """[bas, bit) aralığını günlere böler: [(gün, parça_başı, parça_sonu), ...] (eskiden yeniye)."""
    parcalar: list[tuple[date, float, float]] = []
    if bit <= bas:
        return parcalar
    gun = gun_anahtari(datetime.fromtimestamp(bas), gb)
    while bas < bit:
        _, gun_sonu = gun_araligi(gun, gb)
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


def ayardan_oku(ayarlar: dict) -> time:
    """Ayar sözlüğündeki [hedef] gun_baslangici değerini okur; yoksa ya da geçersizse 00:00 (eski davranış)."""
    try:
        return gun_baslangici_coz(ayarlar.get("hedef", {}).get("gun_baslangici", GUN_BASLANGICI_VARSAYILAN))
    except ValueError:
        return time(0, 0)
