"""Supabase Auth, günlük özet eşitleme ve yetkili geri bildirim istemcisi.

Tasarım ilkeleri:
  - Yerel-öncelikli (local-first): `supabase_url` veya giriş yapılmış hesap yoksa
    hiçbir ağ çağrısı yapılmaz, hata fırlatılmaz; uygulama %100 yerel çalışır.
  - Sıfır ek bağımlılık: Yalnızca Python standart kütüphanesi (`urllib.request`) kullanılır.
  - Gizlilik: Buluta ASLA pencere başlığı, sekme adı, uygulama yolu veya URL gönderilmez;
    yalnızca günlük toplam saniye, ders/proje süre özeti, seri ve isteğe bağlı genel
    çalışma durumu ("Çalışıyor · Veri Yapıları" gibi) gönderilir.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from heatmap import __version__
from heatmap.depo import Depo
from heatmap.gun import takvim_gunu
from heatmap.ozet import GUN_ADLARI, seri_hesapla, seri_ozeti, seviye
from heatmap.proje import proje_temizle

GECERLI_KATEGORILER = ("hata", "tasarim", "fikir")
GECERLI_DURUMLAR = ("yeni", "inceleniyor", "yapildi", "reddedildi")
GECERLI_YARIS_SURELERI = ("1h", "2h", "today", "week")
YARIS_SURE_ETIKETLERI = {
    "1h": "1 Saat",
    "2h": "2 Saat",
    "today": "Bugün",
    "week": "Bu Hafta",
}
GUVENLI_BAGLAM_ANAHTARLARI = ("aktif_sekme", "tema", "surum", "platform")

_KULLANICI_ADI_RE = re.compile(r"^[a-z0-9_]{3,30}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_KOD_ALFABESI = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_KULLANICI_AD_ALFABESI = "abcdefghijklmnopqrstuvwxyz0123456789"
_gunluk = logging.getLogger("heatmap.bulut")

AG_ZAMAN_ASIMI_SN = 10
TOKEN_YENILEME_PAYI_SN = 60
EN_SIK_OTURUM_SENKRON_SN = 20.0
YARIS_AKTIF_SENKRON_SN = 75.0
YARIS_SONUCLANDIRMA_TOLERANS_SN = 180.0   # Bitiş sonrası son skorların gelmesi için 3 dk pay (O2)
CANLI_GORULME_TAZELIK_SN = 600.0
GECE_SENKRON_SN = 300.0                   # Gece taşması penceresinde en uzun eşitleme aralığı
GECMIS_GUN_SAYISI = 371                   # Arkadaş ısı haritası okuma aralığı (53 hafta)
GECMIS_YUKLEME_GUN_SAYISI = 30            # [bulut] gecmis_yukle = true iken buluta yüklenen pencere (30 gün)


# --- Bulutun ortak gün tanımı ---------------------------------------------------------
# Arkadaşların gun_baslangici ayarı farklı olabilir. Buluta giden günlük özetler ve arkadaş
# kıyasları bu yüzden HERKES İÇİN takvim gece yarısına (00:00) göre hesaplanır; yerel ekranlar
# ise kullanıcının kendi gün sınırını kullanır. Yarış "Bugün"/"Bu hafta" pencereleri de aynı
# nedenle takvim günüdür (bkz. yaris_araligi_hesapla).
def takvim_depo(depo: Depo) -> Depo:
    """Aynı veritabanının gün sınırı 00:00 olan görünümü (bulut hesapları bununla yapılır)."""
    return depo.gun_baslangiciyla("00:00")


def canli_takvim_gunu_sn(depo: Depo, takipci, simdi: float) -> int:
    """Takvim gününün (00:00-24:00) çalışma süresi; takipçinin henüz yazılmamış canlı saniyeleri dahil."""
    bas, bit = takvim_depo(depo).gun_araligi(takvim_gunu(simdi))
    if hasattr(takipci, "aralik_ders_ozeti"):
        return int(takipci.aralik_ders_ozeti(bas, bit)[0])
    return round(depo.ders_suresi(bas, bit))


def gecmis_aralik(bugun: date, gun_sayisi: int = GECMIS_YUKLEME_GUN_SAYISI) -> tuple[date, date]:
    """Geçmiş yüklemesinin kapsadığı [ilk gün, son gün] (varsayılan: son 30 gün)."""
    return bugun - timedelta(days=max(1, gun_sayisi - 1)), bugun


class BulutHatasi(Exception):
    """Supabase ağ, doğrulama veya API hataları için kullanıcıya gösterilebilir Türkçe hata."""

    def __init__(self, mesaj: str, durum_kodu: int | None = None, teknik_detay: str = "",
                 hata_kodu: str = "", ham_mesaj: str = ""):
        super().__init__(mesaj)
        self.durum_kodu = durum_kodu
        self.teknik_detay = teknik_detay
        # PostgREST/PostgreSQL hata gövdesinden: örn. hata_kodu="23514" (CheckPaper iptal koruması bakar)
        self.hata_kodu = hata_kodu
        self.ham_mesaj = ham_mesaj


class BulutYetkiHatasi(BulutHatasi):
    """Oturum açılmamış veya kullanıcının rolü bu işleme yetkili değil."""


def url_temizle(url: str | None) -> str:
    """Supabase proje URL'sini temizler ve doğrular; boşsa '' döndürür."""
    temiz = (url or "").strip().rstrip("/")
    if not temiz:
        return ""
    ayrisim = urllib.parse.urlparse(temiz)
    sema = ayrisim.scheme.lower()
    alan = (ayrisim.hostname or "").lower()
    if sema == "https" and alan:
        return f"https://{ayrisim.netloc}"
    if sema == "http" and alan in ("127.0.0.1", "localhost"):
        return f"http://{ayrisim.netloc}"
    return ""


def kullanici_adi_temizle(metin: str | None) -> str:
    """Kullanıcı adını küçük harfe çevirip doğrular (`a-z`, `0-9`, `_`, 3–30 karakter)."""
    temiz = (metin or "").strip().lower()
    turkce_donusum = str.maketrans("çğıöşüıİ", "cgiosuii")
    temiz = temiz.translate(turkce_donusum)
    if not _KULLANICI_ADI_RE.fullmatch(temiz):
        raise ValueError(
            "Kullanıcı adı 3–30 karakter olmalı ve yalnızca küçük harf (a-z), rakam veya alt çizgi (_) içermeli."
        )
    return temiz


def geri_bildirim_basligi_uret(baslik: str | None, aciklama: str) -> str:
    """Başlık girilmemişse açıklamanın ilk satırından temiz bir kısa başlık üretir."""
    temiz_baslik = re.sub(r"\s+", " ", (baslik or "").strip())
    if len(temiz_baslik) >= 3:
        return temiz_baslik[:140]
    ilk_satir = (aciklama or "").strip().splitlines()[0] if (aciklama or "").strip() else ""
    ilk_satir = re.sub(r"\s+", " ", ilk_satir).strip()
    if len(ilk_satir) > 80:
        ilk_satir = ilk_satir[:77].rstrip() + "..."
    if len(ilk_satir) < 3:
        return "Geri bildirim"
    return ilk_satir[:140]


def geri_bildirim_baglami_temizle(baglam: dict | None, surum: str = __version__) -> dict:
    """Geri bildirim ekindeki `context_json` sözlüğüne yalnızca güvenli arayüz alanlarını alır."""
    ham = baglam if isinstance(baglam, dict) else {}
    temiz: dict[str, str] = {}
    for anahtar in GUVENLI_BAGLAM_ANAHTARLARI:
        deger = ham.get(anahtar)
        if isinstance(deger, str) and deger.strip():
            temiz[anahtar] = deger.strip()[:60]
    temiz["surum"] = surum
    return temiz


def canli_aktivite_metni(takipci_durumu: dict, paylas_acik: bool, proje_paylas: bool = True) -> str:
    """Canlı durum paylaşımı açıksa pencere başlığı İÇERMEYEN kısa durum metni üretir.

    `proje_paylas=False` ise IDE klasör/ders adı gizlenir ve yalnızca genel durum ("Çalışıyor") döner.
    """
    if not paylas_acik:
        return ""
    if takipci_durumu.get("duraklatildi"):
        return "Duraklatıldı"
    if takipci_durumu.get("calisiyor"):
        if proje_paylas:
            proje = proje_temizle(takipci_durumu.get("proje")) or proje_temizle(
                takipci_durumu.get("aktif_manuel_proje")
            )
            if proje:
                return f"Çalışıyor · {proje}"[:120]
        return "Çalışıyor"
    return "Mola / Boşta"


def gunluk_ozet_verisi_hazirla(
    depo: Depo,
    hedef_sn: int,
    gun: date,
    canli_toplam_sn: int | None = None,
    proje_paylas: bool = True,
) -> dict:
    """`daily_summaries` tablosuna gönderilecek başlıksız ve URL'siz günlük özeti üretir.

    `gun` takvim günüdür: hesap, yerel gun_baslangici ayarından bağımsız 00:00-24:00 ile yapılır.
    `proje_paylas=False` ise IDE klasör/proje adları gönderilmez (`project_breakdown_json` boş kalır).
    """
    depo = takvim_depo(depo)
    bas, bit = depo.gun_araligi(gun)
    kayitli_sn = round(depo.ders_suresi(bas, bit))
    toplam_sn = max(kayitli_sn, int(canli_toplam_sn or 0))
    toplam_sn = min(86_400, max(0, toplam_sn))

    proje_dagilimi: dict[str, int] = {}
    if proje_paylas:
        for satir in depo.proje_dokumu(bas, bit):
            sure = int(satir.get("sure_sn") or 0)
            ad = str(satir.get("ad") or "").strip()[:80]
            if ad and sure > 0:
                proje_dagilimi[ad] = sure

    seri_bilgi = seri_ozeti(depo, hedef_sn, gun)
    seri_gun = max(0, int(seri_bilgi.get("mevcut_seri", seri_bilgi.get("seri_gun", 0))))

    return {
        "day": gun.isoformat(),
        "total_seconds": toplam_sn,
        "project_breakdown_json": proje_dagilimi,
        "streak_days": seri_gun,
    }


def yerel_arkadas_kodu_uret(kullanici_adi: str) -> str:
    """Kullanıcı adından `MERT-7K4M9Q` biçiminde yüksek entropili arkadaş kodu üretir."""
    kok = re.sub(r"[^A-Za-z0-9]", "", (kullanici_adi or "")).upper()[:6]
    if len(kok) < 2:
        kok = "HM"
    rastgele = "".join(secrets.choice(_KOD_ALFABESI) for _ in range(6))
    return f"{kok}-{rastgele}"


def _guvenli_tamsayi(deger: object, en_az: int = 0, en_cok: int | None = None) -> int:
    """Sunucudan gelen sayıyı güvenli biçimde tam sayıya çevirir ve [en_az, en_cok] aralığına kırpar."""
    if isinstance(deger, bool) or deger is None:
        sayi = 0
    else:
        try:
            sayi = int(deger)
        except (TypeError, ValueError):
            sayi = 0
    if sayi < en_az:
        sayi = en_az
    if en_cok is not None and sayi > en_cok:
        sayi = en_cok
    return sayi


def davet_kodu_uret() -> str:
    """Odak yarışı için `ODAK-7K4M9` biçiminde karışmayan davet kodu üretir."""
    rastgele = "".join(secrets.choice(_KOD_ALFABESI) for _ in range(5))
    return f"ODAK-{rastgele}"


