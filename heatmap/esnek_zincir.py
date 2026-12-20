"""Esnek Zincir motoru: Tam / Bronz / Mazeret (Hasta-Tatil) / Gümüş Kalkan.

CheckPaper esnek zincir felsefesiyle uyumlu saf hesap motorudur:
  * tam     : ders_sn >= hedef_sn -> zinciri +1 uzatır, 7'lik tam halka sayacını +1 artırır.
  * bronz   : ders_sn >= kurtarma_sn (varsayılan 30 dk) -> zinciri +1 uzatır, 7'lik tam sayacını sıfırlar.
  * mazeret : 'hasta' veya 'tatil' işaretlenmiş ve tam/bronz tutmamış gün -> NÖTR:
              zinciri kırmaz, uzatmaz ve 7'lik tam halka kalkan sayacını SIFIRLAMAZ.
  * kalkan  : elde gümüş kalkan hakkı varken (veya manuel kalkan kaydıyla) kurtarılan boş gün ->
              zinciri korur (kırmaz), 1 kalkan hakkı harcar, 7'lik tam sayacını sıfırlar.
  * bos     : çalışma ve koruma yok -> geçmiş günde zinciri kırar; devam eden bugünde kırmaz.

Kalkan kazanımı: kesintisiz her 7 'tam' halka 1 gümüş kalkan kazandırır (tavan 2).
Zaman dışarıdan `bugun_tarih: date` ve isteğe bağlı `simdi: float | None` olarak verilir.
"""

from datetime import date, timedelta

from heatmap.ozet import GUN_ADLARI

KALKAN_ICIN_TAM_GUN = 7
EN_FAZLA_KALKAN = 2
VARSAYILAN_KURTARMA_SN = 30 * 60
MAZERET_TURLERI = ("hasta", "tatil")

KILOMETRE_TASLARI = [
    (60, "efsane", "Efsane", 100),
    (30, "altin", "Altın", 60),
    (14, "gumus", "Gümüş", 30),
    (7, "turkuaz", "Haftalık", 14),
    (0, "zumrut", "Başlangıç", 7),
]


def esnek_kilometre_tasi(uzunluk: int) -> dict:
    """Zincir uzunluğuna göre kademe unvanı ve sıradaki kilometre taşı hedefi."""
    uzunluk = max(0, int(uzunluk))
    for esik, kod, ad, sonraki in KILOMETRE_TASLARI:
        if uzunluk >= esik:
            if uzunluk >= 100:
                sonraki = 365
            return {
                "kod": kod,
                "ad": ad,
                "sonraki": sonraki,
                "kalan": max(0, sonraki - uzunluk),
            }
    return {"kod": "zumrut", "ad": "Başlangıç", "sonraki": 7, "kalan": 7}


def _mazeret_coz(mazeretler: dict | None, tarih: str) -> tuple[str | None, str]:
    if not mazeretler or tarih not in mazeretler:
        return None, ""
    kayit = mazeretler[tarih]
    if isinstance(kayit, str):
        tur = kayit.strip().lower()
        return (tur, "") if tur in MAZERET_TURLERI else (None, "")
    if isinstance(kayit, dict):
        tur = str(kayit.get("tur") or "").strip().lower()
        not_metni = str(kayit.get("not_metni") or kayit.get("not") or "").strip()
        return (tur, not_metni) if tur in MAZERET_TURLERI else (None, "")
    return None, ""


def _manuel_kalkan_mi(manuel_kalkanlar: set[str] | dict[str, str] | None, tarih: str) -> bool:
    if not manuel_kalkanlar:
        return False
    if isinstance(manuel_kalkanlar, dict):
        return manuel_kalkanlar.get(tarih) == "kalkan"
    return tarih in manuel_kalkanlar


