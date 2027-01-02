"""Paylaşım kartı: özeti 1080x1920 (Instagram hikâyesi) PNG olarak çizer.

Dört kart türü var:
    gunluk   : bir gün; haftanın 7 günü çubuk grafik
    haftalik : bir hafta; aynı çubuk grafik
    aylik    : bir ay; takvim biçiminde ısı haritası
    yillik   : son 12 ay; her satır bir ay, her kare bir gün (ısı haritası)

Beş tema seçeneği var (arayüz temalarıyla birebir uyumlu):
    gece     : Gece Mürekkebi (sıcak kömür & zümrüt)
    kagit    : Sıcak Kâğıt (göz yormayan parşömen & espresso mürekkep)
    orman    : Orman & Yosun (derin çam yeşili & kehribar)
    karbon   : Karbon & Ateş (mat karbon & Strava turuncusu)
    gruvbox  : Retro Amber (klasik sıcak Gruvbox paleti)

İki adım var:
    kart_verisi(...) -> kartta görünecek HER ŞEYİ içeren sade bir sözlük
    kart_ciz(veri)   -> o sözlükten PNG üretir

--------------------------------------------------------------------
GİZLİLİK: Kart başkalarıyla paylaşılır. Bu yüzden kart_verisi() içine
pencere başlığı, sekme başlığı ya da video adı ASLA girmez. Uygulama ve
site adları yalnızca Adlandirici.etiket() üzerinden gelir; o da sadece
ayar dosyasındaki adları döndürür. kart_ciz() veritabanına hiç erişmez,
yani veride olmayan bir şeyi çizmesi mümkün değildir.
(tests/test_kart.py bunu kontrol eder.)
--------------------------------------------------------------------

YERLEŞİM: Instagram hikâyede üstteki ~250 ve alttaki ~250 pikseli kendi
düğmeleriyle örter. Bu yüzden bütün içerik GUVENLI_UST..GUVENLI_ALT
arasına yerleştirildi; o bantların dışında yalnızca zemin ve küçük imza var.
"""

import calendar
import io
import os
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from heatmap.depo import Depo
from heatmap.ozet import GUN_ADLARI, Adlandirici, en_uzun_seri, seri_hesapla, seviye

GENISLIK, YUKSEKLIK = 1080, 1920
KENAR = 84                     # Sağ/sol boşluk
GUVENLI_UST, GUVENLI_ALT = 250, 1670
EN_COK_KAC_UYGULAMA = 4
KART_TURLERI = ("gunluk", "haftalik", "aylik", "yillik")
KART_TEMALARI = ("sehir", "gece", "kagit", "orman", "karbon", "gruvbox")

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
         "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
AY_KISA = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
UZUN_GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
TUR_ETIKETI = {"gunluk": "GÜNLÜK ÖZET", "haftalik": "HAFTALIK ÖZET",
               "aylik": "AYLIK ÖZET", "yillik": "YILLIK ÖZET"}