def iso_zaman_coz(metin: str | None) -> float | None:
    """PostgreSQL / ISO-8601 zaman damgasını güvenli biçimde epoch saniyesine çevirir."""
    if not metin or not isinstance(metin, str):
        return None
    temiz = metin.strip()
    if not temiz:
        return None
    if temiz.endswith("Z"):
        temiz = temiz[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(temiz)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def gecmis_gunluk_ozetleri_hazirla(
    depo: Depo,
    hedef_sn: int,
    bugun: date,
    gun_sayisi: int = GECMIS_YUKLEME_GUN_SAYISI,
    canli_bugun_sn: int | None = None,
    proje_paylas: bool = True,
) -> list[dict]:
    """Seçilen penceredeki (varsayılan: son 30 gün) aktif günlerin başlıksız/URL'siz günlük özetlerini hazırlar.

    `[bulut] gecmis_yukle = true` iken girişte veya elle eşitlemede çalışır. Seri (streak_days)
    hesabı pencereden önceki yerel veriye de bakarak kesintisiz ve doğru kalır.
    """
    depo = takvim_depo(depo)   # Bulut herkes için takvim gününe göre hesaplar
    ilk_gun, _ = gecmis_aralik(bugun, gun_sayisi)
    gunluk = depo.gunluk_sureler(ilk_gun, bugun)
    proje_harita = depo.gunluk_proje_sureleri(ilk_gun, bugun) if proje_paylas else {}

    # Pencerenin ilk günü zaten hedefteyse öncesindeki kesintisiz seriyi yerel veriden ekle (T-S6).
    seri = (
        seri_hesapla(depo, hedef_sn, ilk_gun - timedelta(days=1), bugun_muaf=False)
        if (hedef_sn > 0 and gunluk and int(gunluk[0]["ders_sn"] or 0) >= hedef_sn)
        else 0
    )
    bugun_iso = bugun.isoformat()
    sonuc: list[dict] = []
    for satir in gunluk:
        tarih = satir["tarih"]
        sure = int(satir["ders_sn"] or 0)
        if tarih == bugun_iso and canli_bugun_sn is not None:
            sure = max(sure, int(canli_bugun_sn))
        sure = min(86_400, max(0, sure))

        if hedef_sn > 0:
            if sure >= hedef_sn:
                seri += 1
            elif tarih != bugun_iso:
                seri = 0

        if sure > 0 or tarih == bugun_iso:
            sonuc.append({
                "day": tarih,
                "total_seconds": sure,
                "project_breakdown_json": proje_harita.get(tarih, {}),
                "streak_days": seri,
            })
    return sonuc


def arkadas_canli_durum_coz(profil: dict, simdi_epoch: float) -> dict:
    """Arkadaşın gizlilik tercihine göre canlı çalışma durumunu veya son görülme metnini üretir."""
    paylas = bool(profil.get("share_live_status"))
    if not paylas:
        return {
            "paylasiliyor": False,
            "calisiyor": False,
            "etiket": "Canlı durum gizli",
            "son_gorulme_dk": None,
        }

    gorulme_epoch = iso_zaman_coz(profil.get("last_seen_at"))
    fark_sn = max(0.0, simdi_epoch - gorulme_epoch) if gorulme_epoch is not None else None
    aktivite = str(profil.get("current_activity") or "").strip()

    if aktivite.startswith("Çalışıyor") and (fark_sn is None or fark_sn <= CANLI_GORULME_TAZELIK_SN):
        ek = aktivite[len("Çalışıyor"):].strip()
        etiket = f"Şu an çalışıyor {ek}".strip() if ek else "Şu an çalışıyor"
        return {
            "paylasiliyor": True,
            "calisiyor": True,
            "etiket": etiket[:120],
            "son_gorulme_dk": round((fark_sn or 0.0) / 60),
        }

    if fark_sn is not None:
        dakika = round(fark_sn / 60)
        if dakika < 2:
            metin = "Son görülme az önce"
        elif dakika < 60:
            metin = f"Son görülme {dakika} dk önce"
        elif dakika < 1440:
            metin = f"Son görülme {dakika // 60} sa önce"
        else:
            metin = f"Son görülme {dakika // 1440} gün önce"
        return {
            "paylasiliyor": True,
            "calisiyor": False,
            "etiket": metin,
            "son_gorulme_dk": dakika,
        }

    return {
        "paylasiliyor": True,
        "calisiyor": False,
        "etiket": "Henüz çevrimiçi olmadı",
        "son_gorulme_dk": None,
    }


def arkadas_isi_ve_kiyaslama_hesapla(
    arkadas_profil: dict,
    arkadas_ozet_satirlari: list[dict],
    yerel_depo: Depo,
    hedef_sn: int,
    bugun: date,
    simdi_epoch: float,
    canli_bugun_sn: int = 0,
    hafta_sayisi: int = 53,
) -> dict:
    """Arkadaşın 53 haftalık ısı haritasını, serilerini ve 'Sen vs Arkadaşın' haftalık kıyasını üretir."""
    referans_hedef_sn = hedef_sn if hedef_sn > 0 else 7200  # Hedef kapalıysa 2 saatlik referans ölçeği
    bu_pazartesi = bugun - timedelta(days=bugun.weekday())
    ilk_gun = bu_pazartesi - timedelta(weeks=hafta_sayisi - 1)
    son_gun = bu_pazartesi + timedelta(days=6)

    ozet_harita: dict[str, dict] = {}
    for satir in arkadas_ozet_satirlari:
        gun_str = str(satir.get("day") or "")
        if gun_str:
            ozet_harita[gun_str] = satir

    gunler: list[dict] = []
    aktif_gun = 0
    toplam_sn = 0
    esik_sn = min(referans_hedef_sn, 1800)  # Arkadaşın kişisel hedefini bilmiyorsak en az 30 dk aktif gün serisi
    kayitli_en_uzun_seri = 0
    hesaplanan_en_uzun = 0
    yuruyen_seri = 0

    imlec = ilk_gun
    while imlec <= bugun:
        iso = imlec.isoformat()
        kayit = ozet_harita.get(iso, {})
        sn = _guvenli_tamsayi(kayit.get("total_seconds"), 0, 86_400)
        kayit_seri = _guvenli_tamsayi(kayit.get("streak_days"), 0)
        kayitli_en_uzun_seri = max(kayitli_en_uzun_seri, kayit_seri)

        if sn > 0:
            aktif_gun += 1
            toplam_sn += sn
        if sn >= esik_sn:
            yuruyen_seri += 1
            hesaplanan_en_uzun = max(hesaplanan_en_uzun, yuruyen_seri)
        else:
            yuruyen_seri = 0

        gunler.append({
            "tarih": iso,
            "ders_sn": sn,
            "seviye": seviye(sn, referans_hedef_sn),
            "gelecek": False,
        })
        imlec += timedelta(days=1)

    gelecek_imlec = bugun + timedelta(days=1)
    while gelecek_imlec <= son_gun:
        gunler.append({
            "tarih": gelecek_imlec.isoformat(),
            "ders_sn": 0,
            "seviye": 0,
            "gelecek": True,
        })
        gelecek_imlec += timedelta(days=1)

    # Mevcut seri: arkadaşın kendi bildirdiği güncel streak_days varsa onu, yoksa aktif gün serisini kullan
    bugun_kayit = ozet_harita.get(bugun.isoformat())
    dun_kayit = ozet_harita.get((bugun - timedelta(days=1)).isoformat())
    hesaplanan_mevcut = 0
    kontrol_gun = bugun
    for sira in range(GECMIS_GUN_SAYISI):
        sn = _guvenli_tamsayi(ozet_harita.get(kontrol_gun.isoformat(), {}).get("total_seconds"), 0, 86_400)
        if sn >= esik_sn:
            hesaplanan_mevcut += 1
        elif sira != 0:
            break
        kontrol_gun -= timedelta(days=1)

    bildirilen_mevcut = 0
    bugun_seri = _guvenli_tamsayi((bugun_kayit or {}).get("streak_days"), 0)
    dun_seri = _guvenli_tamsayi((dun_kayit or {}).get("streak_days"), 0)
    if bugun_seri > 0:
        bildirilen_mevcut = bugun_seri
    elif dun_seri > 0:
        bildirilen_mevcut = dun_seri

    mevcut_seri = bildirilen_mevcut if bildirilen_mevcut > 0 else hesaplanan_mevcut
    en_uzun_seri = max(kayitli_en_uzun_seri, mevcut_seri, hesaplanan_en_uzun)

    # Bu hafta: Sen vs Arkadaşın (Pazartesi..Pazar)
    sen_hafta_kayitlar = {   # Arkadaşla aynı tanım: takvim günü (yerel gun_baslangici'ndan bağımsız)
        s["tarih"]: int(s["ders_sn"])
        for s in takvim_depo(yerel_depo).gunluk_sureler(bu_pazartesi, son_gun)
    }
    bugun_iso = bugun.isoformat()
    if canli_bugun_sn > 0:
        sen_hafta_kayitlar[bugun_iso] = max(sen_hafta_kayitlar.get(bugun_iso, 0), int(canli_bugun_sn))

    hafta_gunler: list[dict] = []
    sen_hafta_toplam = 0
    arkadas_hafta_toplam = 0
    for indeks in range(7):
        g_tarih = bu_pazartesi + timedelta(days=indeks)
        g_iso = g_tarih.isoformat()
        sen_sn = sen_hafta_kayitlar.get(g_iso, 0) if g_tarih <= bugun else 0
        ark_sn = _guvenli_tamsayi(ozet_harita.get(g_iso, {}).get("total_seconds"), 0, 86_400) if g_tarih <= bugun else 0
        sen_hafta_toplam += sen_sn
        arkadas_hafta_toplam += ark_sn
        hafta_gunler.append({
            "tarih": g_iso,
            "gun_adi": GUN_ADLARI[indeks],
            "bugun": g_tarih == bugun,
            "gelecek": g_tarih > bugun,
            "sen_sn": sen_sn,
            "arkadas_sn": ark_sn,
        })

    bugun_proje_dagilimi = {}
    if bugun_kayit and isinstance(bugun_kayit.get("project_breakdown_json"), dict):
        bugun_proje_dagilimi = bugun_kayit["project_breakdown_json"]

    return {
        "arkadas": {
            "id": arkadas_profil.get("id", ""),
            "username": arkadas_profil.get("username", ""),
            "display_name": arkadas_profil.get("display_name") or arkadas_profil.get("username") or "",
            "friend_code": arkadas_profil.get("friend_code", ""),
            "canli_durum": arkadas_canli_durum_coz(arkadas_profil, simdi_epoch),
            "bugun_sn": _guvenli_tamsayi((bugun_kayit or {}).get("total_seconds"), 0, 86_400),
            "bugun_projeler": bugun_proje_dagilimi,
        },
        "seri": {
            "mevcut_seri": mevcut_seri,
            "en_uzun_seri": en_uzun_seri,
            "bu_hafta_sn": arkadas_hafta_toplam,
        },
        "isi_haritasi": {
            "baslangic": ilk_gun.isoformat(),
            "bitis": son_gun.isoformat(),
            "hedef_sn": referans_hedef_sn,
            "gunler": gunler,
            "aktif_gun": aktif_gun,
            "toplam_sn": toplam_sn,
            "aktif_gun_ortalamasi_sn": round(toplam_sn / aktif_gun) if aktif_gun else 0,
        },
        "haftalik_kiyas": {
            "hafta_baslangic": bu_pazartesi.isoformat(),
            "hafta_bitis": son_gun.isoformat(),
            "sen_toplam_sn": sen_hafta_toplam,
            "arkadas_toplam_sn": arkadas_hafta_toplam,
            "fark_sn": sen_hafta_toplam - arkadas_hafta_toplam,
            "gunler": hafta_gunler,
        },
    }


def yaris_araligi_hesapla(sure_secimi: str, simdi_epoch: float) -> tuple[datetime, datetime]:
    """Seçilen yarış kipine ('1h', '2h', 'today', 'week') göre UTC başlangıç ve bitiş zamanını üretir.

    'today' ve 'week' BİLEREK takvim gece yarısına göredir (yerel gun_baslangici'ndan bağımsız): yarışa
    katılan arkadaşların gün sınırı ayarı farklı olabilir ve pencere herkes için aynı zaman aralığıdır.
    """
    if sure_secimi not in GECERLI_YARIS_SURELERI:
        raise ValueError("Yarış süresi 1h, 2h, today veya week olmalı.")

    yerel_simdi = datetime.fromtimestamp(simdi_epoch).astimezone()
    if sure_secimi == "1h":
        bas, bit = yerel_simdi, yerel_simdi + timedelta(hours=1)
    elif sure_secimi == "2h":
        bas, bit = yerel_simdi, yerel_simdi + timedelta(hours=2)
    elif sure_secimi == "today":
        gun_basi = yerel_simdi.replace(hour=0, minute=0, second=0, microsecond=0)
        gun_sonu = gun_basi + timedelta(days=1)
        if (gun_sonu - yerel_simdi).total_seconds() < 60:
            gun_sonu = yerel_simdi + timedelta(minutes=15)
        bas, bit = gun_basi, gun_sonu
    else:  # "week"
        gun_basi = yerel_simdi.replace(hour=0, minute=0, second=0, microsecond=0)
        hafta_basi = gun_basi - timedelta(days=gun_basi.weekday())
        hafta_sonu = hafta_basi + timedelta(days=7)
        if (hafta_sonu - yerel_simdi).total_seconds() < 60:
            hafta_sonu = yerel_simdi + timedelta(minutes=15)
        bas, bit = hafta_basi, hafta_sonu

    return bas.astimezone(timezone.utc), bit.astimezone(timezone.utc)


def _supabase_hata_ayristir(ham_govde: str) -> dict[str, str]:
    """Supabase Auth / PostgREST hata gövdesinden mesaj, kod, details ve hint alanlarını çıkarır."""
    mesaj = ""
    hata_kodu = ""
    detay = ""
    ipucu = ""
    try:
        veri = json.loads(ham_govde) if ham_govde else {}
        if isinstance(veri, dict):
            mesaj = str(
                veri.get("msg")
                or veri.get("error_description")
                or veri.get("message")
                or veri.get("error")
                or ""
            ).strip()
            ham_kod = veri.get("error_code") if veri.get("error_code") is not None else veri.get("code")
            if ham_kod is not None and str(ham_kod).strip():
                hata_kodu = str(ham_kod).strip()
            if veri.get("details") is not None and str(veri.get("details")).strip():
                detay = str(veri.get("details")).strip()
            if veri.get("hint") is not None and str(veri.get("hint")).strip():
                ipucu = str(veri.get("hint")).strip()
        elif veri:
            mesaj = str(veri).strip()[:200]
    except json.JSONDecodeError:
        mesaj = (ham_govde or "").strip()[:200]

    parcalar: list[str] = []
    if hata_kodu and hata_kodu != mesaj:
        parcalar.append(f"kod={hata_kodu}")
    if mesaj:
        parcalar.append(mesaj)
    if detay:
        parcalar.append(f"detay={detay}")
    if ipucu:
        parcalar.append(f"ipucu={ipucu}")
    teknik_detay = " | ".join(parcalar)
    if len(teknik_detay) > 280:
        teknik_detay = teknik_detay[:277].rstrip() + "..."
    return {
        "mesaj": mesaj,
        "kod": hata_kodu,
        "detay": detay,
        "ipucu": ipucu,
        "teknik_detay": teknik_detay,
    }


def _supabase_hata_cevir(kod: int, ham_govde: str) -> str:
    """Supabase Auth / PostgREST hata yanıtlarını anlaşılır Türkçe mesaja + teknik detaya çevirir."""
    ayrisim = _supabase_hata_ayristir(ham_govde)
    ayrinti = ayrisim["mesaj"]
    teknik = ayrisim["teknik_detay"]
    kucuk = ayrinti.lower()

    if "invalid login credentials" in kucuk:
        return "E-posta veya şifre hatalı."
    if "email not confirmed" in kucuk:
        return "E-posta adresi henüz doğrulanmamış. Gelen kutunu kontrol et."
    if "user already registered" in kucuk or "already been registered" in kucuk:
        return "Bu e-posta adresiyle zaten kayıtlı bir hesap var."
    if "profiles_username_key" in kucuk or ("duplicate key" in kucuk and "username" in kucuk):
        return "Bu kullanıcı adı zaten alınmış; başka bir kullanıcı adı dene."
    if "password should be at least" in kucuk or "weak password" in kucuk:
        return "Şifre en az 8 karakter olmalı."
    if "rate limit" in kucuk or kod == 429:
        return "Çok sık istek gönderildi; lütfen biraz bekleyip tekrar dene."
    if "permission denied" in kucuk:
        ozet = "Veritabanı tablo veya fonksiyon izni reddedildi"
        return f"{ozet} (HTTP {kod}: {teknik})." if teknik else f"{ozet} (HTTP {kod})."
    if "row-level security" in kucuk or kod == 403:
        ozet = "Bu işlem için hesabının yetkisi bulunmuyor"
        return f"{ozet} (HTTP {kod}: {teknik})." if teknik else f"{ozet} (HTTP {kod})."
    if kod == 401:
        ozet = "Oturum süresi doldu veya anahtar geçersiz; lütfen yeniden giriş yap"
        return f"{ozet} (HTTP {kod}: {teknik})." if teknik else f"{ozet} (HTTP {kod})."
    if kod == 400 and ayrinti and not ayrinti.isascii():
        return ayrinti
    if teknik:
        return f"Bulut hatası ({kod}): {teknik}"
    return f"Bulut isteği başarısız oldu (HTTP {kod})."


class BulutIstemci:
    """Standart `urllib` üzerinde çalışan hafif Supabase Auth ve PostgREST istemcisi."""

    def __init__(
        self,
        supabase_url: str = "",
        supabase_anon_key: str = "",
        oturum_dosyasi: Path | None = None,
        http_acici: Callable[..., object] | None = None,
        saat_kaynagi: Callable[[], float] = time.time,
    ):
        self._kilit = threading.RLock()
        self.oturum_dosyasi = Path(oturum_dosyasi) if oturum_dosyasi is not None else None
        self._http_acici = http_acici or urllib.request.urlopen
        self._saat = saat_kaynagi

        self.supabase_url = ""
        self.supabase_anon_key = ""
        self._oturum: dict = {}
        self._profil: dict | None = None
        self._son_senkron: str | None = None
        self._son_hata: str | None = None

        self._oturumu_yukle()
        self.ayarlari_guncelle(supabase_url, supabase_anon_key)

    # ------------------------------------------------------------------
    #  Yapılandırma ve yerel jeton saklama
    # ------------------------------------------------------------------
    def _oturumu_yukle(self) -> None:
        if self.oturum_dosyasi is None or not self.oturum_dosyasi.exists():
            self._oturum = {}
            return
        try:
            veri = json.loads(self.oturum_dosyasi.read_text(encoding="utf-8"))
            if isinstance(veri, dict):
                self._oturum = veri
                if isinstance(veri.get("profil"), dict):
                    self._profil = veri["profil"]
        except (OSError, json.JSONDecodeError):
            self._oturum = {}

    def _oturumu_kaydet(self) -> None:
        if self.oturum_dosyasi is None:
            return
        gecici = self.oturum_dosyasi.with_suffix(".json.yaziliyor")
        try:
            self.oturum_dosyasi.parent.mkdir(parents=True, exist_ok=True)
            kayit = dict(self._oturum)
            if self._profil is not None:
                kayit["profil"] = self._profil
            gecici.write_text(json.dumps(kayit, ensure_ascii=False, indent=2), encoding="utf-8")
            gecici.replace(self.oturum_dosyasi)
        except OSError:
            try:
                gecici.unlink(missing_ok=True)
            except OSError:
                pass

    def _oturumu_temizle(self) -> None:
        self._oturum = {}
        self._profil = None
        if self.oturum_dosyasi is not None:
            try:
                self.oturum_dosyasi.unlink(missing_ok=True)
            except OSError:
                pass

    def ayarlari_guncelle(self, supabase_url: str, supabase_anon_key: str) -> None:
        """Ayarlar değiştiğinde URL ve anon anahtarını canlı günceller."""
        with self._kilit:
            yeni_url = url_temizle(supabase_url)
            yeni_anahtar = (supabase_anon_key or "").strip()
            kayitli_url = url_temizle(self._oturum.get("supabase_url"))
            if kayitli_url and yeni_url and kayitli_url != yeni_url:
                # Farklı bir Supabase projesine geçildiyse eski jetonu temizle.
                self._oturumu_temizle()
            self.supabase_url = yeni_url
            self.supabase_anon_key = yeni_anahtar

    def yapilandirildi_mi(self) -> bool:
        with self._kilit:
            return bool(self.supabase_url and self.supabase_anon_key)

    def giris_yapildi_mi(self) -> bool:
        with self._kilit:
            return self.yapilandirildi_mi() and bool(
                self._oturum.get("user_id")
                and (self._oturum.get("access_token") or self._oturum.get("refresh_token"))
            )

    def kullanici_id(self) -> str:
        with self._kilit:
            return str(self._oturum.get("user_id") or "")

    def rol(self) -> str:
        with self._kilit:
            if self._profil and self._profil.get("role") in ("admin", "tester", "user"):
                return str(self._profil["role"])
            return "user"

    def durum(self) -> dict:
        """Arayüz için güvenli bulut ve hesap özeti (gizli anahtar ve jetonları içermez)."""
        with self._kilit:
            yapilandirildi = self.yapilandirildi_mi()
            giris_var = self.giris_yapildi_mi()
            profil = dict(self._profil) if (giris_var and self._profil) else None
            rol = str(profil.get("role") or "user") if profil else "user"
            return {
                "yapilandirildi": yapilandirildi,
                "supabase_url": self.supabase_url,
                "giris_yapildi": giris_var,
                "eposta": str(self._oturum.get("email") or "") if giris_var else "",
                "kullanici_id": str(self._oturum.get("user_id") or "") if giris_var else "",
                "profil": profil,
                "rol": rol if giris_var else "",
                "geri_bildirim_yetkili": bool(giris_var and rol in ("admin", "tester")),
                "admin_mi": bool(giris_var and rol == "admin"),
                "son_senkron": self._son_senkron,
                "son_hata": self._son_hata,
            }

    # ------------------------------------------------------------------
    #  Düşük seviye HTTP ve otomatik token yenileme
    # ------------------------------------------------------------------
    def _ham_istek(
        self,
        yontem: str,
        yol: str,
        govde: dict | list | None = None,
        token: str | None = None,
        ek_basliklar: dict[str, str] | None = None,
    ) -> object:
        if not self.yapilandirildi_mi():
            raise BulutHatasi("Supabase bağlantısı henüz ayarlanmamış.")

        tam_url = f"{self.supabase_url}{yol}"
        basliklar = {
            "apikey": self.supabase_anon_key,
            "Accept": "application/json",
            "User-Agent": f"Heatmap/{__version__}",
        }
        etkin_token = (token or "").strip()
        if etkin_token:
            basliklar["Authorization"] = f"Bearer {etkin_token}"
        elif self.supabase_anon_key and not self.supabase_anon_key.startswith("sb_publishable_"):
            # Eski JWT anon anahtarlarında Bearer gönderilebilir; `sb_publishable_...` JWT değildir,
            # yalnızca `apikey` başlığında gönderilir ve Authorization'a yazılmaz.
            basliklar["Authorization"] = f"Bearer {self.supabase_anon_key}"
        if ek_basliklar:
            basliklar.update(ek_basliklar)

        veri_bayt = None
        if govde is not None:
            veri_bayt = json.dumps(govde, ensure_ascii=False).encode("utf-8")
            basliklar["Content-Type"] = "application/json; charset=utf-8"

        istek = urllib.request.Request(tam_url, data=veri_bayt, headers=basliklar, method=yontem)
        try:
            with self._http_acici(istek, timeout=AG_ZAMAN_ASIMI_SN) as yanit:  # type: ignore[attr-defined]
                icerik = yanit.read().decode("utf-8", errors="replace").strip()
                return json.loads(icerik) if icerik else None
        except urllib.error.HTTPError as hata:
            hata_govde = ""
            try:
                hata_govde = hata.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            finally:
                try:
                    hata.close()
                except Exception:
                    pass
            ayrisim = _supabase_hata_ayristir(hata_govde)
            mesaj = _supabase_hata_cevir(hata.code, hata_govde)
            teknik = ayrisim["teknik_detay"]
            yol_kisa = yol.split("?", 1)[0]
            _gunluk.warning(
                "Supabase HTTP %s (%s %s): %s",
                hata.code,
                yontem,
                yol_kisa,
                teknik or "(yanıt gövdesi boş)",
            )
            if hata.code in (401, 403):
                raise BulutYetkiHatasi(mesaj, durum_kodu=hata.code, teknik_detay=teknik) from hata
            raise BulutHatasi(
                mesaj, durum_kodu=hata.code, teknik_detay=teknik,
                hata_kodu=ayrisim["kod"], ham_mesaj=ayrisim["mesaj"],
            ) from hata
        except (urllib.error.URLError, TimeoutError, OSError) as hata:
            raise BulutHatasi("Bulut sunucusuna ulaşılamadı (internet bağlantını kontrol et).") from hata
        except json.JSONDecodeError as hata:
            raise BulutHatasi("Bulut sunucusundan beklenmeyen yanıt alındı.") from hata

    def _oturum_yanitini_uygula(self, yanit: dict) -> None:
        kullanici = yanit.get("user") if isinstance(yanit.get("user"), dict) else {}
        erisim = str(yanit.get("access_token") or "")
        eski_uid = str(self._oturum.get("user_id") or "")
        yeni_uid = str(kullanici.get("id") or eski_uid)
        gelen_yenileme = str(yanit.get("refresh_token") or "")
        if gelen_yenileme:
            yenileme = gelen_yenileme
        elif not eski_uid or yeni_uid == eski_uid:
            # Yenileme yanıtında refresh_token dönmezse mevcut jetonu koru.
            yenileme = str(self._oturum.get("refresh_token") or "")
        else:
            yenileme = ""
        gecerlilik_sn = int(yanit.get("expires_in") or 3600)
        bitis = yanit.get("expires_at")
        bitis_epoch = float(bitis) if isinstance(bitis, (int, float)) else (self._saat() + gecerlilik_sn)

        self._oturum = {
            "supabase_url": self.supabase_url,
            "access_token": erisim,
            "refresh_token": yenileme,
            "expires_at": bitis_epoch,
            "user_id": yeni_uid,
            "email": str(kullanici.get("email") or self._oturum.get("email") or ""),
        }
        self._oturumu_kaydet()

    def token_yenile(self) -> str:
        """`refresh_token` kullanarak yeni `access_token` alır ve diske kaydeder."""
        with self._kilit:
            yenileme = str(self._oturum.get("refresh_token") or "")
            if not yenileme:
                self._oturumu_temizle()
                raise BulutYetkiHatasi("Oturum bilgisi bulunamadı; lütfen giriş yap.", durum_kodu=401)
            try:
                yanit = self._ham_istek(
                    "POST",
                    "/auth/v1/token?grant_type=refresh_token",
                    govde={"refresh_token": yenileme},
                )
            except BulutHatasi as hata:
                if hata.durum_kodu in (400, 401):
                    self._oturumu_temizle()
                raise
            if not isinstance(yanit, dict) or not yanit.get("access_token"):
                self._oturumu_temizle()
                raise BulutYetkiHatasi("Oturum yenilenemedi; lütfen tekrar giriş yap.", durum_kodu=401)
            self._oturum_yanitini_uygula(yanit)
            return str(self._oturum["access_token"])

    def _gecerli_token(self) -> str:
        with self._kilit:
            if not self.giris_yapildi_mi():
                raise BulutYetkiHatasi("Önce bulut hesabına giriş yapmalısın.", durum_kodu=401)
            erisim = str(self._oturum.get("access_token") or "")
            bitis = float(self._oturum.get("expires_at") or 0.0)
            if not erisim or self._saat() + TOKEN_YENILEME_PAYI_SN >= bitis:
                return self.token_yenile()
            return erisim

    def _yetkili_istek(
        self,
        yontem: str,
        yol: str,
        govde: dict | list | None = None,
        ek_basliklar: dict[str, str] | None = None,
    ) -> object:
        """Geçerli kullanıcı token'ı ile istek atar; 401 alırsa 1 kez token yenileyip tekrar dener."""
        token = self._gecerli_token()
        try:
            return self._ham_istek(yontem, yol, govde=govde, token=token, ek_basliklar=ek_basliklar)
        except BulutYetkiHatasi as hata:
            if hata.durum_kodu == 401 and self._oturum.get("refresh_token"):
                yeni_token = self.token_yenile()
                return self._ham_istek(yontem, yol, govde=govde, token=yeni_token, ek_basliklar=ek_basliklar)
            raise

    def yetkili_istek(
        self,
        yontem: str,
        yol: str,
        govde: dict | list | None = None,
        ek_basliklar: dict[str, str] | None = None,
    ) -> object:
        """Diğer modüller (CheckPaper) için herkese açık yetkili istek.

        `ek_basliklar` (örn. Accept-Profile) YALNIZCA bu çağrıya eklenir; varsayılan başlıklar ve
        diğer isteklerin başlıkları değişmez.
        """
        return self._yetkili_istek(yontem, yol, govde=govde, ek_basliklar=ek_basliklar)

    # ------------------------------------------------------------------
    #  Hesap Yönetimi (Kayıt / Giriş / Çıkış / Profil)
    # ------------------------------------------------------------------
    def kayit_ol(self, eposta: str, sifre: str, kullanici_adi: str, gorunen_ad: str = "") -> dict:
        """Yeni Supabase kullanıcısı kaydeder ve oturum dönerse profili hazırlar."""
        temiz_eposta = (eposta or "").strip().lower()
        if "@" not in temiz_eposta or len(temiz_eposta) < 5:
            raise ValueError("Geçerli bir e-posta adresi gir.")
        if len(sifre or "") < 8:
            raise ValueError("Şifre en az 8 karakter olmalı.")
        temiz_kullanici = kullanici_adi_temizle(kullanici_adi)
        temiz_gorunen = (gorunen_ad or "").strip()[:60] or temiz_kullanici

        yanit = self._ham_istek(
            "POST",
            "/auth/v1/signup",
            govde={
                "email": temiz_eposta,
                "password": sifre,
                "data": {
                    "username": temiz_kullanici,
                    "display_name": temiz_gorunen,
                },
            },
        )
        if not isinstance(yanit, dict):
            raise BulutHatasi("Kayıt yanıtı okunamadı.")

        # Supabase'de "Confirm email" kapalıysa doğrudan access_token gelir; açıksa session boş döner.
        oturum_verisi = yanit if yanit.get("access_token") else (
            yanit.get("session") if isinstance(yanit.get("session"), dict) else None
        )
        if oturum_verisi and oturum_verisi.get("access_token"):
            if "user" not in oturum_verisi and isinstance(yanit.get("user"), dict):
                oturum_verisi = {**oturum_verisi, "user": yanit["user"]}
            with self._kilit:
                self._oturum_yanitini_uygula(oturum_verisi)
                self._son_hata = None
            self._oturum_sonrasi_profil_hazirla(temiz_kullanici, temiz_gorunen)
            return {
                "tamam": True,
                "dogrulama_bekliyor": False,
                "mesaj": f"Hoş geldin @{temiz_kullanici}! Hesabın açıldı ve bağlandı.",
                "durum": self.durum(),
            }

        return {
            "tamam": True,
            "dogrulama_bekliyor": True,
            "mesaj": "Kayıt oluşturuldu. E-posta adresine gönderilen doğrulama bağlantısını onayladıktan sonra giriş yapabilirsin.",
            "durum": self.durum(),
        }

    def giris_yap(self, eposta: str, sifre: str) -> dict:
        """E-posta ve şifreyle giriş yapar, profil ve rol bilgisini çeker."""
        temiz_eposta = (eposta or "").strip().lower()
        if not temiz_eposta or not sifre:
            raise ValueError("E-posta ve şifre boş bırakılamaz.")

        yanit = self._ham_istek(
            "POST",
            "/auth/v1/token?grant_type=password",
            govde={"email": temiz_eposta, "password": sifre},
        )
        if not isinstance(yanit, dict) or not yanit.get("access_token"):
            raise BulutHatasi("Giriş yapılamadı; sunucu oturum döndürmedi.")

        with self._kilit:
            self._oturum_yanitini_uygula(yanit)
            self._son_hata = None

        varsayilan_ad = self._varsayilan_kullanici_adi()
        self._oturum_sonrasi_profil_hazirla(varsayilan_ad, varsayilan_ad)
        return {
            "tamam": True,
            "mesaj": "Bulut hesabına giriş yapıldı.",
            "durum": self.durum(),
        }

    def _oturum_sonrasi_profil_hazirla(self, kullanici_adi: str, gorunen_ad: str) -> dict | None:
        try:
            return self._profil_getir_veya_olustur(kullanici_adi, gorunen_ad)
        except BulutHatasi as hata:
            with self._kilit:
                # Giriş/kayıt sonrası profil hazırlanamazsa yarım kalmış oturumu temizle (O3).
                self._oturumu_temizle()
                self._son_hata = str(hata)
            raise

    @staticmethod
    def _varsayilan_kullanici_adi() -> str:
        """E-posta adresinden türetmeden, gizlilik dostu rastgele kullanıcı adı üretir (`kullanici_xxxxxx`)."""
        ek = "".join(secrets.choice(_KULLANICI_AD_ALFABESI) for _ in range(6))
        return f"kullanici_{ek}"

    def cikis_yap(self) -> dict:
        """Sunucu oturumunu sonlandırır ve yerel jeton dosyasını her durumda temizler."""
        with self._kilit:
            token = str(self._oturum.get("access_token") or "")
        if token and self.yapilandirildi_mi():
            try:
                self._ham_istek("POST", "/auth/v1/logout", token=token)
            except BulutHatasi:
                pass
        with self._kilit:
            self._oturumu_temizle()
            self._son_hata = None
            self._son_senkron = None
        return {"tamam": True, "mesaj": "Hesaptan çıkış yapıldı.", "durum": self.durum()}

    def profil_getir(self) -> dict | None:
        """Giriş yapılmış kullanıcının güncel `profiles` kaydını (rol ve arkadaş kodu dahil) çeker."""
        uid = self.kullanici_id()
        if not uid:
            return None
        sorgu = urllib.parse.urlencode({
            "id": f"eq.{uid}",
            "select": "id,username,display_name,friend_code,role,share_live_status,current_activity,last_seen_at",
        })
        satirlar = self._yetkili_istek("GET", f"/rest/v1/profiles?{sorgu}")
        if isinstance(satirlar, list) and satirlar and isinstance(satirlar[0], dict):
            with self._kilit:
                self._profil = satirlar[0]
                self._oturumu_kaydet()
            return dict(satirlar[0])
        return None

    def _profil_getir_veya_olustur(self, yedek_kullanici_adi: str, yedek_gorunen_ad: str) -> dict | None:
        mevcut = self.profil_getir()
        if mevcut is not None:
            return mevcut
        uid = self.kullanici_id()
        if not uid:
            return None
        aday = re.sub(r"[^a-z0-9_]", "", yedek_kullanici_adi.lower())[:24]
        if len(aday) < 3:
            aday = self._varsayilan_kullanici_adi()
        satirlar = self._yetkili_istek(
            "POST",
            "/rest/v1/profiles?select=id,username,display_name,friend_code,role,share_live_status,current_activity,last_seen_at",
            govde={
                "id": uid,
                "username": aday,
                "display_name": (yedek_gorunen_ad or aday)[:60],
                "friend_code": yerel_arkadas_kodu_uret(aday),
            },
            ek_basliklar={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        if isinstance(satirlar, list) and satirlar and isinstance(satirlar[0], dict):
            with self._kilit:
                self._profil = satirlar[0]
                self._oturumu_kaydet()
            return dict(satirlar[0])
        return None

    def profil_guncelle(
        self,
        gorunen_ad: str | None = None,
        canli_durum_paylas: bool | None = None,
    ) -> dict:
        """Görünen adı ve/veya canlı durum paylaşım tercihini günceller."""
        uid = self.kullanici_id()
        if not uid:
            raise BulutYetkiHatasi("Önce giriş yapmalısın.", durum_kodu=401)
        degisiklik: dict[str, object] = {}
        if gorunen_ad is not None:
            degisiklik["display_name"] = gorunen_ad.strip()[:60]
        if canli_durum_paylas is not None:
            degisiklik["share_live_status"] = bool(canli_durum_paylas)
            if not canli_durum_paylas:
                degisiklik["current_activity"] = ""
        if not degisiklik:
            return self.durum()

        sorgu = urllib.parse.urlencode({
            "id": f"eq.{uid}",
            "select": "id,username,display_name,friend_code,role,share_live_status,current_activity,last_seen_at",
        })
        satirlar = self._yetkili_istek(
            "PATCH",
            f"/rest/v1/profiles?{sorgu}",
            govde=degisiklik,
            ek_basliklar={"Prefer": "return=representation"},
        )
        if isinstance(satirlar, list) and satirlar and isinstance(satirlar[0], dict):
            with self._kilit:
                self._profil = satirlar[0]
                self._oturumu_kaydet()
        return self.durum()

    # ------------------------------------------------------------------
    #  Günlük Özet ve Canlı Durum Eşitleme
    # ------------------------------------------------------------------
    def gunluk_ozet_satiri_gonder(self, ozet: dict, simdi: float | None = None) -> None:
        """Yalnızca `daily_summaries` tablosuna tek bir günün özet satırını yazar (profili güncellemez)."""
        if not self.giris_yapildi_mi():
            return
        uid = self.kullanici_id()
        an = simdi if simdi is not None else self._saat()
        utc_iso = datetime.fromtimestamp(an, tz=timezone.utc).isoformat(timespec="seconds")
        kayit = {
            "user_id": uid,
            "day": str(ozet["day"]),
            "total_seconds": min(86_400, max(0, int(ozet.get("total_seconds") or 0))),
            "project_breakdown_json": dict(ozet.get("project_breakdown_json") or {}),
            "streak_days": max(0, int(ozet.get("streak_days") or 0)),
            "updated_at": utc_iso,
        }
        self._yetkili_istek(
            "POST",
            "/rest/v1/daily_summaries?on_conflict=user_id,day",
            govde=kayit,
            ek_basliklar={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def gunluk_ozet_esitle(
        self,
        ozet: dict,
        canli_aktivite: str = "",
        paylas_acik: bool | None = None,
        simdi: float | None = None,
    ) -> dict:
        """Günlük çalışma özetini ve isteğe bağlı canlı durumu Supabase'e gönderir."""
        if not self.giris_yapildi_mi():
            return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmış hesap yok."}

        uid = self.kullanici_id()
        an = simdi if simdi is not None else self._saat()
        utc_iso = datetime.fromtimestamp(an, tz=timezone.utc).isoformat(timespec="seconds")
        yerel_iso = datetime.fromtimestamp(an).isoformat(timespec="seconds")

        kayit = {
            "user_id": uid,
            "day": str(ozet["day"]),
            "total_seconds": min(86_400, max(0, int(ozet.get("total_seconds") or 0))),
            "project_breakdown_json": dict(ozet.get("project_breakdown_json") or {}),
            "streak_days": max(0, int(ozet.get("streak_days") or 0)),
            "updated_at": utc_iso,
        }

        try:
            if self._profil is None:
                varsayilan_ad = self._varsayilan_kullanici_adi()
                self._profil_getir_veya_olustur(varsayilan_ad, varsayilan_ad)

            self._yetkili_istek(
                "POST",
                "/rest/v1/daily_summaries?on_conflict=user_id,day",
                govde=kayit,
                ek_basliklar={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

            profil_guncelleme: dict[str, object] = {
                "current_activity": (canli_aktivite or "")[:120],
            }
            if paylas_acik is not None:
                profil_guncelleme["share_live_status"] = bool(paylas_acik)
            # GİZLİLİK: "Son görülme" zamanı yalnızca canlı durum paylaşımı AÇIKSA gönderilir.
            # Tercih bu çağrıda verilmediyse son bilinen profildeki değere bakılır; o da yoksa
            # paylaşım kapalı sayılır. (Sunucudaki tetikleyici de kapalıyken alanı boşaltır.)
            paylasim_acik = (
                bool(paylas_acik) if paylas_acik is not None
                else bool((self._profil or {}).get("share_live_status"))
            )
            if paylasim_acik:
                profil_guncelleme["last_seen_at"] = utc_iso

            sorgu = urllib.parse.urlencode({
                "id": f"eq.{uid}",
                "select": "id,username,display_name,friend_code,role,share_live_status,current_activity,last_seen_at",
            })
            satirlar = self._yetkili_istek(
                "PATCH",
                f"/rest/v1/profiles?{sorgu}",
                govde=profil_guncelleme,
                ek_basliklar={"Prefer": "return=representation"},
            )
            with self._kilit:
                if isinstance(satirlar, list) and satirlar and isinstance(satirlar[0], dict):
                    self._profil = satirlar[0]
                    self._oturumu_kaydet()
                self._son_senkron = yerel_iso
                self._son_hata = None
            return {"tamam": True, "son_senkron": yerel_iso}
        except BulutHatasi as hata:
            with self._kilit:
                self._son_hata = str(hata)
            return {"tamam": False, "hata": str(hata)}

    def _bulutta_kalan_dolu_gunler(self, uid: str, aralik: tuple[date, date]) -> set[str]:
        """KENDİ satırlarım arasında, aralıkta süresi 0'dan büyük görünen günler (ISO tarih metni)."""
        sorgu = urllib.parse.urlencode({
            "user_id": f"eq.{uid}",
            "and": f"(day.gte.{aralik[0].isoformat()},day.lte.{aralik[1].isoformat()})",
            "total_seconds": "gt.0",
            "select": "day",
            "limit": "500",
        })
        satirlar = self._yetkili_istek("GET", f"/rest/v1/daily_summaries?{sorgu}")
        return {str(s["day"]) for s in satirlar if isinstance(s, dict) and s.get("day")} \
            if isinstance(satirlar, list) else set()

    def gecmis_ozetleri_esitle(
        self,
        ozet_listesi: list[dict],
        simdi: float | None = None,
        aralik: tuple[date, date] | None = None,
        sifirlanabilir_gunler: set[str] | None = None,
    ) -> dict:
        """Geçmiş penceresindeki (varsayılan son 30 gün) aktif gün özetlerini tek toplu istekle aktarır.

        aralik verilirse (ilk gün, son gün) bulutta KENDİ satırlarımda o aralıkta süresi > 0 görünüp
        yerelde artık süresi 0 olan günler de sıfırlanır (örn. oturum silinmiş ya da düzeltmeyle
        "çalışma değil" yapılmış). sifirlanabilir_gunler verilirse sıfırlama yalnızca yerelde
        gerçekten oturum kaydı bulunan bu günlerle sınırlanır; boş/yeni bir yerel veritabanı
        buluttaki geçmişi (veya başka cihazdan gelen günleri) 0'a çekmez. Başkasının satırına
        dokunulmaz: yalnızca user_id = ben olan satırlar sorgulanır, RLS de başkasının satırını
        güncellemeye zaten izin vermez. Silme izni olmadığı için satır silinmez, 0'a çekilir.
        """
        if not self.giris_yapildi_mi() or not ozet_listesi:
            return {"tamam": False, "atlandi": True}
        uid = self.kullanici_id()
        an = simdi if simdi is not None else self._saat()
        utc_iso = datetime.fromtimestamp(an, tz=timezone.utc).isoformat(timespec="seconds")

        kayitlar = [
            {
                "user_id": uid,
                "day": str(o["day"]),
                "total_seconds": min(86_400, max(0, int(o.get("total_seconds") or 0))),
                "project_breakdown_json": dict(o.get("project_breakdown_json") or {}),
                "streak_days": max(0, int(o.get("streak_days") or 0)),
                "updated_at": utc_iso,
            }
            for o in ozet_listesi
        ]

        sifirlanan = 0
        temizleme_hatasi = ""
        if aralik is not None:
            yerel_gunler = {k["day"] for k in kayitlar}
            try:
                eski_gunler = self._bulutta_kalan_dolu_gunler(uid, aralik)
            except BulutHatasi as hata:   # Temizlik başarısızsa asıl yükleme yine de yapılır
                eski_gunler = set()
                temizleme_hatasi = str(hata)
            silinecek_gunler = eski_gunler - yerel_gunler
            if sifirlanabilir_gunler is not None:
                # Yalnızca yerelde gerçekten kaydı bulunan (ama süresi 0'a inen) günleri sıfırla.
                silinecek_gunler &= sifirlanabilir_gunler
            for gun in sorted(silinecek_gunler):
                kayitlar.append({
                    "user_id": uid, "day": gun, "total_seconds": 0, "project_breakdown_json": {},
                    "streak_days": 0, "updated_at": utc_iso,
                })
                sifirlanan += 1

        self._yetkili_istek(
            "POST",
            "/rest/v1/daily_summaries?on_conflict=user_id,day",
            govde=kayitlar,
            ek_basliklar={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )
        sonuc = {"tamam": True, "aktarilan_gun": len(kayitlar) - sifirlanan, "sifirlanan_gun": sifirlanan}
        if temizleme_hatasi:
            sonuc["temizleme_hatasi"] = temizleme_hatasi
        return sonuc

    def bulut_proje_adlarini_temizle(self) -> dict:
        """Bulutta kullanıcının KENDİ tüm `daily_summaries` satırlarındaki proje adlarını temizler.

        RLS politikası gereği yalnızca giriş yapmış kullanıcının kendi satırları güncellenir.
        """
        if not self.yapilandirildi_mi():
            raise BulutHatasi("Önce Supabase bağlantısını yapılandır.", durum_kodu=400)
        if not self.giris_yapildi_mi():
            raise BulutYetkiHatasi("Önce bulut hesabına giriş yapmalısın.", durum_kodu=401)
        uid = self.kullanici_id()
        sorgu = urllib.parse.urlencode({"user_id": f"eq.{uid}"})
        self._yetkili_istek(
            "PATCH",
            f"/rest/v1/daily_summaries?{sorgu}",
            govde={"project_breakdown_json": {}},
            ek_basliklar={"Prefer": "return=minimal"},
        )
        return {
            "tamam": True,
            "mesaj": "Buluttaki geçmiş ders/proje adları temizlendi.",
        }

    # ------------------------------------------------------------------
    #  Sosyal: Arkadaş Ekleme, Liste ve Profil Isı Haritası
    # ------------------------------------------------------------------
    def _giris_zorunlu(self) -> str:
        if not self.giris_yapildi_mi():
            raise BulutYetkiHatasi("Sosyal özellikler için önce bulut hesabına giriş yapmalısın.", durum_kodu=401)
        return self.kullanici_id()

    def arkadas_listesi_getir(self, simdi: float | None = None, bugun: date | None = None) -> dict:
        """Kabul edilmiş arkadaşları (canlı durum + bugünkü süre ile) ve bekleyen istekleri döndürür."""
        uid = self._giris_zorunlu()
        an = simdi if simdi is not None else self._saat()
        hedef_gun = bugun or takvim_gunu(an)

        sorgu = urllib.parse.urlencode({
            "or": f"(requester_id.eq.{uid},addressee_id.eq.{uid})",
            "select": "id,requester_id,addressee_id,status,created_at,updated_at",
            "order": "updated_at.desc",
        })
        baglantilar = self._yetkili_istek("GET", f"/rest/v1/friendships?{sorgu}")
        satirlar = baglantilar if isinstance(baglantilar, list) else []

        diger_idler: list[str] = []
        kabul_edilen_idler: list[str] = []
        for b in satirlar:
            durum = b.get("status")
            if durum == "blocked":
                continue
            diger = b.get("addressee_id") if b.get("requester_id") == uid else b.get("requester_id")
            if isinstance(diger, str) and _UUID_RE.fullmatch(diger):
                if diger not in diger_idler:
                    diger_idler.append(diger)
                if durum == "accepted" and diger not in kabul_edilen_idler:
                    kabul_edilen_idler.append(diger)

        # Profilin tamamı (canlı durum, arkadaş kodu) yalnızca KABUL EDİLMİŞ arkadaşlar için okunur;
        # RLS de bekleyen istekteki kişiye profil satırını açmaz.
        profiller: dict[str, dict] = {}
        if kabul_edilen_idler:
            p_sorgu = urllib.parse.urlencode({
                "id": f"in.({','.join(kabul_edilen_idler)})",
                "select": "id,username,display_name,friend_code,share_live_status,current_activity,last_seen_at",
            })
            p_yanit = self._yetkili_istek("GET", f"/rest/v1/profiles?{p_sorgu}")
            if isinstance(p_yanit, list):
                for p in p_yanit:
                    if isinstance(p, dict) and p.get("id"):
                        profiller[str(p["id"])] = p

        # Bekleyen isteklerdeki kişiler için yalnızca kullanıcı adı ve görünen ad (RPC).
        # RPC başarısız olursa liste yine gelir; adların yerinde "Kullanıcı" görünür.
        if any(i not in kabul_edilen_idler for i in diger_idler):
            try:
                b_yanit = self._yetkili_istek("POST", "/rest/v1/rpc/bekleyen_istek_profilleri", govde={})
            except BulutHatasi:
                b_yanit = []
            if isinstance(b_yanit, list):
                for p in b_yanit:
                    if isinstance(p, dict) and p.get("id") and str(p["id"]) not in profiller:
                        profiller[str(p["id"])] = {
                            "id": str(p["id"]),
                            "username": p.get("username") or "",
                            "display_name": p.get("display_name") or "",
                        }

        bugun_ozetler: dict[str, dict] = {}
        if kabul_edilen_idler:
            o_sorgu = urllib.parse.urlencode({
                "user_id": f"in.({','.join(kabul_edilen_idler)})",
                "day": f"eq.{hedef_gun.isoformat()}",
                "select": "user_id,total_seconds,streak_days,project_breakdown_json",
            })
            o_yanit = self._yetkili_istek("GET", f"/rest/v1/daily_summaries?{o_sorgu}")
            if isinstance(o_yanit, list):
                for o in o_yanit:
                    if isinstance(o, dict) and o.get("user_id"):
                        bugun_ozetler[str(o["user_id"])] = o

        arkadaslar: list[dict] = []
        gelen_istekler: list[dict] = []
        giden_istekler: list[dict] = []

        for b in satirlar:
            durum = b.get("status")
            if durum == "blocked":
                continue
            istek_gonderen_ben = b.get("requester_id") == uid
            diger_id = str(b.get("addressee_id") if istek_gonderen_ben else b.get("requester_id"))
            p = profiller.get(diger_id, {"id": diger_id, "username": "kullanici", "display_name": "Kullanıcı"})

            temel_kisi = {
                "id": diger_id,
                "arkadaslik_id": b.get("id"),
                "username": p.get("username") or "kullanici",
                "display_name": p.get("display_name") or p.get("username") or "Kullanıcı",
                "friend_code": p.get("friend_code") or "",
            }

            if durum == "accepted":
                oz = bugun_ozetler.get(diger_id, {})
                canli = arkadas_canli_durum_coz(p, an)
                arkadaslar.append({
                    **temel_kisi,
                    "canli_durum": canli,
                    "bugun_sn": _guvenli_tamsayi(oz.get("total_seconds"), 0, 86_400),
                    "seri_gun": _guvenli_tamsayi(oz.get("streak_days"), 0),
                })
            elif durum == "pending":
                istek_kaydi = {
                    **temel_kisi,
                    "istek_id": b.get("id"),
                    "created_at": b.get("created_at") or "",
                }
                if istek_gonderen_ben:
                    giden_istekler.append(istek_kaydi)
                else:
                    gelen_istekler.append(istek_kaydi)

        arkadaslar.sort(key=lambda a: (
            not a["canli_durum"]["calisiyor"],
            -a["bugun_sn"],
            a["display_name"].lower(),
        ))

        benim_profil = self.profil_getir() or self._profil or {}
        return {
            "arkadas_kodum": benim_profil.get("friend_code") or "",
            "canli_durum_paylas": bool(benim_profil.get("share_live_status")),
            "arkadaslar": arkadaslar,
            "gelen_istekler": gelen_istekler,
            "giden_istekler": giden_istekler,
        }

    def arkadas_istegi_gonder(self, arkadas_kodu: str) -> dict:
        """Arkadaş koduyla (`MERT-4821` gibi) arkadaşlık isteği gönderir."""
        self._giris_zorunlu()
        temiz_kod = (arkadas_kodu or "").strip().upper()
        if len(temiz_kod) < 4 or len(temiz_kod) > 24:
            raise ValueError("Geçerli bir arkadaş kodu gir (örn. MERT-4821).")

        yanit = self._yetkili_istek(
            "POST",
            "/rest/v1/rpc/arkadas_istegi_gonder",
            govde={"girilen_kod": temiz_kod},
        )
        veri = yanit if isinstance(yanit, dict) else {}
        kisi = veri.get("kullanici") if isinstance(veri.get("kullanici"), dict) else {}
        ad = kisi.get("display_name") or kisi.get("username") or temiz_kod
        if veri.get("otomatik_kabul"):
            mesaj = f"{ad} de sana istek göndermişti; artık arkadaşsınız!"
        else:
            mesaj = f"{ad} kullanıcısına arkadaşlık isteği gönderildi."
        return {"tamam": True, "mesaj": mesaj, "sonuc": veri}

    def arkadas_istegi_yanitla(self, istek_id: str, kabul: bool) -> dict:
        """Gelen arkadaşlık isteğini kabul eder veya reddeder."""
        uid = self._giris_zorunlu()
        temiz_id = (istek_id or "").strip()
        if not _UUID_RE.fullmatch(temiz_id):
            raise ValueError("Geçersiz arkadaşlık isteği kimliği.")

        sorgu = urllib.parse.urlencode({
            "id": f"eq.{temiz_id}",
            "addressee_id": f"eq.{uid}",
        })
        if kabul:
            satirlar = self._yetkili_istek(
                "PATCH",
                f"/rest/v1/friendships?{sorgu}&select=id,status",
                govde={"status": "accepted"},
                ek_basliklar={"Prefer": "return=representation"},
            )
            if not isinstance(satirlar, list) or not satirlar:
                raise BulutHatasi("Arkadaşlık isteği bulunamadı.", durum_kodu=404)
            return {"tamam": True, "kabul": True, "mesaj": "Arkadaşlık isteği kabul edildi."}

        self._yetkili_istek("DELETE", f"/rest/v1/friendships?{sorgu}")
        return {"tamam": True, "kabul": False, "mesaj": "Arkadaşlık isteği reddedildi."}

    def arkadas_sil(self, arkadas_kullanici_id: str) -> dict:
        """Bir arkadaşı listeden çıkarır (veya gönderilmiş bekleyen isteği iptal eder)."""
        uid = self._giris_zorunlu()
        hedef = (arkadas_kullanici_id or "").strip()
        if not _UUID_RE.fullmatch(hedef):
            raise ValueError("Geçersiz kullanıcı kimliği.")

        sorgu = urllib.parse.urlencode({
            "or": f"(and(requester_id.eq.{uid},addressee_id.eq.{hedef}),and(requester_id.eq.{hedef},addressee_id.eq.{uid}))",
        })
        self._yetkili_istek("DELETE", f"/rest/v1/friendships?{sorgu}")
        return {"tamam": True, "mesaj": "Arkadaş bağlantısı kaldırıldı."}

    def arkadas_profil_detayi(
        self,
        arkadas_id: str,
        yerel_depo: Depo,
        hedef_sn: int,
        bugun: date | None = None,
        simdi: float | None = None,
        canli_bugun_sn: int = 0,
    ) -> dict:
        """Seçilen arkadaşın yıllık ısı haritasını, serilerini ve haftalık kıyaslamasını döndürür."""
        uid = self._giris_zorunlu()
        hedef = (arkadas_id or "").strip()
        if not _UUID_RE.fullmatch(hedef):
            raise ValueError("Geçersiz arkadaş kimliği.")
        if hedef == uid:
            raise ValueError("Kendi profilin zaten Özet sekmesinde gösteriliyor.")

        # Önce kabul edilmiş arkadaşlık var mı doğrula
        f_sorgu = urllib.parse.urlencode({
            "status": "eq.accepted",
            "or": f"(and(requester_id.eq.{uid},addressee_id.eq.{hedef}),and(requester_id.eq.{hedef},addressee_id.eq.{uid}))",
            "select": "id",
        })
        bag = self._yetkili_istek("GET", f"/rest/v1/friendships?{f_sorgu}")
        if not isinstance(bag, list) or not bag:
            raise BulutYetkiHatasi("Yalnızca kabul edilmiş arkadaşlarının profilini görüntüleyebilirsin.", durum_kodu=403)

        p_sorgu = urllib.parse.urlencode({
            "id": f"eq.{hedef}",
            "select": "id,username,display_name,friend_code,share_live_status,current_activity,last_seen_at",
        })
        p_satirlar = self._yetkili_istek("GET", f"/rest/v1/profiles?{p_sorgu}")
        if not isinstance(p_satirlar, list) or not p_satirlar:
            raise BulutHatasi("Arkadaş profili bulunamadı.", durum_kodu=404)

        etkin_bugun = bugun or takvim_gunu(simdi if simdi is not None else self._saat())
        bu_pazartesi = etkin_bugun - timedelta(days=etkin_bugun.weekday())
        ilk_gun = bu_pazartesi - timedelta(weeks=52)

        o_sorgu = urllib.parse.urlencode({
            "user_id": f"eq.{hedef}",
            "and": f"(day.gte.{ilk_gun.isoformat()},day.lte.{etkin_bugun.isoformat()})",
            "select": "day,total_seconds,streak_days,project_breakdown_json",
            "order": "day.asc",
            "limit": "400",
        })
        o_satirlar = self._yetkili_istek("GET", f"/rest/v1/daily_summaries?{o_sorgu}")
        ozetler = o_satirlar if isinstance(o_satirlar, list) else []

        return arkadas_isi_ve_kiyaslama_hesapla(
            arkadas_profil=p_satirlar[0],
            arkadas_ozet_satirlari=ozetler,
            yerel_depo=yerel_depo,
            hedef_sn=hedef_sn,
            bugun=etkin_bugun,
            simdi_epoch=simdi if simdi is not None else self._saat(),
            canli_bugun_sn=canli_bugun_sn,
        )

    # ------------------------------------------------------------------
    #  Sosyal: Süreli Odak Yarışları (Düello / Oda)
    # ------------------------------------------------------------------
    def yaris_kur(
        self,
        baslik: str,
        sure_secimi: str,
        baslangic_odak_sn: int = 0,
        baslangic_oturum: int = 0,
        simdi: float | None = None,
    ) -> dict:
        """Yeni bir süreli odak yarışı (1 sa / 2 sa / Bugün / Bu Hafta) kurar ve davet kodu üretir."""
        uid = self._giris_zorunlu()
        temiz_baslik = re.sub(r"\s+", " ", (baslik or "").strip())
        if len(temiz_baslik) < 2 or len(temiz_baslik) > 100:
            raise ValueError("Yarış adı 2 ile 100 karakter arasında olmalı.")
        if sure_secimi not in GECERLI_YARIS_SURELERI:
            raise ValueError("Geçersiz yarış süresi seçimi.")

        an = simdi if simdi is not None else self._saat()
        bas_dt, bit_dt = yaris_araligi_hesapla(sure_secimi, an)
        davet_kodu = davet_kodu_uret()

        sorgu = urllib.parse.urlencode({
            "select": "id,creator_id,title,duration_preset,invite_code,starts_at,ends_at,status,created_at",
        })
        satirlar = self._yetkili_istek(
            "POST",
            f"/rest/v1/competitions?{sorgu}",
            govde={
                "creator_id": uid,
                "title": temiz_baslik,
                "duration_preset": sure_secimi,
                "invite_code": davet_kodu,
                "metric": "total_seconds",
                "starts_at": bas_dt.isoformat(timespec="seconds"),
                "ends_at": bit_dt.isoformat(timespec="seconds"),
                "status": "active",
            },
            ek_basliklar={"Prefer": "return=representation"},
        )
        if not isinstance(satirlar, list) or not satirlar:
            raise BulutHatasi("Yarış oluşturulamadı.")
        yaris = satirlar[0]

        # Kurucu kendini katılımcı olarak ekler. Yarış az önce oluşturulduğu için çakışma olamaz;
        # bu yüzden upsert (on_conflict) değil düz INSERT: upsert, kimlik sütunlarında da UPDATE
        # yetkisi ister. İkinci adım başarısız olursa sahipsiz yarış kalmaması için yarış silinir.
        try:
            self._yetkili_istek(
                "POST",
                "/rest/v1/competition_participants",
                govde={
                    "competition_id": yaris["id"],
                    "user_id": uid,
                    "focused_seconds": max(0, int(baslangic_odak_sn)),
                    "session_count": max(0, int(baslangic_oturum)),
                },
                ek_basliklar={"Prefer": "return=minimal"},
            )
        except BulutHatasi:
            try:
                sil_sorgu = urllib.parse.urlencode({"id": f"eq.{yaris['id']}", "creator_id": f"eq.{uid}"})
                self._yetkili_istek("DELETE", f"/rest/v1/competitions?{sil_sorgu}")
            except BulutHatasi:
                pass
            raise
        return {
            "tamam": True,
            "mesaj": f"'{temiz_baslik}' yarışı başlatıldı! Davet kodunu arkadaşlarınla paylaşabilirsin.",
            "yaris": yaris,
        }

    def yarisa_katil(self, davet_kodu: str) -> dict:
        """Davet koduyla (`ODAK-XXXXX`) aktif bir odak yarışına katılır."""
        self._giris_zorunlu()
        temiz_kod = (davet_kodu or "").strip().upper()
        if len(temiz_kod) < 4 or len(temiz_kod) > 24:
            raise ValueError("Geçerli bir yarış davet kodu gir (örn. ODAK-7K4M9).")

        yanit = self._yetkili_istek(
            "POST",
            "/rest/v1/rpc/yarisa_katil",
            govde={"girilen_kod": temiz_kod},
        )
        veri = yanit if isinstance(yanit, dict) else {}
        baslik = veri.get("title") or temiz_kod
        return {
            "tamam": True,
            "mesaj": f"'{baslik}' yarışına katıldın!",
            "yaris": veri,
        }

    def yaris_skorumu_guncelle(self, yaris_id: str, odak_sn: int, oturum_sayisi: int) -> None:
        """Katılımcının ilgili yarış zaman aralığındaki odak saniyesini günceller."""
        uid = self._giris_zorunlu()
        if not _UUID_RE.fullmatch(yaris_id):
            return
        sorgu = urllib.parse.urlencode({
            "competition_id": f"eq.{yaris_id}",
            "user_id": f"eq.{uid}",
        })
        self._yetkili_istek(
            "PATCH",
            f"/rest/v1/competition_participants?{sorgu}",
            govde={
                "focused_seconds": max(0, int(odak_sn)),
                "session_count": max(0, int(oturum_sayisi)),
            },
            ek_basliklar={"Prefer": "return=minimal"},
        )

    def yarisi_sonuclandir(self, yaris_id: str) -> dict:
        """Süresi dolmuş bir yarışı sonuçlandırıp kazananı ve özet kartını kaydeder."""
        self._giris_zorunlu()
        if not _UUID_RE.fullmatch(yaris_id):
            raise ValueError("Geçersiz yarış kimliği.")
        yanit = self._yetkili_istek(
            "POST",
            "/rest/v1/rpc/yarisi_sonuclandir",
            govde={"hedef_yaris_id": yaris_id},
        )
        return yanit if isinstance(yanit, dict) else {}

    def _yaris_katilimci_adlari(self, yaris_idler: list[str]) -> dict[tuple[str, str], dict]:
        """Yarış ekranı için katılımcı adlarını RPC'den alır: {(yaris_id, user_id): {username, display_name}}.

        Profil tablosu yarış üzerinden hiç açılmaz; hem aktif hem bitmiş yarışlardaki katılımcı
        adları yalnızca bu RPC'den gelir. RPC başarısız olursa sıralama yine gösterilir, adların
        yerinde "Kullanıcı" yazar.
        """
        temiz = [i for i in yaris_idler if _UUID_RE.fullmatch(i)]
        if not temiz:
            return {}
        try:
            yanit = self._yetkili_istek(
                "POST",
                "/rest/v1/rpc/yaris_katilimci_adlari",
                govde={"yaris_idler": temiz},
            )
        except BulutHatasi:
            return {}
        adlar: dict[tuple[str, str], dict] = {}
        for s in yanit if isinstance(yanit, list) else []:
            if isinstance(s, dict) and s.get("competition_id") and s.get("user_id"):
                adlar[(str(s["competition_id"]), str(s["user_id"]))] = {
                    "username": s.get("username") or "",
                    "display_name": s.get("display_name") or "",
                }
        return adlar

    def yarislari_listele_ve_guncelle(
        self,
        aralik_hesaplayici: Callable[[float, float], tuple[int, int]] | None = None,
        simdi: float | None = None,
    ) -> dict:
        """Kullanıcının dahil olduğu aktif ve tamamlanmış odak yarışlarını skorlarıyla döndürür.

        `aralik_hesaplayici(bas_epoch, bit_epoch)` verilirse aktif yarışlardaki yerel çalışma
        süresi önce Supabase'e eşitlenir ve süresi dolan yarışlar otomatik sonuçlandırılır.
        """
        uid = self._giris_zorunlu()
        an = simdi if simdi is not None else self._saat()

        sorgu = urllib.parse.urlencode({
            "select": (
                "id,creator_id,title,duration_preset,invite_code,starts_at,ends_at,status,"
                "winner_user_id,summary_json,created_at,"
                "competition_participants(user_id,focused_seconds,session_count,joined_at,updated_at)"
            ),
            "order": "created_at.desc",
            "limit": "30",
        })
        yanit = self._yetkili_istek("GET", f"/rest/v1/competitions?{sorgu}")
        ham_liste = yanit if isinstance(yanit, list) else []
        katilimci_adlari = self._yaris_katilimci_adlari(
            [str(y["id"]) for y in ham_liste if isinstance(y, dict) and y.get("id")]
        )

        aktif_yarislar: list[dict] = []
        tamamlanan_yarislar: list[dict] = []

        for y in ham_liste:
            if not isinstance(y, dict) or not y.get("id"):
                continue
            yaris_id = str(y["id"])
            durum = str(y.get("status") or "active")
            if durum == "cancelled":
                continue

            bas_epoch = iso_zaman_coz(y.get("starts_at")) or an
            bit_epoch = iso_zaman_coz(y.get("ends_at")) or an
            katilimcilar_ham = y.get("competition_participants")
            katilimci_listesi = katilimcilar_ham if isinstance(katilimcilar_ham, list) else []

            # Aktif yarışta yerel kullanıcının o zaman aralığındaki odak süresini eşitle
            if durum == "active" and aralik_hesaplayici is not None:
                etkin_bit = min(bit_epoch, an)
                yerel_sn, yerel_oturum = (
                    aralik_hesaplayici(bas_epoch, etkin_bit) if etkin_bit > bas_epoch else (0, 0)
                )
                benim_satir = next((k for k in katilimci_listesi if k.get("user_id") == uid), None)
                mevcut_sn = _guvenli_tamsayi((benim_satir or {}).get("focused_seconds"), 0)
                mevcut_oturum = _guvenli_tamsayi((benim_satir or {}).get("session_count"), 0)
                if yerel_sn != mevcut_sn or yerel_oturum != mevcut_oturum:
                    try:
                        self.yaris_skorumu_guncelle(yaris_id, yerel_sn, yerel_oturum)
                        if benim_satir is not None:
                            benim_satir["focused_seconds"] = yerel_sn
                            benim_satir["session_count"] = yerel_oturum
                    except BulutHatasi:
                        pass

            # Süresi dolmuş (ve son skor eşitleme toleransı geçmiş) yarışı sonuçlandır (O2)
            ozet_json = y.get("summary_json") if isinstance(y.get("summary_json"), dict) else {}
            if durum == "active" and an >= bit_epoch + YARIS_SONUCLANDIRMA_TOLERANS_SN:
                try:
                    ozet_json = self.yarisi_sonuclandir(yaris_id)
                    durum = "completed"
                except BulutHatasi:
                    pass

            # Katılımcı skor tablosunu sırala
            skor_tablosu: list[dict] = []
            for k in katilimci_listesi:
                if not isinstance(k, dict):
                    continue
                k_uid = str(k.get("user_id") or "")
                prof = katilimci_adlari.get((yaris_id, k_uid), {})
                skor_tablosu.append({
                    "user_id": k_uid,
                    "ben_mi": k_uid == uid,
                    "username": prof.get("username") or "kullanici",
                    "display_name": prof.get("display_name") or prof.get("username") or "Kullanıcı",
                    "focused_seconds": _guvenli_tamsayi(k.get("focused_seconds"), 0),
                    "session_count": _guvenli_tamsayi(k.get("session_count"), 0),
                    "joined_at": str(k.get("joined_at") or ""),
                })
            skor_tablosu.sort(key=lambda s: (-s["focused_seconds"], -s["session_count"], s["joined_at"]))
            for sira_no, satir in enumerate(skor_tablosu, start=1):
                satir["sira"] = sira_no

            preset = str(y.get("duration_preset") or "1h")
            ortak_bilgi = {
                "id": yaris_id,
                "title": y.get("title") or "Odak Yarışı",
                "duration_preset": preset,
                "sure_etiketi": YARIS_SURE_ETIKETLERI.get(preset, preset),
                "invite_code": y.get("invite_code") or "",
                "starts_at": y.get("starts_at") or "",
                "ends_at": y.get("ends_at") or "",
                "baslangic_epoch": round(bas_epoch),
                "bitis_epoch": round(bit_epoch),
                "toplam_sure_sn": max(1, round(bit_epoch - bas_epoch)),
                "status": durum,
                "katilimcilar": skor_tablosu,
                "toplam_grup_odak_sn": sum(s["focused_seconds"] for s in skor_tablosu),
            }

            if durum == "active" and bit_epoch > an:
                aktif_yarislar.append({
                    **ortak_bilgi,
                    "kalan_sn": max(0, round(bit_epoch - an)),
                })
            else:
                # Özet kartı boşsa istemci tarafında mevcut sıralamadan tamamla
                if not ozet_json:
                    en_iyi = skor_tablosu[0] if skor_tablosu and skor_tablosu[0]["focused_seconds"] > 0 else None
                    berabere = (
                        len(skor_tablosu) >= 2
                        and en_iyi is not None
                        and skor_tablosu[1]["focused_seconds"] == en_iyi["focused_seconds"]
                    )
                    ozet_json = {
                        "toplam_odak_sn": ortak_bilgi["toplam_grup_odak_sn"],
                        "katilimci_sayisi": len(skor_tablosu),
                        "kazanan_id": None if (en_iyi is None or berabere) else en_iyi["user_id"],
                        "kazanan_username": "" if en_iyi is None else en_iyi["username"],
                        "kazanan_display_name": "" if en_iyi is None else en_iyi["display_name"],
                        "kazanan_odak_sn": 0 if en_iyi is None else en_iyi["focused_seconds"],
                        "berabere": berabere,
                        "siralama": skor_tablosu,
                    }
                tamamlanan_yarislar.append({
                    **ortak_bilgi,
                    "kalan_sn": 0,
                    "ozet": ozet_json,
                })

        aktif_yarislar.sort(key=lambda a: a["bitis_epoch"])
        return {
            "aktif_yarislar": aktif_yarislar,
            "tamamlanan_yarislar": tamamlanan_yarislar,
        }

    # ------------------------------------------------------------------
    #  Yetkili Geri Bildirim Sistemi (tester ve admin rolleri)
    # ------------------------------------------------------------------
    def _yetki_dogrula(self, yalniz_admin: bool = False) -> dict:
        if not self.giris_yapildi_mi():
            raise BulutYetkiHatasi("Geri bildirim paneli için önce giriş yapmalısın.", durum_kodu=401)
        profil = self.profil_getir() or self._profil
        rol = str((profil or {}).get("role") or "user")
        if yalniz_admin and rol != "admin":
            raise BulutYetkiHatasi("Bu işlem yalnızca admin rolündeki kullanıcılar içindir.", durum_kodu=403)
        if rol not in ("admin", "tester"):
            raise BulutYetkiHatasi("Geri bildirim paneli yalnızca tester ve admin kullanıcılarına açıktır.", durum_kodu=403)
        return profil or {}

    def geri_bildirim_listele(self) -> dict:
        """`admin` için tüm gelen kutusunu, `tester` için kendi kayıtlarını döndürür."""
        profil = self._yetki_dogrula(yalniz_admin=False)
        rol = str(profil.get("role") or "user")
        uid = self.kullanici_id()

        parametreler: dict[str, str] = {
            "order": "created_at.desc",
            "limit": "200" if rol == "admin" else "100",
        }
        if rol == "admin":
            parametreler["select"] = (
                "id,user_id,category,title,description,context_json,status,admin_note,"
                "created_at,updated_at,profiles(username,display_name,role)"
            )
        else:
            parametreler["user_id"] = f"eq.{uid}"
            parametreler["select"] = (
                "id,user_id,category,title,description,context_json,status,admin_note,"
                "created_at,updated_at"
            )

        sorgu = urllib.parse.urlencode(parametreler)
        satirlar = self._yetkili_istek("GET", f"/rest/v1/feedback_items?{sorgu}")
        kayitlar = satirlar if isinstance(satirlar, list) else []
        return {
            "rol": rol,
            "admin_mi": rol == "admin",
            "kayitlar": kayitlar,
        }

    def geri_bildirim_gonder(
        self,
        kategori: str,
        aciklama: str,
        baslik: str | None = None,
        baglam: dict | None = None,
        surum: str = __version__,
    ) -> dict:
        """Yeni geri bildirim kaydı açar (`tester` veya `admin`)."""
        self._yetki_dogrula(yalniz_admin=False)
        temiz_kategori = (kategori or "").strip().lower()
        if temiz_kategori not in GECERLI_KATEGORILER:
            raise ValueError("Kategori hata, tasarim veya fikir olmalı.")
        temiz_aciklama = (aciklama or "").strip()
        if len(temiz_aciklama) < 5:
            raise ValueError("Açıklama en az 5 karakter olmalı.")
        if len(temiz_aciklama) > 4000:
            raise ValueError("Açıklama en fazla 4000 karakter olabilir.")

        temiz_baslik = geri_bildirim_basligi_uret(baslik, temiz_aciklama)
        temiz_baglam = geri_bildirim_baglami_temizle(baglam, surum=surum)

        sorgu = urllib.parse.urlencode({
            "select": "id,user_id,category,title,description,context_json,status,admin_note,created_at,updated_at",
        })
        satirlar = self._yetkili_istek(
            "POST",
            f"/rest/v1/feedback_items?{sorgu}",
            govde={
                "user_id": self.kullanici_id(),
                "category": temiz_kategori,
                "title": temiz_baslik,
                "description": temiz_aciklama,
                "context_json": temiz_baglam,
            },
            ek_basliklar={"Prefer": "return=representation"},
        )
        kayit = satirlar[0] if (isinstance(satirlar, list) and satirlar) else {}
        return {"tamam": True, "kayit": kayit}

    def geri_bildirim_yonet(self, bildirim_id: str, yeni_durum: str, admin_notu: str = "") -> dict:
        """Bir geri bildirimin durumunu ve admin notunu günceller (yalnızca `admin`)."""
        self._yetki_dogrula(yalniz_admin=True)
        temiz_id = (bildirim_id or "").strip()
        if not _UUID_RE.fullmatch(temiz_id):
            raise ValueError("Geçersiz geri bildirim kimliği.")
        temiz_durum = (yeni_durum or "").strip().lower()
        if temiz_durum not in GECERLI_DURUMLAR:
            raise ValueError("Geçersiz durum değeri.")
        temiz_not = (admin_notu or "").strip()
        if len(temiz_not) > 2000:
            raise ValueError("Admin notu en fazla 2000 karakter olabilir.")

        sorgu = urllib.parse.urlencode({
            "id": f"eq.{temiz_id}",
            "select": (
                "id,user_id,category,title,description,context_json,status,admin_note,"
                "created_at,updated_at,profiles(username,display_name,role)"
            ),
        })
        satirlar = self._yetkili_istek(
            "PATCH",
            f"/rest/v1/feedback_items?{sorgu}",
            govde={
                "status": temiz_durum,
                "admin_note": temiz_not,
            },
            ek_basliklar={"Prefer": "return=representation"},
        )
        if not isinstance(satirlar, list) or not satirlar:
            raise BulutHatasi("Geri bildirim kaydı bulunamadı.", durum_kodu=404)
        return {"tamam": True, "kayit": satirlar[0]}


class BulutSenkronlayici:
    """Arka planda periyodik olarak (varsayılan 5 dk) ve oturum bitimlerinde özeti eşitler.

    Hesapsız veya çevrimdışı çalışmada hiçbir hata fırlatmaz ve takip döngüsünü bekletmez.
    """

    def __init__(
        self,
        istemci: BulutIstemci,
        depo: Depo,
        takipci,
        ayarlar_kaynagi: Callable[[], dict],
        en_sik_oturum_senkron_sn: float = EN_SIK_OTURUM_SENKRON_SN,
        saat: Callable[[], float] = time.time,
        checkpaper_durum_dosyasi: Path | None = None,
        checkpaper_pc_adi: str | None = None,
        mobil_durum_dosyasi: Path | None = None,
    ):
        self._saat = saat   # Testler sabit bir saat verir
        self.istemci = istemci
        self.depo = depo
        self.takipci = takipci
        self._ayarlar_al = ayarlar_kaynagi
        self.en_sik_oturum_senkron_sn = en_sik_oturum_senkron_sn

        self._uyandir = threading.Event()
        self._dur = False
        self._oturum_tetiklendi = False
        self._aktif_yaris_var = False
        self._gecmis_aktarilan_kullanici = ""
        self._son_esitlenen_gun: date | None = None
        self._son_esitlenen_kullanici = ""
        self._son_deneme_mono = 0.0
        self._kilit = threading.Lock()
        self._esitleme_kilidi = threading.Lock()
        self._tekrar_esitle = False
        self._tekrar_tam_gecmis = False
        self._tekrar_canli_temizle = False
        self._thread: threading.Thread | None = None

        # CheckPaper oturum eşitlemesi (isteğe bağlı; durum dosyası verilmezse hiç kurulmaz).
        self.checkpaper = None
        if checkpaper_durum_dosyasi is not None:
            from heatmap.checkpaper import CheckPaperSenkron   # Dairesel içe aktarmayı önlemek için burada
            self.checkpaper = CheckPaperSenkron(istemci, depo, checkpaper_durum_dosyasi, pc_adi=checkpaper_pc_adi)

        # Heatmap Mobil: tablet/telefon oturumlarını çekme (isteğe bağlı; durum dosyası verilmezse kurulmaz).
        self.mobil = None
        if mobil_durum_dosyasi is not None:
            from heatmap.mobil import MobilCekici   # Dairesel içe aktarmayı önlemek için burada
            self.mobil = MobilCekici(istemci, depo, mobil_durum_dosyasi)

    def checkpaper_etkin_mi(self) -> bool:
        ayarlar = self._ayarlar_al() or {}
        return bool(ayarlar.get("bulut", {}).get("checkpaper_senkron", False))

    def checkpaper_durumu(self) -> dict:
        """Arayüz için CheckPaper durumu (gizli bilgi içermez)."""
        temel = {"etkin": self.checkpaper_etkin_mi(), "iptal_edildi": False, "uyari": "",
                 "cihaz_bagli": False, "son_senkron": None, "son_hata": ""}
        if self.checkpaper is None:
            return temel
        try:
            return {**temel, **self.checkpaper.durum()}
        except Exception:
            _gunluk.exception("CheckPaper durumu okunamadı")
            return temel

    def _checkpaper_esitle(self, simdi_epoch: float) -> None:
        """CheckPaper eşitlemesi: genel (public) eşitlemeden BAĞIMSIZ; hatası onu asla bozmaz."""
        if self.checkpaper is None or not self.checkpaper_etkin_mi():
            return
        try:
            acik_id = getattr(self.takipci, "acik_oturum_id", lambda: None)()
            self.checkpaper.esitle(simdi_epoch, acik_id)
        except Exception:
            _gunluk.exception("CheckPaper eşitlemesinde beklenmeyen hata")

    def mobil_etkin_mi(self) -> bool:
        ayarlar = self._ayarlar_al() or {}
        return bool(ayarlar.get("bulut", {}).get("mobil_oturumlari_cek", False))

    def mobil_durumu(self) -> dict:
        """Arayüz için Heatmap Mobil çekme durumu (gizli bilgi içermez)."""
        temel = {"etkin": self.mobil_etkin_mi(), "son_cekim": None, "son_cekilen": 0, "atlanan": 0, "son_hata": ""}
        if self.mobil is None:
            return temel
        try:
            return {**temel, **self.mobil.durum()}
        except Exception:
            _gunluk.exception("Mobil çekme durumu okunamadı")
            return temel

    def _mobil_cek(self, simdi_epoch: float) -> None:
        """Tablet/telefon oturumlarını çeker; hatası genel eşitlemeyi asla bozmaz."""
        if self.mobil is None or not self.mobil_etkin_mi():
            return
        try:
            self.mobil.cek(simdi_epoch)
        except Exception:
            _gunluk.exception("Mobil oturum çekmede beklenmeyen hata")

    def aktif_yaris_bildir(self, var_mi: bool = True) -> None:
        """Yeni yarış kurulduğunda veya katılındığında eşitleme sıklığını 1–2 dakikaya düşürür."""
        with self._kilit:
            self._aktif_yaris_var = bool(var_mi)
        if var_mi:
            self._uyandir.set()

    def _aralik_sn(self) -> float:
        ayarlar = self._ayarlar_al() or {}
        dakika = ayarlar.get("bulut", {}).get("senkron_araligi_dk", 5)
        try:
            normal = max(60.0, float(dakika) * 60.0)
        except (TypeError, ValueError):
            normal = 300.0
        with self._kilit:
            if self._aktif_yaris_var:
                return min(normal, YARIS_AKTIF_SENKRON_SN)
        return normal

    def _bekleme_sn(self) -> float:
        """Sıradaki eşitlemeye kadar beklenecek süre.

        Gece taşması açıkken CheckPaper'ın süren bloğu 04:00'ten önce görmesi gerekir: pencerenin
        başında mutlaka uyanılır ve pencere boyunca en geç 5 dakikada bir eşitlenir.
        """
        normal = self._aralik_sn()
        if self.checkpaper is None or not self.checkpaper_etkin_mi():
            return normal
        kalan = self.depo.gece_penceresine_kalan_sn(self._saat())
        if kalan is None:
            return normal
        return min(normal, kalan if kalan > 0 else GECE_SENKRON_SN)

    def _canli_paylas_tercihi(self) -> bool:
        durum = self.istemci.durum()
        profil = durum.get("profil")
        if isinstance(profil, dict) and "share_live_status" in profil:
            return bool(profil["share_live_status"])
        ayarlar = self._ayarlar_al() or {}
        return bool(ayarlar.get("bulut", {}).get("canli_durum_paylas", False))

    def simdi_esitle(self, canli_durum_temizle: bool = False, tam_gecmis: bool = False) -> dict:
        """Anlık günlük çalışma özetini, canlı durumu ve aktif yarış skorunu hemen eşitler."""
        if not self.istemci.giris_yapildi_mi():
            return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmamış."}

        if not self._esitleme_kilidi.acquire(blocking=False):
            # Eşitleme zaten sürüyorsa çakışan ikinci bir ağ isteği atma; süren eşitleme
            # bittiğinde taze değerle bir geçiş daha yapılmasını işaretle (O4).
            with self._kilit:
                self._tekrar_esitle = True
                self._tekrar_tam_gecmis = self._tekrar_tam_gecmis or tam_gecmis
                self._tekrar_canli_temizle = self._tekrar_canli_temizle or canli_durum_temizle
            return {"tamam": True, "kuyruga_alindi": True}

        try:
            sonuc = self._simdi_esitle_tek(
                canli_durum_temizle=canli_durum_temizle,
                tam_gecmis=tam_gecmis,
            )
            while True:
                with self._kilit:
                    if not self._tekrar_esitle:
                        break
                    self._tekrar_esitle = False
                    sonraki_gecmis = self._tekrar_tam_gecmis
                    sonraki_temizle = self._tekrar_canli_temizle
                    self._tekrar_tam_gecmis = False
                    self._tekrar_canli_temizle = False
                sonuc = self._simdi_esitle_tek(
                    canli_durum_temizle=sonraki_temizle,
                    tam_gecmis=sonraki_gecmis,
                )
            return sonuc
        finally:
            self._esitleme_kilidi.release()

    def _simdi_esitle_tek(self, canli_durum_temizle: bool = False, tam_gecmis: bool = False) -> dict:
        if not self.istemci.giris_yapildi_mi():
            return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmamış."}

        # Tablet/telefon oturumları günlük özet hesaplanmadan ÖNCE çekilir: böylece buluta giden
        # günlük toplam ve yarış skoru tablet süresini bu turda görür. Kapanışta ek istek atılmaz.
        if not canli_durum_temizle:
            self._mobil_cek(self._saat())

        ayarlar = self._ayarlar_al() or {}
        hedef_sn = int(ayarlar.get("hedef", {}).get("gunluk_dk", 0) * 60)
        bulut_ayari = ayarlar.get("bulut", {})
        proje_paylas = bool(bulut_ayari.get("proje_adlari_paylas", False))
        gecmis_yukle = bool(bulut_ayari.get("gecmis_yukle", False))
        takip_durum = self.takipci.durum()
        simdi_epoch = self._saat()
        bugun = takvim_gunu(simdi_epoch)   # Bulutun ortak günü: takvim gece yarısı
        canli_bugun = canli_takvim_gunu_sn(self.depo, self.takipci, simdi_epoch)
        uid = self.istemci.kullanici_id()

        with self._kilit:
            ilk_kez = bool(uid and self._gecmis_aktarilan_kullanici != uid)
            onceki_gun = self._son_esitlenen_gun if self._son_esitlenen_kullanici == uid else None

        # Geçmiş yükleme açıksa: ilk girişte veya elle senkronda son 30 günün aktif özetlerini aktar.
        # Kapalıysa (varsayılan) yalnızca bugünden itibaren günlük toplamlar gider.
        gecmis_gonderildi = False
        if gecmis_yukle and (tam_gecmis or ilk_kez) and not canli_durum_temizle:
            try:
                aralik = gecmis_aralik(bugun, GECMIS_YUKLEME_GUN_SAYISI)
                gecmis = gecmis_gunluk_ozetleri_hazirla(
                    depo=self.depo,
                    hedef_sn=hedef_sn,
                    bugun=bugun,
                    gun_sayisi=GECMIS_YUKLEME_GUN_SAYISI,
                    canli_bugun_sn=canli_bugun,
                    proje_paylas=proje_paylas,
                )
                # Yalnızca yerelde gerçekten oturum kaydı bulunan günler sıfırlanabilir;
                # boş veya yeni yerel veritabanı buluttaki eski günleri 0'a çekmez.
                kayitli_gunler = takvim_depo(self.depo).kayitli_gunler(*aralik)
                gecmis_sonuc = self.istemci.gecmis_ozetleri_esitle(
                    gecmis,
                    aralik=aralik,
                    sifirlanabilir_gunler=kayitli_gunler,
                )
                # Temizlik sorgusu başarısızsa sonraki turda yeniden denenmeli.
                if not gecmis_sonuc.get("temizleme_hatasi"):
                    with self._kilit:
                        self._gecmis_aktarilan_kullanici = uid
                gecmis_gonderildi = True
            except BulutHatasi:
                pass

        # Gece yarısı devri (O1): son eşitlenen günden düne kadar her gün sırayla gönderilir
        # (çevrimdışı kalınan günler atlanmaz); biri hata verirse döngü durur ama bugün yine denenir.
        ilk_gonderilemeyen: date | None = None
        devir_denendi = False
        if (
            not gecmis_gonderildi
            and not canli_durum_temizle
            and onceki_gun is not None
            and onceki_gun < bugun
        ):
            devir_denendi = True
            gun = max(onceki_gun, bugun - timedelta(days=GECMIS_YUKLEME_GUN_SAYISI))
            while gun < bugun:
                try:
                    onceki_ozet = gunluk_ozet_verisi_hazirla(
                        depo=self.depo,
                        hedef_sn=hedef_sn,
                        gun=gun,
                        proje_paylas=proje_paylas,
                    )
                    self.istemci.gunluk_ozet_satiri_gonder(onceki_ozet, simdi=simdi_epoch)
                except BulutHatasi:
                    ilk_gonderilemeyen = gun
                    break
                gun += timedelta(days=1)

        ozet = gunluk_ozet_verisi_hazirla(
            depo=self.depo,
            hedef_sn=hedef_sn,
            gun=bugun,
            canli_toplam_sn=canli_bugun,
            proje_paylas=proje_paylas,
        )
        paylas = self._canli_paylas_tercihi()
        aktivite = "" if canli_durum_temizle else canli_aktivite_metni(
            takip_durum,
            paylas_acik=paylas,
            proje_paylas=proje_paylas,
        )

        with self._kilit:
            self._son_deneme_mono = time.monotonic()
        sonuc = self.istemci.gunluk_ozet_esitle(ozet=ozet, canli_aktivite=aktivite, simdi=simdi_epoch)
        # Devirde hata olduysa yalnızca ilk gönderilemeyen güne kadar ilerle; sonraki tur oradan sürsün.
        if ilk_gonderilemeyen is not None:
            with self._kilit:
                self._son_esitlenen_gun = ilk_gonderilemeyen
                self._son_esitlenen_kullanici = uid
        elif sonuc.get("tamam") or devir_denendi:
            with self._kilit:
                self._son_esitlenen_gun = bugun
                self._son_esitlenen_kullanici = uid

        # Aktif odak yarışları varsa skorları güncelle ve 75 sn'lik hızlı kipi ayarla.
        # Kapanışta veya günlük özet gönderilemediyse ek ağ isteği atılmaz (durdur <= 10 sn).
        if not canli_durum_temizle and sonuc.get("tamam") and hasattr(self.takipci, "aralik_ders_ozeti"):
            try:
                simdi_epoch = self._saat()
                yaris_veri = self.istemci.yarislari_listele_ve_guncelle(
                    aralik_hesaplayici=lambda b, s: self.takipci.aralik_ders_ozeti(b, s, simdi=simdi_epoch),
                    simdi=simdi_epoch,
                )
                with self._kilit:
                    self._aktif_yaris_var = bool(yaris_veri.get("aktif_yarislar"))
            except BulutHatasi:
                pass

        # CheckPaper oturumları: kapanışta (durdur <= 10 sn kuralı) hiçbir ek istek atılmaz.
        if not canli_durum_temizle:
            self._checkpaper_esitle(self._saat())

        return sonuc

    def oturum_kapandi_bildir(self) -> None:
        """Takipci bir oturumu kapattığında çağrılır; takip thread'ini hiç bloklamaz."""
        if not self.istemci.giris_yapildi_mi():
            return
        with self._kilit:
            self._oturum_tetiklendi = True
        self._uyandir.set()

    def _dongu(self) -> None:
        while not self._dur:
            self._uyandir.wait(timeout=self._bekleme_sn())
            self._uyandir.clear()
            if self._dur:
                break

            with self._kilit:
                oturum_tetikli = self._oturum_tetiklendi
                self._oturum_tetiklendi = False
                gecen = time.monotonic() - self._son_deneme_mono

            if oturum_tetikli and self._son_deneme_mono > 0 and gecen < self.en_sik_oturum_senkron_sn:
                continue

            try:
                self.simdi_esitle()
            except Exception:
                # Bulut hatası arka plan döngüsünü veya yerel çalışmayı asla kırmamalı;
                # ancak beklenmeyen hatalar sessizce kaybolmasın diye günlüğe yazılır.
                _gunluk.exception("Arka plan bulut eşitleme döngüsünde beklenmeyen hata")

    def baslat(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._dur = False
        self._thread = threading.Thread(target=self._dongu, name="bulut-senkron", daemon=True)
        self._thread.start()
        # Giriş yapılmış bir hesap varsa açılıştan kısa süre sonra ilk eşitlemeyi tetikle.
        if self.istemci.giris_yapildi_mi():
            self._uyandir.set()

    def durdur(self) -> None:
        """Program kapanırken arka plan döngüsünü durdurur ve son özeti sessizce gönderir."""
        self._dur = True
        self._uyandir.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        if self.istemci.giris_yapildi_mi():
            try:
                self.simdi_esitle(canli_durum_temizle=True)
            except Exception:
                pass
