"""Gece taşması testleri: 04:00'ü kesintisiz geçen çalışma bloğu başladığı güne yazılır.

`tests/tasma_vakalari.json` CheckPaper'daki dosyanın birebir kopyasıdır
(CheckPaper: android/app/src/test/resources/tasma_vakalari.json; eşitliği ekosistem-doctor denetler).
Hiçbir test gerçek saate bakmaz. Tarihler: 22 Aralık 2026 = Salı, 23 = Çarşamba.
"""

import json
import tempfile
import tomllib
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from heatmap.ayar_duzenleyici import dogrula
from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle
from heatmap.bulut import (
    GECE_SENKRON_SN, BulutIstemci, BulutSenkronlayici, gunluk_ozet_verisi_hazirla, takvim_depo,
)
from heatmap.checkpaper import CheckPaperSenkron, kaynak_oturum_id
from heatmap.depo import Depo
from heatmap.gun import (
    TASMA_EN_COK_ARA_DK, TASMA_TAVANI, ayardan_tasma_oku, gece_penceresine_kalan_sn, gun_baslangici_coz,
    gunlere_bol, tasma_kaymalari, tasma_tarihi_coz,
)
from heatmap.motor import KararMotoru
from heatmap.odak import gunluk_odak_hesapla
from heatmap.ozet import Adlandirici, zaman_cizelgesi
from heatmap.sinyal import DERS, DERS_DEGIL
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from heatmap.zincir import zincir_durumu
from tests.test_bulut import ORNEK_ANON, ORNEK_URL
from tests.test_checkpaper import CIHAZ_UUID_2, _CheckPaperSunucu, _oturum_ekle

VAKALAR = json.loads((Path(__file__).parent / "tasma_vakalari.json").read_text(encoding="utf-8"))
D21, D22, D23 = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)
DORT = gun_baslangici_coz("04:00")
ACIK = "2026-12-01"


def ms(metin: str) -> float:
    return datetime.fromisoformat(metin).timestamp()


def an(gun: date, saat: int, dakika: int = 0, saniye: int = 0) -> float:
    return datetime(gun.year, gun.month, gun.day, saat, dakika, saniye).timestamp()


class OrtakVakalarTesti(unittest.TestCase):
    """Python, TypeScript ve Kotlin aynı dosyayı okur."""

    def test_sabitler(self):
        self.assertEqual(TASMA_EN_COK_ARA_DK, VAKALAR["araSiniriDk"])
        self.assertEqual(TASMA_TAVANI.strftime("%H:%M"), VAKALAR["tavan"])
        self.assertGreaterEqual(len(VAKALAR["vakalar"]), 15)

    def test_saf_islevler(self):
        for vaka in VAKALAR["vakalar"]:
            gb = gun_baslangici_coz(vaka["gunBaslangici"])
            dersler = [(ms(b), ms(s)) for k, b, s in vaka["oturumlar"] if k == "ders"]
            kaymalar = tasma_kaymalari(dersler, D21, date(2026, 12, 31), gb, tasma_tarihi_coz(vaka["tasmaBaslangic"]))
            for kategori, gunler in vaka["dakikalar"].items():
                sureler: dict[str, float] = {}
                for k, b, s in vaka["oturumlar"]:
                    if k == kategori:
                        kayma = kaymalar if k in ("ders", "satranc") else None
                        for gun, bas, bit in gunlere_bol(ms(b), ms(s), gb, kayma):
                            sureler[gun.isoformat()] = sureler.get(gun.isoformat(), 0) + (bit - bas) / 60
                for gun, dakika in gunler.items():
                    with self.subTest(vaka=vaka["ad"], kategori=kategori, gun=gun):
                        self.assertAlmostEqual(sureler.get(gun, 0), dakika)

    def test_depo(self):
        for vaka in VAKALAR["vakalar"]:
            with self.subTest(vaka=vaka["ad"]), tempfile.TemporaryDirectory() as klasor:
                saat = {"simdi": ms("2026-12-31T12:00:00")}
                depo = Depo(Path(klasor) / "t.db", gun_baslangici=vaka["gunBaslangici"],
                            saat=lambda s=saat: s["simdi"], tasma_baslangic=vaka["tasmaBaslangic"])
                satranc_var = False
                for kategori, b, s in vaka["oturumlar"]:
                    ek = {}
                    if kategori == "satranc":   # Kullanıcı satranç sitesini "çalışma" saysa bile uzatmamalı
                        ek, satranc_var = {"kaynak": "baslik", "alan_adi": "lichess.org"}, True
                    elif kategori == "sosyal":
                        ek = {"kaynak": "baslik", "alan_adi": "youtube.com", "hukum": DERS_DEGIL}
                    _oturum_ekle(depo, ms(b), ms(s), **ek)

                for gun, beklenen in vaka["sinir"].items():
                    g = date.fromisoformat(gun)
                    self.assertEqual(depo.gun_araligi(g)[0], ms(beklenen))
                    self.assertEqual(depo.gun_araligi(g - timedelta(days=1))[1], ms(beklenen))
                if not satranc_var:
                    for gun, dakika in vaka["dakikalar"]["ders"].items():
                        g = date.fromisoformat(gun)
                        self.assertEqual(depo.gunluk_sureler(g, g)[0]["ders_sn"], dakika * 60)
                        self.assertEqual(round(depo.ders_suresi(*depo.gun_araligi(g))), dakika * 60)
                        self.assertEqual(gunluk_odak_hesapla(depo, g)["toplam_ders_sn"], dakika * 60)
                for simdi, gun in vaka["aktifGun"].items():
                    # Depo o ana kadar bitmiş kayıtları görür; süren oturumun bitişi "şimdi"dir.
                    saat["simdi"] = ms(simdi)
                    self.assertEqual(depo.bugun().isoformat(), gun, simdi)


class DepoTasmaTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D23, 12)
        self.depo = Depo(self.kok / "t.db", gun_baslangici="04:00", saat=lambda: self.simdi, tasma_baslangic=ACIK)

    def test_varsayilan_kapali_ve_sorgu_yapmaz(self):
        kapali = Depo(self.kok / "k.db", gun_baslangici="04:00", saat=lambda: self.simdi)
        kapali._tasma_kanitlari = lambda *a: self.fail("kural kapalıyken sorgu yapılmamalı")
        self.assertEqual(kapali.gun_araligi(D22), (an(D22, 4), an(D23, 4)))
        self.simdi = an(D23, 4, 10)
        self.assertEqual(kapali.bugun(), D23)
        kapali.gunluk_sureler(D21, D23)

    def test_bulut_gorunumu_saf_takvim_gunu_kalir(self):
        _oturum_ekle(self.depo, an(D22, 23), an(D23, 5, 15))
        takvim = takvim_depo(self.depo)
        self.assertEqual(takvim.gun_araligi(D22), (an(D22, 0), an(D23, 0)))
        self.assertIsNone(takvim._tasma_baslangic)
        ozet = [gunluk_ozet_verisi_hazirla(self.depo, 3600, g)["total_seconds"] for g in (D22, D23)]
        self.assertEqual(ozet, [3600, 5 * 3600 + 900])
        # 00:00 dışında bir sınırla açılan görünümde de taşma kapalıdır; asıl depo etkilenmez.
        self.assertEqual(self.depo.gun_baslangiciyla("04:00").gun_araligi(D22)[1], an(D23, 4))
        self.assertEqual(self.depo.gun_araligi(D22)[1], an(D23, 5, 15))

    def test_blok_surerken_zincir_kirilmaz_kalkan_harcanmaz(self):
        _oturum_ekle(self.depo, an(D21, 10), an(D21, 12))
        _oturum_ekle(self.depo, an(D23, 3, 50), an(D23, 4, 10))
        self.simdi = an(D23, 4, 12)
        bugun = self.depo.bugun()
        self.assertEqual(bugun, D22)
        self.assertEqual(zincir_durumu(self.depo, 3600, 1800, True, bugun)["zincir_uzunlugu"], 1)

    def test_zaman_seridi_1440_dakikayi_asar(self):
        _oturum_ekle(self.depo, an(D22, 23), an(D23, 5, 15))
        _oturum_ekle(self.depo, an(D23, 9), an(D23, 10))
        adlandirici = Adlandirici({})
        dun, bugun = (zaman_cizelgesi(self.depo, adlandirici, g) for g in (D22, D23))
        self.assertEqual((dun["gun_baslangici_dk"], dun["uzunluk_dk"]), (240, 1515))
        self.assertEqual([(p["bas_dk"], p["bit_dk"]) for p in dun["parcalar"]], [(1140, 1515)])
        self.assertEqual(dun["toplam_sn"]["ders"], 375 * 60)
        self.assertEqual(bugun["uzunluk_dk"], 1440)
        self.assertEqual([(p["bas_dk"], p["bit_dk"]) for p in bugun["parcalar"]], [(300, 360)])

    def test_saat_matrisi_ve_projeler_tasan_dakikayi_dune_yazar(self):
        _oturum_ekle(self.depo, an(D23, 3), an(D23, 5, 30), proje="Fizik")
        matris = self.depo._saatlik_matris_ham(D22, D23)
        self.assertEqual([matris[1][s] for s in (3, 4, 5)], [3600, 3600, 1800])   # 1 = Salı satırı
        self.assertEqual(sum(matris[2]), 0)
        self.assertEqual(self.depo.gunluk_proje_sureleri(D22, D23), {"2026-12-22": {"Fizik": 9000}})

    def test_elle_kayit_uzatmaz_ve_secilen_gunde_kalir(self):
        _oturum_ekle(self.depo, an(D23, 3), an(D23, 3, 50))
        self.depo.manuel_oturum_ekle(D23, 60, baslangic_saat="04:20", simdi=self.simdi)
        self.assertEqual([g["ders_sn"] for g in self.depo.gunluk_sureler(D22, D23)], [3000, 3600])

    def test_toplam_dakika_korunur(self):
        for sira, (b, s) in enumerate([((3, 0), (4, 50)), ((5, 30), (6, 40)), ((6, 45), (8, 0)), ((9, 0), (9, 30))]):
            _oturum_ekle(self.depo, an(D23, *b), an(D23, *s), uygulama=f"u{sira}.exe")
        gunler = self.depo.gunluk_sureler(D22, D23)
        self.assertEqual([g["ders_sn"] for g in gunler], [(110 + 70 + 15) * 60, (60 + 30) * 60])

    def test_ayar_dogrulama_ve_okuma(self):
        anahtar = "hedef.gece_tasmasi_baslangic"
        self.assertEqual(dogrula({anahtar: " 2026-12-28 "}), ({anahtar: "2026-12-28"}, {}))
        self.assertEqual(dogrula({anahtar: ""}), ({anahtar: ""}, {}))
        for kotu in ("28.12.2026", "2026-13-01", "2026-02-30", 5):
            self.assertIn(anahtar, dogrula({anahtar: kotu})[1])
        self.assertIsNone(ayardan_tasma_oku({}))
        self.assertIsNone(ayardan_tasma_oku({"hedef": {"gece_tasmasi_baslangic": "yarın"}}))
        self.assertEqual(ayardan_tasma_oku({"hedef": {"gece_tasmasi_baslangic": date(2026, 12, 28)}}), date(2026, 12, 28))
        with open(ORNEK_DOSYA, "rb") as dosya:   # Yeni kurulumda kapalı gelir
            self.assertEqual(tomllib.load(dosya)["hedef"]["gece_tasmasi_baslangic"], "")
        with self.assertRaises(ValueError):
            self.depo.gece_tasmasini_ayarla("bozuk")
        self.assertEqual(self.depo._tasma_baslangic, date(2026, 12, 1))   # Geçersiz değer eskisini bozmaz

    def test_ayar_api_ile_yeniden_baslatmadan_acilir_kapanir(self):
        dosya = self.kok / "config.toml"
        dosya.write_text('[hedef]\ngunluk_dk = 60\ngun_baslangici = "04:00"\n', encoding="utf-8")
        ayarlar = ayarlari_yukle(ORNEK_DOSYA, dosya)
        self.depo.gece_tasmasini_ayarla(ayardan_tasma_oku(ayarlar))
        self.simdi = an(D23, 4, 20)
        _oturum_ekle(self.depo, an(D23, 3), an(D23, 4, 15))
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        istemci = TestClient(uygulama_olustur(takipci, self.depo, ayarlar, ayar_dosyasi=dosya),
                             base_url="http://127.0.0.1")
        self.assertEqual(istemci.get("/api/durum").json()["bugun"], "2026-12-23")
        for deger, gun, sure in ((ACIK, "2026-12-22", 4500), ("", "2026-12-23", 900)):
            y = istemci.post("/api/ayarlar", json={"degisiklikler": {"hedef.gece_tasmasi_baslangic": deger}},
                             headers={"X-Heatmap": "1"})
            self.assertEqual(y.status_code, 200, y.text)
            d = istemci.get("/api/durum").json()
            self.assertEqual((d["bugun"], d["bugun_ders_sn"]), (gun, sure))