# Tema paletleri (arayüzdeki CSS değişkenlerinin PNG karşılıkları)
_TEMALAR: dict[str, dict] = {
    "sehir": {
        "zemin_ust": (18, 48, 90),
        "zemin_alt": (6, 23, 46),
        "parilti_1": (255, 207, 63, 26),
        "parilti_2": (255, 122, 107, 18),
        "nokta": (127, 166, 216, 20),
        "kutu_dolgu": (10, 31, 61, 235),
        "kutu_cizgi": (36, 80, 140, 255),
        "kutu_golge": (4, 16, 31, 190),
        "yazi": (255, 255, 255),
        "soluk": (195, 214, 240),
        "vurgu": (255, 207, 63),
        "vurgu_ikincil": (255, 122, 107),
        "pasif_cubuk": (31, 69, 119, 255),
        "ray": (7, 26, 51, 255),
        "hedef_cizgi": (195, 214, 240, 110),
        "gelecek_cizgi": (47, 95, 156, 255),
        "seviye": {
            0: (31, 69, 119, 255),
            1: (140, 106, 53, 255),
            2: (217, 154, 30, 255),
            3: (255, 207, 63, 255),
            4: (255, 243, 196, 255),
        },
        "dolu_hucre_yazi": (27, 20, 0),
    },
    "gece": {
        "zemin_ust": (25, 23, 20),
        "zemin_alt": (15, 14, 12),
        "parilti_1": (16, 185, 129, 56),
        "parilti_2": (249, 115, 22, 34),
        "nokta": (235, 228, 216, 15),
        "kutu_dolgu": (35, 32, 28, 228),
        "kutu_cizgi": (74, 68, 59, 255),
        "kutu_golge": (8, 7, 6, 190),
        "yazi": (235, 228, 216),
        "soluk": (167, 158, 146),
        "vurgu": (52, 211, 153),
        "vurgu_ikincil": (249, 115, 22),
        "pasif_cubuk": (235, 228, 216, 38),
        "ray": (235, 228, 216, 26),
        "hedef_cizgi": (235, 228, 216, 82),
        "gelecek_cizgi": (235, 228, 216, 30),
        "seviye": {
            0: (235, 228, 216, 20),
            1: (16, 185, 129, 72),
            2: (16, 185, 129, 132),
            3: (16, 185, 129, 196),
            4: (52, 211, 153, 255),
        },
        "dolu_hucre_yazi": (10, 28, 22),
    },
    "kagit": {
        "zemin_ust": (229, 220, 204),
        "zemin_alt": (214, 203, 184),
        "parilti_1": (15, 118, 110, 26),
        "parilti_2": (194, 65, 12, 22),
        "nokta": (36, 31, 26, 24),
        "kutu_dolgu": (239, 232, 219, 238),
        "kutu_cizgi": (44, 38, 32, 230),
        "kutu_golge": (44, 38, 32, 65),
        "yazi": (36, 31, 26),
        "soluk": (96, 88, 78),
        "vurgu": (15, 118, 110),
        "vurgu_ikincil": (194, 65, 12),
        "pasif_cubuk": (36, 31, 26, 38),
        "ray": (36, 31, 26, 28),
        "hedef_cizgi": (36, 31, 26, 92),
        "gelecek_cizgi": (36, 31, 26, 36),
        "seviye": {
            0: (36, 31, 26, 20),
            1: (167, 215, 197, 255),
            2: (92, 184, 155, 255),
            3: (31, 138, 112, 255),
            4: (15, 92, 74, 255),
        },
        "dolu_hucre_yazi": (244, 239, 230),
    },
    "orman": {
        "zemin_ust": (20, 32, 27),
        "zemin_alt": (11, 18, 15),
        "parilti_1": (52, 211, 153, 55),
        "parilti_2": (234, 179, 8, 32),
        "nokta": (214, 232, 222, 15),
        "kutu_dolgu": (26, 42, 35, 230),
        "kutu_cizgi": (55, 84, 71, 255),
        "kutu_golge": (6, 11, 9, 195),
        "yazi": (223, 236, 229),
        "soluk": (144, 171, 160),
        "vurgu": (52, 211, 153),
        "vurgu_ikincil": (234, 179, 8),
        "pasif_cubuk": (214, 232, 222, 36),
        "ray": (214, 232, 222, 25),
        "hedef_cizgi": (214, 232, 222, 82),
        "gelecek_cizgi": (214, 232, 222, 30),
        "seviye": {
            0: (214, 232, 222, 20),
            1: (52, 211, 153, 68),
            2: (52, 211, 153, 128),
            3: (52, 211, 153, 192),
            4: (110, 231, 183, 255),
        },
        "dolu_hucre_yazi": (8, 26, 19),
    },
    "karbon": {
        "zemin_ust": (20, 20, 24),
        "zemin_alt": (10, 10, 12),
        "parilti_1": (255, 90, 31, 58),
        "parilti_2": (132, 204, 22, 30),
        "nokta": (255, 255, 255, 13),
        "kutu_dolgu": (27, 27, 33, 234),
        "kutu_cizgi": (56, 56, 66, 255),
        "kutu_golge": (0, 0, 0, 215),
        "yazi": (240, 240, 243),
        "soluk": (148, 148, 163),
        "vurgu": (255, 90, 31),
        "vurgu_ikincil": (163, 230, 53),
        "pasif_cubuk": (255, 255, 255, 36),
        "ray": (255, 255, 255, 24),
        "hedef_cizgi": (255, 255, 255, 82),
        "gelecek_cizgi": (255, 255, 255, 30),
        "seviye": {
            0: (255, 255, 255, 18),
            1: (255, 90, 31, 70),
            2: (255, 90, 31, 132),
            3: (255, 90, 31, 198),
            4: (255, 118, 68, 255),
        },
        "dolu_hucre_yazi": (24, 10, 6),
    },
    "gruvbox": {
        "zemin_ust": (36, 38, 39),
        "zemin_alt": (23, 25, 26),
        "parilti_1": (250, 189, 47, 50),
        "parilti_2": (184, 187, 38, 30),
        "nokta": (235, 219, 178, 15),
        "kutu_dolgu": (45, 43, 42, 234),
        "kutu_cizgi": (85, 77, 72, 255),
        "kutu_golge": (15, 16, 16, 205),
        "yazi": (235, 219, 178),
        "soluk": (168, 153, 132),
        "vurgu": (250, 189, 47),
        "vurgu_ikincil": (184, 187, 38),
        "pasif_cubuk": (235, 219, 178, 36),
        "ray": (235, 219, 178, 26),
        "hedef_cizgi": (235, 219, 178, 84),
        "gelecek_cizgi": (235, 219, 178, 30),
        "seviye": {
            0: (235, 219, 178, 20),
            1: (250, 189, 47, 68),
            2: (250, 189, 47, 128),
            3: (250, 189, 47, 194),
            4: (250, 189, 47, 255),
        },
        "dolu_hucre_yazi": (28, 22, 12),
    },
}

