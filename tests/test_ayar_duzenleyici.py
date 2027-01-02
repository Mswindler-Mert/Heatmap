"""Ayarları arayüzden düzenleme: doğrulama ve yorumları koruyarak dosyaya yazma."""

import tempfile
import tomllib
import unittest
from pathlib import Path

from heatmap.ayar_duzenleyici import (
    ALANLAR, TABLOLAR, AyarDosyasiHatasi, alanlar_ve_degerler, degisenleri_bul, dogrula, dosyaya_yaz,
    editor_ad_degisikligi, editor_kategori_degisikligi, editor_kural_degisikligi, editor_kurallari_getir,
    tablolar_ve_degerler,
)
from heatmap.ayarlar import ORNEK_DOSYA, _toml_oku

KISISEL = """# =====================================================================
#  KİŞİSEL ayar dosyam
# =====================================================================

[hedef]
gunluk_dk = 120   # günlük hedef

[pencere]
ders_surecleri = [
    # Kod
    "Code.exe",                # VS Code
    "idea64.exe",              # IntelliJ IDEA
    "Eski.exe",                # bu çıkarılacak
]
bilinmeyen_hukum = "belirsiz"  # listede olmayanlar
"""


class DogrulamaTesti(unittest.TestCase):
    def test_gecerli_degerler(self):
        temiz, hatalar = dogrula({
            "hedef.gunluk_dk": 90, "pencere.bilinmeyen_hukum": "ders_degil",
            "pencere.ders_surecleri": [" Code.exe ", "", "code.exe", "Yeni.exe"],
            "kart.ust_metin": "  Mert  ", "genel.acilista_arayuzu_ac": False,
        })
        self.assertEqual(hatalar, {})
        self.assertEqual(temiz["pencere.ders_surecleri"], ["Code.exe", "Yeni.exe"])  # boş ve tekrar atıldı
        self.assertEqual(temiz["kart.ust_metin"], "Mert")

    def test_hatali_degerler(self):
        _, hatalar = dogrula({
            "hedef.gunluk_dk": -5, "tolerans.durdurma_sn": "15", "bosta.esik_sn": 12.5,
            "pencere.bilinmeyen_hukum": "ders", "kart.ust_metin": "x" * 30,
            "genel.acilista_arayuzu_ac": 1, "genel.port": 9000, "pencere.ders_surecleri": "Code.exe",
        })
        self.assertEqual(set(hatalar), {
            "hedef.gunluk_dk", "tolerans.durdurma_sn", "bosta.esik_sn", "pencere.bilinmeyen_hukum",
            "kart.ust_metin", "genel.acilista_arayuzu_ac", "genel.port", "pencere.ders_surecleri",
        })
        self.assertIn("değiştirilemez", hatalar["genel.port"])  # port arayüzden değiştirilemez

    def test_butun_alanlar_ornek_dosyada_var_ve_gecerli(self):
        """Her düzenlenebilir alan örnek ayar dosyasında bulunmalı ve oradaki değer geçerli olmalı."""
        ornek = _toml_oku(ORNEK_DOSYA)
        for alan in ALANLAR:
            bolum, ad = alan["anahtar"].split(".")
            with self.subTest(alan=alan["anahtar"]):
                self.assertIn(ad, ornek[bolum])
                _, hatalar = dogrula({alan["anahtar"]: ornek[bolum][ad]})
                self.assertEqual(hatalar, {})

    def test_arayuz_icin_gruplar(self):
        gruplar = alanlar_ve_degerler(_toml_oku(ORNEK_DOSYA))
        self.assertEqual(
            [(g["sekme"], g["ad"]) for g in gruplar][:4],
            [("genel", "Açılış ve yedek"), ("hedefler", "Günlük hedef"), ("hedefler", "Zincir"), ("hedefler", "Hatırlatmalar")],
        )
        # Hiçbir alan sekmesiz kalmasın: arayüzde görünmeyen ayar olmaz
        self.assertEqual(sorted(a["anahtar"] for g in gruplar for a in g["alanlar"]), sorted(a["anahtar"] for a in ALANLAR))
        hedef = gruplar[1]["alanlar"][0]
        self.assertEqual((hedef["anahtar"], hedef["deger"]), ("hedef.gunluk_dk", 120))

    def test_yalnizca_degisenler(self):
        ayarlar = {"hedef": {"gunluk_dk": 120}, "kart": {"ust_metin": "Heatmap"}}
        self.assertEqual(degisenleri_bul(ayarlar, {"hedef.gunluk_dk": 120, "kart.ust_metin": "Mert"}),
                         {"kart.ust_metin": "Mert"})

    def test_tablolar_ornek_dosyadan_yuklenir_ve_dogrulanir(self):
        ornek = _toml_oku(ORNEK_DOSYA)
        tablolar = tablolar_ve_degerler(ornek, ornek)
        self.assertEqual([t["anahtar"] for t in tablolar], [t["anahtar"] for t in TABLOLAR])
        temiz, hatalar = dogrula({
            "adlar": {**ornek["adlar"], "Yeni.exe": "Yeni Uygulama"},
            "siteler": {**ornek["siteler"], "GitLab": ["GitLab", "gitlab.com"]},
            "kategoriler": {**ornek["kategoriler"], "Tasarım": ["Figma"]},
        }, ornek=ornek)
        self.assertEqual(hatalar, {})
        self.assertEqual(temiz["adlar"]["Yeni.exe"], "Yeni Uygulama")

    def test_tablolar_varsayilan_silme_ve_gecersiz_giris_reddedilir(self):
        ornek = _toml_oku(ORNEK_DOSYA)
        eksik_adlar = {k: v for k, v in ornek["adlar"].items() if k != "Code.exe"}
        _, hatalar = dogrula({
            "adlar": eksik_adlar,
            "siteler": {**ornek["siteler"], "BosSite": []},
            "kategoriler": {**ornek["kategoriler"], "Kod": ["VS Code"], "kod": ["Diğer"]},
        }, ornek=ornek)
        self.assertIn("silinemez", hatalar["adlar"])
        self.assertIn("en az bir", hatalar["siteler"])
        self.assertIn("birden fazla", hatalar["kategoriler"])


class DosyayaYazmaTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.klasor = Path(gecici.name)
        self.dosya = self.klasor / "config.toml"
        self.dosya.write_text(KISISEL, encoding="utf-8")
        self.yedek = self.klasor / "yedek"

    def oku(self) -> str:
        return self.dosya.read_text(encoding="utf-8")

    def test_yorumlar_korunur_liste_fark_ile_guncellenir(self):
        dosyaya_yaz(self.dosya, {"hedef.gunluk_dk": 90,
                                 "pencere.ders_surecleri": ["Code.exe", "idea64.exe", "Yeni.exe"]}, self.yedek)
        metin = self.oku()
        self.assertIn("gunluk_dk = 90   # günlük hedef", metin)       # satır sonu yorumu kaldı
        self.assertIn('"Code.exe",                # VS Code', metin)   # liste öğesi yorumu kaldı
        self.assertIn("# Kod", metin)
        self.assertIn("KİŞİSEL ayar dosyam", metin)                   # baş yorum kaldı
        self.assertNotIn("Eski.exe", metin)
        self.assertNotIn("bu çıkarılacak", metin)                      # silinen öğenin yorumu da gitti
        self.assertIn('"Yeni.exe"', metin)
        veri = tomllib.loads(metin)
        self.assertEqual(veri["pencere"]["ders_surecleri"], ["Code.exe", "idea64.exe", "Yeni.exe"])
        self.assertEqual(veri["pencere"]["bilinmeyen_hukum"], "belirsiz")  # dokunulmayan kaldı

    def test_dosyada_olmayan_bolum_ve_ayar_eklenir(self):
        dosyaya_yaz(self.dosya, {"kart.ust_metin": "Mert", "baslik.ders_alanlari": ["a.com", "b.com", "c.com",
                                                                                     "d.com"]})
        veri = tomllib.loads(self.oku())
        self.assertEqual(veri["kart"]["ust_metin"], "Mert")
        self.assertEqual(veri["baslik"]["ders_alanlari"], ["a.com", "b.com", "c.com", "d.com"])
        self.assertEqual(veri["hedef"]["gunluk_dk"], 120)

    def test_onceki_dosya_yedeklenir(self):
        dosyaya_yaz(self.dosya, {"hedef.gunluk_dk": 60}, self.yedek)
        yedekler = list(self.yedek.glob("config-*.toml"))
        self.assertEqual(len(yedekler), 1)
        self.assertIn("gunluk_dk = 120", yedekler[0].read_text(encoding="utf-8"))

    def test_bozuk_dosyaya_yazilmaz(self):
        bozuk = '[hedef]\ngunluk_dk = "120\n'
        self.dosya.write_text(bozuk, encoding="utf-8")
        with self.assertRaises(AyarDosyasiHatasi):
            dosyaya_yaz(self.dosya, {"hedef.gunluk_dk": 60}, self.yedek)
        self.assertEqual(self.oku(), bozuk)
        self.assertFalse(self.yedek.exists())
        self.assertFalse(list(self.klasor.glob("*.yaziliyor")))

    def test_tablolar_diger_ayarlari_ve_yorumlari_bozmadan_yazilir(self):
        kisisel = KISISEL + '\n[adlar]\n"Code.exe" = "VS Code"   # benim editor\n"Silinecek.exe" = "Sil"\n'
        self.dosya.write_text(kisisel, encoding="utf-8")
        ornek = _toml_oku(ORNEK_DOSYA)
        yeni_adlar = {**ornek["adlar"], "Code.exe": "VS Code", "Yeni.exe": "Yeni Uygulama"}
        dosyaya_yaz(self.dosya, {"adlar": yeni_adlar, "siteler": {**ornek["siteler"], "GitLab": ["GitLab", "gitlab.com"]}},
                    self.yedek, ornek=ornek)
        metin = self.oku()
        self.assertIn("gunluk_dk = 120   # günlük hedef", metin)
        self.assertIn('"Code.exe" = "VS Code"   # benim editor', metin)
        self.assertNotIn("Silinecek.exe", metin)
        # Örnek dosyadaki değişmeyen diğer adlar gereksiz yere kopyalanmadı
        self.assertNotIn("FoxitPDFReader.exe", metin)
        veri = tomllib.loads(metin)
        self.assertEqual(veri["adlar"]["Yeni.exe"], "Yeni Uygulama")
        self.assertEqual(veri["siteler"]["GitLab"], ["GitLab", "gitlab.com"])

    def test_proje_kurallari_tablosu_yazilir_ve_silinir(self):
        ornek = _toml_oku(ORNEK_DOSYA)
        dosyaya_yaz(
            self.dosya,
            {"proje_kurallari": {"Veri Yapıları": ["veri yapıları", "CS201"], "Bitirme": ["tez"]}},
            self.yedek,
            ornek=ornek,
        )
        metin = self.oku()
        self.assertIn("gunluk_dk = 120   # günlük hedef", metin)
        veri = tomllib.loads(metin)
        self.assertEqual(veri["proje_kurallari"]["Veri Yapıları"], ["veri yapıları", "CS201"])
        self.assertEqual(veri["proje_kurallari"]["Bitirme"], ["tez"])

        # Kural silindiğinde diğer kurallar ve ayarlar bozulmaz
        dosyaya_yaz(self.dosya, {"proje_kurallari": {"Bitirme": ["tez", "bitirme"]}}, self.yedek, ornek=ornek)
        veri2 = tomllib.loads(self.oku())
        self.assertEqual(veri2["proje_kurallari"], {"Bitirme": ["tez", "bitirme"]})


