"""Şema sürümleme testleri: her eski hâlden güncel şemaya veri kaybetmeden geçiş."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from heatmap.depo import Depo
from heatmap.sema import GOCLER, GUNCEL_SURUM, SemaHatasi, eski_surumu_tani, semayi_guncelle, surumu_oku

# İlk "Ders Takip" sürümünün (v1) oluşturduğu şema: alan_adi yok, sağlık tablosu yok, user_version 0
ESKI_V1 = """
CREATE TABLE oturumlar (
    id INTEGER PRIMARY KEY AUTOINCREMENT, baslangic REAL NOT NULL, bitis REAL NOT NULL,
    hukum TEXT NOT NULL, duzeltme TEXT, kaynak TEXT, aciklama TEXT, uygulama TEXT, baslik TEXT);
CREATE INDEX oturumlar_baslangic ON oturumlar (baslangic);
CREATE TABLE ogrenilen_kurallar (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tur TEXT NOT NULL, desen TEXT NOT NULL,
    hukum TEXT NOT NULL, olusturma REAL NOT NULL, UNIQUE (tur, desen));
INSERT INTO oturumlar (baslangic, bitis, hukum, duzeltme, kaynak, uygulama, baslik)
    VALUES (100, 700, 'belirsiz', 'ders', 'pencere', 'Code.exe', 'main.py');
INSERT INTO ogrenilen_kurallar (tur, desen, hukum, olusturma) VALUES ('surec', 'Code.exe', 'ders', 1);
"""
# v2: alan_adi sütunu sonradan ALTER ile eklenmiş hâl
ESKI_V2 = ESKI_V1 + "ALTER TABLE oturumlar ADD COLUMN alan_adi TEXT;"
# v3: sağlık tablosu da var, ama sürüm numarası hâlâ 0 (sürümleme öncesi son hâl)
ESKI_V3 = ESKI_V2 + """
CREATE TABLE saglik_gunluk (tarih TEXT PRIMARY KEY, adim INTEGER, egzersiz_dk INTEGER,
    uyku_dk INTEGER, kaynak TEXT NOT NULL, guncelleme REAL NOT NULL);