# Bölümlerin dikey konumları (piksel). Hepsi güvenli alan (250..1670) içinde.
Y_UST = 262          # logo ve kart türü rozeti
Y_TARIH = 318
Y_SURE_ETIKET = 398
Y_SURE_TABAN = 582   # büyük rakamların taban çizgisi
Y_MOTIVASYON = 618
Y_KUTU = (692, 838)
Y_GRAFIK_KUTU = (868, 1272)
Y_BOLUM = 894        # orta kutunun başlığı (gün gün / takvim / son 12 ay)
Y_LISTE_BASLIK = 1304
Y_LISTE = 1352
LISTE_ADIMI = 74


def _palet_al(tema: str | None) -> dict:
    secim = (tema or "gece").strip().lower()
    if secim not in _TEMALAR:
        raise ValueError(f"Bilinmeyen kart teması: {tema}")
    return _TEMALAR[secim]


# =====================================================================
#  1. Veri
# =====================================================================
def _gunlere_seviye_ekle(gunler: list[dict], hedef_sn: int, bugun: date) -> list[dict]:
    """depo.gunluk_sureler() çıktısına seviye ve "gelecek" bilgisi ekler."""
    return [{
        "tarih": g["tarih"],
        "sure_sn": g["ders_sn"],
        "seviye": seviye(g["ders_sn"], hedef_sn),
        "gelecek": date.fromisoformat(g["tarih"]) > bugun,
    } for g in gunler]


