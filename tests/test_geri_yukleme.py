"""Yedekten geri yükleme testleri (geçici klasörde; gerçek data/ klasörüne dokunmaz)."""

import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from heatmap import geri_yukleme
from heatmap.depo import Depo
from heatmap.geri_yukleme import BEKLEYEN_BILGI, BEKLEYEN_DB, GeriYuklemeHatasi, YedekBulunamadi
from heatmap.motor import Durum, KararMotoru
from heatmap.sema import GOCLER, GUNCEL_SURUM, surumu_oku
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from heatmap.yedek import eskileri_sil, gunluk_yedek_al, yedekleri_listele
from tests.test_sema import ESKI_V1
from tests.yardimci import SABIT_SIMDI, sabit_saat

BASLIK = {"X-Heatmap": "1"}
GIZLI = "COKGIZLIBASLIK"
ESKI_YEDEK = "heatmap-2026-11-12.db"


def an(gun: int, saat: int = 12) -> float:
    """Kasım 2026'nın bir günü (yerel saat)."""
    return datetime(2026, 11, gun, saat).timestamp()


class _Temel(unittest.TestCase):
    """10 ve 12 Kasım kayıtlı bir yedek; şimdiki veride ayrıca 15 ve 17 Kasım var."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        # Boşluk ve Türkçe harf: salt okunur açarken yol adrese (URI) çevriliyor.
        self.klasor = Path(gecici.name) / "veri klasörü"
        self.klasor.mkdir()
        self.db = self.klasor / "heatmap.db"
        self.yedekler = self.klasor / "yedek"
        self.depo = Depo(self.db, saat=sabit_saat())
        self.oturum_ekle(10)
        self.oturum_ekle(12)
        gunluk_yedek_al(self.db, self.yedekler, datetime.fromtimestamp(an(12)).date())
        self.oturum_ekle(15)
        self.oturum_ekle(17)

    def oturum_ekle(self, gun: int, saat: int = 12) -> int:
        durum = Durum("ders", "Code.exe", "pencere", GIZLI, "Code.exe", "x")
        oid = self.depo.oturum_baslat(durum, an(gun, saat))
        self.depo.oturum_bitisini_guncelle(oid, an(gun, saat) + 600)
        return oid

    def gunler(self, db: Path | None = None) -> list[int]:
        with closing(sqlite3.connect(db or self.db)) as vt:
            return [datetime.fromtimestamp(s[0]).day
                    for s in vt.execute("SELECT baslangic FROM oturumlar ORDER BY baslangic")]

    def hazirla(self, ad: str = ESKI_YEDEK):
        return geri_yukleme.hazirla(self.db, self.yedekler, ad, SABIT_SIMDI)

    def uygula(self, simdi: float = SABIT_SIMDI, **secenekler):
        return geri_yukleme.uygula(self.db, self.yedekler, simdi, **secenekler)

    def guvenlik_yedekleri(self) -> list[Path]:
        return sorted(self.yedekler.glob("heatmap-geri-yukleme-oncesi-*.db"))

    def bekleyen_dosyalari(self) -> list[str]:
        return sorted(p.name for p in self.klasor.iterdir()
                      if p.name.startswith((BEKLEYEN_DB, BEKLEYEN_BILGI)))


class ListeVeOnizlemeTesti(_Temel):
    def test_dort_tur_yedek_tarih_ve_boyutla_listelenir(self):
        kaynak = self.yedekler / ESKI_YEDEK
        for ad in ("heatmap-gocmeden-once-v9-2026-11-01.db", "heatmap-guncelleme-oncesi-v0.10.0.db",
                   "heatmap-geri-yukleme-oncesi-2026-11-16-140500.db",
                   "notlar.txt", "config-20261112-101010.toml", "heatmap-2026-11-13.db.yaziliyor"):
            shutil.copy(kaynak, self.yedekler / ad)
        (self.yedekler / "heatmap-2026-11-14.db").mkdir()   # Klasör yedek değildir

        liste = geri_yukleme.listele(self.yedekler)
        self.assertEqual({y["tur"] for y in liste},
                         {"gunluk", "gocmeden_once", "guncelleme_oncesi", "geri_yukleme_oncesi"})
        self.assertEqual(len(liste), 4)
        self.assertEqual([y["zaman"] for y in liste], sorted((y["zaman"] for y in liste), reverse=True))
        gunluk = next(y for y in liste if y["ad"] == ESKI_YEDEK)
        self.assertEqual(datetime.fromtimestamp(gunluk["zaman"]).date().isoformat(), "2026-11-12")
        self.assertEqual(gunluk["boyut"], kaynak.stat().st_size)
        onceki = next(y for y in liste if y["tur"] == "geri_yukleme_oncesi")
        self.assertEqual(datetime.fromtimestamp(onceki["zaman"]), datetime(2026, 11, 16, 14, 5))

    def test_yedek_klasoru_yoksa_liste_bos(self):
        self.assertEqual(geri_yukleme.listele(self.klasor / "yok"), [])

    def test_onizleme_son_kayit_ve_kaybolacak_gun(self):
        o = geri_yukleme.onizle(self.db, self.yedekler, ESKI_YEDEK, self.depo.gun_baslangici)
        self.assertEqual(o["son_kayit"], an(12) + 600)
        self.assertEqual(o["kaybolacak_gun"], 2)   # 15 ve 17 Kasım
        self.assertNotIn(GIZLI, json.dumps(o))

    def test_onizleme_yedekten_sonra_uzayan_oturumu_da_sayar(self):
        with closing(sqlite3.connect(self.db)) as vt, vt:
            vt.execute("DELETE FROM oturumlar WHERE baslangic > ?", (an(13),))
        o = geri_yukleme.onizle(self.db, self.yedekler, ESKI_YEDEK, self.depo.gun_baslangici)
        self.assertEqual(o["kaybolacak_gun"], 0)
        with closing(sqlite3.connect(self.db)) as vt, vt:
            vt.execute("UPDATE oturumlar SET bitis = bitis + 900 WHERE baslangic = ?", (an(12),))
        o = geri_yukleme.onizle(self.db, self.yedekler, ESKI_YEDEK, self.depo.gun_baslangici)
        self.assertEqual(o["kaybolacak_gun"], 1)

    def test_gun_siniri_ayari_sayima_uygulanir(self):
        self.oturum_ekle(18, saat=2)   # 04:00 sınırıyla 17 Kasım'a yazılır
        o = geri_yukleme.onizle(self.db, self.yedekler, ESKI_YEDEK, datetime(2026, 1, 1, 4).time())
        self.assertEqual(o["kaybolacak_gun"], 2)


class UygulamaTesti(_Temel):
    def test_hazirla_veritabanini_degistirmez(self):
        once = self.db.read_bytes()
        self.hazirla()
        self.assertEqual(self.db.read_bytes(), once)
        self.assertEqual(geri_yukleme.bekleyen(self.db)["ad"], ESKI_YEDEK)
        self.assertEqual(self.guvenlik_yedekleri(), [])   # Güvenlik yedeği uygulanırken alınır

    def test_acilista_uygulanir_ve_once_guvenlik_yedegi_alinir(self):
        self.hazirla()
        self.oturum_ekle(18)   # Onaydan sonra, kapatmadan önce yazılan kayıt da güvenlik yedeğinde olmalı
        sonuc = self.uygula()
        self.assertTrue(sonuc["tamam"])
        self.assertEqual(self.gunler(), [10, 12])
        [guvenlik] = self.guvenlik_yedekleri()
        self.assertEqual(self.gunler(guvenlik), [10, 12, 15, 17, 18])
        self.assertEqual(self.bekleyen_dosyalari(), [])
        self.assertTrue(geri_yukleme.son_sonuc(self.db)["tamam"])
        self.assertIsNone(self.uygula())   # İkinci açılışta bir daha uygulanmaz
        self.assertEqual(Depo(self.db).uygulanan_gocler, [])

    def test_guvenlik_yedegi_otomatik_temizlikte_silinmez_ve_geri_donulur(self):
        self.hazirla()
        self.uygula()
        [guvenlik] = self.guvenlik_yedekleri()
        for gun in range(13, 30):
            gunluk_yedek_al(self.db, self.yedekler, datetime.fromtimestamp(an(gun)).date(), saklanacak=3)
        eskileri_sil(self.yedekler, 1)
        self.assertEqual(len(yedekleri_listele(self.yedekler)), 1)
        self.assertTrue(guvenlik.exists())

        self.hazirla(guvenlik.name)
        self.assertTrue(self.uygula(SABIT_SIMDI + 60)["tamam"])
        self.assertEqual(self.gunler(), [10, 12, 15, 17])

    def test_iptal_edilen_istek_uygulanmaz(self):
        self.hazirla()
        geri_yukleme.iptal(self.db)
        self.assertIsNone(self.uygula())
        self.assertEqual(self.gunler(), [10, 12, 15, 17])

    def test_secilen_yedek_sonradan_silinse_de_uygulanir(self):
        self.hazirla()
        (self.yedekler / ESKI_YEDEK).unlink()   # Günlük temizlik gece silmiş olabilir
        self.assertTrue(self.uygula()["tamam"])
        self.assertEqual(self.gunler(), [10, 12])

    def test_mobil_cekim_isareti_yedegin_son_kaydina_cekilir(self):
        durum = self.klasor / "mobil_senkron.json"
        durum.write_text(json.dumps({"surum": 1, "kullanicilar": {
            "a": {"isaret": an(17), "son_cekim": "x"}, "b": {"isaret": an(11)}, "c": {}}}), encoding="utf-8")
        self.hazirla()
        self.uygula(mobil_durum_dosyasi=durum)
        kayitlar = json.loads(durum.read_text(encoding="utf-8"))["kullanicilar"]
        self.assertEqual(kayitlar["a"], {"isaret": an(12) + 600, "son_cekim": "x"})
        self.assertEqual(kayitlar["b"], {"isaret": an(11)})   # Zaten daha geride
        self.assertEqual(kayitlar["c"], {})


class DenetimTesti(_Temel):
    """Denetimden geçmeyen dosyada hiçbir şey değişmez."""

    def reddedilmeli(self, ad: str, mesaj: str = ""):
        once = self.db.read_bytes()
        with self.assertRaisesRegex(GeriYuklemeHatasi, mesaj):
            self.hazirla(ad)
        with self.assertRaises(GeriYuklemeHatasi):
            geri_yukleme.onizle(self.db, self.yedekler, ad, self.depo.gun_baslangici)
        self.assertEqual(self.db.read_bytes(), once)
        self.assertEqual(self.bekleyen_dosyalari(), [])

    def yedek_uret(self, ad: str, betik: str) -> str:
        shutil.copy(self.yedekler / ESKI_YEDEK, self.yedekler / ad)
        with closing(sqlite3.connect(self.yedekler / ad)) as vt:
            vt.executescript(betik)
        return ad

    def test_veritabani_olmayan_dosya(self):
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(b"bu bir veritabani degil" * 500)
        self.reddedilmeli("heatmap-2026-11-01.db", "bozuk")

    def test_bos_dosya(self):
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(b"")
        self.reddedilmeli("heatmap-2026-11-01.db", "Heatmap yedeği değil")

    def test_butunluk_denetiminden_gecmeyen_dosya(self):
        veri = bytearray((self.yedekler / ESKI_YEDEK).read_bytes())
        sayfa = int.from_bytes(veri[16:18], "big")
        veri[sayfa:sayfa * 3] = b"\xa5" * (sayfa * 2)   # Başlık sayfası sağlam, sonrakiler bozuk
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(veri)
        self.reddedilmeli("heatmap-2026-11-01.db", "bozuk")

    def test_yarim_kopyalanmis_yedek(self):
        veri = (self.yedekler / ESKI_YEDEK).read_bytes()
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(veri[:len(veri) // 2])
        self.reddedilmeli("heatmap-2026-11-01.db", "bozuk")

    def test_daha_yeni_sema_reddedilir(self):
        ad = self.yedek_uret("heatmap-2026-11-01.db", f"PRAGMA user_version = {GUNCEL_SURUM + 1};")
        self.reddedilmeli(ad, "daha yeni")

    def test_baska_bir_sqlite_dosyasi(self):
        with closing(sqlite3.connect(self.yedekler / "heatmap-2026-11-01.db")) as vt, vt:
            vt.execute("CREATE TABLE notlar (metin TEXT)")
        self.reddedilmeli("heatmap-2026-11-01.db", "Heatmap yedeği değil")

    def test_eksik_tablo(self):
        ad = self.yedek_uret("heatmap-2026-11-01.db", "DROP TABLE saglik_gunluk;")
        self.reddedilmeli(ad, "Heatmap yedeği değil")

    def test_eksik_sutun(self):
        ad = self.yedek_uret("heatmap-2026-11-01.db", "ALTER TABLE oturumlar DROP COLUMN proje;")
        self.reddedilmeli(ad, "Heatmap yedeği değil")

    def test_basarisiz_istek_onceki_bekleyeni_bozmaz(self):
        self.hazirla()
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(b"x" * 100)
        with self.assertRaises(GeriYuklemeHatasi):
            self.hazirla("heatmap-2026-11-01.db")
        self.assertEqual(geri_yukleme.bekleyen(self.db)["ad"], ESKI_YEDEK)

    def test_ilk_surum_semasi_goc_adimlariyla_acilir(self):
        eski = self.yedekler / "heatmap-2026-11-01.db"
        with closing(sqlite3.connect(eski)) as vt:
            vt.executescript(ESKI_V1)
        once = eski.read_bytes()
        self.hazirla(eski.name)
        self.assertEqual(eski.read_bytes(), once)   # Yedeğin kendisi değişmez
        self.assertTrue(self.uygula()["tamam"])
        with closing(sqlite3.connect(self.db)) as vt:
            self.assertEqual(surumu_oku(vt), GUNCEL_SURUM)
            self.assertEqual(vt.execute("SELECT uygulama, duzeltme FROM oturumlar").fetchall(),
                             [("Code.exe", "ders")])

    def test_her_sema_surumu_kabul_edilir(self):
        for surum, _aciklama, _tasima in GOCLER:
            with self.subTest(surum=surum):
                yol = self.yedekler / f"heatmap-gocmeden-once-v{surum}-2026-11-01.db"
                with closing(sqlite3.connect(yol)) as vt, vt:
                    for _numara, _a, tasima in GOCLER[:surum]:
                        tasima(vt)
                    vt.execute(f"PRAGMA user_version = {surum}")
                self.assertEqual(geri_yukleme.denetle(yol), surum)
                self.hazirla(yol.name)
                self.assertEqual(geri_yukleme.denetle(self.klasor / BEKLEYEN_DB), GUNCEL_SURUM)


def yarim_kopya(kaynak, hedef):
    """Kopyalama ortasında disk dolmuş gibi: yarım dosya bırakır."""
    kaynak.close()
    Path(hedef).write_bytes(b"yarim")
    raise OSError("disk dolu")


class YaridaKalmaTesti(_Temel):
    """Nerede kesilirse kesilsin eski veri sağlam kalır."""

    def test_hazirlarken_kopyalama_yarida_kalirsa(self):
        once = self.db.read_bytes()
        with mock.patch.object(geri_yukleme, "_kopyala", yarim_kopya), self.assertRaises(GeriYuklemeHatasi):
            self.hazirla()
        self.assertEqual(self.db.read_bytes(), once)
        self.assertEqual(self.bekleyen_dosyalari(), [])

    def test_guvenlik_yedegi_alinamazsa_degisiklik_yok(self):
        self.hazirla()
        with mock.patch.object(geri_yukleme, "_kopyala", yarim_kopya):
            sonuc = self.uygula()
        self.assertFalse(sonuc["tamam"])
        self.assertEqual(self.gunler(), [10, 12, 15, 17])
        self.assertEqual(self.bekleyen_dosyalari(), [])   # Her açılışta yeniden denenmez
        self.assertEqual(list(self.yedekler.glob("*.yaziliyor")), [])

    def test_son_adim_basarisiz_olursa_eski_veri_kalir(self):
        self.hazirla()
        asil = geri_yukleme.os.replace

        def kilitli(kaynak, hedef):
            if Path(hedef) == self.db:
                raise PermissionError("dosya kullanımda")
            asil(kaynak, hedef)

        with mock.patch.object(geri_yukleme.os, "replace", kilitli):
            sonuc = self.uygula()
        self.assertFalse(sonuc["tamam"])
        self.assertIn("kullanılıyor", sonuc["hata"])
        self.assertEqual(self.gunler(), [10, 12, 15, 17])

    def test_program_tam_degistirirken_oldurulurse_sonraki_acilista_tamamlanir(self):
        self.hazirla()
        asil = geri_yukleme.os.replace

        def elektrik_kesildi(kaynak, hedef):
            if Path(hedef) == self.db:
                raise KeyboardInterrupt
            asil(kaynak, hedef)

        with mock.patch.object(geri_yukleme.os, "replace", elektrik_kesildi), self.assertRaises(KeyboardInterrupt):
            self.uygula()
        self.assertEqual(self.gunler(), [10, 12, 15, 17])
        self.assertTrue(self.uygula(SABIT_SIMDI + 60)["tamam"])
        self.assertEqual(self.gunler(), [10, 12])

    def test_baska_program_yaziyorsa_degisiklik_yok(self):
        self.hazirla()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as vt:
            vt.execute("BEGIN EXCLUSIVE")
            asil = sqlite3.connect
            with mock.patch.object(geri_yukleme.sqlite3, "connect",
                                   lambda *a, **k: asil(*a, **{**k, "timeout": 0.1})):
                sonuc = self.uygula()
            vt.execute("ROLLBACK")
        self.assertFalse(sonuc["tamam"])
        self.assertEqual(self.gunler(), [10, 12, 15, 17])

    def test_eski_veritabaninin_yarim_gunlugu_yenisine_uygulanmaz(self):
        # Program işlem ortasında çökmüş gibi: veritabanı + "-journal" dosyası geride kalır.
        kopya = self.klasor / "cokme"
        kopya.mkdir()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as vt:
            vt.execute("PRAGMA cache_size = 1")
            vt.execute("BEGIN")
            vt.executemany("INSERT INTO oturumlar (baslangic, bitis, hukum, baslik) VALUES (?, ?, 'ders', ?)",
                           [(an(20), an(20) + 1, "x" * 1000)] * 500)
            shutil.copy(self.db, kopya / "db")
            shutil.copy(self.klasor / "heatmap.db-journal", kopya / "journal")
            vt.execute("ROLLBACK")
        self.hazirla()
        shutil.copy(kopya / "db", self.db)
        shutil.copy(kopya / "journal", self.klasor / "heatmap.db-journal")

        self.assertTrue(self.uygula()["tamam"])
        self.assertFalse((self.klasor / "heatmap.db-journal").exists())
        self.assertEqual(geri_yukleme.denetle(self.db), GUNCEL_SURUM)
        self.assertEqual(self.gunler(), [10, 12])
        [guvenlik] = self.guvenlik_yedekleri()
        self.assertEqual(self.gunler(guvenlik), [10, 12, 15, 17])   # Yarım işlem geri alınmış


class ApiTesti(_Temel):
    def setUp(self):
        super().setUp()
        ayarlar = {"genel": {"tarama_araligi_sn": 1}, "hedef": {"gunluk_dk": 120}}
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        self.istemci = TestClient(uygulama_olustur(takipci, self.depo, ayarlar, yedek_klasoru=self.yedekler),
                                  base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)

    def geri_yukle(self, govde, basliklar=BASLIK):
        return self.istemci.post("/api/yedek/geri-yukle", json=govde, headers=basliklar)

    def test_liste_onizleme_onay_iptal(self):
        d = self.istemci.get("/api/yedek").json()
        self.assertEqual([y["ad"] for y in d["yedekler"]], [ESKI_YEDEK])
        self.assertIsNone(d["bekleyen"])
        o = self.istemci.get("/api/yedek/onizleme", params={"ad": ESKI_YEDEK})
        self.assertEqual(o.json()["kaybolacak_gun"], 2)
        self.assertIsNone(self.istemci.get("/api/yedek").json()["bekleyen"])   # Bakmak bir şey başlatmaz

        y = self.geri_yukle({"ad": ESKI_YEDEK, "onay": True})
        self.assertEqual(y.status_code, 200)
        self.assertEqual(self.istemci.get("/api/yedek").json()["bekleyen"]["ad"], ESKI_YEDEK)
        self.assertEqual(self.gunler(), [10, 12, 15, 17])
        for yanit in (d, o.json(), y.json(), self.istemci.get("/api/yedek").json()):
            self.assertNotIn(GIZLI, json.dumps(yanit))

        self.assertEqual(self.istemci.delete("/api/yedek/geri-yukle", headers=BASLIK).status_code, 200)
        self.assertIsNone(self.istemci.get("/api/yedek").json()["bekleyen"])

    def test_onaysiz_baslamaz(self):
        for govde in ({"ad": ESKI_YEDEK}, {"ad": ESKI_YEDEK, "onay": False}):
            self.assertEqual(self.geri_yukle(govde).status_code, 400)
        self.assertEqual(self.bekleyen_dosyalari(), [])

    def test_degistiren_uclar_baslik_ister(self):
        self.assertEqual(self.geri_yukle({"ad": ESKI_YEDEK, "onay": True}, {}).status_code, 403)
        self.hazirla()
        self.assertEqual(self.istemci.delete("/api/yedek/geri-yukle").status_code, 403)
        self.assertIsNotNone(geri_yukleme.bekleyen(self.db))

    def test_yol_kacisi_reddedilir(self):
        shutil.copy(self.yedekler / ESKI_YEDEK, self.klasor / "heatmap-2026-11-01.db")   # Klasör dışında
        adlar = [
            "../heatmap-2026-11-01.db", "..\\heatmap-2026-11-01.db", "../heatmap.db", "heatmap.db",
            str(self.klasor / "heatmap-2026-11-01.db"), str(self.yedekler / ESKI_YEDEK),
            f"./{ESKI_YEDEK}", f"{ESKI_YEDEK}\n", f"{ESKI_YEDEK}/..", f"{ESKI_YEDEK}:akis",
            "heatmap-guncelleme-oncesi-v../../../heatmap.db", "heatmap-2026-11-01.db",
        ]
        for ad in adlar:
            with self.subTest(ad=ad):
                with self.assertRaises(YedekBulunamadi):
                    geri_yukleme.yedek_dosyasi(self.yedekler, ad)
                self.assertEqual(self.istemci.get("/api/yedek/onizleme", params={"ad": ad}).status_code, 404)
                self.assertEqual(self.geri_yukle({"ad": ad, "onay": True}).status_code, 404)
        self.assertEqual(self.bekleyen_dosyalari(), [])

    def test_bozuk_yedek_aciklamayla_reddedilir(self):
        (self.yedekler / "heatmap-2026-11-01.db").write_bytes(b"x" * 100)
        yanit = self.geri_yukle({"ad": "heatmap-2026-11-01.db", "onay": True})
        self.assertEqual(yanit.status_code, 422)
        self.assertIn("bozuk", yanit.json()["detail"])

    def test_sonuc_bir_hafta_sonra_gosterilmez(self):
        self.hazirla()
        self.uygula(SABIT_SIMDI - 8 * 86_400)
        self.assertIsNone(self.istemci.get("/api/yedek").json()["sonuc"])
        self.hazirla()
        self.uygula(SABIT_SIMDI)
        self.assertTrue(self.istemci.get("/api/yedek").json()["sonuc"]["tamam"])


class YedekKlasorsuzApiTesti(unittest.TestCase):
    def test_yedek_klasoru_verilmezse_hicbir_sey_yapilmaz(self):
        with tempfile.TemporaryDirectory() as klasor:
            depo = Depo(Path(klasor) / "heatmap.db", saat=sabit_saat())
            takipci = Takipci({"genel": {"tarama_araligi_sn": 1}}, depo, [], KararMotoru(5, 15))
            app = uygulama_olustur(takipci, depo, {"genel": {"tarama_araligi_sn": 1}})
            with TestClient(app, base_url="http://127.0.0.1") as istemci:
                self.assertFalse(istemci.get("/api/yedek").json()["kullanilabilir"])
                self.assertEqual(istemci.get("/api/yedek/onizleme", params={"ad": ESKI_YEDEK}).status_code, 503)
                self.assertEqual(istemci.post("/api/yedek/geri-yukle", json={"ad": ESKI_YEDEK, "onay": True},
                                              headers=BASLIK).status_code, 503)


if __name__ == "__main__":
    unittest.main()
