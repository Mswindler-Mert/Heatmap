"""Supabase bulut istemcisi, gizlilik, yetkili geri bildirim ve arayüz güvenliği testleri."""

import io
import json
from pathlib import Path
import re
import tempfile
import unittest
import urllib.error

from fastapi.testclient import TestClient

from heatmap.bulut import (
    GECMIS_GUN_SAYISI,
    GECMIS_YUKLEME_GUN_SAYISI,
    TOKEN_YENILEME_PAYI_SN,
    BulutHatasi,
    BulutIstemci,
    BulutSenkronlayici,
    BulutYetkiHatasi,
    arkadas_isi_ve_kiyaslama_hesapla,
    canli_aktivite_metni,
    geri_bildirim_baglami_temizle,
    geri_bildirim_basligi_uret,
    gunluk_ozet_verisi_hazirla,
    kullanici_adi_temizle,
)
from heatmap.depo import Depo
from heatmap.gun import takvim_gunu
from heatmap.guncelleyici import Guncelleyici
from heatmap.motor import Durum, KararMotoru
from heatmap.sinyal import DERS, DERS_DEGIL, Dedektor, Sinyal
from heatmap.takipci import Takipci
from tests.yardimci import sabit_saat
from heatmap.web.api import uygulama_olustur

BASLIK = {"X-Heatmap": "1"}
ORNEK_URL = "https://ornekproje.supabase.co"
ORNEK_ANON = "sb_publishable_test_anahtari"
KULLANICI_UUID = "11111111-2222-3333-4444-555555555555"
BILDIRIM_UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class _JsonYanit:
    def __init__(self, veri):
        ham = b"" if veri is None else json.dumps(veri, ensure_ascii=False).encode("utf-8")
        self._tampon = io.BytesIO(ham)

    def read(self, boyut: int = -1) -> bytes:
        return self._tampon.read(boyut)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _SahteSupabase:
    """Supabase Auth + PostgREST uçlarını bellekte taklit eden test sunucusu."""

    def __init__(self, baslangic_rolu: str = "tester"):
        self.rol = baslangic_rolu
        self.istekler: list[dict] = []
        self.gunluk_ozetler: list[dict] = []
        self.bulut_satirlari: list[dict] = []   # GET /daily_summaries bunu döndürür (kendi satırlarım)
        self.bildirimler: list[dict] = []
        self.profil = {
            "id": KULLANICI_UUID,
            "username": "mert_cs",
            "display_name": "Mert",
            "friend_code": "HM-AB12CD",
            "role": baslangic_rolu,
            "share_live_status": True,
            "current_activity": "",
            "last_seen_at": None,
        }

    def __call__(self, istek, timeout=10):
        govde_metin = istek.data.decode("utf-8") if istek.data else ""
        govde = json.loads(govde_metin) if govde_metin else None
        kayit = {
            "yontem": istek.get_method(),
            "url": istek.full_url,
            "basliklar": {k.lower(): v for k, v in istek.header_items()},
            "govde": govde,
            "ham": govde_metin,
        }
        self.istekler.append(kayit)
        yol = istek.full_url[len(ORNEK_URL):]

        # Auth: Kayıt & Giriş & Token Yenileme
        if yol.startswith("/auth/v1/signup"):
            veri = (govde or {}).get("data") or {}
            self.profil["username"] = veri.get("username", self.profil["username"])
            self.profil["display_name"] = veri.get("display_name", self.profil["display_name"])
            return _JsonYanit({
                "access_token": "erisim_jetonu_1",
                "refresh_token": "yenileme_jetonu_1",
                "expires_in": 3600,
                "user": {"id": KULLANICI_UUID, "email": govde["email"]},
            })

        if yol.startswith("/auth/v1/token?grant_type=password"):
            if govde.get("password") != "dogrusifre":
                raise urllib.error.HTTPError(
                    istek.full_url, 400, "Bad Request", {},
                    io.BytesIO(b'{"error_description":"Invalid login credentials"}'),
                )
            return _JsonYanit({
                "access_token": "erisim_jetonu_giris",
                "refresh_token": "yenileme_jetonu_giris",
                "expires_in": 3600,
                "user": {"id": KULLANICI_UUID, "email": govde["email"]},
            })

        if yol.startswith("/auth/v1/token?grant_type=refresh_token"):
            return _JsonYanit({
                "access_token": "yenilenmis_erisim_jetonu",
                "refresh_token": "yenilenmis_yenileme_jetonu",
                "expires_in": 3600,
                "user": {"id": KULLANICI_UUID, "email": "mert@ornek.com"},
            })

        if yol.startswith("/auth/v1/logout"):
            return _JsonYanit({})

        # REST: profiles
        if yol.startswith("/rest/v1/profiles"):
            self.profil["role"] = self.rol
            if istek.get_method() == "GET":
                return _JsonYanit([dict(self.profil)])
            if istek.get_method() in ("PATCH", "POST") and isinstance(govde, dict):
                for k in ("display_name", "share_live_status", "current_activity", "last_seen_at"):
                    if k in govde:
                        self.profil[k] = govde[k]
                return _JsonYanit([dict(self.profil)])

        # REST: daily_summaries
        if yol.startswith("/rest/v1/daily_summaries"):
            if istek.get_method() == "GET":
                return _JsonYanit(list(self.bulut_satirlari))
            if istek.get_method() == "PATCH":
                return _JsonYanit(None)
            self.gunluk_ozetler.append(govde)
            return _JsonYanit(None)

        # REST: feedback_items
        if yol.startswith("/rest/v1/feedback_items"):
            if istek.get_method() == "POST":
                yeni = {
                    "id": BILDIRIM_UUID,
                    "user_id": govde["user_id"],
                    "category": govde["category"],
                    "title": govde["title"],
                    "description": govde["description"],
                    "context_json": govde["context_json"],
                    "status": "yeni",
                    "admin_note": "",
                    "created_at": "2026-12-07T23:00:00Z",
                    "updated_at": "2026-12-07T23:00:00Z",
                    "profiles": {
                        "username": self.profil["username"],
                        "display_name": self.profil["display_name"],
                        "role": self.rol,
                    },
                }
                self.bildirimler.insert(0, yeni)
                return _JsonYanit([yeni])
            if istek.get_method() == "GET":
                return _JsonYanit(list(self.bildirimler))
            if istek.get_method() == "PATCH":
                if not self.bildirimler:
                    return _JsonYanit([])
                self.bildirimler[0]["status"] = govde["status"]
                self.bildirimler[0]["admin_note"] = govde["admin_note"]
                return _JsonYanit([dict(self.bildirimler[0])])

        if yol.startswith("/rest/v1/competitions") and istek.get_method() == "GET":
            return _JsonYanit([])

        raise AssertionError(f"Beklenmeyen sahte Supabase isteği: {istek.get_method()} {yol}")


class BulutVeGizlilikTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.kok = Path(self.gecici.name)
        self.depo = Depo(self.kok / "test.db", saat=sabit_saat())
        self.oturum_dosyasi = self.kok / "bulut_oturum.json"

    def tearDown(self):
        self.gecici.cleanup()

    def test_hesapsiz_ve_ayarsiz_yerel_mod_sifir_istek_atar(self):
        cagri_sayisi = 0

        def hic_cagrilmamali(istek, timeout=10):
            nonlocal cagri_sayisi
            cagri_sayisi += 1
            raise AssertionError("Hesapsız modda ağ çağrısı yapılmamalı!")

        istemci = BulutIstemci(supabase_url="", supabase_anon_key="", http_acici=hic_cagrilmamali)
        self.assertFalse(istemci.yapilandirildi_mi())
        self.assertFalse(istemci.giris_yapildi_mi())

        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}, "bulut": {}}
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        senkron = BulutSenkronlayici(istemci, self.depo, takipci, lambda: ayarlar)
        sonuc = senkron.simdi_esitle()
        self.assertTrue(sonuc["atlandi"])
        self.assertEqual(cagri_sayisi, 0)

    def test_gizlilik_ozet_ve_canli_durumda_pencere_basligi_ve_url_yok(self):
        gizli_baslik = "COKGIZLI_BANKA_HESAP_OZETI_9988"
        gizli_alan = "gizlibanka.ornek.com"
        bugun = takvim_gunu(self.depo.simdi())   # Sabit saatten; bulut takvim gününü kullanır
        bas = self.depo.gun_araligi(bugun)[0] + 3600

        oid = self.depo.oturum_baslat(
            Durum(DERS, "brave.exe", "baslik", "", "brave.exe", gizli_baslik, gizli_alan, proje="Veri Yapıları"),
            bas,
        )
        self.depo.oturum_bitisini_guncelle(oid, bas + 3600)

        ozet = gunluk_ozet_verisi_hazirla(self.depo, hedef_sn=3600, gun=bugun)
        aktivite = canli_aktivite_metni(
            {
                "calisiyor": True,
                "duraklatildi": False,
                "proje": "Veri Yapıları",
                "baslik": gizli_baslik,
                "alan_adi": gizli_alan,
                "uygulama": "brave.exe",
            },
            paylas_acik=True,
        )

        sahte = _SahteSupabase(baslangic_rolu="user")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=sahte)
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        istemci.gunluk_ozet_esitle(ozet=ozet, canli_aktivite=aktivite)

        # Giden tüm HTTP istek gövdelerinde gizli pencere başlığı veya URL asla geçmemeli!
        tum_trafigin_metni = "\n".join(i["ham"] + " " + i["url"] for i in sahte.istekler)
        self.assertNotIn(gizli_baslik, tum_trafigin_metni)
        self.assertNotIn(gizli_alan, tum_trafigin_metni)
        self.assertEqual(sahte.gunluk_ozetler[-1]["total_seconds"], 3600)
        self.assertEqual(sahte.gunluk_ozetler[-1]["project_breakdown_json"], {"Veri Yapıları": 3600})
        self.assertEqual(sahte.profil["current_activity"], "Çalışıyor · Veri Yapıları")

    def test_kayit_oturum_kaliciligi_token_yenileme_ve_cikis(self):
        saat = [1_000_000.0]
        sahte = _SahteSupabase(baslangic_rolu="tester")
        istemci = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.oturum_dosyasi,
            http_acici=sahte,
            saat_kaynagi=lambda: saat[0],
        )
        kayit = istemci.kayit_ol("mert@ornek.com", "guclusifre", "Mert_CS", "Mert Y")
        self.assertTrue(kayit["tamam"])
        self.assertTrue(self.oturum_dosyasi.exists())

        # Uygulama yeniden açıldığında yerel oturum dosyasından yüklenmeli
        istemci2 = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.oturum_dosyasi,
            http_acici=sahte,
            saat_kaynagi=lambda: saat[0],
        )
        self.assertTrue(istemci2.giris_yapildi_mi())
        self.assertEqual(istemci2.rol(), "tester")

        # Token süresi dolduğunda otomatik refresh_token ile yenilenmeli
        saat[0] += 4000.0
        istemci2.profil_getir()
        yenileme_istekleri = [i for i in sahte.istekler if "grant_type=refresh_token" in i["url"]]
        self.assertEqual(len(yenileme_istekleri), 1)

        # Çıkış yapınca yerel jeton dosyası silinmeli
        istemci2.cikis_yap()
        self.assertFalse(self.oturum_dosyasi.exists())
        self.assertFalse(istemci2.giris_yapildi_mi())

    def test_yetkili_geri_bildirim_rolleri_tester_admin_user(self):
        sahte = _SahteSupabase(baslangic_rolu="user")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=sahte)
        istemci.giris_yap("normal@ornek.com", "dogrusifre")

        # 1) Normal 'user' geri bildirim panelini okuyamaz ve kayıt açamaz
        with self.assertRaises(BulutYetkiHatasi):
            istemci.geri_bildirim_listele()
        with self.assertRaises(BulutYetkiHatasi):
            istemci.geri_bildirim_gonder("hata", "Bir hata buldum")

        # 2) 'tester' kayıt açabilir, kendi kaydını görebilir ama admin güncellemesi yapamaz
        sahte.rol = "tester"
        eklenen = istemci.geri_bildirim_gonder(
            kategori="tasarim",
            aciklama="Oturumlar sekmesinde filtre çubuğu dar ekranda sıkışıyor.\nİkinci satır.",
            baslik=None,
            baglam={"aktif_sekme": "oturumlar", "tema": "orman", "gizli_baslik": "SIZMAMALI"},
            surum="0.8.0",
        )
        self.assertTrue(eklenen["tamam"])
        kayit = eklenen["kayit"]
        self.assertIn("Oturumlar sekmesinde", kayit["title"])
        self.assertEqual(kayit["context_json"], {"aktif_sekme": "oturumlar", "tema": "orman", "surum": "0.8.0"})
        self.assertNotIn("gizli_baslik", kayit["context_json"])

        with self.assertRaises(BulutYetkiHatasi):
            istemci.geri_bildirim_yonet(BILDIRIM_UUID, "yapildi", "Cozuldu")

        # 3) 'admin' tüm gelen kutusunu görür, durum ve admin notu günceller
        sahte.rol = "admin"
        guncel = istemci.geri_bildirim_yonet(BILDIRIM_UUID, "yapildi", "v0.8.1 içinde düzeltildi.")
        self.assertEqual(guncel["kayit"]["status"], "yapildi")
        self.assertEqual(guncel["kayit"]["admin_note"], "v0.8.1 içinde düzeltildi.")

    def test_takipci_oturum_bitis_kancasi_tetiklenir(self):
        class _SahteDedektor(Dedektor):
            ad = "pencere"

            def __init__(self):
                self.hukum = DERS

            def oku(self, onceki):
                return Sinyal("pencere", self.hukum, "", {"uygulama": "Code.exe"})

        tetiklenen = []
        dedektor = _SahteDedektor()
        ayarlar = {"genel": {"tarama_araligi_sn": 1}}
        takipci = Takipci(
            ayarlar,
            self.depo,
            [dedektor],
            KararMotoru(baslatma_sn=0, durdurma_sn=1),
            oturum_bitis_kancasi=lambda: tetiklenen.append(True),
        )
        takipci.tik(100.0)  # Oturum açılır
        self.assertEqual(len(tetiklenen), 0)
        dedektor.hukum = DERS_DEGIL
        takipci.tik(101.0)
        takipci.tik(103.0)  # Tolerans dolar, eski oturum kapanır -> kanca tetiklenir
        self.assertEqual(len(tetiklenen), 1)

    def test_yardimci_dogrulamalar(self):
        self.assertEqual(kullanici_adi_temizle("Mert_Öğrenci1"), "mert_ogrenci1")
        with self.assertRaises(ValueError):
            kullanici_adi_temizle("ab")
        self.assertEqual(geri_bildirim_basligi_uret("", "Kısa açıklama satırı\ndetay"), "Kısa açıklama satırı")
        self.assertEqual(
            geri_bildirim_baglami_temizle({"aktif_sekme": "ozet", "rastgele": "silinir"}, "0.8.0"),
            {"aktif_sekme": "ozet", "surum": "0.8.0"},
        )

    def test_sb_publishable_ve_bearer_basliklari(self):
        sahte = _SahteSupabase(baslangic_rolu="user")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=sahte)
        istemci.giris_yap("mert@ornek.com", "dogrusifre")

        # 1) Oturumsuz Auth isteğinde sb_publishable_ anahtarı Authorization: Bearer olarak gönderilmemeli
        auth_istek = next(i for i in sahte.istekler if "/auth/v1/token" in i["url"])
        self.assertEqual(auth_istek["basliklar"]["apikey"], ORNEK_ANON)
        self.assertNotIn("authorization", auth_istek["basliklar"])

        # 2) Oturumlu REST isteğinde hem apikey hem Authorization: Bearer <access_token> gönderilmeli
        rest_istek = next(i for i in sahte.istekler if "/rest/v1/profiles" in i["url"])
        self.assertEqual(rest_istek["basliklar"]["apikey"], ORNEK_ANON)
        self.assertEqual(rest_istek["basliklar"]["authorization"], "Bearer erisim_jetonu_giris")

        # 3) Eski JWT anon anahtarında Auth isteğinde Authorization: Bearer <anon_key> korunmalı
        eski_jwt = "eyJhbGciOiJIUzI1NiJ9.eski.imza"
        sahte2 = _SahteSupabase(baslangic_rolu="user")
        istemci2 = BulutIstemci(ORNEK_URL, eski_jwt, self.kok / "oturum2.json", http_acici=sahte2)
        istemci2.giris_yap("mert@ornek.com", "dogrusifre")
        auth_istek2 = next(i for i in sahte2.istekler if "/auth/v1/token" in i["url"])
        self.assertEqual(auth_istek2["basliklar"]["authorization"], f"Bearer {eski_jwt}")

    def test_401_ve_403_postgrest_hata_detaylari_gizlenmez_ve_loglanir(self):
        def hata_donduren_acici(kod: int, govde: dict):
            def ac(istek, timeout=10):
                raise urllib.error.HTTPError(
                    istek.full_url,
                    kod,
                    "Error",
                    {},
                    io.BytesIO(json.dumps(govde).encode("utf-8")),
                )
            return ac

        # 403 permission denied -> code, message, details ve hint kullanıcı mesajında + logda yer almalı
        self.oturum_dosyasi.write_text(
            json.dumps({
                "supabase_url": ORNEK_URL,
                "access_token": "gecerli_jeton",
                "refresh_token": "yenileme",
                "expires_at": 9_999_999_999.0,
                "user_id": KULLANICI_UUID,
                "email": "mert@ornek.com",
            }),
            encoding="utf-8",
        )
        istemci_403 = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.oturum_dosyasi,
            http_acici=hata_donduren_acici(
                403,
                {
                    "code": "42501",
                    "message": "permission denied for table daily_summaries",
                    "details": "role authenticated lacks INSERT",
                    "hint": "Run GRANT on public.daily_summaries",
                },
            ),
            saat_kaynagi=lambda: 1_000_000.0,
        )
        with self.assertLogs("heatmap.bulut", level="WARNING") as log_kaydi:
            sonuc = istemci_403.gunluk_ozet_esitle(
                {"day": "2026-12-10", "total_seconds": 60, "project_breakdown_json": {}, "streak_days": 1}
            )
        self.assertFalse(sonuc["tamam"])
        self.assertIn("403", sonuc["hata"])
        self.assertIn("42501", sonuc["hata"])
        self.assertIn("permission denied for table daily_summaries", sonuc["hata"])
        self.assertIn("role authenticated lacks INSERT", sonuc["hata"])
        self.assertIn("Run GRANT on public.daily_summaries", sonuc["hata"])
        self.assertTrue(any("42501" in satir and "permission denied" in satir for satir in log_kaydi.output))

        # 401 PostgREST/Auth hatası da asıl kod ve mesajı göstermeli
        istemci_401 = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.oturum_dosyasi,
            http_acici=hata_donduren_acici(401, {"code": "PGRST301", "message": "JWT expired"}),
            saat_kaynagi=lambda: 1_000_000.0,
        )
        with self.assertLogs("heatmap.bulut", level="WARNING"):
            with self.assertRaises(BulutYetkiHatasi) as yakalanan:
                istemci_401.profil_getir()
        self.assertIn("401", str(yakalanan.exception))
        self.assertIn("PGRST301", str(yakalanan.exception))
        self.assertIn("JWT expired", str(yakalanan.exception))

    def test_esitlemede_eksik_profil_otomatik_kurtarilir(self):
        # Önce profil olmadan kaydedilmiş yarım bir oturum dosyası hazırla (@kullanici / kod: — durumu)
        self.oturum_dosyasi.write_text(
            json.dumps({
                "supabase_url": ORNEK_URL,
                "access_token": "erisim_jetonu_giris",
                "refresh_token": "yenileme_jetonu_giris",
                "expires_at": 9_999_999_999.0,
                "user_id": KULLANICI_UUID,
                "email": "mert@ornek.com",
            }),
            encoding="utf-8",
        )
        sahte = _SahteSupabase(baslangic_rolu="admin")
        istemci = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.oturum_dosyasi,
            http_acici=sahte,
            saat_kaynagi=lambda: 1_000_000.0,
        )
        self.assertIsNone(istemci.durum()["profil"])
        sonuc = istemci.gunluk_ozet_esitle(
            {"day": "2026-12-10", "total_seconds": 1200, "project_breakdown_json": {}, "streak_days": 1}
        )
        self.assertTrue(sonuc["tamam"])
        durum = istemci.durum()
        self.assertEqual(durum["profil"]["username"], "mert_cs")
        self.assertEqual(durum["profil"]["friend_code"], "HM-AB12CD")
        self.assertEqual(durum["rol"], "admin")

    def test_supabase_schema_grant_ve_rls_butunlugu(self):
        sema = (Path(__file__).resolve().parent.parent / "supabase" / "schema.sql").read_text(encoding="utf-8")
        self.assertIn("GRANT USAGE ON SCHEMA public TO anon, authenticated;", sema)
        self.assertIn("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated;", sema)
        for tablo in (
            "profiles",
            "daily_summaries",
            "feedback_items",
            "friendships",
            "competitions",
            "competition_participants",
        ):
            self.assertIn(f"REVOKE ALL ON TABLE public.{tablo} FROM anon;", sema)
            self.assertRegex(sema, rf"GRANT SELECT, INSERT(?:, UPDATE)?(?:, DELETE)? ON TABLE public\.{tablo} TO authenticated;")
        for fonk in (
            "arkadas_kodu_uret(text)",
            "kullanici_rolu()",
            "admin_mi()",
            "geri_bildirim_yetkili_mi()",
            "arkadas_mi(uuid)",
            "arkadas_baglantisi_var_mi(uuid)",
            "ortak_yaris_var_mi(uuid)",
            "yaris_uyesi_mi(uuid)",
            "arkadas_istegi_gonder(text)",
            "yarisa_katil(text)",
            "yarisi_sonuclandir(uuid)",
        ):
            self.assertIn(f"GRANT EXECUTE ON FUNCTION public.{fonk} TO authenticated;", sema)
        self.assertIn("creator_id = auth.uid()", sema.split("CREATE POLICY competitions_okuma", 1)[1].split(";", 1)[0])
        self.assertIn("NOTIFY pgrst, 'reload schema';", sema)

    def test_supabase_schema_sosyal_guvenlik_sikilastirmalari(self):
        """Arkadaşlık, yarış katılımcısı, günlük özet ve profil okuma kuralları (statik şema denetimi).

        Not: SQL burada çalıştırılmaz; canlı veritabanı doğrulaması SQL Editor sorgularıyla yapılır.
        """
        sema = (Path(__file__).resolve().parent.parent / "supabase" / "schema.sql").read_text(encoding="utf-8")
        # Yorum satırlarını at: aşağıdaki "içermemeli" kontrolleri açıklamalara takılmasın
        kod = "\n".join(s.split("--", 1)[0] for s in sema.splitlines())

        def ifade(baslangic: str) -> str:
            self.assertIn(baslangic, kod)
            return kod.split(baslangic, 1)[1].split(";", 1)[0]

        # Bulgu 1: friendships yalnızca `status` sütununda güncellenebilir, taraflar değişemez
        self.assertNotRegex(kod, r"GRANT [A-Z, ]*\bUPDATE\b[A-Z, ]* ON TABLE public\.friendships")
        self.assertIn("REVOKE UPDATE ON TABLE public.friendships FROM authenticated;", kod)
        self.assertIn("GRANT UPDATE (status) ON TABLE public.friendships TO authenticated;", kod)
        guncelleme = ifade("CREATE POLICY friendships_guncelleme")
        self.assertIn("addressee_id = auth.uid() AND status = 'pending'", guncelleme)
        self.assertIn("addressee_id = auth.uid() AND status IN ('accepted', 'blocked')", guncelleme)
        self.assertIn("BEFORE UPDATE ON public.friendships", ifade("CREATE TRIGGER trg_friendships_taraf_koru"))
        taraf_koru = kod.split("FUNCTION public.arkadaslik_taraflarini_koru()", 1)[1].split("$$;", 1)[0]
        self.assertIn("NEW.requester_id IS DISTINCT FROM OLD.requester_id", taraf_koru)
        self.assertIn("NEW.addressee_id IS DISTINCT FROM OLD.addressee_id", taraf_koru)

        # Bulgu 2: katılımcı satırında sütun yetkisi + kimlik koruması + skor üst sınırı + kurucu INSERT
        self.assertNotRegex(kod, r"GRANT [A-Z, ]*\bUPDATE\b[A-Z, ]* ON TABLE public\.competition_participants")
        self.assertIn("REVOKE UPDATE ON TABLE public.competition_participants FROM authenticated;", kod)
        self.assertRegex(
            kod,
            r"GRANT UPDATE \(competition_id, user_id, focused_seconds, session_count\)\s+"
            r"ON TABLE public\.competition_participants TO authenticated;",
        )
        self.assertIn("public.yaris_kurucusu_mu(competition_id)", ifade("CREATE POLICY competition_participants_katilma"))
        self.assertIn(
            "BEFORE INSERT OR UPDATE ON public.competition_participants",
            ifade("CREATE TRIGGER trg_competition_participants_koru"),
        )
        katilimci_koru = kod.split("FUNCTION public.yaris_katilimcisini_koru()", 1)[1].split("$$;", 1)[0]
        self.assertIn("NEW.competition_id IS DISTINCT FROM OLD.competition_id", katilimci_koru)
        self.assertIn("NEW.focused_seconds := yaris_sure_sn", katilimci_koru)

        # Bulgu 3: ortak yarış ve admin günlük özet izni vermez; profil izni ortak yarışa açılmaz
        gunluk_okuma = ifade("CREATE POLICY daily_summaries_okuma")
        self.assertNotIn("ortak_yaris", gunluk_okuma)
        self.assertNotIn("admin_mi", gunluk_okuma)
        self.assertIn("user_id = auth.uid()", gunluk_okuma)
        self.assertIn("public.arkadas_mi(user_id)", gunluk_okuma)
        ortak = kod.split("FUNCTION public.ortak_yaris_var_mi(hedef_kullanici uuid)", 1)[1].split("$$;", 1)[0]
        self.assertIn("c.status = 'active'", ortak)
        self.assertIn("c.ends_at > now()", ortak)

        # Bulgu 4: bekleyen istek ve ortak yarış profil satırını açmaz; paylaşım kapalıyken son görülme tutulmaz
        profil_okuma = ifade("CREATE POLICY profiles_okuma")
        self.assertNotIn("arkadas_baglantisi_var_mi", profil_okuma)
        self.assertNotIn("ortak_yaris_var_mi", profil_okuma)
        self.assertIn("public.arkadas_mi(id)", profil_okuma)
        profil_koru = kod.split("FUNCTION public.profil_guncelleme_koru()", 1)[1].split("$$;", 1)[0]
        self.assertIn("IF NEW.share_live_status IS NOT TRUE THEN", profil_koru)
        self.assertIn("NEW.last_seen_at := NULL;", profil_koru)
        bekleyen = kod.split("FUNCTION public.bekleyen_istek_profilleri()", 1)[1].split("$$;", 1)[0]
        self.assertIn("RETURNS TABLE (id uuid, username text, display_name text)", bekleyen)
        self.assertNotIn("last_seen_at", bekleyen)
        self.assertNotIn("friend_code", bekleyen)
        adlar = kod.split("FUNCTION public.yaris_katilimci_adlari(yaris_idler uuid[])", 1)[1].split("$$;", 1)[0]
        self.assertIn("RETURNS TABLE (competition_id uuid, user_id uuid, username text, display_name text)", adlar)
        self.assertIn("public.yaris_uyesi_mi(cp.competition_id)", adlar)
        self.assertNotIn("friend_code", adlar)
        self.assertNotIn("current_activity", adlar)
        self.assertNotIn("last_seen_at", adlar)

        # Kullanıcı adı tetikleyicide asla e-postadan türetilmez
        profil_tetik = kod.split("FUNCTION public.yeni_kullanici_profili_olustur()", 1)[1].split("$$;", 1)[0]
        self.assertNotIn("split_part", profil_tetik)
        self.assertNotIn("NEW.email", profil_tetik)
        self.assertIn("'kullanici_'", profil_tetik)

        # Yeni fonksiyonlar yalnızca authenticated'a açık
        for fonk in ("yaris_kurucusu_mu(uuid)", "yaris_katilimci_adlari(uuid[])", "bekleyen_istek_profilleri()"):
            self.assertIn(f"GRANT EXECUTE ON FUNCTION public.{fonk} TO authenticated;", kod)
            self.assertIn(f"REVOKE EXECUTE ON FUNCTION public.{fonk} FROM PUBLIC, anon;", kod)

        # O6: competitions yalnızca `title` sütununda güncellenebilir; katılımcı skoru bitmiş yarışta değişemez
        self.assertNotRegex(kod, r"GRANT [A-Z, ]*\bUPDATE\b[A-Z, ]* ON TABLE public\.competitions")
        self.assertIn("REVOKE UPDATE ON TABLE public.competitions FROM authenticated;", kod)
        self.assertIn("GRANT UPDATE (title) ON TABLE public.competitions TO authenticated;", kod)
        kat_guncelle = ifade("CREATE POLICY competition_participants_guncelleme")
        self.assertIn("c.status = 'active'", kat_guncelle)
        self.assertIn("interval '3 minutes'", kat_guncelle)
        sonuclandir = kod.split("FUNCTION public.yarisi_sonuclandir(hedef_yaris_id uuid)", 1)[1].split("$$;", 1)[0]
        self.assertIn("interval '3 minutes'", sonuclandir)

        # Bulgu 6: arkadaş kodu 6 karakterli yüksek entropi; arkadas_istegi_gonder UUID döndürmez ve hız sınırlıdır
        kod_uret = kod.split("FUNCTION public.arkadas_kodu_uret(kullanici text", 1)[1].split("$$;", 1)[0]
        self.assertIn("gen_random_uuid()", kod_uret)
        self.assertIn("FOR i IN 0..5 LOOP", kod_uret)
        istek_rpc = kod.split("FUNCTION public.arkadas_istegi_gonder(girilen_kod text)", 1)[1].split("$$;", 1)[0]
        self.assertNotIn("'id', hedef.id", istek_rpc)
        self.assertIn("interval '1 hour'", istek_rpc)

    def test_supabase_schema_tekrar_calistirilabilir(self):
        """Her politika/tetikleyici önce DROP ... IF EXISTS ile kaldırılır; tablolar IF NOT EXISTS ile kurulur."""
        sema = (Path(__file__).resolve().parent.parent / "supabase" / "schema.sql").read_text(encoding="utf-8")
        for ad, tablo in re.findall(r"CREATE POLICY (\w+) ON (public\.\w+)", sema):
            self.assertIn(f"DROP POLICY IF EXISTS {ad} ON {tablo};", sema)
        for ad, tablo in re.findall(r"CREATE TRIGGER (\w+)\s+(?:BEFORE|AFTER)[A-Z ]+? ON ([\w.]+)", sema):
            self.assertIn(f"DROP TRIGGER IF EXISTS {ad} ON {tablo};", sema)
        self.assertNotRegex(sema, r"CREATE FUNCTION(?! OR REPLACE)")
        self.assertNotRegex(sema, r"CREATE TABLE (?!IF NOT EXISTS)")
        self.assertNotRegex(sema, r"CREATE (?:UNIQUE )?INDEX (?!IF NOT EXISTS)")

    def test_varsayilan_kullanici_adi_epostadan_turetilmez_ve_kurala_uyar(self):
        uretilenler = {BulutIstemci._varsayilan_kullanici_adi() for _ in range(20)}
        self.assertGreater(len(uretilenler), 1)
        for ad in uretilenler:
            self.assertRegex(ad, r"^kullanici_[a-z0-9]{6}$")
            self.assertRegex(ad, r"^[a-z0-9_]{3,30}$")

        # Profil henüz yoksa giriş sırasında oluşturulan kullanıcı adı da e-postanın hiçbir parçasını içermemeli
        sahte = _SahteSupabase(baslangic_rolu="user")
        asil = sahte.__call__
        profil_yok = {"durum": True}

        def bos_profilli(istek, timeout=10):
            yol = istek.full_url[len(ORNEK_URL):]
            if yol.startswith("/rest/v1/profiles") and istek.get_method() == "GET" and profil_yok["durum"]:
                profil_yok["durum"] = False
                sahte.istekler.append({
                    "yontem": "GET", "url": istek.full_url, "basliklar": {}, "govde": None, "ham": "",
                })
                return _JsonYanit([])
            return asil(istek, timeout)

        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=bos_profilli)
        istemci.giris_yap("ozelisim.gizlisoyad99@ornekalan.com", "dogrusifre")
        post_profil = next(
            i for i in sahte.istekler if i["yontem"] == "POST" and "/rest/v1/profiles" in i["url"]
        )
        olusturulan_ad = post_profil["govde"]["username"]
        self.assertRegex(olusturulan_ad, r"^[a-z0-9_]{3,30}$")
        self.assertRegex(olusturulan_ad, r"^kullanici_[a-z0-9]{6}$")
        for parca in ("ozelisim", "gizlisoyad99", "ornekalan"):
            self.assertNotIn(parca, olusturulan_ad)
            self.assertNotIn(parca, post_profil["govde"]["display_name"])

    def test_proje_adlarini_temizle_istemci_metodu(self):
        # Yapılandırılmamışsa BulutHatasi (400)
        bos = BulutIstemci("", "", self.kok / "bos.json")
        with self.assertRaises(BulutHatasi) as b_hata:
            bos.bulut_proje_adlarini_temizle()
        self.assertEqual(b_hata.exception.durum_kodu, 400)

        # Yapılandırılmış ama giriş yoksa BulutYetkiHatasi (401)
        sahte = _SahteSupabase(baslangic_rolu="user")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=sahte)
        with self.assertRaises(BulutYetkiHatasi) as y_hata:
            istemci.bulut_proje_adlarini_temizle()
        self.assertEqual(y_hata.exception.durum_kodu, 401)

        # Giriş yapılmışsa tek PATCH isteğiyle kendi satırlarındaki project_breakdown_json = {} olur
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        sahte.istekler.clear()
        sonuc = istemci.bulut_proje_adlarini_temizle()
        self.assertTrue(sonuc["tamam"])
        patch_istekleri = [i for i in sahte.istekler if i["yontem"] == "PATCH"]
        self.assertEqual(len(patch_istekleri), 1)
        self.assertIn(f"/rest/v1/daily_summaries?user_id=eq.{KULLANICI_UUID}", patch_istekleri[0]["url"])
        self.assertEqual(patch_istekleri[0]["govde"], {"project_breakdown_json": {}})

    def test_arkadas_isi_haritasi_okuma_araligi_53_hafta_kalir(self):
        self.assertEqual(GECMIS_GUN_SAYISI, 371)
        self.assertEqual(GECMIS_YUKLEME_GUN_SAYISI, 30)
        bugun = takvim_gunu(self.depo.simdi())
        sonuc = arkadas_isi_ve_kiyaslama_hesapla(
            arkadas_profil={"id": KULLANICI_UUID, "username": "ali", "display_name": "Ali"},
            arkadas_ozet_satirlari=[],
            yerel_depo=self.depo,
            hedef_sn=3600,
            bugun=bugun,
            simdi_epoch=self.depo.simdi(),
        )
        self.assertEqual(len(sonuc["isi_haritasi"]["gunler"]), 53 * 7)


class BulutVeGuncelleyiciApiTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.kok = Path(self.gecici.name)
        self.depo = Depo(self.kok / "api_bulut.db", saat=sabit_saat())
        self.sahte_supabase = _SahteSupabase(baslangic_rolu="tester")
        self.bulut = BulutIstemci(
            ORNEK_URL,
            ORNEK_ANON,
            self.kok / "oturum.json",
            http_acici=self.sahte_supabase,
        )
        self.guncelleyici = Guncelleyici(
            mevcut_surum="0.8.0",
            paketli=False,
            veri_klasoru=None,
            ayar_dosyasi=None,
            http_acici=lambda istek, timeout=10: _JsonYanit({
                "tag_name": "v0.8.0",
                "name": "v0.8.0",
                "html_url": "https://github.com/Mswindler-Mert/Heatmap/releases/tag/v0.8.0",
                "assets": [],
            }),
        )
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}}
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        self.senkron = BulutSenkronlayici(
            self.bulut, self.depo, takipci, lambda: ayarlar, saat=self.depo.simdi
        )
        app = uygulama_olustur(
            takipci,
            self.depo,
            ayarlar,
            guncelleyici=self.guncelleyici,
            bulut_istemci=self.bulut,
            bulut_senkron=self.senkron,
        )
        self.istemci = TestClient(app, base_url="http://127.0.0.1")

    def tearDown(self):
        self.istemci.close()
        self.gecici.cleanup()

    def test_yeni_uclarda_csrf_korumasi_ve_tam_akis(self):
        # X-Heatmap başlığı olmadan POST istekleri 403 dönmeli
        self.assertEqual(self.istemci.post("/api/guncelleme/kontrol").status_code, 403)
        self.assertEqual(self.istemci.post("/api/bulut/giris", json={"eposta": "a@b.com", "sifre": "123456"}).status_code, 403)
        self.assertEqual(self.istemci.post("/api/geri-bildirim", json={
            "kategori": "hata", "aciklama": "Deneme hatasi"
        }).status_code, 403)

        # Güncelleyici kontrol ucu
        g = self.istemci.post("/api/guncelleme/kontrol", headers=BASLIK).json()
        self.assertTrue(g["kontrol_edildi"])
        self.assertFalse(g["yeni_surum_var"])

        # Yanlış şifre 400 dönmeli
        yanlis = self.istemci.post("/api/bulut/giris", json={"eposta": "mert@ornek.com", "sifre": "yanlis"}, headers=BASLIK)
        self.assertEqual(yanlis.status_code, 400)

        # Doğru giriş + otomatik senkron + tester geri bildirim gönderimi
        giris = self.istemci.post("/api/bulut/giris", json={"eposta": "mert@ornek.com", "sifre": "dogrusifre"}, headers=BASLIK)
        self.assertEqual(giris.status_code, 200)
        durum = giris.json()["durum"]
        self.assertTrue(durum["giris_yapildi"])
        self.assertTrue(durum["geri_bildirim_yetkili"])

        gb = self.istemci.post("/api/geri-bildirim", json={
            "kategori": "fikir",
            "aciklama": "Arkadaşlarla haftalık seri yarışı çok güzel olur.",
            "aktif_sekme": "ozet",
            "tema": "gece",
        }, headers=BASLIK)
        self.assertEqual(gb.status_code, 200)

        # Tester yönetici ucuna erişememeli (403)
        yasak = self.istemci.post(
            f"/api/geri-bildirim/{BILDIRIM_UUID}/yonet",
            json={"durum": "inceleniyor", "admin_notu": "Bakiyorum"},
            headers=BASLIK,
        )
        self.assertEqual(yasak.status_code, 403)

        # Admin rolüne geçince yönetebilmeli
        self.sahte_supabase.rol = "admin"
        yonet = self.istemci.post(
            f"/api/geri-bildirim/{BILDIRIM_UUID}/yonet",
            json={"durum": "inceleniyor", "admin_notu": "Faz 2 planına alındı."},
            headers=BASLIK,
        )
        self.assertEqual(yonet.status_code, 200)
        self.assertEqual(yonet.json()["kayit"]["status"], "inceleniyor")

    def test_arayuz_dosyalarinda_innerhtml_kullanilmiyor(self):
        statik = Path(__file__).resolve().parent.parent / "heatmap" / "web" / "static"
        for dosya_adi in ("uygulama.js", "dashboard.html", "index.html"):
            metin = (statik / dosya_adi).read_text(encoding="utf-8")
            # Yorum satırlarını çıkarıp gerçek kodda innerHTML / outerHTML / insertAdjacentHTML olmadığını doğrula
            kod_satirlari = [
                satir for satir in metin.splitlines()
                if not satir.lstrip().startswith("//")
            ]
            temiz_kod = "\n".join(kod_satirlari)
            self.assertIsNone(
                re.search(r"\.(innerHTML|outerHTML)\b|insertAdjacentHTML", temiz_kod),
                f"{dosya_adi} içinde güvenli olmayan HTML ataması bulundu!",
            )