def _araligi_belirle(tur: str, tarih: date) -> tuple[date, date]:
    """Kart türüne göre kapsanan ilk ve son gün."""
    if tur == "gunluk":
        return tarih, tarih
    if tur == "haftalik":
        pazartesi = tarih - timedelta(days=tarih.weekday())
        return pazartesi, pazartesi + timedelta(days=6)
    if tur == "aylik":
        son_gun = calendar.monthrange(tarih.year, tarih.month)[1]
        return tarih.replace(day=1), tarih.replace(day=son_gun)
    # yillik: tarihin ayı ve ondan önceki 11 ay
    ay_index = tarih.year * 12 + tarih.month - 1 - 11
    ilk = date(ay_index // 12, ay_index % 12 + 1, 1)
    son_gun = calendar.monthrange(tarih.year, tarih.month)[1]
    return ilk, tarih.replace(day=son_gun)


def _tarih_metni(tur: str, ilk: date, son: date, tarih: date) -> str:
    if tur == "gunluk":
        return f"{tarih.day} {AYLAR[tarih.month - 1]} {tarih.year}, {UZUN_GUNLER[tarih.weekday()]}"
    if tur == "aylik":
        return f"{AYLAR[tarih.month - 1]} {tarih.year}"
    if tur == "yillik":
        return f"{AYLAR[ilk.month - 1]} {ilk.year} – {AYLAR[son.month - 1]} {son.year}"
    if ilk.month == son.month:
        return f"{ilk.day}–{son.day} {AYLAR[son.month - 1]} {son.year}"
    return f"{ilk.day} {AYLAR[ilk.month - 1]} – {son.day} {AYLAR[son.month - 1]} {son.year}"


def kart_verisi(depo: Depo, adlandirici: Adlandirici, hedef_sn: int, tur: str,
                tarih: date, bugun: date | None = None, uygulamalari_goster: bool = True,
                kategoriye_gore: bool = False, projeye_gore: bool = False) -> dict:
    """Kartta görünecek bütün bilgiyi toplar.

    tur   : "gunluk", "haftalik", "aylik" ya da "yillik"
    tarih : kartın ait olduğu gün (geçmiş bir gün de olabilir)
    bugun : gerçek bugün; bundan sonraki günler "henüz gelmedi" diye boş çizilir
    uygulamalari_goster: False ise kartta alt liste hiç yer almaz
    kategoriye_gore    : True ise liste uygulamalar yerine kategorilerden oluşur
    projeye_gore       : True ise liste ders ve proje etiketlerinden oluşur
    """
    if tur not in KART_TURLERI:
        raise ValueError(f"Bilinmeyen kart türü: {tur}")
    bugun = bugun or depo.bugun()
    ilk, son = _araligi_belirle(tur, tarih)
    gecmis_son = min(son, bugun)  # Sayılabilecek son gün

    # Toplam süre ve alt liste dökümü (yalnızca okunabilir adlar / etiketler; pencere başlığı YOK)
    bas, _ = depo.gun_araligi(ilk)
    _, bit = depo.gun_araligi(max(ilk, gecmis_son))
    uygulama_dokum = depo.uygulama_dokumu(bas, bit, adlandirici.etiket) if ilk <= bugun else []
    toplam = sum(d["sure_sn"] for d in uygulama_dokum)

    if projeye_gore:
        dokum = depo.proje_dokumu(bas, bit) if ilk <= bugun else []
        liste_basligi = "DERS VE PROJELER"
    elif kategoriye_gore:
        dokum = adlandirici.kategorilere_grupla(uygulama_dokum)
        liste_basligi = "KATEGORİLER"
    else:
        dokum = uygulama_dokum
        liste_basligi = "EN ÇOK ZAMAN GEÇENLER"

    liste_toplam = sum(d["sure_sn"] for d in dokum) or toplam
    en_cok = [
        {"ad": d["ad"], "sure_sn": d["sure_sn"], "oran": d["sure_sn"] / liste_toplam if liste_toplam else 0}
        for d in dokum[:EN_COK_KAC_UYGULAMA]
    ]

    veri = {
        "tur": tur,
        "tarih_metni": _tarih_metni(tur, ilk, son, tarih),
        "toplam_sn": toplam,
        "uygulamalar": en_cok if uygulamalari_goster else [],
        "uygulamalar_gizli": not uygulamalari_goster,
        "liste_basligi": liste_basligi,
        "seri_gun": seri_hesapla(depo, hedef_sn, min(tarih, bugun)),
        "hedef_sn": hedef_sn,
    }

    if tur in ("gunluk", "haftalik"):
        pazartesi = tarih - timedelta(days=tarih.weekday())
        hafta = depo.gunluk_sureler(pazartesi, pazartesi + timedelta(days=6))
        gunler = []
        for sira, gun in enumerate(hafta):
            gun_tarihi = pazartesi + timedelta(days=sira)
            gunler.append({
                "ad": GUN_ADLARI[sira],
                "sure_sn": gun["ders_sn"],
                # Günlük kartta yalnızca o gün, haftalık kartta geçmiş bütün günler vurgulanır.
                "vurgulu": gun_tarihi == tarih if tur == "gunluk" else gun_tarihi <= bugun,
            })
        gecen = [g for sira, g in enumerate(gunler) if pazartesi + timedelta(days=sira) <= bugun]
        hafta_toplam = sum(g["sure_sn"] for g in gunler)
        en_iyi = max(gunler, key=lambda g: g["sure_sn"])
        veri.update({
            "gunler": gunler,
            "hafta_toplam_sn": hafta_toplam,
            "gunluk_ortalama_sn": round(hafta_toplam / len(gecen)) if gecen else 0,
            "en_iyi_gun": en_iyi["ad"] if en_iyi["sure_sn"] else "",
            "en_iyi_gun_sn": en_iyi["sure_sn"],
            "hedefe_ulasilan_gun": sum(1 for g in gunler if hedef_sn and g["sure_sn"] >= hedef_sn),
        })
        return veri

    # aylik / yillik: günlük ısı haritası
    gunler = _gunlere_seviye_ekle(depo.gunluk_sureler(ilk, son), hedef_sn, bugun)
    gecmis = [{"ders_sn": g["sure_sn"]} for g in gunler if not g["gelecek"]]
    aktif = sum(1 for g in gecmis if g["ders_sn"] > 0)
    veri.update({
        "aktif_gun": aktif,
        "gecen_gun": len(gecmis),
        "hedefe_ulasilan_gun": sum(1 for g in gecmis if hedef_sn and g["ders_sn"] >= hedef_sn),
        "en_uzun_seri": en_uzun_seri(gecmis, hedef_sn),
        "gunluk_ortalama_sn": round(toplam / len(gecmis)) if gecmis else 0,
    })
    if tur == "aylik":
        veri["takvim"] = {"ilk_hafta_gunu": ilk.weekday(), "secili_gun": tarih.day,
                          "gunler": [{**g, "gun": i + 1} for i, g in enumerate(gunler)]}
    else:
        aylar: list[dict] = []
        for g in gunler:  # Günleri aylara grupla: her ay kartta bir satır
            ay = int(g["tarih"][5:7])
            if not aylar or aylar[-1]["ay"] != ay:
                aylar.append({"ay": ay, "ad": AY_KISA[ay - 1], "gunler": []})
            aylar[-1]["gunler"].append(g)
        veri["aylar"] = aylar
    return veri


def _motivasyon(veri: dict) -> str:
    """Büyük sürenin altındaki tek satırlık cümle."""
    tur = veri["tur"]
    if veri["toplam_sn"] == 0:
        return "Yeni bir başlangıç için güzel bir gün." if tur == "gunluk" else "Bu dönemde henüz kayıt yok."
    if veri["seri_gun"] >= 2:
        return f"{veri['seri_gun']} gündür üst üste hedefte."
    if tur == "gunluk":
        if veri["hedef_sn"] and veri["toplam_sn"] >= veri["hedef_sn"]:
            return "Günlük hedef tamam."
    elif tur == "haftalik" and veri["hedefe_ulasilan_gun"]:
        return f"Bu hafta {veri['hedefe_ulasilan_gun']} gün hedefe ulaşıldı."
    elif tur == "aylik":
        return f"Bu ay {veri['aktif_gun']} gün aktif, {veri['hedefe_ulasilan_gun']} gün hedefte."
    elif tur == "yillik":
        return f"Son 12 ayda {veri['aktif_gun']} aktif gün."
    return "Her dakika sayılır."


# =====================================================================
#  2. Çizim yardımcıları
# =====================================================================
_YAZI_KLASORU = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
_YAZI_DOSYALARI = {"normal": "segoeui.ttf", "yari": "seguisb.ttf", "kalin": "segoeuib.ttf"}
_LINUX_YAZI_YOLLARI = {
    "normal": (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
    ),
    "yari": (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-SemiBold.ttf"),
    ),
    "kalin": (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
    ),
}


@lru_cache(maxsize=None)
def _yazi(boyut: int, agirlik: str = "normal"):
    """Windows Segoe UI veya Linux DejaVu/Liberation yazı tipini yükler; yoksa Pillow varsayılanına döner."""
    adaylar = [_YAZI_KLASORU / _YAZI_DOSYALARI[agirlik], *_LINUX_YAZI_YOLLARI.get(agirlik, ())]
    for yol in adaylar:
        if yol.exists():
            try:
                return ImageFont.truetype(str(yol), boyut)
            except OSError:
                continue
    return ImageFont.load_default(boyut)


def _sure_metni(sn: int) -> str:
    """5400 -> "1 sa 30 dk",  1500 -> "25 dk" """
    dakika = sn // 60
    if dakika < 60:
        return f"{dakika} dk"
    return f"{dakika // 60} sa {dakika % 60} dk" if dakika % 60 else f"{dakika // 60} sa"


def _kisa_sure(sn: int) -> str:
    """Grafik çubuklarının üstü için çok kısa biçim: "45dk", "2,5sa" """
    if sn < 60:
        return ""
    if sn < 3600:
        return f"{sn // 60}dk"
    return f"{sn / 3600:.1f}".replace(".", ",") + "sa"


def _aralikli_yazi(cizim, x: float, y: float, metin: str, yazi, renk, aralik: int = 6) -> None:
    """Harf aralığı açılmış küçük başlık yazısı (örn. "AKTİF SÜRE")."""
    for harf in metin:
        cizim.text((x, y), harf, font=yazi, fill=renk)
        x += cizim.textlength(harf, font=yazi) + aralik


def _aralikli_genislik(cizim, metin: str, yazi, aralik: int = 6) -> float:
    if not metin:
        return 0.0
    return sum(cizim.textlength(h, font=yazi) + aralik for h in metin) - aralik


def buyuk_harf(metin: str) -> str:
    """Türkçe kurallarıyla büyük harf: "çalışma" -> "ÇALIŞMA" (Python'un upper()'ı "i"yi "I" yapar)."""
    return metin.replace("i", "İ").replace("ı", "I").upper()


def _sigdir(cizim, metin: str, yazi, en_fazla: float) -> str:
    """Metin `en_fazla` pikselden genişse sonunu "…" ile keser."""
    if cizim.textlength(metin, font=yazi) <= en_fazla:
        return metin
    while metin and cizim.textlength(metin + "…", font=yazi) > en_fazla:
        metin = metin[:-1]
    return metin.rstrip() + "…"


def _cerceveli_kutu(c, kutu: tuple[float, float, float, float], palet: dict, yaricap: int = 26) -> None:
    """Arayüzdeki mürekkep gölgeli kart hissini veren dokulu kutu."""
    x1, y1, x2, y2 = kutu
    c.rounded_rectangle((x1 + 5, y1 + 5, x2 + 5, y2 + 5), radius=yaricap, fill=palet["kutu_golge"])
    c.rounded_rectangle(kutu, radius=yaricap, fill=palet["kutu_dolgu"], outline=palet["kutu_cizgi"], width=2)


def _zemin(palet: dict) -> Image.Image:
    """Temaya uygun geçişli zemin + köşe parıltıları + ince noktalı defter dokusu."""
    zemin = Image.new("RGB", (GENISLIK, YUKSEKLIK))
    cizim = ImageDraw.Draw(zemin)
    ust, alt = palet["zemin_ust"], palet["zemin_alt"]
    for y in range(YUKSEKLIK):
        oran = y / YUKSEKLIK
        cizim.line(
            [(0, y), (GENISLIK, y)],
            fill=tuple(round(u + (a - u) * oran) for u, a in zip(ust, alt, strict=True)),
        )

    # Köşe parıltılarını 1/4 boyutta çizip bulanıklaştırıyoruz.
    kucuk = Image.new("RGBA", (GENISLIK // 4, YUKSEKLIK // 4), (0, 0, 0, 0))
    k = ImageDraw.Draw(kucuk)
    k.ellipse((-70, 10, 175, 255), fill=palet["parilti_1"])
    k.ellipse((145, 275, 385, 505), fill=palet["parilti_2"])
    kucuk = kucuk.filter(ImageFilter.GaussianBlur(55))
    parilti = kucuk.resize((GENISLIK, YUKSEKLIK), Image.BILINEAR)

    birlesik = Image.alpha_composite(zemin.convert("RGBA"), parilti)
    # Arayüzle görsel bütünlük için çok hafif noktalı defter dokusu
    doku_katmani = Image.new("RGBA", (GENISLIK, YUKSEKLIK), (0, 0, 0, 0))
    doku = ImageDraw.Draw(doku_katmani)
    r, g, b, a = palet["nokta"]
    nokta_renk = (r, g, b, max(6, a // 2))
    for y in range(20, YUKSEKLIK, 32):
        for x in range(20, GENISLIK, 32):
            doku.rectangle((x, y, x + 1, y + 1), fill=nokta_renk)
    return Image.alpha_composite(birlesik, doku_katmani).convert("RGB")


# =====================================================================
#  3. Kartın bölümleri
# =====================================================================
def _ust_bolum(c, veri: dict, palet: dict) -> None:
    # Küçük halka logo + uygulama adı
    c.ellipse((KENAR, Y_UST, KENAR + 34, Y_UST + 34), fill=palet["vurgu"], outline=palet["kutu_cizgi"], width=2)
    c.ellipse((KENAR + 10, Y_UST + 10, KENAR + 24, Y_UST + 24), fill=palet["zemin_ust"])
    ust_metin = buyuk_harf((veri.get("ust_metin") or "Heatmap").strip())[:22]
    _aralikli_yazi(c, KENAR + 50, Y_UST - 1, ust_metin, _yazi(27, "kalin"), palet["yazi"], aralik=5)

    # Sağ üstte çerçeveli tür rozeti (örn. GÜNLÜK ÖZET)
    etiket = TUR_ETIKETI[veri["tur"]]
    yazi = _yazi(22, "yari")
    genislik = _aralikli_genislik(c, etiket, yazi, aralik=4)
    rozet_sol = GENISLIK - KENAR - genislik - 36
    c.rounded_rectangle(
        (rozet_sol, Y_UST - 4, GENISLIK - KENAR, Y_UST + 38),
        radius=21,
        fill=palet["kutu_dolgu"],
        outline=palet["kutu_cizgi"],
        width=2,
    )
    _aralikli_yazi(c, rozet_sol + 18, Y_UST + 3, etiket, yazi, palet["soluk"], aralik=4)

    c.text((KENAR, Y_TARIH), veri["tarih_metni"], font=_yazi(40, "yari"), fill=palet["yazi"])


def _buyuk_sure(c, veri: dict, palet: dict) -> None:
    """Kartın kahramanı: dev rakamlarla toplam aktif süre."""
    c.rounded_rectangle((KENAR, Y_SURE_ETIKET + 6, KENAR + 8, Y_SURE_ETIKET + 34), radius=4, fill=palet["vurgu"])
    _aralikli_yazi(c, KENAR + 20, Y_SURE_ETIKET, "AKTİF SÜRE", _yazi(29, "kalin"), palet["vurgu"], aralik=7)

    dakika = veri["toplam_sn"] // 60
    saat = dakika // 60
    parcalar = []  # (metin, yazı tipi, renk)
    rakam, birim = _yazi(172, "kalin"), _yazi(60, "yari")
    if saat:
        parcalar += [(str(saat), rakam, palet["yazi"]), (" sa  ", birim, palet["soluk"])]
    if saat < 100:  # 100 saati geçince dakika gösterilmez (yıllık kartta sığsın diye)
        parcalar += [(str(dakika % 60), rakam, palet["yazi"]), (" dk", birim, palet["soluk"])]

    x = KENAR - 6
    for metin, yazi, renk in parcalar:
        c.text((x, Y_SURE_TABAN), metin, font=yazi, fill=renk, anchor="ls")
        x += c.textlength(metin, font=yazi)

    c.text((KENAR, Y_MOTIVASYON), _motivasyon(veri), font=_yazi(36, "yari"), fill=palet["soluk"])


def _kutucuklar(c, veri: dict, palet: dict) -> None:
    """Üç küçük istatistik kutusu; içerik kart türüne göre değişir."""
    tur, hedef = veri["tur"], veri["hedef_sn"]
    seri = (f"{veri['seri_gun']} gün" if veri["seri_gun"] else "—", "SERİ")
    if tur == "gunluk":
        yuzde = f"%{min(999, round(veri['toplam_sn'] / hedef * 100))}" if hedef else "—"
        kutular = [seri, (yuzde, "GÜNLÜK HEDEF"), (_sure_metni(veri["hafta_toplam_sn"]), "BU HAFTA")]
    elif tur == "haftalik":
        en_iyi = f"{veri['en_iyi_gun']} · {_kisa_sure(veri['en_iyi_gun_sn'])}" if veri["en_iyi_gun"] else "—"
        kutular = [seri, (_sure_metni(veri["gunluk_ortalama_sn"]), "GÜNLÜK ORT."), (en_iyi, "EN İYİ GÜN")]
    elif tur == "aylik":
        kutular = [seri, (f"{veri['aktif_gun']}/{veri['gecen_gun']}", "AKTİF GÜN"),
                   (_sure_metni(veri["gunluk_ortalama_sn"]), "GÜNLÜK ORT.")]
    else:
        kutular = [seri, (f"{veri['aktif_gun']} gün", "AKTİF GÜN"),
                   (f"{veri['en_uzun_seri']} gün" if veri["en_uzun_seri"] else "—", "EN UZUN SERİ")]

    bosluk = 20
    en = (GENISLIK - 2 * KENAR - 2 * bosluk) / 3
    ust, alt = Y_KUTU
    for sira, (deger, etiket) in enumerate(kutular):
        sol = KENAR + sira * (en + bosluk)
        _cerceveli_kutu(c, (sol, ust, sol + en, alt), palet, yaricap=24)
        deger_yazi = _yazi(44, "kalin")
        if c.textlength(deger, font=deger_yazi) > en - 44:
            deger_yazi = _yazi(34, "kalin")
        deger_renk = palet["vurgu_ikincil"] if sira == 0 and veri["seri_gun"] >= 2 else palet["yazi"]
        c.text((sol + 24, ust + 62), deger, font=deger_yazi, fill=deger_renk, anchor="ls")
        _aralikli_yazi(c, sol + 24, ust + 94, etiket, _yazi(20, "yari"), palet["soluk"], aralik=3)


def _orta_cerceve(c, baslik: str, palet: dict) -> tuple[float, float]:
    """Orta grafik alanı için dokulu kart çerçevesi çizer ve iç sol/sağ sınırları döndürür."""
    ust, alt = Y_GRAFIK_KUTU
    _cerceveli_kutu(c, (KENAR, ust, GENISLIK - KENAR, alt), palet, yaricap=26)
    sol_ic = KENAR + 28
    sag_ic = GENISLIK - KENAR - 28
    _aralikli_yazi(c, sol_ic, Y_BOLUM, baslik, _yazi(24, "kalin"), palet["soluk"], aralik=5)
    return sol_ic, sag_ic


def _gun_grafigi(c, veri: dict, palet: dict) -> None:
    """Haftanın yedi günü için çubuk grafik + kesikli hedef çizgisi (günlük/haftalık kart)."""
    sol_ic, sag_ic = _orta_cerceve(c, "GÜN GÜN", palet)

    taban, en_yuksek = 1212, 188
    hedef = veri["hedef_sn"]
    olcek = max([g["sure_sn"] for g in veri["gunler"]] + [hedef, 1800])
    dilim = (sag_ic - sol_ic) / 7
    cubuk_eni = 72

    if hedef:  # Hedef çizgisi (kesikli)
        y = taban - hedef / olcek * en_yuksek
        for x in range(int(sol_ic), int(sag_ic) - 8, 20):
            c.line([(x, y), (min(x + 10, sag_ic), y)], fill=palet["hedef_cizgi"], width=2)
        c.text((sag_ic, y - 8), "hedef", font=_yazi(21, "yari"), fill=palet["soluk"], anchor="rs")

    for sira, gun in enumerate(veri["gunler"]):
        orta = sol_ic + dilim * sira + dilim / 2
        boy = max(8, gun["sure_sn"] / olcek * en_yuksek)
        renk = palet["vurgu"] if gun["vurgulu"] and gun["sure_sn"] else palet["pasif_cubuk"]
        c.rounded_rectangle(
            (orta - cubuk_eni / 2, taban - boy, orta + cubuk_eni / 2, taban),
            radius=min(14, boy / 2),
            fill=renk,
        )
        c.text(
            (orta, taban - boy - 10),
            _kisa_sure(gun["sure_sn"]),
            font=_yazi(23, "yari"),
            fill=palet["yazi"] if gun["vurgulu"] else palet["soluk"],
            anchor="ms",
        )
        c.text(
            (orta, taban + 14),
            gun["ad"],
            font=_yazi(25, "kalin" if gun["vurgulu"] else "normal"),
            fill=palet["yazi"] if gun["vurgulu"] else palet["soluk"],
            anchor="mt",
        )


def _ay_takvimi(c, veri: dict, palet: dict) -> None:
    """Aylık kart: takvim; her gün bir kutu, renk koyuluğu o günün süresi."""
    sol_ic, sag_ic = _orta_cerceve(c, "AYIN GÜNLERİ", palet)
    takvim = veri["takvim"]
    satir_sayisi = (takvim["ilk_hafta_gunu"] + len(takvim["gunler"]) + 6) // 7
    adim_x = (sag_ic - sol_ic) / 7
    ust, alt = 980, 1252
    adim_y = min(52, (alt - ust) / satir_sayisi)
    seviye_renk = palet["seviye"]

    for sira, ad in enumerate(GUN_ADLARI):
        c.text((sol_ic + adim_x * sira + adim_x / 2, 942), ad, font=_yazi(21, "yari"), fill=palet["soluk"], anchor="mt")

    for g in takvim["gunler"]:
        konum = takvim["ilk_hafta_gunu"] + g["gun"] - 1
        x = sol_ic + adim_x * (konum % 7)
        y = ust + adim_y * (konum // 7)
        kutu = (x + 4, y + 3, x + adim_x - 4, y + adim_y - 3)
        if g["gelecek"]:
            c.rounded_rectangle(kutu, radius=9, outline=palet["gelecek_cizgi"], width=2)
        else:
            c.rounded_rectangle(kutu, radius=9, fill=seviye_renk[g["seviye"]])
        if g["gun"] == takvim["secili_gun"]:
            c.rounded_rectangle(kutu, radius=9, outline=palet["yazi"], width=3)
        yuksek_seviye = g["seviye"] >= 3 and not g["gelecek"]
        c.text(
            (x + 14, y + 7),
            str(g["gun"]),
            font=_yazi(20, "yari"),
            fill=palet["dolu_hucre_yazi"] if yuksek_seviye else palet["soluk"],
        )


def _yil_haritasi(c, veri: dict, palet: dict) -> None:
    """Yıllık kart: her satır bir ay, her kare o ayın bir günü."""
    sol_ic, sag_ic = _orta_cerceve(c, "SON 12 AY", palet)
    etiket_eni = 60
    adim_x = (sag_ic - sol_ic - etiket_eni) / 31
    ust, adim_y = 944, 24
    seviye_renk = palet["seviye"]

    for sira, ay in enumerate(veri["aylar"]):
        y = ust + sira * adim_y
        c.text((sol_ic, y + adim_y / 2), ay["ad"], font=_yazi(19, "yari"), fill=palet["soluk"], anchor="lm")
        for i, g in enumerate(ay["gunler"]):
            x = sol_ic + etiket_eni + i * adim_x
            kutu = (x + 2, y + 2, x + adim_x - 2, y + adim_y - 2)
            if g["gelecek"]:
                c.rounded_rectangle(kutu, radius=4, outline=palet["gelecek_cizgi"], width=1)
            else:
                c.rounded_rectangle(kutu, radius=4, fill=seviye_renk[g["seviye"]])

    # Lejant: az [] [] [] [] [] hedef
    y = ust + 12 * adim_y + 6
    x = sag_ic
    c.text((x, y + 10), "hedef", font=_yazi(18), fill=palet["soluk"], anchor="rm")
    x -= c.textlength("hedef", font=_yazi(18)) + 10
    for s in (4, 3, 2, 1, 0):
        c.rounded_rectangle((x - 17, y + 2, x, y + 19), radius=4, fill=seviye_renk[s])
        x -= 22
    c.text((x - 4, y + 10), "az", font=_yazi(18), fill=palet["soluk"], anchor="rm")


def _uygulama_listesi(c, veri: dict, palet: dict) -> None:
    """En çok zaman geçen uygulamalar/siteler/projeler: ad, süre, yüzde ve ince bir çubuk."""
    baslik = veri.get("liste_basligi", "EN ÇOK ZAMAN GEÇENLER")
    _aralikli_yazi(c, KENAR, Y_LISTE_BASLIK, baslik, _yazi(25, "kalin"), palet["soluk"], aralik=6)

    if not veri["uygulamalar"]:
        c.text((KENAR, Y_LISTE + 10), "Bu aralıkta kayıt yok.", font=_yazi(32), fill=palet["soluk"])
        return

    en_buyuk = veri["uygulamalar"][0]["oran"] or 1
    sag = GENISLIK - KENAR
    y = Y_LISTE
    for sira, u in enumerate(veri["uygulamalar"]):
        ad_yazi = _yazi(35, "yari")
        c.text((KENAR, y), _sigdir(c, u["ad"], ad_yazi, 500), font=ad_yazi, fill=palet["yazi"])
        c.text((sag, y), f"%{round(u['oran'] * 100)}", font=_yazi(35, "kalin"), fill=palet["yazi"], anchor="ra")
        c.text((sag - 120, y + 7), _sure_metni(u["sure_sn"]), font=_yazi(27), fill=palet["soluk"], anchor="ra")
        c.rounded_rectangle((KENAR, y + 53, sag, y + 63), radius=5, fill=palet["ray"])
        dolgu = max(12, (sag - KENAR) * u["oran"] / en_buyuk)
        cubuk_renk = palet["vurgu"] if sira == 0 else palet["seviye"][3]
        c.rounded_rectangle((KENAR, y + 53, KENAR + dolgu, y + 63), radius=5, fill=cubuk_renk)
        y += LISTE_ADIMI


# =====================================================================
#  4. Hepsini birleştir
# =====================================================================
def kart_ciz(veri: dict, tema: str | None = None) -> bytes:
    """kart_verisi() çıktısından 1080x1920 PNG üretir ve dosya içeriğini (bytes) döndürür."""
    palet = _palet_al(tema or veri.get("tema", "gece"))
    resim = _zemin(palet)
    c = ImageDraw.Draw(resim, "RGBA")

    _ust_bolum(c, veri, palet)
    _buyuk_sure(c, veri, palet)
    _kutucuklar(c, veri, palet)
    if veri["tur"] == "aylik":
        _ay_takvimi(c, veri, palet)
    elif veri["tur"] == "yillik":
        _yil_haritasi(c, veri, palet)
    else:
        _gun_grafigi(c, veri, palet)
    if not veri.get("uygulamalar_gizli"):
        _uygulama_listesi(c, veri, palet)

    # İmza güvenli alanın dışında: Instagram örterse sorun değil.
    imza_renk = palet["soluk"] + (165,)
    c.text(
        (GENISLIK / 2, YUKSEKLIK - 60),
        "heatmap  ·  otomatik çalışma takibi",
        font=_yazi(24),
        fill=imza_renk,
        anchor="ms",
    )

    tampon = io.BytesIO()
    resim.save(tampon, format="PNG")
    return tampon.getvalue()