class GonderimPenceresiTesti(unittest.TestCase):
    def test_pencereye_kalan_sure(self):
        ilk = tasma_tarihi_coz(ACIK)
        for (saat, dakika), beklenen in {
            (3, 0): 45 * 60, (3, 45): 0, (4, 0): 0, (7, 14): 0, (7, 15): (20 * 60 + 30) * 60, (23, 45): 4 * 3600,
        }.items():
            with self.subTest(saat=saat, dakika=dakika):
                self.assertEqual(gece_penceresine_kalan_sn(an(D23, saat, dakika), DORT, ilk), beklenen)
        self.assertIsNone(gece_penceresine_kalan_sn(an(D23, 4), DORT, None))
        self.assertIsNone(gece_penceresine_kalan_sn(an(D23, 4), DORT, D23))   # Dünün gecesi: kural henüz yok
        self.assertEqual(gece_penceresine_kalan_sn(an(D23, 12), DORT, D23), (15 * 60 + 45) * 60)
        self.assertIsNone(gece_penceresine_kalan_sn(an(D23, 4), gun_baslangici_coz("00:00"), tasma_tarihi_coz(ACIK)))


class GeceGonderimiTesti(unittest.TestCase):
    """Süren ders bloğu 04:00 geçişinde kapanması beklenmeden CheckPaper'a ulaşır."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name)
        self.simdi = an(D22, 23, 30)
        self.depo = Depo(self.kok / "t.db", gun_baslangici="04:00", saat=lambda: self.simdi, tasma_baslangic=ACIK)
        self.sunucu = _CheckPaperSunucu()
        self.istemci = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json",
                                    http_acici=self.sunucu, saat_kaynagi=lambda: self.simdi)
        self.istemci.giris_yap("mert@ornek.com", "dogrusifre")
        self.cp = CheckPaperSenkron(self.istemci, self.depo, self.kok / "cp.json", pc_adi="PC")

    def esitle(self, simdi: float, acik: int | None) -> int:
        self.simdi = simdi
        sonuc = self.cp.esitle(simdi, acik)
        self.assertTrue(sonuc["tamam"], sonuc)
        return sonuc["gonderilen"]

    def bulut(self) -> dict[str, tuple[str, str, str]]:
        """Sunucudaki son hâl (merge-duplicates): kimlik -> (kategori, başlangıç, bitiş), yerel SS:DD:sn."""
        yerel = lambda iso: datetime.fromisoformat(iso).astimezone().strftime("%H:%M:%S")   # noqa: E731
        return {s["kaynak_oturum_id"]: (s["kategori"], yerel(s["baslangic"]), yerel(s["bitis"]))
                for s in self.sunucu.cp_oturumlar}

    def test_tek_parca_gece_blogu_gecici_gider_kapaninca_kesinlesir(self):
        oid = _oturum_ekle(self.depo, an(D22, 23), an(D22, 23, 30))
        self.assertEqual(self.esitle(self.simdi, oid), 0)          # Pencere dışı: eskisi gibi bekler
        self.depo.oturum_bitisini_guncelle(oid, an(D23, 3, 44))
        self.assertEqual(self.esitle(an(D23, 3, 44), oid), 0)

        for (saat, dakika), bitis in {(3, 45): "03:43:00", (4, 0): "03:58:00", (6, 30): "06:28:00"}.items():
            self.depo.oturum_bitisini_guncelle(oid, an(D23, saat, dakika))
            self.assertEqual(self.esitle(an(D23, saat, dakika), oid), 1)
            self.assertEqual(list(self.bulut().values()), [("ders", "23:00:00", bitis)])
        self.assertEqual(self.esitle(an(D23, 6, 30), oid), 0)      # Değişiklik yoksa istek yok

        # Motor geçişi geriye çekti: kesin bitiş, gönderilen geçici bitişten KISA olsa da yazılır.
        self.depo.oturum_bitisini_guncelle(oid, an(D23, 6, 10))
        self.assertEqual(self.esitle(an(D23, 6, 35), None), 1)
        self.assertEqual(list(self.bulut().values()), [("ders", "23:00:00", "06:10:00")])
        self.assertEqual(self.esitle(an(D23, 6, 40), None), 0)
        self.assertEqual(self.cp.durum_deposu.getir(self.istemci.kullanici_id())["gecici"], {})

    def test_kural_kapaliyken_acik_blok_hic_gitmez(self):
        self.depo.gece_tasmasini_ayarla(None)
        oid = _oturum_ekle(self.depo, an(D22, 23), an(D23, 4, 30))
        self.assertEqual(self.esitle(an(D23, 4, 30), oid), 0)
        self.assertEqual(self.sunucu.cp_oturumlar, [])

    def test_ders_olmayan_acik_blok_beklemeye_devam_eder(self):
        _oturum_ekle(self.depo, an(D23, 3), an(D23, 3, 50))
        oid = _oturum_ekle(self.depo, an(D23, 3, 50), an(D23, 4, 10), kaynak="baslik",
                           alan_adi="lichess.org", uygulama="brave.exe")
        self.assertEqual(self.esitle(an(D23, 4, 10), oid), 1)
        self.assertEqual(list(self.bulut().values()), [("ders", "03:00:00", "03:50:00")])

    def test_blok_yerelde_kalmazsa_buluttaki_satir_etkisizlesir(self):
        oid = _oturum_ekle(self.depo, an(D23, 3), an(D23, 4))
        self.esitle(an(D23, 4), oid)
        self.depo.oturum_duzelt(oid, DERS_DEGIL)                   # Kullanıcı "çalışma değildi" dedi
        self.assertEqual(self.esitle(an(D23, 4, 5), oid), 0)       # Silme gonderilen sayısına girmez
        self.assertEqual(self.bulut(), {})

    def test_gecici_satir_duzeltilince_hayalet_satir_kalmaz(self):
        _oturum_ekle(self.depo, an(D23, 1), an(D23, 2))
        self.esitle(an(D23, 2, 5), None)
        oid = _oturum_ekle(self.depo, an(D23, 3, 30), an(D23, 3, 55))
        self.assertEqual(self.esitle(an(D23, 3, 55), oid), 1)
        self.depo.oturum_duzelt(oid, DERS_DEGIL)
        self.depo.oturum_bitisini_guncelle(oid, an(D23, 3, 58))
        self.assertEqual(self.esitle(an(D23, 3, 58), oid), 0)
        self.depo.oturum_bitisini_guncelle(oid, an(D23, 4, 0))
        self.esitle(an(D23, 4, 0), None)
        self.assertEqual(
            sorted(self.bulut().values(), key=lambda s: s[1:]),
            [("ders", "01:00:00", "02:00:00"), ("diger", "03:30:00", "04:00:00")],
        )

    def test_gecici_silme_hata_verirse_sonraki_turda_yeniden_denenir(self):
        ilk = _oturum_ekle(self.depo, an(D23, 3, 0), an(D23, 3, 30), hukum=DERS_DEGIL)
        acik = _oturum_ekle(self.depo, an(D23, 3, 30), an(D23, 3, 55))
        self.esitle(an(D23, 3, 55), acik)
        uid = self.istemci.kullanici_id()
        eski_gecici = self.cp.durum_deposu.getir(uid)["gecici"]
        cihaz_1 = self.cp.durum_deposu.getir(uid)["cihaz_id"]
        eski_kimlik = eski_gecici["kaynak_oturum_id"]
        # Başka cihazın aynı kimlikli satırı bu silmeden etkilenmemeli
        self.sunucu.cp_oturumlar.append({**eski_gecici, "cihaz_id": CIHAZ_UUID_2})

        self.depo.oturum_duzelt(ilk, DERS)
        self.depo.oturum_bitisini_guncelle(acik, an(D23, 3, 58))
        self.sunucu.cp_silme_hatasi = True
        self.sunucu.istekler.clear()
        self.simdi = an(D23, 3, 58)
        self.assertFalse(self.cp.esitle(self.simdi, acik)["tamam"])
        yontemler = [i["yontem"] for i in self.sunucu.istekler if "/rest/v1/sessions" in i["url"]]
        self.assertEqual(yontemler, ["POST", "DELETE"])
        self.assertEqual(self.cp.durum_deposu.getir(uid)["gecici"], eski_gecici)

        self.sunucu.cp_silme_hatasi = False
        self.assertEqual(self.esitle(an(D23, 3, 58), acik), 1)
        tablo = self.sunucu.cp_tablo()
        self.assertNotIn((cihaz_1, eski_kimlik), tablo)
        self.assertIn((CIHAZ_UUID_2, eski_kimlik), tablo)
        self.assertNotEqual(self.cp.durum_deposu.getir(uid)["gecici"]["kaynak_oturum_id"], eski_kimlik)

    def test_kesin_blogun_devami_geri_cekilmez(self):
        ilk = _oturum_ekle(self.depo, an(D23, 3), an(D23, 3, 50))
        self.esitle(an(D23, 3, 50, 30), None)
        ikinci = _oturum_ekle(self.depo, an(D23, 3, 50), an(D23, 3, 51), proje="Baska")
        self.assertNotEqual(ilk, ikinci)
        self.assertEqual(self.esitle(an(D23, 3, 51), ikinci), 0)   # 03:49 yazıp 03:50'yi kısaltmamalı
        self.depo.oturum_bitisini_guncelle(ikinci, an(D23, 4, 10))
        self.esitle(an(D23, 4, 10), ikinci)
        self.assertEqual(list(self.bulut().values()), [("ders", "03:00:00", "04:08:00")])
        # Devam tümüyle geri çekildi: bulut kesin 03:50 bitişine döner.
        self.depo.oturum_bitisini_guncelle(ikinci, an(D23, 3, 50))
        self.esitle(an(D23, 4, 12), None)
        self.assertEqual(list(self.bulut().values()), [("ders", "03:00:00", "03:50:00")])

    def test_hata_olursa_gecici_durum_yazilmaz_ve_yeniden_denenir(self):
        oid = _oturum_ekle(self.depo, an(D23, 3), an(D23, 4))
        self.sunucu.cp_sessions_hatasi = (500, {"code": "XX000", "message": "sunucu coktu"})
        self.simdi = an(D23, 4)
        self.assertFalse(self.cp.esitle(self.simdi, oid)["tamam"])
        self.sunucu.cp_sessions_hatasi = None
        self.assertEqual(self.esitle(self.simdi, oid), 1)
        kimlik = kaynak_oturum_id(self.sunucu.cp_oturumlar[0]["baslangic"], DERS, None)
        self.assertIn(kimlik, self.bulut())

    def test_bekleme_suresi_pencere_basinda_uyanir(self):
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {},
                   "bulut": {"checkpaper_senkron": True, "senkron_araligi_dk": 60}}
        senk = BulutSenkronlayici(self.istemci, self.depo, Takipci(ayarlar, self.depo, [], KararMotoru(5, 15)),
                                  lambda: ayarlar, saat=lambda: self.simdi,
                                  checkpaper_durum_dosyasi=self.kok / "cp2.json")
        for zaman, beklenen in ((an(D22, 23), 3600), (an(D23, 3, 30), 900), (an(D23, 4, 30), GECE_SENKRON_SN)):
            self.simdi = zaman
            self.assertEqual(senk._bekleme_sn(), beklenen)
        self.simdi = an(D23, 4, 30)
        ayarlar["bulut"]["checkpaper_senkron"] = False
        self.assertEqual(senk._bekleme_sn(), 3600)


if __name__ == "__main__":
    unittest.main()