def esnek_zincir_hesapla(
    gunluk_sureler: list[dict],
    hedef_sn: int,
    bugun_tarih: date,
    kurtarma_sn: int = VARSAYILAN_KURTARMA_SN,
    mazeretler: dict[str, dict | str] | None = None,
    manuel_kalkanlar: set[str] | dict[str, str] | None = None,
    otomatik_kalkan: bool = True,
    gorunen_gun: int = 14,
    simdi: float | None = None,
) -> dict:
    """Kronolojik gün listesi üzerinden esnek zincir, kalkan ve mazeret durumunu hesaplar.

    Saf işlevdir; saat okumaz (`bugun_tarih` ve isteğe bağlı `simdi` parametre olarak verilir).
    """
    _ = simdi  # Saf zaman arayüzü uyumluluğu
    bugun_str = bugun_tarih.isoformat()
    sirali = sorted(
        (g for g in gunluk_sureler if str(g.get("tarih", "")) <= bugun_str),
        key=lambda g: str(g["tarih"]),
    )

    mevcut_seri = 0
    en_uzun_seri = 0
    tam_blok = 0
    kalkan_hakki = 0
    kullanilan_kalkan = 0

    tam_sayisi = 0
    bronz_sayisi = 0
    mazeret_sayisi = 0
    kalkan_sayisi = 0

    durumlar: list[dict] = []

    for g in sirali:
        tarih = str(g["tarih"])
        sn = max(0, int(round(g.get("ders_sn", 0))))
        mazeret_tur, mazeret_not = _mazeret_coz(mazeretler, tarih)
        manuel_kalkan = _manuel_kalkan_mi(manuel_kalkanlar, tarih)
        bugun_mu = tarih == bugun_str

        if hedef_sn > 0 and sn >= hedef_sn:
            tur = "tam"
            mevcut_seri += 1
            tam_blok += 1
            tam_sayisi += 1
            if tam_blok % KALKAN_ICIN_TAM_GUN == 0:
                kalkan_hakki = min(EN_FAZLA_KALKAN, kalkan_hakki + 1)
        elif kurtarma_sn > 0 and sn >= kurtarma_sn:
            tur = "bronz"
            mevcut_seri += 1
            tam_blok = 0
            bronz_sayisi += 1
        elif mazeret_tur is not None:
            # Nötr gün: zinciri kırmaz, uzatmaz, 7'lik tam halka kalkan sayacını sıfırlamaz.
            tur = "mazeret"
            mazeret_sayisi += 1
        elif manuel_kalkan:
            tur = "kalkan"
            tam_blok = 0
            kalkan_hakki = max(0, kalkan_hakki - 1)
            kullanilan_kalkan += 1
            kalkan_sayisi += 1
        elif otomatik_kalkan and (not bugun_mu) and kalkan_hakki > 0 and mevcut_seri > 0:
            tur = "kalkan"
            tam_blok = 0
            kalkan_hakki -= 1
            kullanilan_kalkan += 1
            kalkan_sayisi += 1
        else:
            tur = "bos"
            if not bugun_mu:
                # Geçmiş boş gün zinciri ve 7'lik tam halka sayacını sıfırlar; devam eden bugün kırmaz.
                mevcut_seri = 0
                tam_blok = 0

        en_uzun_seri = max(en_uzun_seri, mevcut_seri)
        durumlar.append({
            "tarih": tarih,
            "ders_sn": sn,
            "tur": tur,
            "mazeret_tur": mazeret_tur,
            "mazeret_not": mazeret_not,
            "bugun": bugun_mu,
        })

    sonraki_kalkana_kalan = KALKAN_ICIN_TAM_GUN - (tam_blok % KALKAN_ICIN_TAM_GUN)

    son_dilim = durumlar[-max(1, gorunen_gun):] if durumlar else []
    halkalar = []
    for kayit in son_dilim:
        d = date.fromisoformat(kayit["tarih"])
        halkalar.append({
            **kayit,
            "gun_adi": GUN_ADLARI[d.weekday()],
            "gun_no": d.day,
        })

    bugun_kaydi = durumlar[-1] if durumlar and durumlar[-1]["bugun"] else {
        "tarih": bugun_str,
        "ders_sn": 0,
        "tur": "bos",
        "mazeret_tur": None,
        "mazeret_not": "",
        "bugun": True,
    }

    return {
        "bugun": bugun_str,
        "hedef_sn": hedef_sn,
        "kurtarma_sn": kurtarma_sn,
        "zincir_uzunlugu": mevcut_seri,
        "mevcut_seri": mevcut_seri,
        "en_uzun_seri": en_uzun_seri,
        "kilometre_tasi": esnek_kilometre_tasi(mevcut_seri),
        "kalkan_hakki": kalkan_hakki,
        "en_fazla_kalkan": EN_FAZLA_KALKAN,
        "kullanilan_kalkan": kullanilan_kalkan,
        "sonraki_kalkana_kalan": sonraki_kalkana_kalan,
        "tam_blok_sayaci": tam_blok,
        "tam_sayisi": tam_sayisi,
        "bronz_sayisi": bronz_sayisi,
        "mazeret_sayisi": mazeret_sayisi,
        "kalkan_sayisi": kalkan_sayisi,
        "bugun_durumu": bugun_kaydi,
        "gunler": halkalar,
    }


def depo_esnek_zincir(
    depo,
    hedef_sn: int,
    bugun: date,
    kurtarma_sn: int = VARSAYILAN_KURTARMA_SN,
    otomatik_kalkan: bool = True,
    gorunen_gun: int = 14,
    simdi: float | None = None,
) -> dict:
    """Depo üzerinden son 365 gün verisini çekerek esnek zincir durumunu hesaplar."""
    ilk_gun = bugun - timedelta(days=365)
    gunler = depo.gunluk_sureler(ilk_gun, bugun)
    mazeretler = depo.mazeret_gunleri_getir(ilk_gun, bugun)
    halkalar = depo.zincir_halkalari_getir(ilk_gun, bugun)
    return esnek_zincir_hesapla(
        gunluk_sureler=gunler,
        hedef_sn=hedef_sn,
        bugun_tarih=bugun,
        kurtarma_sn=kurtarma_sn,
        mazeretler=mazeretler,
        manuel_kalkanlar=halkalar,
        otomatik_kalkan=otomatik_kalkan,
        gorunen_gun=gorunen_gun,
        simdi=simdi,
    )