INSERT INTO saglik_gunluk VALUES ('2026-11-20', 8000, NULL, NULL, 'elle', 1);
"""


class SemaTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.klasor = Path(gecici.name)
        self.db = self.klasor / "heatmap.db"
        self.yedekler = self.klasor / "yedek"

    def eski_olustur(self, betik: str) -> None:
        vt = sqlite3.connect(self.db)
        vt.executescript(betik)
        vt.close()

    def vt(self):
        """Kullanım: with self.vt() as vt: ...  (blok bitince bağlantı kapanır; Windows açık
        dosyayı silmeye izin vermediği için bu önemli)"""
        return closing(sqlite3.connect(self.db))

    def guncel_mi(self) -> None:
        with self.vt() as vt:
            self.assertEqual(surumu_oku(vt), GUNCEL_SURUM)
            oturum_sutunlari = {s[1] for s in vt.execute("PRAGMA table_info(oturumlar)")}
            self.assertTrue({"alan_adi", "proje"} <= oturum_sutunlari)
            proje_sutunlari = {s[1] for s in vt.execute("PRAGMA table_info(proje_etiketleri)")}
            self.assertTrue({"ad", "olusturma", "haftalik_hedef_dk", "teslim_tarihi"} <= proje_sutunlari)
            tablolar = {s[0] for s in vt.execute("SELECT name FROM sqlite_master")}
        self.assertTrue({"oturumlar", "ogrenilen_kurallar", "saglik_gunluk",
                         "zincir_halkalari", "proje_etiketleri",
                         "oturumlar_bitis", "odak_oturumlari", "odak_molalari"} <= tablolar)

    def test_yeni_dosya(self):
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), [n for n, _, _ in GOCLER])
        self.guncel_mi()
        self.assertFalse(self.yedekler.exists())  # Boş dosya için yedek gereksiz

    def test_ikinci_acilista_tasima_yok(self):
        semayi_guncelle(self.db)
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), [])
        self.assertFalse(self.yedekler.exists())

    def test_her_eski_halden_gecis_veri_kaybetmeden(self):
        for betik, beklenen_ilk in ((ESKI_V1, 2), (ESKI_V2, 3), (ESKI_V3, 4)):
            with self.subTest(baslangic=beklenen_ilk - 1):
                self.db.unlink(missing_ok=True)
                self.eski_olustur(betik)
                with self.vt() as vt:
                    self.assertEqual(eski_surumu_tani(vt), beklenen_ilk - 1)
                uygulanan = semayi_guncelle(self.db, self.yedekler)
                self.assertEqual(uygulanan, list(range(beklenen_ilk, GUNCEL_SURUM + 1)))
                self.guncel_mi()
                depo = Depo(self.db)
                oturum = depo.oturum_getir(1)
                self.assertEqual((oturum["uygulama"], oturum["duzeltme"], oturum["alan_adi"]),
                                 ("Code.exe", "ders", None))
                self.assertEqual(depo.ogrenilen_kurallar()[0]["desen"], "Code.exe")

    def test_veri_varsa_tasimadan_once_yedek_alinir(self):
        self.eski_olustur(ESKI_V1)
        semayi_guncelle(self.db, self.yedekler)
        yedekler = list(self.yedekler.glob("heatmap-gocmeden-once-v1-*.db"))
        self.assertEqual(len(yedekler), 1)
        vt = sqlite3.connect(yedekler[0])
        try:  # Yedek, taşıma ÖNCESİ hâli içerir
            self.assertNotIn("alan_adi", {s[1] for s in vt.execute("PRAGMA table_info(oturumlar)")})
            self.assertEqual(vt.execute("SELECT COUNT(*) FROM oturumlar").fetchone()[0], 1)
        finally:
            vt.close()

    def test_hatali_tasima_geri_alinir(self):
        semayi_guncelle(self.db)

        def bozuk(vt):
            vt.execute("CREATE TABLE yari_kalan (x)")
            raise RuntimeError("taşıma yarıda kaldı")

        with self.assertRaises(RuntimeError):
            semayi_guncelle(self.db, gocler=GOCLER + [(GUNCEL_SURUM + 1, "bozuk", bozuk)])
        with self.vt() as vt:
            self.assertEqual(surumu_oku(vt), GUNCEL_SURUM)  # Sürüm yükselmedi
            tablolar = {s[0] for s in vt.execute("SELECT name FROM sqlite_master")}
        self.assertNotIn("yari_kalan", tablolar)

    def test_daha_yeni_surumlu_dosya_bozulmaz(self):
        semayi_guncelle(self.db)
        vt = sqlite3.connect(self.db)
        vt.execute(f"PRAGMA user_version = {GUNCEL_SURUM + 5}")
        vt.close()
        with self.assertRaises(SemaHatasi):
            semayi_guncelle(self.db)

    def test_numaralar_sirali_ve_benzersiz(self):
        numaralar = [n for n, _, _ in GOCLER]
        self.assertEqual(numaralar, list(range(1, len(GOCLER) + 1)))

    def test_v6_dan_v7_ye_gecis_mevcut_etiketleri_korur(self):
        semayi_guncelle(self.db, gocler=GOCLER[:6])
        with self.vt() as vt:
            vt.execute("INSERT INTO proje_etiketleri (ad, olusturma) VALUES ('Algoritmalar', 100.0)")
            vt.commit()
        uygulanan = semayi_guncelle(self.db, self.yedekler)
        self.assertEqual(uygulanan, list(range(7, GUNCEL_SURUM + 1)))   # 7 ve sonrakiler
        self.guncel_mi()
        depo = Depo(self.db)
        detaylar = depo.proje_etiket_detaylari()
        self.assertEqual(len(detaylar), 1)
        self.assertEqual(detaylar[0]["ad"], "Algoritmalar")
        self.assertIsNone(detaylar[0]["haftalik_hedef_dk"])
        self.assertIsNone(detaylar[0]["teslim_tarihi"])

    def test_v7_den_v8_e_gecis_ve_eski_mazeret_tablosu_uyumlulugu(self):
        # 1) v7'den güncel sürüme geçiş hatasız tamamlanır ve kullanılmayan mazeret_gunleri tablosunu açmaz.
        semayi_guncelle(self.db, gocler=GOCLER[:7])
        uygulanan = semayi_guncelle(self.db, self.yedekler)
        self.assertEqual(uygulanan, list(range(8, GUNCEL_SURUM + 1)))
        self.guncel_mi()
        with self.vt() as vt:
            tablolar = {s[0] for s in vt.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("mazeret_gunleri", tablolar)

        # 2) Daha önce v8'de mazeret_gunleri tablosu ve kullanıcı verisi oluşmuş yerel DB hatasız açılır,
        # hiçbir mevcut veri silinmez.
        with self.vt() as vt:
            vt.execute(
                "INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, uygulama, baslik)"
                " VALUES (1000, 4600, 'ders', 'pencere', 'Code.exe', 'test.py')"
            )
            vt.execute("""
                CREATE TABLE mazeret_gunleri (
                    tarih TEXT PRIMARY KEY, tur TEXT NOT NULL,
                    not_metni TEXT NOT NULL DEFAULT '', olusturma_ts REAL NOT NULL
                )""")
            vt.execute(
                "INSERT INTO mazeret_gunleri VALUES ('2026-11-15', 'hasta', 'Grip', 1000.0)"
            )
            vt.commit()

        depo = Depo(self.db)
        self.assertEqual(depo.oturum_getir(1)["uygulama"], "Code.exe")
        with self.vt() as vt:
            self.assertEqual(surumu_oku(vt), GUNCEL_SURUM)
            self.assertEqual(vt.execute("SELECT COUNT(*) FROM mazeret_gunleri").fetchone()[0], 1)

    def test_v9_dan_v10_a_gecis_veriyi_korur_ve_tekrar_calismaz(self):
        semayi_guncelle(self.db, gocler=GOCLER[:9])
        with self.vt() as vt:
            vt.execute("INSERT INTO oturumlar (baslangic, bitis, hukum, kaynak, uygulama, dis_kimlik)"
                       " VALUES (1000, 4600, 'ders', 'tablet', 'com.notes', 'k1')")
            vt.commit()
            once = vt.execute("SELECT * FROM oturumlar").fetchall()
            sutunlar = vt.execute("PRAGMA table_info(oturumlar)").fetchall()
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), [10])
        self.assertEqual(len(list(self.yedekler.glob("heatmap-gocmeden-once-v9-*.db"))), 1)
        self.assertEqual(semayi_guncelle(self.db, self.yedekler), [])
        with self.vt() as vt:   # oturumlar tablosuna satır/sütun eklenmez
            self.assertEqual(vt.execute("SELECT * FROM oturumlar").fetchall(), once)
            self.assertEqual(vt.execute("PRAGMA table_info(oturumlar)").fetchall(), sutunlar)
            GOCLER[9][2](vt)    # Taşıma işlevi ikinci kez çalışsa da hata vermez (idempotent)
        self.guncel_mi()

    def test_ayni_anda_tek_acik_odak_oturumu(self):
        depo = Depo(self.db)
        ilk = depo.odak_oturumu_baslat(1000, "acik")
        with self.assertRaises(sqlite3.IntegrityError):
            depo.odak_oturumu_baslat(2000, "hedefli", 3600)
        self.assertFalse(depo.odak_oturumu_sil(ilk))   # Süren oturum silinemez
        depo.odak_mola_ekle(ilk, 1500, None, "kullanici")
        with self.assertRaises(sqlite3.IntegrityError):
            depo.odak_mola_ekle(ilk, 1600, None, "ritim")
        depo.odak_oturumu_bitir(ilk, 3000, "kullanici")
        self.assertEqual(depo.odak_molalari(ilk)[0]["bitis"], 3000)
        ikinci = depo.odak_oturumu_baslat(4000, "hedefli", 3600)
        self.assertEqual(depo.acik_odak_oturumu()["id"], ikinci)
        self.assertEqual([o["id"] for o in depo.odak_oturumlari(0, 9999)], [ilk])
        self.assertTrue(depo.odak_oturumu_sil(ilk))
        self.assertEqual(depo.odak_molalari(ilk), [])


class SupabaseSemaGizlilikTesti(unittest.TestCase):
    """supabase/schema.sql statik gizlilik kuralları (yorum satırları hariç)."""

    def _kod_oku(self) -> str:
        yol = Path(__file__).resolve().parent.parent / "supabase" / "schema.sql"
        metin = yol.read_text(encoding="utf-8")
        return "\n".join(satir.split("--", 1)[0] for satir in metin.splitlines())

    def _politika(self, kod: str, ad: str) -> str:
        baslangic = f"CREATE POLICY {ad}"
        self.assertIn(baslangic, kod)
        return kod.split(baslangic, 1)[1].split(";", 1)[0]

    def test_daily_summaries_okuma_admin_icermez(self):
        kod = self._kod_oku()
        self.assertIn("DROP POLICY IF EXISTS daily_summaries_okuma ON public.daily_summaries;", kod)
        politika = self._politika(kod, "daily_summaries_okuma")
        self.assertNotIn("admin_mi", politika)
        self.assertNotIn("ortak_yaris", politika)
        self.assertIn("user_id = auth.uid()", politika)
        self.assertIn("public.arkadas_mi(user_id)", politika)

    def test_profiles_okuma_ortak_yaris_icermez_ve_rpc_sinirli(self):
        kod = self._kod_oku()
        self.assertIn("DROP POLICY IF EXISTS profiles_okuma ON public.profiles;", kod)
        politika = self._politika(kod, "profiles_okuma")
        self.assertNotIn("ortak_yaris_var_mi", politika)
        self.assertNotIn("arkadas_baglantisi_var_mi", politika)
        # Kullanılmayan fonksiyon, politika yeniden oluşturulduktan SONRA silinir
        # (eski kurulumda politika ona bağlı olduğu için önce silinirse hata verir)
        politika_yeri = kod.index("CREATE POLICY profiles_okuma")
        silme_yeri = kod.index("DROP FUNCTION IF EXISTS public.ortak_yaris_var_mi(uuid);")
        self.assertLess(politika_yeri, silme_yeri)
        # Admin yalnızca geri bildirim gönderenlerin profilini görür
        self.assertIn("public.admin_mi()", politika)
        self.assertIn("FROM public.feedback_items f", politika)
        self.assertIn("f.user_id = profiles.id", politika)
        # Yarış adları RPC'si yalnızca kimlik + ad alanlarını döndürür
        rpc = kod.split("FUNCTION public.yaris_katilimci_adlari(yaris_idler uuid[])", 1)[1].split("$$;", 1)[0]
        self.assertIn("RETURNS TABLE (competition_id uuid, user_id uuid, username text, display_name text)", rpc)
        for gizli_alan in ("current_activity", "last_seen_at", "friend_code"):
            self.assertNotIn(gizli_alan, rpc)

    def test_cihaz_oturumlari_yalnizca_sahibine_acik(self):
        # Heatmap Mobil: tablet/telefon oturumlarını admin, arkadaş ya da yarış rakibi OKUYAMAZ.
        kod = self._kod_oku()
        for ad in ("okuma", "ekleme", "guncelleme", "silme"):
            self.assertIn(f"DROP POLICY IF EXISTS cihaz_oturumlari_{ad} ON public.cihaz_oturumlari;", kod)
            politika = self._politika(kod, f"cihaz_oturumlari_{ad}")
            self.assertIn("user_id = auth.uid()", politika)
            for yasak in ("admin_mi", "arkadas_mi", "yaris_", " OR "):
                self.assertNotIn(yasak, politika, f"cihaz_oturumlari_{ad}")
        self.assertIn("ALTER TABLE public.cihaz_oturumlari ENABLE ROW LEVEL SECURITY;", kod)
        self.assertIn("REVOKE ALL ON TABLE public.cihaz_oturumlari FROM anon;", kod)
        # Tekrar çalıştırılabilir: tablo IF NOT EXISTS, tetikleyici önce DROP
        self.assertIn("CREATE TABLE IF NOT EXISTS public.cihaz_oturumlari", kod)
        self.assertIn("DROP TRIGGER IF EXISTS trg_cihaz_oturumlari_updated_at ON public.cihaz_oturumlari;", kod)
        # YouTube sunucuda da reddedilir; tabloda başlık/URL/içerik sütunu yoktur
        tablo = kod.split("CREATE TABLE IF NOT EXISTS public.cihaz_oturumlari", 1)[1].split(");", 1)[0]
        self.assertIn("youtube", tablo)
        for gizli in ("baslik", "title", "url", "icerik"):
            self.assertNotIn(gizli, tablo.lower())

    def test_profil_tetikleyicisi_epostadan_kullanici_adi_uretmez(self):
        kod = self._kod_oku()
        tetik = kod.split("FUNCTION public.yeni_kullanici_profili_olustur()", 1)[1].split("$$;", 1)[0]
        self.assertNotIn("split_part", tetik)
        self.assertNotIn("NEW.email", tetik)
        self.assertIn("'kullanici_'", tetik)


if __name__ == "__main__":
    unittest.main()
