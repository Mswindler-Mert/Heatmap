"""Heatmap Mobil (Aşama 2) testleri: buluttaki tablet/telefon oturumlarını çekme ve doğrulama.

Ağ kullanılmaz; bellek içi sahte Supabase/PostgREST sunucusu ve sabit saat kullanılır.
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from heatmap import mobil
from heatmap.bulut import BulutIstemci, BulutSenkronlayici
from heatmap.depo import Depo
from heatmap.mobil import DIS_KIMLIK_ONEKI, MobilCekici, satiri_coz, yasakli_paket_mi
from heatmap.motor import Durum, KararMotoru
from heatmap.takipci import Takipci
from tests.test_bulut import ORNEK_ANON, ORNEK_URL, _JsonYanit, _SahteSupabase
from tests.test_gun import D18, an

NOTES = "com.samsung.android.app.notes"


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def bulut_satiri(no: int, bas: float, bit: float, *, paket: str = NOTES, tur: str = "tablet",
                 guncelleme: float | None = None, **ek) -> dict:
    """Supabase'in döndüreceği biçimde tek `cihaz_oturumlari` satırı."""
    return {
        "id": f"{no:064x}",
        "cihaz_adi": "Galaxy Tab S9",
        "cihaz_turu": tur,
        "kategori": "ders",
        "uygulama": paket,
        "baslangic": _iso(bas),
        "bitis": _iso(bit),
        "updated_at": _iso(guncelleme if guncelleme is not None else bit),
        **ek,
    }


class _MobilSunucu(_SahteSupabase):
    """`_SahteSupabase` üzerine `cihaz_oturumlari` okuma ucunu ekler (updated_at süzgeci + sayfalama)."""

    def __init__(self):
        super().__init__(baslangic_rolu="user")
        self.cihaz_satirlari: list[dict] = []
        self.mobil_sorgulari: list[dict] = []
        self.mobil_hatasi: int | None = None

    def __call__(self, istek, timeout=10):
        yol = istek.full_url[len(ORNEK_URL):]
        if yol.startswith("/rest/v1/competitions") and istek.get_method() == "GET":
            return _JsonYanit([])
        if yol.startswith("/rest/v1/cihaz_oturumlari") and istek.get_method() == "GET":
            parametreler = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(istek.full_url).query))
            self.mobil_sorgulari.append(parametreler)
            self.istekler.append({"yontem": "GET", "url": istek.full_url, "basliklar": {}, "govde": None})
            if self.mobil_hatasi is not None:
                raise urllib.error.HTTPError(istek.full_url, self.mobil_hatasi, "Hata", {},
                                             io.BytesIO(b'{"message":"gecici hata"}'))
            esik = datetime.fromisoformat(parametreler["updated_at"].removeprefix("gte."))
            uygun = [s for s in self.cihaz_satirlari if datetime.fromisoformat(s["updated_at"]) >= esik]
            uygun.sort(key=lambda s: (s["updated_at"], s["id"]))
            ofset, limit = int(parametreler["offset"]), int(parametreler["limit"])
            return _JsonYanit(uygun[ofset:ofset + limit])
        return super().__call__(istek, timeout)


class SatirCozmeTesti(unittest.TestCase):
    """mobil.satiri_coz: buluttan gelen veriye körü körüne güvenilmez."""

    def setUp(self):
        self.simdi = an(D18, 14, 30)
        self.bas, self.bit = an(D18, 10, 0), an(D18, 11, 0)

    def test_gecerli_satir(self):
        kayit = satiri_coz(bulut_satiri(1, self.bas, self.bit), self.simdi)
        self.assertEqual(kayit, {
            "dis_kimlik": DIS_KIMLIK_ONEKI + f"{1:064x}", "kaynak": "tablet", "uygulama": NOTES,
            "cihaz_adi": "Galaxy Tab S9", "baslangic": self.bas, "bitis": self.bit,
        })
        self.assertEqual(satiri_coz(bulut_satiri(2, self.bas, self.bit, tur="telefon"), self.simdi)["kaynak"],
                         "telefon")

    def test_youtube_hicbir_zaman_ders_sayilmaz(self):
        for paket in ("com.google.android.youtube", "com.google.android.youtube.tv",
                      "com.google.android.apps.youtube.music", "com.google.android.apps.youtube.kids"):
            self.assertTrue(yasakli_paket_mi(paket), paket)
            self.assertIsNone(satiri_coz(bulut_satiri(3, self.bas, self.bit, paket=paket), self.simdi), paket)
        self.assertFalse(yasakli_paket_mi(NOTES))

    def test_gecersiz_satirlar_atlanir(self):
        bozuklar = [
            {"id": "kisa"}, {"id": "Z" * 64}, {"kategori": "sosyal"}, {"cihaz_turu": "pc"},
            {"uygulama": "notes"}, {"uygulama": "com.ornek/../x"}, {"uygulama": "a." + "b" * 150},
            {"baslangic": "dun"}, {"bitis": None},
            {"bitis": _iso(self.bas)},                                   # 0 süre
            {"bitis": _iso(self.bas + 6 * 3600 + 1)},                     # 6 saatten uzun
            {"baslangic": _iso(self.simdi), "bitis": _iso(self.simdi + 16 * 60)},   # gelecekte
        ]
        for bozuk in bozuklar:
            self.assertIsNone(satiri_coz({**bulut_satiri(4, self.bas, self.bit), **bozuk}, self.simdi), bozuk)
        self.assertIsNone(satiri_coz("satir degil", self.simdi))

    def test_cihaz_adi_temizlenir(self):
        kayit = satiri_coz(bulut_satiri(5, self.bas, self.bit, cihaz_adi="Tab\x00\x1b[31m " + "x" * 80),
                           self.simdi)
        self.assertNotIn("\x00", kayit["cihaz_adi"])
        self.assertNotIn("\x1b", kayit["cihaz_adi"])
        self.assertLessEqual(len(kayit["cihaz_adi"]), 60)
        self.assertEqual(satiri_coz(bulut_satiri(6, self.bas, self.bit, cihaz_adi=""), self.simdi)["cihaz_adi"],
                         "Tablet")


class MobilCekiciTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(self.kok / "t.db", saat=lambda: self.simdi)
        self.sunucu = _MobilSunucu()
        self.istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json",
                                    http_acici=self.sunucu, saat_kaynagi=lambda: self.simdi)
        self.istemci.giris_yap("mert@ornek.com", "dogrusifre")
        self.durum_dosyasi = self.kok / "mobil_senkron.json"
        self.cekici = MobilCekici(self.istemci, self.depo, self.durum_dosyasi)
        self.gun_bas, self.gun_bit = self.depo.gun_araligi(D18)

    def test_ilk_cekim_14_gun_ve_birlesik_sure(self):
        # Bilgisayar 14:00-15:00 yerine sabit saatten önce: 10:00-11:00; tablet 10:40-11:20 → 80 dk
        oid = self.depo.oturum_baslat(Durum("ders", "x", "pencere", "", "Code.exe", "x", ""), an(D18, 10, 0))
        self.depo.oturum_bitisini_guncelle(oid, an(D18, 11, 0))
        self.sunucu.cihaz_satirlari = [bulut_satiri(1, an(D18, 10, 40), an(D18, 11, 20))]

        sonuc = self.cekici.cek(self.simdi)
        self.assertEqual(sonuc, {"tamam": True, "yazilan": 1, "atlanan": 0})
        esik = datetime.fromisoformat(self.sunucu.mobil_sorgulari[0]["updated_at"].removeprefix("gte."))
        self.assertEqual(esik.timestamp(), self.simdi - 14 * 86_400)
        self.assertEqual(self.sunucu.mobil_sorgulari[0]["user_id"], "eq." + self.istemci.kullanici_id())
        self.assertEqual(self.depo.ders_suresi(self.gun_bas, self.gun_bit), 80 * 60)
        tablet = [o for o in self.depo.oturumlari_getir(self.gun_bas, self.gun_bit) if o["kaynak"] == "tablet"]
        self.assertEqual(len(tablet), 1)
        self.assertEqual((tablet[0]["uygulama"], tablet[0]["aciklama"]), (NOTES, "Galaxy Tab S9"))
        self.assertIsNone(tablet[0]["baslik"])

    def test_ikinci_cekim_isaretten_10_dk_geriden_ve_kopya_acmaz(self):
        self.sunucu.cihaz_satirlari = [bulut_satiri(1, an(D18, 9, 0), an(D18, 9, 20), guncelleme=an(D18, 9, 21))]
        self.cekici.cek(self.simdi)
        # Süren oturum bulutta uzadı (aynı kimlik, yeni updated_at)
        self.sunucu.cihaz_satirlari = [bulut_satiri(1, an(D18, 9, 0), an(D18, 9, 50), guncelleme=an(D18, 9, 51))]
        sonuc = self.cekici.cek(self.simdi)
        self.assertTrue(sonuc["tamam"])
        esik = datetime.fromisoformat(self.sunucu.mobil_sorgulari[1]["updated_at"].removeprefix("gte."))
        self.assertEqual(esik.timestamp(), an(D18, 9, 21) - 10 * 60)
        oturumlar = self.depo.oturumlari_getir(self.gun_bas, self.gun_bit)
        self.assertEqual(len(oturumlar), 1)
        self.assertEqual(oturumlar[0]["bitis"], an(D18, 9, 50))
        self.assertEqual(self.cekici.durum()["son_cekilen"], 1)

    def test_gecersiz_satirlar_atlanir_gecerliler_yazilir(self):
        self.sunucu.cihaz_satirlari = [
            bulut_satiri(1, an(D18, 9, 0), an(D18, 9, 30)),
            bulut_satiri(2, an(D18, 10, 0), an(D18, 10, 30), paket="com.google.android.youtube"),
            bulut_satiri(3, an(D18, 11, 0), an(D18, 11, 30), kategori="sosyal"),
        ]
        sonuc = self.cekici.cek(self.simdi)
        self.assertEqual(sonuc, {"tamam": True, "yazilan": 1, "atlanan": 2})
        self.assertEqual(self.depo.ders_suresi(self.gun_bas, self.gun_bit), 30 * 60)
        self.assertEqual(self.cekici.durum()["atlanan"], 2)

    def test_sayfalama(self):
        self.sunucu.cihaz_satirlari = [
            bulut_satiri(no, an(D18, 8, 0) + no * 120, an(D18, 8, 0) + no * 120 + 60) for no in range(1, 8)
        ]
        with mock.patch.object(mobil, "SAYFA_BOYUTU", 3):
            sonuc = self.cekici.cek(self.simdi)
        self.assertEqual(sonuc["yazilan"], 7)
        self.assertEqual([s["offset"] for s in self.sunucu.mobil_sorgulari], ["0", "3", "6"])
        self.assertEqual(len(self.depo.oturumlari_getir(self.gun_bas, self.gun_bit)), 7)

    def test_sunucu_hatasi_isareti_ilerletmez_ve_kaydedilir(self):
        self.sunucu.mobil_hatasi = 500
        sonuc = self.cekici.cek(self.simdi)
        self.assertFalse(sonuc["tamam"])
        self.assertTrue(self.cekici.durum()["son_hata"])
        self.assertNotIn("isaret", json.loads(self.durum_dosyasi.read_text(encoding="utf-8"))["kullanicilar"]
                         [self.istemci.kullanici_id()])
        # Hata geçince her şey yeniden istenir ve hata temizlenir
        self.sunucu.mobil_hatasi = None
        self.sunucu.cihaz_satirlari = [bulut_satiri(1, an(D18, 9, 0), an(D18, 9, 30))]
        self.assertTrue(self.cekici.cek(self.simdi)["tamam"])
        self.assertEqual(self.cekici.durum()["son_hata"], "")

    def test_giris_yokken_istek_atilmaz(self):
        self.istemci.cikis_yap()
        self.sunucu.istekler.clear()
        self.assertTrue(self.cekici.cek(self.simdi)["atlandi"])
        self.assertEqual(self.sunucu.mobil_sorgulari, [])