# ----------------------------------------------------------------------------------------------
#  TEST_PLANI.md: yarım kalmış giriş (T-H1), jeton yenileme kenarları (T-H2), ayar/oturum dosyası (T-S7)
# ----------------------------------------------------------------------------------------------
def _http_hatasi(url: str, kod: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, kod, "hata", {}, io.BytesIO(b'{"message":"test"}'))


class _ProfilHatali(_SahteSupabase):
    """Girişi başarılı ama `GET profiles` isteğini 500 ile düşüren sunucu."""

    def __call__(self, istek, timeout=10):
        if istek.full_url.startswith(f"{ORNEK_URL}/rest/v1/profiles"):
            self.istekler.append({"yontem": istek.get_method(), "url": istek.full_url})
            raise _http_hatasi(istek.full_url, 500)
        return super().__call__(istek, timeout)


class YarimKalmisGirisTesti(unittest.TestCase):
    """T-H1: giriş (auth) başarılı, profil okuma 500 → durum tutarlı olmalı."""

    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.kok = Path(self.gecici.name)
        self.oturum_dosyasi = self.kok / "bulut_oturum.json"

    def test_giris_hata_verirse_girissiz_ya_da_hata_kayitli(self):
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=_ProfilHatali("user"))
        try:
            istemci.giris_yap("mert@ornek.com", "dogrusifre")
            hata_atildi = False
        except BulutHatasi:
            hata_atildi = True
        durum = istemci.durum()
        # Kabul edilen iki tutarlı sonuçtan biri:
        #  (a) hata atıldı -> girişsiz ve jeton dosyası yok;  (b) hata atılmadı -> girişli ve son_hata dolu.
        girissiz_temiz = hata_atildi and not durum["giris_yapildi"] and not self.oturum_dosyasi.exists()
        girisli_hatali = (not hata_atildi) and durum["giris_yapildi"] and bool(durum["son_hata"])
        self.assertTrue(girissiz_temiz or girisli_hatali,
                        f"Tutarsız: hata_atildi={hata_atildi}, giris={durum['giris_yapildi']}, "
                        f"dosya={self.oturum_dosyasi.exists()}, son_hata={durum['son_hata']!r}")

    def test_api_giris_yaniti_ile_durum_tutarli(self):
        depo = Depo(self.kok / "api.db", saat=sabit_saat())
        bulut = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=_ProfilHatali("user"))
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}}
        takipci = Takipci(ayarlar, depo, [], KararMotoru(5, 15))
        app = uygulama_olustur(takipci, depo, ayarlar, bulut_istemci=bulut)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            yanit = istemci.post("/api/bulut/giris", json={"eposta": "mert@ornek.com", "sifre": "dogrusifre"},
                                 headers=BASLIK)
            giris_var = istemci.get("/api/bulut/durum").json()["giris_yapildi"]
        self.assertEqual(giris_var, yanit.status_code == 200,
                         f"POST /giris -> {yanit.status_code} ama durum.giris_yapildi={giris_var}")