class GorselEditorYardimciTesti(unittest.TestCase):
    """Görsel Kural & Kategori Editörü yardımcıları: doğrulama, boş girdi koruması, yorum koruma ve yedekleme."""

    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.klasor = Path(gecici.name)
        self.dosya = self.klasor / "config.toml"
        self.yedek = self.klasor / "yedek"
        self.dosya.write_text(KISISEL, encoding="utf-8")
        self.ornek = _toml_oku(ORNEK_DOSYA)

    def test_editor_ad_bos_anahtar_deger_ve_buyuk_kucuk_harf_guncelleme(self):
        temiz, hata = editor_ad_degisikligi(self.ornek, "   ", "Gorunen")
        self.assertIsNone(temiz)
        self.assertIn("boş", hata.lower())

        temiz2, hata2 = editor_ad_degisikligi(self.ornek, "Cursor.exe", "   ")
        self.assertIsNone(temiz2)
        self.assertIn("boş", hata2.lower())

        # Mevcut anahtar büyük/küçük harf duyarsız olarak güncellenir (ikinci satır açmaz)
        temiz3, hata3 = editor_ad_degisikligi(self.ornek, "code.exe", "Visual Studio Code")
        self.assertIsNone(hata3)
        self.assertEqual(temiz3["adlar"]["Code.exe"], "Visual Studio Code")
        self.assertNotIn("code.exe", temiz3["adlar"])

    def test_editor_kategori_ekle_cikar_ve_varsayilan_koruma(self):
        # Boş girişler ve geçersiz işlem reddedilir
        self.assertIsNotNone(editor_kategori_degisikligi(self.ornek, "", "Cursor", "ekle", self.ornek)[1])
        self.assertIsNotNone(editor_kategori_degisikligi(self.ornek, "Kod", "   ", "ekle", self.ornek)[1])
        self.assertIsNotNone(editor_kategori_degisikligi(self.ornek, "Kod", "Cursor", "sil", self.ornek)[1])

        # Olmayan kategori veya öğe çıkarma reddedilir
        self.assertIsNotNone(editor_kategori_degisikligi(self.ornek, "OlmayanKat", "X", "cikar", self.ornek)[1])
        self.assertIsNotNone(editor_kategori_degisikligi(self.ornek, "Kod", "OlmayanUyg", "cikar", self.ornek)[1])

        # Yeni özel kategori ekle, sonra son öğesini çıkarınca kategori temizce silinir
        temiz_ekle, hata_ekle = editor_kategori_degisikligi(self.ornek, "Tasarım", "Figma", "ekle", self.ornek)
        self.assertIsNone(hata_ekle)
        self.assertEqual(temiz_ekle["kategoriler"]["Tasarım"], ["Figma"])

        ayar_guncel = {**self.ornek, "kategoriler": temiz_ekle["kategoriler"]}
        temiz_cikar, hata_cikar = editor_kategori_degisikligi(ayar_guncel, "Tasarım", "Figma", "cikar", self.ornek)
        self.assertIsNone(hata_cikar)
        self.assertNotIn("Tasarım", temiz_cikar["kategoriler"])

        # Varsayılan kategoride tek öğe kalmışsa çıkarılamaz
        tek_ogeli = {**self.ornek, "kategoriler": {**self.ornek["kategoriler"], "İletişim": ["Teams"]}}
        temiz_red, hata_red = editor_kategori_degisikligi(tek_ogeli, "İletişim", "Teams", "cikar", self.ornek)
        self.assertIsNone(temiz_red)
        self.assertIn("en az bir", hata_red.lower())

    def test_editor_kural_gecersiz_liste_bos_deger_ve_yorum_yedek_koruma(self):
        self.assertIsNotNone(editor_kural_degisikligi(self.ornek, "gecersiz_liste", "x", "ekle")[1])
        self.assertIsNotNone(editor_kural_degisikligi(self.ornek, "ders_surecleri", "   ", "ekle")[1])
        self.assertIsNotNone(editor_kural_degisikligi(self.ornek, "ders_surecleri", "Olmayan.exe", "sil")[1])

        temiz, hata = editor_kural_degisikligi(self.ornek, "ders_surecleri", "Cursor.exe", "ekle")
        self.assertIsNone(hata)
        dosyaya_yaz(self.dosya, temiz, self.yedek, ornek=self.ornek)

        metin = self.dosya.read_text(encoding="utf-8")
        self.assertIn("#  KİŞİSEL ayar dosyam", metin)
        self.assertIn('"Code.exe",                # VS Code', metin)
        self.assertIn('"Cursor.exe"', metin)
        self.assertEqual(len(list(self.yedek.glob("config-*.toml"))), 1)

        ozet = editor_kurallari_getir(self.ornek)
        self.assertIn("ders_surecleri", ozet["kurallar"])
        self.assertIn("adlar", ozet)
        self.assertIn("kategoriler", ozet)


if __name__ == "__main__":
    unittest.main()
