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
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from heatmap import __version__
from heatmap.depo import Depo, gun_araligi
from heatmap.ozet import seri_ozeti
from heatmap.proje import proje_temizle

GECERLI_KATEGORILER = ("hata", "tasarim", "fikir")
GECERLI_DURUMLAR = ("yeni", "inceleniyor", "yapildi", "reddedildi")
GUVENLI_BAGLAM_ANAHTARLARI = ("aktif_sekme", "tema", "surum", "platform")

_KULLANICI_ADI_RE = re.compile(r"^[a-z0-9_]{3,30}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

AG_ZAMAN_ASIMI_SN = 10
TOKEN_YENILEME_PAYI_SN = 60
EN_SIK_OTURUM_SENKRON_SN = 20.0


class BulutHatasi(Exception):
    """Supabase ağ, doğrulama veya API hataları için kullanıcıya gösterilebilir Türkçe hata."""

    def __init__(self, mesaj: str, durum_kodu: int | None = None):
        super().__init__(mesaj)
        self.durum_kodu = durum_kodu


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


def canli_aktivite_metni(takipci_durumu: dict, paylas_acik: bool) -> str:
    """Canlı durum paylaşımı açıksa pencere başlığı İÇERMEYEN kısa durum metni üretir."""
    if not paylas_acik:
        return ""
    if takipci_durumu.get("duraklatildi"):
        return "Duraklatıldı"
    if takipci_durumu.get("calisiyor"):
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
) -> dict:
    """`daily_summaries` tablosuna gönderilecek başlıksız ve URL'siz günlük özeti üretir."""
    bas, bit = gun_araligi(gun)
    kayitli_sn = round(depo.ders_suresi(bas, bit))
    toplam_sn = max(kayitli_sn, int(canli_toplam_sn or 0))
    toplam_sn = min(86_400, max(0, toplam_sn))

    proje_dagilimi: dict[str, int] = {}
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


