"""CheckPaper M2 Faz E (isteğe bağlı bulut oturum senkronu) testleri.

Ağ kullanılmaz; bellek içi sahte Supabase/PostgREST sunucusu ve sabit saat kullanılır.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.parse

from fastapi.testclient import TestClient

from heatmap.bulut import BulutIstemci, BulutSenkronlayici
from heatmap.checkpaper import (
    CHESS_COACH_ALANI,
    IPTAL_MESAJI,
    IZINLI_UYGULAMALAR,
    KATEGORILER,
    CheckPaperSenkron,
    aktif_pc_mi,
    bloklari_olustur,
    cihaz_adi_olustur,
    gonderilecek_bloklar,
    kaynak_oturum_id,
    oturum_siniflandir,
    site_uygulamasi,
)
from heatmap.dedektorler.tarayici import alan_adini_temizle
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru
from heatmap.sema import GOCLER
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from tests.test_bulut import ORNEK_ANON, ORNEK_URL, _JsonYanit, _SahteSupabase
from tests.test_gun import D18, an
from tests.yardimci import SABIT_SIMDI

CIHAZ_UUID_1 = "11111111-2222-3333-4444-555555555555"
CIHAZ_UUID_2 = "66666666-7777-8888-9999-aaaaaaaaaaaa"


def _oturum_ekle(
    depo: Depo,
    bas: float,
    bit: float,
    *,
    hukum: str = DERS,
    kaynak: str = "pencere",
    uygulama: str = "Code.exe",
    baslik: str = "GIZLI_PROJE_DOSYASI - Visual Studio Code",
    alan_adi: str = "",
    proje: str = "GizliTezProjesi",
    duzeltme: str | None = None,
) -> int:
    durum = Durum(
        hukum=hukum,
        baglam=f"{kaynak}:{uygulama}:{baslik}",
        kaynak=kaynak,
        uygulama=uygulama,
        baslik=baslik,
        alan_adi=alan_adi,
        proje=proje,
    )
    oid = depo.oturum_baslat(durum, bas)
    depo.oturum_bitisini_guncelle(oid, bit)
    if duzeltme is not None:
        depo.oturum_duzelt(oid, duzeltme)
    return oid


class _CheckPaperSunucu(_SahteSupabase):
    """`_SahteSupabase` üzerine `checkpaper` şeması uçlarını ekler."""

    def __init__(self):
        super().__init__(baslangic_rolu="user")
        self.cp_cihazlar: list[dict] = []
        self.cp_oturum_istekleri: list[dict] = []
        self.cp_oturumlar: list[dict] = []
        self.cp_sonraki_cihaz_id = CIHAZ_UUID_1
        self.cp_sessions_hatasi: tuple[int, dict] | None = None
        self.cp_hata_verilecek_batch: set[int] = set()
        self.cp_batch_sayaci = 0
        self.cp_401_bir_kez = False
        self.cp_silme_hatasi = False

    def cp_tablo(self) -> dict[tuple[str, str], dict]:
        """`sessions` tablosunun son hâli: aynı (cihaz, kimlik) yeniden yazılınca satır güncellenir."""
        return {(s["cihaz_id"], s["kaynak_oturum_id"]): s for s in self.cp_oturumlar}

    def _cp_oturum_oku_ya_da_sil(self, istek, yol: str):
        sorgu = urllib.parse.parse_qsl(yol.partition("?")[2])
        satirlar = list(self.cp_tablo().values())
        for ad, deger in sorgu:
            islem, _, sinir = deger.partition(".")
            if ad == "baslangic":
                sinir_zamani = datetime.fromisoformat(sinir)
                satirlar = [s for s in satirlar if (datetime.fromisoformat(s[ad]) >= sinir_zamani) == (islem == "gte")]
            elif islem == "eq":
                satirlar = [s for s in satirlar if s[ad] == sinir]
            elif islem == "gt":
                satirlar = [s for s in satirlar if s[ad] > sinir]
            elif islem == "in":
                satirlar = [s for s in satirlar if s[ad] in sinir.strip("()").split(",")]
        if istek.get_method() == "DELETE":
            if self.cp_silme_hatasi:
                raise urllib.error.HTTPError(
                    istek.full_url, 500, "Server Error", {}, io.BytesIO(b'{"code":"XX000","message":"silinemedi"}'))
            silinen = {(s["cihaz_id"], s["kaynak_oturum_id"]) for s in satirlar}
            self.cp_oturumlar = [s for s in self.cp_oturumlar if (s["cihaz_id"], s["kaynak_oturum_id"]) not in silinen]
            return _JsonYanit(None)
        satirlar.sort(key=lambda s: s["kaynak_oturum_id"])
        return _JsonYanit(satirlar[:int(dict(sorgu)["limit"])])

    def __call__(self, istek, timeout=10):
        yol = istek.full_url[len(ORNEK_URL):]
        basliklar = {k.lower(): v for k, v in istek.header_items()}
        profil = basliklar.get("accept-profile") or basliklar.get("content-profile")

        if yol.startswith("/rest/v1/competitions") and istek.get_method() == "GET":
            self.istekler.append({"yontem": "GET", "url": istek.full_url, "basliklar": basliklar, "govde": None})
            return _JsonYanit([])

        if profil == "checkpaper":
            govde_metin = istek.data.decode("utf-8") if istek.data else ""
            govde = json.loads(govde_metin) if govde_metin else None
            kayit = {
                "yontem": istek.get_method(),
                "url": istek.full_url,
                "basliklar": basliklar,
                "govde": govde,
                "ham": govde_metin,
            }
            self.istekler.append(kayit)

            if self.cp_401_bir_kez:
                self.cp_401_bir_kez = False
                raise urllib.error.HTTPError(
                    istek.full_url, 401, "Unauthorized", {},
                    io.BytesIO(b'{"code":"PGRST301","message":"JWT expired"}'),
                )

            if yol.startswith("/rest/v1/devices") and istek.get_method() == "GET":
                if "select=*" in yol:
                    raise urllib.error.HTTPError(
                        istek.full_url, 403, "Forbidden", {},
                        io.BytesIO(b'{"code":"42501","message":"permission denied for column anahtar_hash"}'),
                    )
                return _JsonYanit(list(self.cp_cihazlar))

            if yol == "/rest/v1/rpc/cihaz_olustur" and istek.get_method() == "POST":
                yeni = {
                    "id": self.cp_sonraki_cihaz_id,
                    "ad": govde["p_ad"],
                    "tur": govde["p_tur"],
                    "iptal_edildi": None,
                    "olusturuldu": "2026-11-18T10:00:00+00:00",
                    "son_gorulme": None,
                }
                self.cp_cihazlar.append(yeni)
                return _JsonYanit([{"cihaz_id": yeni["id"], "anahtar": None}])

            if yol.startswith("/rest/v1/sessions") and istek.get_method() in ("GET", "DELETE"):
                return self._cp_oturum_oku_ya_da_sil(istek, yol)

            if yol.startswith("/rest/v1/sessions") and istek.get_method() == "POST":
                self.cp_batch_sayaci += 1
                if self.cp_sessions_hatasi is not None:
                    kod, hata_govde = self.cp_sessions_hatasi
                    raise urllib.error.HTTPError(
                        istek.full_url, kod, "Error", {},
                        io.BytesIO(json.dumps(hata_govde).encode("utf-8")),
                    )
                if self.cp_batch_sayaci in self.cp_hata_verilecek_batch:
                    raise urllib.error.HTTPError(
                        istek.full_url, 500, "Server Error", {},
                        io.BytesIO(b'{"code":"XX000","message":"gecici sunucu hatasi"}'),
                    )
                self.cp_oturum_istekleri.append(kayit)
                if isinstance(govde, list):
                    self.cp_oturumlar.extend(govde)
                return _JsonYanit(None)

        return super().__call__(istek, timeout)


class NormalizasyonVeSiniflandirmaTesti(unittest.TestCase):
    def test_alan_adi_normalizasyon_ve_chess_coach_yolu(self):
        self.assertEqual(alan_adini_temizle("https://www.youtube.com/watch?v=1"), "")
        self.assertEqual(alan_adini_temizle("www.YouTube.com"), "youtube.com")
        self.assertEqual(alan_adini_temizle("m.youtube.com"), "youtube.com")
        self.assertEqual(alan_adini_temizle("mobile.twitter.com"), "x.com")
        self.assertEqual(alan_adini_temizle("twitter.com"), "x.com")
        self.assertEqual(alan_adini_temizle("youtu.be"), "youtube.com")
        self.assertEqual(alan_adini_temizle("mswindler-mert.github.io/Chess-Coach"), CHESS_COACH_ALANI)
        self.assertEqual(alan_adini_temizle("MSWINDLER-MERT.GITHUB.IO/chess-coach/openings"), CHESS_COACH_ALANI)
        # Başka hiçbir yol kabul edilmez
        self.assertEqual(alan_adini_temizle("mswindler-mert.github.io/baska-proje"), "")
        self.assertEqual(alan_adini_temizle("github.com/user/repo"), "")

    def test_kok_alan_nokta_siniri(self):
        self.assertEqual(site_uygulamasi("music.youtube.com"), ("sosyal", "youtube.com"))
        self.assertEqual(site_uygulamasi("old.reddit.com"), ("sosyal", "reddit.com"))
        self.assertEqual(site_uygulamasi("www.chess.com"), ("satranc", "chess.com"))
        self.assertEqual(site_uygulamasi(CHESS_COACH_ALANI), ("satranc", "chess-coach"))
        # Nokta sınırı: notyoutube.com eşleşmemeli
        self.assertIsNone(site_uygulamasi("notyoutube.com"))
        self.assertIsNone(site_uygulamasi("mychess.com"))
        self.assertIsNone(site_uygulamasi("fakeinstagram.com"))

    def test_aktif_pc_elemesi(self):
        temel = {"baslangic": 100.0, "bitis": 200.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"}
        self.assertTrue(aktif_pc_mi(temel))
        self.assertFalse(aktif_pc_mi({**temel, "bitis": 100.0}))
        self.assertFalse(aktif_pc_mi({**temel, "bitis": 90.0}))
        self.assertFalse(aktif_pc_mi({**temel, "kaynak": "bosta"}))
        self.assertFalse(aktif_pc_mi({**temel, "kaynak": "manuel"}))
        self.assertFalse(aktif_pc_mi({**temel, "kaynak": "kamera", "hukum": DERS_DEGIL}))
        self.assertFalse(aktif_pc_mi({**temel, "kaynak": "kamera", "hukum": DERS, "duzeltme": DERS_DEGIL}))
        self.assertTrue(aktif_pc_mi({**temel, "kaynak": "kamera", "hukum": DERS}))
        self.assertFalse(aktif_pc_mi({**temel, "uygulama": "LockApp.exe"}))
        self.assertFalse(aktif_pc_mi({**temel, "uygulama": "LogonUI.exe"}))
        self.assertFalse(aktif_pc_mi({**temel, "uygulama": "mystify.SCR"}))

    def test_siniflandirma_onceligi_ders_youtube_ve_satranc(self):
        # 1) Tarayıcıda satranç sitesi: hüküm ders olsa bile satranç öncelikli
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": "lichess.org", "hukum": DERS, "duzeltme": None}),
            ("satranc", "lichess.org"),
        )
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": CHESS_COACH_ALANI, "hukum": DERS_DEGIL, "duzeltme": None}),
            ("satranc", "chess-coach"),
        )
        # 2) Heatmap'in ders saydığı YouTube videosu -> ("ders", None), sosyal medya cezası yazmaz
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": "youtube.com", "hukum": DERS, "duzeltme": None}),
            ("ders", None),
        )
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": "youtube.com", "hukum": DERS_DEGIL, "duzeltme": DERS}),
            ("ders", None),
        )
        # VS Code ders -> ("ders", None)
        self.assertEqual(
            oturum_siniflandir({"kaynak": "pencere", "uygulama": "Code.exe", "hukum": DERS, "duzeltme": None}),
            ("ders", None),
        )
        # 3) Ders olmayan sosyal site -> ("sosyal", <app>)
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": "m.youtube.com", "hukum": DERS_DEGIL, "duzeltme": None}),
            ("sosyal", "youtube.com"),
        )
        self.assertEqual(
            oturum_siniflandir({"kaynak": "baslik", "alan_adi": "twitter.com", "hukum": BELIRSIZ, "duzeltme": None}),
            ("sosyal", "x.com"),
        )
        # 4) Diğer tüm aktif PC satırları -> ("diger", None)
        self.assertEqual(
            oturum_siniflandir({"kaynak": "pencere", "uygulama": "Spotify.exe", "hukum": DERS_DEGIL, "duzeltme": None}),
            ("diger", None),
        )
        # Eski kayıt (alan_adi boş): yalnızca kesin site soneki çalışır, başlık ortası yanlış pozitif üretmez
        self.assertEqual(
            oturum_siniflandir({
                "kaynak": "baslik", "alan_adi": "", "baslik": "Komik Kedi - YouTube - Brave",
                "hukum": DERS_DEGIL, "duzeltme": None,
            }),
            ("sosyal", "youtube.com"),
        )
        self.assertEqual(
            oturum_siniflandir({
                "kaynak": "baslik", "alan_adi": "", "baslik": "YouTube API Belgeleri - Docs - Brave",
                "hukum": DERS_DEGIL, "duzeltme": None,
            }),
            ("diger", None),
        )

    def test_cihaz_adi_siniri(self):
        self.assertEqual(cihaz_adi_olustur("MERT-PC"), "Heatmap (MERT-PC)")
        uzun = cihaz_adi_olustur("A" * 100)
        self.assertTrue(1 <= len(uzun) <= 60)
        self.assertTrue(uzun.startswith("Heatmap ("))
        self.assertEqual(cihaz_adi_olustur(""), "Heatmap (PC)")

    def test_eklenti_js_chess_coach_ve_normalizasyon_kurallari(self):
        js = (Path(__file__).resolve().parents[1] / "eklenti" / "arkaplan.js").read_text(encoding="utf-8")
        self.assertIn("mswindler-mert.github.io/chess-coach", js)
        self.assertIn("twitter.com", js)
        self.assertIn("youtu.be", js)


class BirlestirmeVeBolmeTesti(unittest.TestCase):
    def test_iki_saniye_birlestirme_ve_bosluk_koruma(self):
        satirlar = [
            {"id": 1, "baslangic": 1000.0, "bitis": 1060.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
            # 2.0 sn boşluk -> birleşmeli
            {"id": 2, "baslangic": 1062.0, "bitis": 1120.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
            # 2.1 sn boşluk -> birleşmemeli
            {"id": 3, "baslangic": 1122.1, "bitis": 1200.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
            # Farklı kategori, 0 sn boşluk -> birleşmemeli
            {"id": 4, "baslangic": 1200.0, "bitis": 1260.0, "hukum": DERS_DEGIL, "duzeltme": None, "kaynak": "baslik", "alan_adi": "youtube.com"},
        ]
        bloklar = bloklari_olustur(satirlar)
        self.assertEqual(len(bloklar), 3)
        self.assertEqual((bloklar[0].baslangic, bloklar[0].bitis, bloklar[0].kategori), (1000.0, 1120.0, "ders"))
        self.assertEqual((bloklar[1].baslangic, bloklar[1].bitis, bloklar[1].kategori), (1122.1, 1200.0, "ders"))
        self.assertEqual((bloklar[2].baslangic, bloklar[2].bitis, bloklar[2].kategori, bloklar[2].uygulama),
                         (1200.0, 1260.0, "sosyal", "youtube.com"))

    def test_yirmi_dort_saat_bolme_ve_gelecek_tavani(self):
        bas = SABIT_SIMDI - 30 * 3600
        bit = SABIT_SIMDI + 3600   # simdi + 1 saat -> simdi + 15 dk tavanına kırpılmalı
        satirlar = [
            {"id": 1, "baslangic": bas, "bitis": bit, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
        ]
        bloklar = gonderilecek_bloklar(satirlar, simdi=SABIT_SIMDI)
        self.assertEqual(len(bloklar), 2)
        for b in bloklar:
            sure = round(b.bitis) - round(b.baslangic)
            self.assertGreater(sure, 0)
            self.assertLessEqual(sure, 86_400)
            self.assertLessEqual(b.bitis, SABIT_SIMDI + 15 * 60)

    def test_acik_oturum_kuyruk_blogu_bekletilir(self):
        satirlar = [
            {"id": 1, "baslangic": 1000.0, "bitis": 1100.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
            {"id": 2, "baslangic": 1200.0, "bitis": 1300.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
            # id=3 açık oturum ve id=2 ile 1 sn boşlukta birleşiyor -> tüm son blok beklemeli
            {"id": 3, "baslangic": 1301.0, "bitis": 1350.0, "hukum": DERS, "duzeltme": None, "kaynak": "pencere", "uygulama": "Code.exe"},
        ]
        beklerken = gonderilecek_bloklar(satirlar, simdi=2000.0, acik_oturum_id=3)
        self.assertEqual(len(beklerken), 1)
        self.assertEqual(beklerken[0].baslangic, 1000.0)

        kapaninca = gonderilecek_bloklar(satirlar, simdi=2000.0, acik_oturum_id=None)
        self.assertEqual(len(kapaninca), 2)

    def test_kaynak_oturum_id_deterministik_sha256(self):
        bas_iso = datetime.fromtimestamp(round(SABIT_SIMDI), timezone.utc).isoformat(timespec="seconds")
        beklenen = hashlib.sha256(f"cp-v1|{bas_iso}|satranc|chess-coach".encode()).hexdigest()
        gercek = kaynak_oturum_id(bas_iso, "satranc", "chess-coach")
        self.assertEqual(gercek, beklenen)
        self.assertRegex(gercek, r"^[0-9a-f]{64}$")
        # None uygulama boş dize olarak hash'lenir
        beklenen_none = hashlib.sha256(f"cp-v1|{bas_iso}|ders|".encode()).hexdigest()
        self.assertEqual(kaynak_oturum_id(bas_iso, "ders", None), beklenen_none)


class CheckPaperSenkronTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(self.kok / "t.db", saat=lambda: self.simdi)
        self.sunucu = _CheckPaperSunucu()
        self.durum_dosyasi = self.kok / "checkpaper_senkron.json"
        self.ayarlar = {
            "genel": {"tarama_araligi_sn": 1},
            "hedef": {"gunluk_dk": 60},
            "bulut": {"checkpaper_senkron": True},
        }
        self.istemci = BulutIstemci(
            ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json",
            http_acici=self.sunucu, saat_kaynagi=lambda: self.simdi,
        )
        self.istemci.giris_yap("mert@ornek.com", "dogrusifre")

    def _senkronlayici(self, checkpaper_acik: bool = True) -> BulutSenkronlayici:
        self.ayarlar["bulut"]["checkpaper_senkron"] = checkpaper_acik
        takipci = Takipci(self.ayarlar, self.depo, [], KararMotoru(5, 15))
        return BulutSenkronlayici(
            self.istemci, self.depo, takipci, lambda: self.ayarlar,
            saat=lambda: self.simdi,
            checkpaper_durum_dosyasi=self.durum_dosyasi,
            checkpaper_pc_adi="MERT-LAPTOP",
        )

    def test_varsayilan_kapali_ve_baslik_izolasyonu_ve_gizlilik(self):
        _oturum_ekle(
            self.depo, an(D18, 10, 0), an(D18, 11, 0),
            hukum=DERS, kaynak="pencere", uygulama="Code.exe",
            baslik="COK_GIZLI_SINAV_SORULARI.py - Visual Studio Code",
            proje="GizliOdev",
        )
        _oturum_ekle(
            self.depo, an(D18, 11, 5), an(D18, 11, 20),
            hukum=DERS_DEGIL, kaynak="baslik", uygulama="brave.exe",
            baslik="Gizli Sekme Basligi - YouTube - Brave",
            alan_adi="www.youtube.com",
            proje="GizliProje2",
        )

        # 1) Kapalıyken hiç CheckPaper isteği gitmemeli
        senk_kapali = self._senkronlayici(checkpaper_acik=False)
        senk_kapali.simdi_esitle()
        cp_istekleri = [i for i in self.sunucu.istekler if i["basliklar"].get("accept-profile") == "checkpaper"]
        self.assertEqual(cp_istekleri, [])

        # 2) Açılınca gider, public isteklerde profil başlığı OLMAZ
        self.sunucu.istekler.clear()
        senk = self._senkronlayici(checkpaper_acik=True)
        sonuc = senk.simdi_esitle()
        self.assertTrue(sonuc.get("tamam"))

        public_istekler = [
            i for i in self.sunucu.istekler
            if any(p in i["url"] for p in ("/daily_summaries", "/profiles", "/competitions"))
        ]
        self.assertGreater(len(public_istekler), 0)
        for p in public_istekler:
            self.assertNotIn("accept-profile", p["basliklar"])
            self.assertNotIn("content-profile", p["basliklar"])

        cp_istekler = [
            i for i in self.sunucu.istekler
            if any(p in i["url"] for p in ("/devices", "/rpc/cihaz_olustur", "/sessions"))
        ]
        # GET devices, POST rpc/cihaz_olustur, POST sessions ve ilk karşılaştırma (GET sessions: 1 dolu, 1 boş sayfa)
        self.assertEqual([i["yontem"] for i in cp_istekler], ["GET", "POST", "POST", "GET", "GET"])
        for c in cp_istekler:
            self.assertEqual(c["basliklar"].get("accept-profile"), "checkpaper")
            self.assertEqual(c["basliklar"].get("content-profile"), "checkpaper")

        # GET devices select=* içermez
        devices_get = next(i for i in cp_istekler if "/devices" in i["url"])
        self.assertIn("select=id,ad,tur,iptal_edildi,olusturuldu,son_gorulme", devices_get["url"])
        self.assertNotIn("select=*", devices_get["url"])

        # POST sessions sözleşme kontrolü ve gizlilik sızıntı taraması
        sessions_post = self.sunucu.cp_oturum_istekleri[-1]
        self.assertIn("on_conflict=cihaz_id,kaynak_oturum_id", sessions_post["url"])
        self.assertEqual(sessions_post["basliklar"].get("prefer"), "resolution=merge-duplicates,return=minimal")
        ham = sessions_post["ham"]
        for yasak in ("COK_GIZLI", "GizliOdev", "GizliProje2", "Gizli Sekme", "Code.exe", "brave.exe"):
            self.assertNotIn(yasak, ham)

        self.assertEqual(len(self.sunucu.cp_oturumlar), 2)
        for s in self.sunucu.cp_oturumlar:
            self.assertEqual(set(s.keys()), {"cihaz_id", "kaynak_oturum_id", "kategori", "uygulama", "baslangic", "bitis"})
            self.assertIn(s["kategori"], KATEGORILER)
            self.assertTrue(s["uygulama"] is None or s["uygulama"] in IZINLI_UYGULAMALAR)
            self.assertRegex(s["kaynak_oturum_id"], r"^[0-9a-f]{64}$")

        # SQLite user_version değişmedi
        vt = sqlite3.connect(self.depo.yol)
        try:
            self.assertEqual(vt.execute("PRAGMA user_version").fetchone()[0], GOCLER[-1][0])
        finally:
            vt.close()

    def test_checkpaper_hatasi_public_senkronu_bozmaz_ve_kapanista_calismaz(self):
        _oturum_ekle(self.depo, an(D18, 9, 0), an(D18, 10, 0))
        self.sunucu.cp_sessions_hatasi = (500, {"code": "XX000", "message": "sunucu coktu"})
        senk = self._senkronlayici(checkpaper_acik=True)
        sonuc = senk.simdi_esitle()
        self.assertTrue(sonuc.get("tamam"))   # Public eşitleme yine başarılı!

        # Kapanışta (canli_durum_temizle=True) hiç CheckPaper isteği atılmaz
        self.sunucu.istekler.clear()
        senk.simdi_esitle(canli_durum_temizle=True)
        cp_istekler = [i for i in self.sunucu.istekler if i["basliklar"].get("accept-profile") == "checkpaper"]
        self.assertEqual(cp_istekler, [])

    def test_23514_iptal_korumasi_ve_401_iptal_sayilmaz_ve_yeniden_bagla_api(self):
        _oturum_ekle(self.depo, an(D18, 9, 0), an(D18, 10, 0))
        cp = CheckPaperSenkron(self.istemci, self.depo, self.durum_dosyasi, pc_adi="MERT-PC")

        # 1) Normal 401 -> token yeniler, iptal kilidi KOYMAZ ve gönderir
        self.sunucu.cp_401_bir_kez = True
        sonuc_401 = cp.esitle(self.simdi)
        self.assertTrue(sonuc_401["tamam"])
        self.assertFalse(cp.durum()["iptal_edildi"])

        # 2) Yeni oturum ekle ve sunucu 400 + 23514 + iptal mesajı dönsün
        _oturum_ekle(self.depo, an(D18, 10, 30), an(D18, 11, 0))
        self.sunucu.cp_sessions_hatasi = (400, {"code": "23514", "message": IPTAL_MESAJI})
        sonuc_iptal = cp.esitle(self.simdi)
        self.assertFalse(sonuc_iptal["tamam"])
        self.assertTrue(sonuc_iptal["iptal_edildi"])
        self.assertTrue(cp.durum()["iptal_edildi"])
        self.assertIn("iptal", cp.durum()["uyari"].lower())

        # 3) Sonraki döngülerde hiç ağ isteği atılmaz, otomatik yeni cihaz oluşturulmaz
        self.sunucu.istekler.clear()
        sonraki = cp.esitle(self.simdi)
        self.assertTrue(sonraki.get("atlandi"))
        self.assertEqual(self.sunucu.istekler, [])

        # 4) API: GET /api/bulut/durum uyarıyı döndürür; yeniden-bagla onay:false reddeder, onay:true sıfırlar
        senk = self._senkronlayici(checkpaper_acik=True)
        app = uygulama_olustur(
            senk.takipci, self.depo, self.ayarlar,
            bulut_istemci=self.istemci, bulut_senkron=senk,
        )
        test_api = TestClient(app, base_url="http://127.0.0.1")
        durum_yanit = test_api.get("/api/bulut/durum").json()
        self.assertTrue(durum_yanit["checkpaper"]["iptal_edildi"])
        self.assertTrue(durum_yanit["checkpaper"]["uyari"])

        red = test_api.post("/api/bulut/checkpaper/yeniden-bagla", json={"onay": False}, headers={"X-Heatmap": "1"})
        self.assertEqual(red.status_code, 400)
        self.assertTrue(cp.durum()["iptal_edildi"])

        kabul = test_api.post("/api/bulut/checkpaper/yeniden-bagla", json={"onay": True}, headers={"X-Heatmap": "1"})
        self.assertEqual(kabul.status_code, 200)
        self.assertFalse(kabul.json()["checkpaper"]["iptal_edildi"])

        # Kilit kalkınca (sunucuda eski cihaz artık iptal edilmişse) yeni cihaz oluşturup gönderebilir
        self.sunucu.cp_cihazlar.clear()
        self.sunucu.cp_sonraki_cihaz_id = CIHAZ_UUID_2
        self.sunucu.cp_sessions_hatasi = None
        yeni_sonuc = cp.esitle(self.simdi)
        self.assertTrue(yeni_sonuc["tamam"])
        self.assertEqual(self.sunucu.cp_oturumlar[-1]["cihaz_id"], CIHAZ_UUID_2)

    def test_ondort_gun_backfill_200_batch_ve_yarida_kesilme_watermark(self):
        # 15 gün önceki oturum (14 gün penceresi dışında -> gitmemeli)
        eski_bas = self.simdi - 15 * 86_400
        _oturum_ekle(self.depo, eski_bas, eski_bas + 1800)

        # Son 10 günde 450 ayrı blok (aralarında 10 dk boşluk) -> 200 + 200 + 50 batch
        bas_taban = self.simdi - 10 * 86_400
        for i in range(450):
            b = bas_taban + i * 600
            _oturum_ekle(self.depo, b, b + 300)

        # 2. batch hata versin -> ilk 200 gider ve watermark kaydedilir, kalan 250 bekler
        self.sunucu.cp_hata_verilecek_batch = {2}
        cp = CheckPaperSenkron(self.istemci, self.depo, self.durum_dosyasi, pc_adi="MERT-PC")
        ilk = cp.esitle(self.simdi)
        self.assertFalse(ilk["tamam"])
        self.assertEqual(ilk["gonderilen"], 200)
        self.assertEqual(len(self.sunucu.cp_oturumlar), 200)

        # Hata düzelince 2. çağrı yalnızca kalan 250 bloğu (200 + 50) gönderir
        self.sunucu.cp_hata_verilecek_batch = set()
        ikinci = cp.esitle(self.simdi)
        self.assertTrue(ikinci["tamam"])
        self.assertEqual(ikinci["gonderilen"], 250)
        self.assertEqual(len(self.sunucu.cp_oturumlar), 450)
        # Her batch en fazla 200 satır
        boyutlar = [len(i["govde"]) for i in self.sunucu.cp_oturum_istekleri]
        self.assertEqual(boyutlar, [200, 200, 50])
        # 15 gün önceki kayıt hiç gitmedi
        eski_iso = datetime.fromtimestamp(round(eski_bas), timezone.utc).isoformat(timespec="seconds")
        self.assertFalse(any(s["baslangic"] == eski_iso for s in self.sunucu.cp_oturumlar))

        # 3. çağrıda yeni veri yok -> 0 gönderim, hiç sessions POST atılmaz
        onceki_sayi = len(self.sunucu.cp_oturum_istekleri)
        ucuncu = cp.esitle(self.simdi)
        self.assertTrue(ucuncu["tamam"])
        self.assertEqual(ucuncu["gonderilen"], 0)
        self.assertEqual(len(self.sunucu.cp_oturum_istekleri), onceki_sayi)


if __name__ == "__main__":
    unittest.main()