class JetonYenilemeKenarTesti(unittest.TestCase):
    """T-H2: jeton yenileme ve 401 yeniden deneme kenar durumları."""

    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.oturum_dosyasi = Path(self.gecici.name) / "bulut_oturum.json"
        self.saat = [1_000_000.0]
        self.sahte = _SahteSupabase(baslangic_rolu="user")
        self.yenileme_davranisi = None      # None: sahte sunucunun varsayılanı; ya da çağrılabilir
        self.profil_yaniti_401 = False
        self.istekler: list[str] = []       # "yontem yol" sırası (yenileme/profil sıralamasını görmek için)

    def _http(self, istek, timeout=10):
        yol = istek.full_url[len(ORNEK_URL):]
        self.istekler.append(f"{istek.get_method()} {yol.split('?', 1)[0]}"
                             + (" refresh" if "grant_type=refresh_token" in yol else ""))
        if "grant_type=refresh_token" in yol and self.yenileme_davranisi is not None:
            return self.yenileme_davranisi(istek)
        if self.profil_yaniti_401 and yol.startswith("/rest/v1/profiles"):
            raise _http_hatasi(istek.full_url, 401)
        return self.sahte(istek, timeout)

    def _giris_yapmis_istemci(self) -> BulutIstemci:
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=self._http,
                               saat_kaynagi=lambda: self.saat[0])
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        self.istekler.clear()
        return istemci

    def test_yenileme_yanitinda_refresh_token_yoksa_eskisi_korunur(self):
        self.yenileme_davranisi = lambda istek: _JsonYanit({"access_token": "yeni", "expires_in": 3600})
        istemci = self._giris_yapmis_istemci()
        istemci.token_yenile()
        kayit = json.loads(self.oturum_dosyasi.read_text(encoding="utf-8"))
        self.assertEqual(kayit["access_token"], "yeni")
        self.assertEqual(kayit["refresh_token"], "yenileme_jetonu_giris")

    def test_yenileme_400_oturumu_temizler(self):
        def reddet(istek):
            raise _http_hatasi(istek.full_url, 400)

        self.yenileme_davranisi = reddet
        istemci = self._giris_yapmis_istemci()
        with self.assertRaises(BulutHatasi):
            istemci.token_yenile()
        self.assertFalse(istemci.giris_yapildi_mi())
        self.assertFalse(self.oturum_dosyasi.exists())

    def test_yenileme_agsizken_oturum_temizlenmez(self):
        def kopuk(istek):
            raise urllib.error.URLError("ag yok")

        self.yenileme_davranisi = kopuk
        istemci = self._giris_yapmis_istemci()
        with self.assertRaises(BulutHatasi) as baglam:
            istemci.token_yenile()
        self.assertNotIsInstance(baglam.exception, BulutYetkiHatasi)
        self.assertTrue(istemci.giris_yapildi_mi())
        self.assertTrue(self.oturum_dosyasi.exists())

    def test_401_bir_kez_yenilenir_ikinci_401de_durur(self):
        istemci = self._giris_yapmis_istemci()
        self.profil_yaniti_401 = True
        with self.assertRaises(BulutYetkiHatasi):
            istemci.profil_getir()
        # profil(401) -> yenileme -> profil(401) -> dur: tam 3 istek, sonsuz döngü yok
        self.assertEqual(self.istekler, ["GET /rest/v1/profiles", "POST /auth/v1/token refresh",
                                         "GET /rest/v1/profiles"])

    def test_suresi_dolmak_uzere_jeton_istekten_once_yenilenir(self):
        istemci = self._giris_yapmis_istemci()
        bitis = json.loads(self.oturum_dosyasi.read_text(encoding="utf-8"))["expires_at"]

        self.saat[0] = bitis - TOKEN_YENILEME_PAYI_SN - 30      # Pay dışında: yenileme yok
        istemci.profil_getir()
        self.assertEqual(self.istekler, ["GET /rest/v1/profiles"])

        self.istekler.clear()
        self.saat[0] = bitis - TOKEN_YENILEME_PAYI_SN + 30      # Pay içinde: önce yenile, sonra istek
        istemci.profil_getir()
        self.assertEqual(self.istekler, ["POST /auth/v1/token refresh", "GET /rest/v1/profiles"])