def _supabase_hata_cevir(kod: int, ham_govde: str) -> str:
    """Supabase Auth / PostgREST hata yanıtlarını anlaşılır Türkçe mesaja çevirir."""
    ayrinti = ""
    try:
        veri = json.loads(ham_govde) if ham_govde else {}
        if isinstance(veri, dict):
            ayrinti = str(
                veri.get("msg")
                or veri.get("error_description")
                or veri.get("message")
                or veri.get("error")
                or ""
            ).strip()
    except json.JSONDecodeError:
        ayrinti = (ham_govde or "").strip()[:200]

    kucuk = ayrinti.lower()
    if "invalid login credentials" in kucuk:
        return "E-posta veya şifre hatalı."
    if "email not confirmed" in kucuk:
        return "E-posta adresi henüz doğrulanmamış. Gelen kutunu kontrol et."
    if "user already registered" in kucuk or "already been registered" in kucuk:
        return "Bu e-posta adresiyle zaten kayıtlı bir hesap var."
    if "profiles_username_key" in kucuk or ("duplicate key" in kucuk and "username" in kucuk):
        return "Bu kullanıcı adı zaten alınmış; başka bir kullanıcı adı dene."
    if "password should be at least" in kucuk:
        return "Şifre en az 6 karakter olmalı."
    if "rate limit" in kucuk or kod == 429:
        return "Çok sık istek gönderildi; lütfen biraz bekleyip tekrar dene."
    if "row-level security" in kucuk or kod == 403:
        return "Bu işlem için hesabının yetkisi bulunmuyor."
    if kod == 401:
        return "Oturum süresi doldu veya anahtar geçersiz; lütfen yeniden giriş yap."
    if ayrinti:
        return f"Bulut hatası ({kod}): {ayrinti}"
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
        try:
            self.oturum_dosyasi.parent.mkdir(parents=True, exist_ok=True)
            kayit = dict(self._oturum)
            if self._profil is not None:
                kayit["profil"] = self._profil
            gecici = self.oturum_dosyasi.with_suffix(".json.yaziliyor")
            gecici.write_text(json.dumps(kayit, ensure_ascii=False, indent=2), encoding="utf-8")
            gecici.replace(self.oturum_dosyasi)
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
            "Authorization": f"Bearer {token or self.supabase_anon_key}",
            "Accept": "application/json",
            "User-Agent": f"Heatmap/{__version__}",
        }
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
            mesaj = _supabase_hata_cevir(hata.code, hata_govde)
            if hata.code in (401, 403):
                raise BulutYetkiHatasi(mesaj, durum_kodu=hata.code) from hata
            raise BulutHatasi(mesaj, durum_kodu=hata.code) from hata
        except (urllib.error.URLError, TimeoutError, OSError) as hata:
            raise BulutHatasi("Bulut sunucusuna ulaşılamadı (internet bağlantını kontrol et).") from hata
        except json.JSONDecodeError as hata:
            raise BulutHatasi("Bulut sunucusundan beklenmeyen yanıt alındı.") from hata

    def _oturum_yanitini_uygula(self, yanit: dict) -> None:
        kullanici = yanit.get("user") if isinstance(yanit.get("user"), dict) else {}
        erisim = str(yanit.get("access_token") or "")
        yenileme = str(yanit.get("refresh_token") or "")
        gecerlilik_sn = int(yanit.get("expires_in") or 3600)
        bitis = yanit.get("expires_at")
        bitis_epoch = float(bitis) if isinstance(bitis, (int, float)) else (self._saat() + gecerlilik_sn)

        self._oturum = {
            "supabase_url": self.supabase_url,
            "access_token": erisim,
            "refresh_token": yenileme,
            "expires_at": bitis_epoch,
            "user_id": str(kullanici.get("id") or self._oturum.get("user_id") or ""),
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

    # ------------------------------------------------------------------
    #  Hesap Yönetimi (Kayıt / Giriş / Çıkış / Profil)
    # ------------------------------------------------------------------
    def kayit_ol(self, eposta: str, sifre: str, kullanici_adi: str, gorunen_ad: str = "") -> dict:
        """Yeni Supabase kullanıcısı kaydeder ve oturum dönerse profili hazırlar."""
        temiz_eposta = (eposta or "").strip().lower()
        if "@" not in temiz_eposta or len(temiz_eposta) < 5:
            raise ValueError("Geçerli bir e-posta adresi gir.")
        if len(sifre or "") < 6:
            raise ValueError("Şifre en az 6 karakter olmalı.")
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
            self._profil_getir_veya_olustur(temiz_kullanici, temiz_gorunen)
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

        varsayilan_ad = re.sub(r"[^a-z0-9_]", "", temiz_eposta.split("@", 1)[0])[:24] or "kullanici"
        if len(varsayilan_ad) < 3:
            varsayilan_ad = f"kullanici_{self.kullanici_id()[:6]}"
        self._profil_getir_veya_olustur(varsayilan_ad, varsayilan_ad)
        return {
            "tamam": True,
            "mesaj": "Bulut hesabına giriş yapıldı.",
            "durum": self.durum(),
        }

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
            aday = f"kullanici_{uid.replace('-', '')[:6]}"
        satirlar = self._yetkili_istek(
            "POST",
            "/rest/v1/profiles?select=id,username,display_name,friend_code,role,share_live_status,current_activity,last_seen_at",
            govde={
                "id": uid,
                "username": aday,
                "display_name": (yedek_gorunen_ad or aday)[:60],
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
            self._yetkili_istek(
                "POST",
                "/rest/v1/daily_summaries?on_conflict=user_id,day",
                govde=kayit,
                ek_basliklar={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )

            profil_guncelleme: dict[str, object] = {
                "last_seen_at": utc_iso,
                "current_activity": (canli_aktivite or "")[:120],
            }
            if paylas_acik is not None:
                profil_guncelleme["share_live_status"] = bool(paylas_acik)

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
    ):
        self.istemci = istemci
        self.depo = depo
        self.takipci = takipci
        self._ayarlar_al = ayarlar_kaynagi
        self.en_sik_oturum_senkron_sn = en_sik_oturum_senkron_sn

        self._uyandir = threading.Event()
        self._dur = False
        self._oturum_tetiklendi = False
        self._son_deneme_mono = 0.0
        self._kilit = threading.Lock()
        self._thread: threading.Thread | None = None

    def _aralik_sn(self) -> float:
        ayarlar = self._ayarlar_al() or {}
        dakika = ayarlar.get("bulut", {}).get("senkron_araligi_dk", 5)
        try:
            return max(60.0, float(dakika) * 60.0)
        except (TypeError, ValueError):
            return 300.0

    def _canli_paylas_tercihi(self) -> bool:
        durum = self.istemci.durum()
        profil = durum.get("profil")
        if isinstance(profil, dict) and "share_live_status" in profil:
            return bool(profil["share_live_status"])
        ayarlar = self._ayarlar_al() or {}
        return bool(ayarlar.get("bulut", {}).get("canli_durum_paylas", False))

    def simdi_esitle(self, canli_durum_temizle: bool = False) -> dict:
        """Anlık günlük çalışma özetini ve canlı durumu hemen eşitler."""
        if not self.istemci.giris_yapildi_mi():
            return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmamış."}

        ayarlar = self._ayarlar_al() or {}
        hedef_sn = int(ayarlar.get("hedef", {}).get("gunluk_dk", 0) * 60)
        takip_durum = self.takipci.durum()
        bugun = date.today()
        ozet = gunluk_ozet_verisi_hazirla(
            depo=self.depo,
            hedef_sn=hedef_sn,
            gun=bugun,
            canli_toplam_sn=takip_durum.get("bugun_ders_sn", 0),
        )
        paylas = self._canli_paylas_tercihi()
        aktivite = "" if canli_durum_temizle else canli_aktivite_metni(takip_durum, paylas_acik=paylas)

        with self._kilit:
            self._son_deneme_mono = time.monotonic()
        return self.istemci.gunluk_ozet_esitle(ozet=ozet, canli_aktivite=aktivite)

    def oturum_kapandi_bildir(self) -> None:
        """Takipci bir oturumu kapattığında çağrılır; takip thread'ini hiç bloklamaz."""
        if not self.istemci.giris_yapildi_mi():
            return
        with self._kilit:
            self._oturum_tetiklendi = True
        self._uyandir.set()

    def _dongu(self) -> None:
        while not self._dur:
            self._uyandir.wait(timeout=self._aralik_sn())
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
                # Bulut hatası arka plan döngüsünü veya yerel çalışmayı asla kırmamalı.
                pass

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