class SenkronlayiciBaglantiTesti(unittest.TestCase):
    """BulutSenkronlayici: ayar kapalıyken istek yok; açıkken tablet süresi günlük özete aynı turda girer."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        kok = Path(gecici.name)
        self.simdi = an(D18, 14, 30)
        self.depo = Depo(kok / "t.db", saat=lambda: self.simdi)
        self.sunucu = _MobilSunucu()
        self.istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, kok / "oturum.json",
                                    http_acici=self.sunucu, saat_kaynagi=lambda: self.simdi)
        self.istemci.giris_yap("mert@ornek.com", "dogrusifre")
        self.ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 60}, "bulut": {}}
        takipci = Takipci(self.ayarlar, self.depo, [], KararMotoru(5, 15))
        self.senk = BulutSenkronlayici(self.istemci, self.depo, takipci, lambda: self.ayarlar,
                                       saat=lambda: self.simdi, mobil_durum_dosyasi=kok / "mobil_senkron.json")
        self.sunucu.cihaz_satirlari = [bulut_satiri(1, an(D18, 9, 0), an(D18, 9, 45))]

    def test_kapaliyken_istek_atilmaz(self):
        self.assertTrue(self.senk.simdi_esitle().get("tamam"))
        self.assertEqual(self.sunucu.mobil_sorgulari, [])
        self.assertFalse(self.senk.mobil_durumu()["etkin"])

    def test_acikken_tablet_suresi_ayni_turda_ozete_girer(self):
        self.ayarlar["bulut"]["mobil_oturumlari_cek"] = True
        self.assertTrue(self.senk.simdi_esitle().get("tamam"))
        self.assertEqual(len(self.sunucu.mobil_sorgulari), 1)
        ozet = self.sunucu.gunluk_ozetler[-1]
        ozet = ozet[0] if isinstance(ozet, list) else ozet
        self.assertEqual(ozet["total_seconds"], 45 * 60)
        durum = self.senk.mobil_durumu()
        self.assertTrue(durum["etkin"])
        self.assertEqual(durum["son_cekilen"], 1)

    def test_mobil_hatasi_genel_esitlemeyi_bozmaz(self):
        self.ayarlar["bulut"]["mobil_oturumlari_cek"] = True
        self.sunucu.mobil_hatasi = 503
        self.assertTrue(self.senk.simdi_esitle().get("tamam"))
        self.assertTrue(self.senk.mobil_durumu()["son_hata"])


if __name__ == "__main__":
    unittest.main()