class AyarVeOturumDosyasiTesti(unittest.TestCase):
    """T-S7: ayarlari_guncelle ve oturum dosyası dayanıklılığı."""

    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.kok = Path(self.gecici.name)
        self.oturum_dosyasi = self.kok / "bulut_oturum.json"

    def _girisli(self) -> BulutIstemci:
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=_SahteSupabase("user"))
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        return istemci

    def test_baska_supabase_projesine_gecince_oturum_silinir(self):
        istemci = self._girisli()
        self.assertTrue(self.oturum_dosyasi.exists())
        istemci.ayarlari_guncelle("https://baskaproje.supabase.co", ORNEK_ANON)
        self.assertFalse(istemci.giris_yapildi_mi())
        self.assertFalse(self.oturum_dosyasi.exists())

    def test_url_bosaltilip_ayni_url_geri_yazilirsa_oturum_korunur(self):
        istemci = self._girisli()
        istemci.ayarlari_guncelle("", "")
        self.assertFalse(istemci.yapilandirildi_mi())
        istemci.ayarlari_guncelle(ORNEK_URL + "/", ORNEK_ANON)   # Sondaki "/" fark etmemeli
        self.assertTrue(istemci.giris_yapildi_mi())
        self.assertTrue(self.oturum_dosyasi.exists())

    def test_bozuk_oturum_dosyasi_cokmeden_bos_oturum_verir(self):
        self.oturum_dosyasi.write_text("{bozuk json", encoding="utf-8")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=_SahteSupabase("user"))
        self.assertFalse(istemci.giris_yapildi_mi())
        self.oturum_dosyasi.write_text("[1, 2, 3]", encoding="utf-8")   # Geçerli JSON ama sözlük değil
        self.assertFalse(BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi).giris_yapildi_mi())

    def test_kayit_hatasinda_gecici_dosya_artigi_kalmaz(self):
        self.oturum_dosyasi.mkdir()   # Hedef bir klasör: replace() OSError verir, yazma yarıda kalır
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=_SahteSupabase("user"))
        istemci.giris_yap("mert@ornek.com", "dogrusifre")   # Kayıt hatası sessizce yutulur, çökmemeli
        self.assertEqual(list(self.kok.glob("*.yaziliyor")), [])

    def test_proje_adlari_paylas_kapaliyken_ide_klasor_adi_buluta_gitmez(self):
        # Güvenlik Bulgu 8: varsayılan kapalıyken proje/klasör adları bulut özetinde ve canlı durumda gizlenir.
        depo = Depo(self.kok / "proje.db", saat=sabit_saat())
        bugun = takvim_gunu(depo.simdi())
        bas = depo.gun_araligi(bugun)[0] + 3600
        gizli_proje = "staj-gizli-musteri"
        oid = depo.oturum_baslat(
            Durum(DERS, "Code.exe", "pencere", "", "Code.exe", "gizli.py - staj-gizli-musteri", None, proje=gizli_proje),
            bas,
        )
        depo.oturum_bitisini_guncelle(oid, bas + 1800)

        ozet_gizli = gunluk_ozet_verisi_hazirla(depo, hedef_sn=3600, gun=bugun, proje_paylas=False)
        self.assertEqual(ozet_gizli["total_seconds"], 1800)
        self.assertEqual(ozet_gizli["project_breakdown_json"], {})

        aktivite_gizli = canli_aktivite_metni(
            {"calisiyor": True, "duraklatildi": False, "proje": gizli_proje},
            paylas_acik=True,
            proje_paylas=False,
        )
        self.assertEqual(aktivite_gizli, "Çalışıyor")
        self.assertNotIn(gizli_proje, aktivite_gizli)

        # BulutSenkronlayici varsayılan olarak proje_adlari_paylas=False ile eşitler.
        sahte = _SahteSupabase(baslangic_rolu="user")
        istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.oturum_dosyasi, http_acici=sahte)
        istemci.giris_yap("mert@ornek.com", "dogrusifre")
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 60}, "bulut": {"canli_durum_paylas": True}}
        takipci = Takipci(ayarlar, depo, [], KararMotoru(5, 15))
        senkron = BulutSenkronlayici(istemci, depo, takipci, lambda: ayarlar, saat=depo.simdi)
        senkron.simdi_esitle()
        tum_trafik = "\n".join(i["ham"] for i in sahte.istekler)
        self.assertNotIn(gizli_proje, tum_trafik)


if __name__ == "__main__":
    unittest.main()
