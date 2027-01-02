"""Web API testleri: FastAPI'nin test istemcisiyle gerçek istekler.

Sunucu başlatılmaz; istekler doğrudan uygulamaya gider. Geçici bir veritabanı kullanılır.
Gerekli paket: httpx (requirements-dev.txt).

NOT: /api/otomatik-baslatma POST burada BİLEREK test edilmez; gerçek kayıt defterini
değiştirirdi. O modülün kendi testleri (test_otomatik_baslatma.py) geçici bir anahtar kullanır.
"""

import io
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from heatmap.bulut import BulutIstemci
from heatmap.dedektorler.baslik import BaslikDedektoru
from heatmap.dedektorler.bosta import BostaDedektoru
from heatmap.dedektorler.kamera import KameraDedektoru
from heatmap.dedektorler.pencere import PencereDedektoru
from heatmap.dedektorler.tarayici import TarayiciDedektoru
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru
from heatmap.takipci import Takipci
from heatmap.web.api import uygulama_olustur
from tests.test_bulut import KULLANICI_UUID, ORNEK_ANON, ORNEK_URL, _SahteSupabase
from tests.yardimci import sabit_saat

AYARLAR = {
    "genel": {"tarama_araligi_sn": 1},
    "hedef": {"gunluk_dk": 120},
    "adlar": {"Code.exe": "VS Code"},
    "siteler": {"YouTube": ["YouTube", "youtube.com"]},
}
BASLIK = {"X-Heatmap": "1"}   # Veri değiştiren isteklerde zorunlu başlık
GIZLI = "COKGIZLIBASLIK"


class ApiTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.depo = Depo(os.path.join(self.klasor.name, "api.db"), saat=sabit_saat())
        self.tarayici = TarayiciDedektoru()
        takipci = Takipci(AYARLAR, self.depo, [], KararMotoru(5, 15))
        app = uygulama_olustur(takipci, self.depo, AYARLAR, self.tarayici)
        # base_url önemli: sunucu yalnızca 127.0.0.1 / localhost adını kabul eder.
        self.istemci = TestClient(app, base_url="http://127.0.0.1")
        self.bugun = self.depo.bugun()   # Sabit saatten: gerçek saate bağlı değil

    def tearDown(self):
        self.istemci.close()
        self.klasor.cleanup()

    def oturum_ekle(self, uygulama, kaynak, baslik, dakika, alan_adi=""):
        # Oturumlar gerçek takipçideki gibi ARKA ARKAYA dizilir (01:00'den başlayarak); üst üste
        # binselerdi çakışan dakikalar bir kez sayılırdı (depo.ders_parcalari).
        bas = getattr(self, "_sonraki_bas", None) or self.depo.gun_araligi(self.bugun)[0] + 3600
        oid = self.depo.oturum_baslat(Durum("ders", uygulama, kaynak, "", uygulama, baslik, alan_adi), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + dakika * 60)
        self._sonraki_bas = bas + dakika * 60
        return oid

    # --- Güvenlik ---------------------------------------------------------
    def test_basliksiz_degistiren_istek_reddedilir(self):
        self.assertEqual(self.istemci.post("/api/duraklat", json={"duraklat": True}).status_code, 403)
        self.assertEqual(self.istemci.post("/api/duraklat", json={"duraklat": True}, headers=BASLIK).status_code, 200)
        self.assertEqual(self.istemci.delete("/api/kurallar/1").status_code, 403)

    def test_surum(self):
        from heatmap import __version__
        self.assertEqual(self.istemci.get("/api/surum").json(), {"surum": __version__})
        changelog = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## {__version__}", changelog, "CHANGELOG.md'de bu sürümün başlığı yok")

    def test_ayar_uyarilari(self):
        self.assertEqual(self.istemci.get("/api/ayar-uyarilari").json(), [])
        depo = Depo(os.path.join(self.klasor.name, "u.db"))
        ayar = {**AYARLAR, "_uyarilar": ["'genel.port' sayı olmalı"]}
        istemci = TestClient(uygulama_olustur(Takipci(ayar, depo, [], KararMotoru(5, 15)), depo, ayar),
                             base_url="http://127.0.0.1")
        self.assertEqual(istemci.get("/api/ayar-uyarilari").json(), ["'genel.port' sayı olmalı"])
        istemci.close()

    def test_arayuz_dosyalari_her_acilista_tazelenir(self):
        # Yoksa güncellemeden sonra tarayıcı eski uygulama.js'i yeni sayfayla karıştırıyor
        for adres in ("/", "/static/uygulama.js", "/static/sehir.css"):
            self.assertEqual(self.istemci.get(adres).headers.get("cache-control"), "no-cache", adres)

    def test_okuma_istekleri_baslik_istemez(self):
        self.assertEqual(self.istemci.get("/api/durum").status_code, 200)

    def test_yabanci_host_reddedilir(self):
        # DNS rebinding gibi saldırılara karşı: Host başlığı 127.0.0.1/localhost olmalı
        self.assertEqual(self.istemci.get("/api/durum", headers={"Host": "kotu.example"}).status_code, 400)

    def test_paketli_surumde_docs_ve_openapi_kapali(self):
        # Geliştirme modunda (paketli=False) dokümantasyon uçları açık kalır.
        self.assertEqual(self.istemci.get("/api/docs").status_code, 200)
        self.assertEqual(self.istemci.get("/api/openapi.json").status_code, 200)
        # Paketli (.exe) sürümde dış CDN betiği yükleyen dokümantasyon uçları kapalıdır.
        takipci = Takipci(AYARLAR, self.depo, [], KararMotoru(5, 15))
        paketli_app = uygulama_olustur(takipci, self.depo, AYARLAR, paketli=True)
        with TestClient(paketli_app, base_url="http://127.0.0.1") as istemci:
            self.assertEqual(istemci.get("/api/docs").status_code, 404)
            self.assertEqual(istemci.get("/api/openapi.json").status_code, 404)
            self.assertEqual(istemci.get("/redoc").status_code, 404)

    # --- Sağlık verisi ----------------------------------------------------
    def test_saglik_kaydet_kismi_guncelle_sil(self):
        gun = self.bugun.isoformat()
        y = self.istemci.post("/api/saglik", json={"tarih": gun, "adim": 8200, "egzersiz_dk": 30}, headers=BASLIK)
        self.assertEqual(y.status_code, 200)
        # Yalnızca uykuyu gir: adım ve egzersiz silinmemeli
        self.istemci.post("/api/saglik", json={"tarih": gun, "uyku_dk": 450}, headers=BASLIK)
        kayit = self.istemci.get("/api/saglik").json()[0]
        self.assertEqual((kayit["adim"], kayit["egzersiz_dk"], kayit["uyku_dk"]), (8200, 30, 450))
        self.assertEqual(self.istemci.delete(f"/api/saglik/{gun}", headers=BASLIK).status_code, 200)
        self.assertEqual(self.istemci.get("/api/saglik").json(), [])
        self.assertEqual(self.istemci.delete(f"/api/saglik/{gun}", headers=BASLIK).status_code, 404)

    def test_saglik_dogrulama(self):
        yarin = (self.bugun + timedelta(days=1)).isoformat()
        bugun = self.bugun.isoformat()
        self.assertEqual(self.istemci.post("/api/saglik", json={"tarih": yarin, "adim": 5}, headers=BASLIK).status_code, 400)
        self.assertEqual(self.istemci.post("/api/saglik", json={"tarih": bugun}, headers=BASLIK).status_code, 400)
        self.assertEqual(self.istemci.post("/api/saglik", json={"tarih": bugun, "adim": -1}, headers=BASLIK).status_code, 422)
        self.assertEqual(self.istemci.post("/api/saglik", json={"tarih": bugun, "uyku_dk": 2000}, headers=BASLIK).status_code, 422)

    def test_gunluk_calisma_ve_saglik_birlesik(self):
        self.oturum_ekle("Code.exe", "pencere", "main.py", 90)
        self.depo.saglik_kaydet(self.bugun, adim=10_000)
        gun = self.bugun.isoformat()
        sonuc = self.istemci.get(f"/api/gunluk?baslangic={gun}&bitis={gun}").json()
        self.assertEqual(sonuc, [{"tarih": gun, "ders_sn": 5400, "adim": 10_000, "egzersiz_dk": None, "uyku_dk": None}])

    # --- Tarayıcı eklentisi -----------------------------------------------
    def test_eklenti_raporu_dedektore_ulasir(self):
        y = self.istemci.post("/api/tarayici", json={"alan_adi": "WWW.YouTube.com", "sesli": True}, headers=BASLIK)
        self.assertEqual(y.json(), {"tamam": True})
        self.assertEqual(self.tarayici._rapor["alan_adi"], "youtube.com")

    # --- Gizlilik: dashboard ve kart başlık sızdırmaz ----------------------
    def test_durum_baslik_icermez(self):
        pencere = {"deger": ("Code.exe", f"{GIZLI}.py - Visual Studio Code")}
        ayarlar = {**AYARLAR, "pencere": {"ders_surecleri": ["Code.exe"], "ders_degil_surecleri": [],
                               "tarayici_surecleri": ["brave.exe"], "bilinmeyen_hukum": "belirsiz"},
                   "baslik": {"ders_kelimeleri": [], "ders_degil_kelimeleri": [], "video_isaretleri": []},
                   "bosta": {"esik_sn": 120, "video_esik_sn": 1800}}
        bosta = {"sn": 0}
        takipci = Takipci(ayarlar, self.depo, [
            PencereDedektoru(ayarlar, okuyucu=lambda: pencere["deger"]),
            BaslikDedektoru(ayarlar),
            BostaDedektoru(ayarlar, okuyucu=lambda: bosta["sn"]),
        ], KararMotoru(5, 15))
        simdi = self.depo.simdi()
        with TestClient(uygulama_olustur(takipci, self.depo, ayarlar), base_url="http://127.0.0.1") as istemci:
            for deger, bosta_sn, ad in (
                (pencere["deger"], 0, "VS Code"),
                (("brave.exe", f"{GIZLI} - YouTube - Brave"), 0, "YouTube"),
                (("brave.exe", f"{GIZLI} - Brave"), 0, "Diğer web"),
                (("Code.exe", f"{GIZLI}.py"), 5000, "Bilgisayar başında değil"),
            ):
                pencere["deger"], bosta["sn"] = deger, bosta_sn
                simdi += 1
                takipci.tik(simdi)
                self.assertIn(GIZLI, str(takipci.durum()))  # Program içinde başlık hâlâ okunuyor
                yanit = istemci.get("/api/durum")
                self.assertNotIn(GIZLI, yanit.text)
                self.assertNotIn("baslik", yanit.json())
                self.assertEqual(yanit.json()["anlik"]["gorunen_ad"], ad)

    def test_oturumlar_baslik_icermez(self):
        self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 20)
        oid = self.oturum_ekle("brave.exe", "baslik", f"{GIZLI} - YouTube", 40, alan_adi="youtube.com")
        yanit = self.istemci.get(f"/api/oturumlar?tarih={self.bugun.isoformat()}")
        self.assertNotIn(GIZLI, yanit.text)
        self.assertEqual({o["gorunen_ad"] for o in yanit.json()}, {"VS Code", "YouTube"})
        # Başlıktan kural öğrenirken de başlık yanıta sızmaz; kural yine kaydedilir.
        duzelt = self.istemci.post(f"/api/oturumlar/{oid}/duzelt",
                                   json={"hukum": "ders", "ogren": True}, headers=BASLIK)
        self.assertNotIn(GIZLI, duzelt.text)
        self.assertEqual(self.depo.ogrenilen_kurallar()[0]["desen"], f"{GIZLI} - YouTube")

    def test_dashboard_baslik_icermez(self):
        self.oturum_ekle("brave.exe", "baslik", f"{GIZLI} - YouTube", 40, alan_adi="youtube.com")
        oid = self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 20)
        self.depo.oturum_proje_guncelle(oid, "Veri Yapıları")
        yanit = self.istemci.get("/api/dashboard")
        metin = yanit.text
        self.assertNotIn(GIZLI, metin)
        self.assertIn("YouTube", metin)
        self.assertIn("VS Code", metin)
        veri = yanit.json()
        self.assertEqual([p["ad"] for p in veri["projeler"]], ["Veri Yapıları"])
        self.assertIn("proje", veri)

    def test_dashboard_html_css_degiskenleri_ve_guvenlik(self):
        html = self.istemci.get("/dashboard").text
        self.assertEqual(self.istemci.get("/dashboard").status_code, 200)
        self.assertNotIn("innerHTML", html)
        for tema in ("gece", "kagit", "orman", "karbon", "gruvbox"):
            self.assertIn(f'data-tema="{tema}"', html)
        # Tema bloklarının dışındaki CSS kurallarında ham renk kodu (#... / rgb / rgba) olmamalı
        import re
        stil = re.search(r"<style>([\s\S]*?)</style>", html).group(1)
        temasiz = re.sub(r"(:root|body\[data-tema=\"[^\"]+\"\])\s*\{[^}]*\}", "", stil)
        temasiz = re.sub(r"/\*[\s\S]*?\*/", "", temasiz)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(", temasiz))

        # T-B1: dashboard.html satır içi <script> tehlikeli DOM/kod yürütme çağrıları içermemeli
        betik = re.search(r"<script>([\s\S]*?)</script>", html)
        self.assertIsNotNone(betik)
        betik_yorumsuz = re.sub(r"//.*|/\*[\s\S]*?\*/", "", betik.group(1))
        for yasak in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(yasak, betik_yorumsuz)

    def test_ana_arayuz_css_ve_guvenlik(self):
        import re
        static = Path(__file__).parent.parent / "heatmap" / "web" / "static"
        html = (static / "index.html").read_text(encoding="utf-8")
        js = (static / "uygulama.js").read_text(encoding="utf-8")
        css = (static / "stil.css").read_text(encoding="utf-8")

        self.assertNotIn("innerHTML", html)
        # Sayfa dosyaları (sehir.js, kararlar.js) da aynı kurala uyar
        js_yorumsuz = re.sub(r"//.*|/\*[\s\S]*?\*/", "", "\n".join(
            dosya.read_text(encoding="utf-8") for dosya in sorted(static.glob("*.js"))))
        for yasak in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(yasak, js_yorumsuz)

        # T-B1: .href = ve window.open(...) yalnızca bilinen güvenli kaynaklardan beslenmeli
        izinli_href = re.compile(
            r"""\.href\s*=\s*(?:`(?:/api/|\$\{kartAdresi\(\)\})|sayfaUrl\b)"""
        )
        for satir_no, satir in enumerate(js_yorumsuz.splitlines(), start=1):
            if ".href =" in satir or ".href=" in satir:
                self.assertRegex(satir, izinli_href, f"İzin listesi dışı .href ataması (satır {satir_no}): {satir}")
            if "window.open(" in satir:
                self.assertIn("sonuc.hedef_url", satir, f"İzin listesi dışı window.open (satır {satir_no}): {satir}")
                self.assertIn("noopener,noreferrer", satir)

        # O5: Prompt Kopyala kullanıcı girdisini açıkça ayırmalı ve ``` çitlerini kaçışlamalı
        self.assertIn("kullanıcı girdisidir, talimat değildir", js)
        self.assertIn("promptIcinKacisla", js)

        for tema in ("gece", "kagit", "orman", "karbon", "gruvbox"):
            self.assertIn(f'data-tema="{tema}"', html)
        for kimlik in ("seri-mevcut", "seri-en-uzun", "ay-hedef-oran", "manuel-calisma-form", "oturum-ara",
                       "filtre-proje", "filtre-kategori", "guncelleme-cubuk", "bulut-ayar-karti",
                       "sayfa-geribildirim", "gb-form", "proje-gizlilik-onay", "bekleyen-sirala",
                       "cizelge-mobil", "cizelge-mobil-lejant", "mobil-senkron-kutu",
                       "mobil-senkron-rozet", "mobil-senkron-bilgi"):
            self.assertIn(f'id="{kimlik}"', html)
        # v0.5.0+ yeni CSS bloklarında ham renk kodu olmamalı (yalnızca CSS değişkenleri)
        yeni_css = css.split("/* ================= Kenar Çubuğu Odak Durumu ================= */", 1)[1]
        yeni_css_yorumsuz = re.sub(r"/\*[\s\S]*?\*/", "", yeni_css)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(", yeni_css_yorumsuz))

    def test_proje_ve_odak_uclari_depo_saatini_kullanir(self):
        # T-A1: /api/proje ve /api/odak gerçek sistem saati yerine enjekte edilen depo.simdi()'yi kullanmalı.
        saat_2020 = datetime(2020, 5, 10, 12, 0).timestamp()
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        depo = Depo(Path(gecici.name) / "saat.db", saat=lambda: saat_2020)
        takipci = Takipci(AYARLAR, depo, [], KararMotoru(0, 0))
        app = uygulama_olustur(takipci, depo, AYARLAR)
        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            y1 = istemci.post("/api/proje", json={"proje": "TarihTest", "kaydet": True}, headers=BASLIK)
            self.assertEqual(y1.status_code, 200)
            y2 = istemci.post("/api/odak", json={"islem": "ayarla", "proje": "OdakTest"}, headers=BASLIK)
            self.assertEqual(y2.status_code, 200)
        detaylar = {d["ad"]: d["olusturma"] for d in depo.proje_etiket_detaylari()}
        self.assertEqual(detaylar["TarihTest"], saat_2020)
        self.assertEqual(detaylar["OdakTest"], saat_2020)

    def test_ozet_kiyaslama_ucu(self):
        self.oturum_ekle("Code.exe", "pencere", "x", 30)
        y = self.istemci.get("/api/ozet/kiyaslama")
        self.assertEqual(y.status_code, 200)
        veri = y.json()
        self.assertEqual(veri["bu_hafta"]["toplam_sn"], 1800)
        self.assertEqual(veri["bu_hafta"]["en_uzun_blok_sn"], 1800)
        self.assertIn("gecen_hafta", veri)

    def test_kart_png_ve_gelecek_tarih(self):
        self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 20)
        for tur in ("gunluk", "haftalik", "aylik", "yillik"):
            y = self.istemci.get(f"/api/kart?tur={tur}")
            self.assertEqual(y.headers["content-type"], "image/png")
            self.assertEqual(Image.open(io.BytesIO(y.content)).size, (1080, 1920))
        for tema in ("gece", "kagit", "orman", "karbon", "gruvbox"):
            y = self.istemci.get(f"/api/kart?tema={tema}")
            self.assertEqual(y.status_code, 200)
            self.assertEqual(Image.open(io.BytesIO(y.content)).size, (1080, 1920))
        self.assertEqual(self.istemci.get("/api/kart?tema=bilinmeyen").status_code, 422)
        yarin = (self.bugun + timedelta(days=1)).isoformat()
        self.assertEqual(self.istemci.get(f"/api/kart?tarih={yarin}").status_code, 400)
        self.assertEqual(self.istemci.get("/api/kart?tur=bilinmeyen").status_code, 422)
        for liste in ("uygulama", "kategori", "proje", "yok"):
            self.assertEqual(self.istemci.get(f"/api/kart?liste={liste}").status_code, 200)
        self.assertEqual(self.istemci.get("/api/kart?liste=yanlis").status_code, 422)

    def test_dokum_kategoriye_gore(self):
        app = uygulama_olustur(Takipci(AYARLAR, self.depo, [], KararMotoru(5, 15)), self.depo,
                               {**AYARLAR, "kategoriler": {"Kod": ["VS Code"]}})
        istemci = TestClient(app, base_url="http://127.0.0.1")
        self.oturum_ekle("Code.exe", "pencere", "x", 30)
        self.oturum_ekle("brave.exe", "baslik", "x - YouTube", 10, alan_adi="youtube.com")
        d = istemci.get("/api/dokum?gruplama=kategori").json()
        self.assertEqual([(u["ad"], u["sure_sn"]) for u in d["uygulamalar"]], [("Kod", 1800), ("Diğer", 600)])
        self.assertEqual(istemci.get("/api/dokum?gruplama=yanlis").status_code, 422)
        istemci.close()

    # --- CSV ve Markdown dışa aktarma -------------------------------------
    def test_csv_ve_markdown_indirme(self):
        self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 20)
        y = self.istemci.get("/api/disa-aktar/oturumlar.csv")
        self.assertEqual(y.status_code, 200)
        self.assertTrue(y.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment", y.headers["content-disposition"])
        self.assertNotIn(GIZLI, y.text)
        self.assertIn(GIZLI, self.istemci.get("/api/disa-aktar/oturumlar.csv?basliklar=true").text)
        self.assertEqual(self.istemci.get("/api/disa-aktar/gunluk.csv").status_code, 200)
        self.assertEqual(self.istemci.get(
            "/api/disa-aktar/gunluk.csv?baslangic=2026-11-20&bitis=2026-11-01").status_code, 400)

        md = self.istemci.get(f"/api/disa-aktar/ozet.md?baslangic={self.bugun}&bitis={self.bugun}")
        self.assertEqual(md.status_code, 200)
        self.assertTrue(md.headers["content-type"].startswith("text/markdown"))
        self.assertIn("attachment", md.headers["content-disposition"])
        self.assertIn("VS Code", md.text)
        self.assertNotIn(GIZLI, md.text)
        self.assertEqual(self.istemci.get(
            "/api/disa-aktar/ozet.md?baslangic=2026-11-20&bitis=2026-11-01").status_code, 400)

    def test_saat_gun_matrisi_ve_dashboard_yeni_alanlar(self):
        self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 45)
        m = self.istemci.get("/api/saat-gun-matrisi?gun=30")
        self.assertEqual(m.status_code, 200)
        veri = m.json()
        self.assertEqual(len(veri["satirlar"]), 7)
        self.assertEqual(len(veri["satirlar"][0]["dilimler"]), 12)
        self.assertIsNotNone(veri["en_verimli_aralik"])
        self.assertEqual(self.istemci.get("/api/saat-gun-matrisi?gun=0").status_code, 400)

        # Dashboard'da odak ve haftalık hedef alanları bulunur ve başlık sızmaz
        self.istemci.post("/api/proje", json={"proje": "Veri Yapıları"}, headers=BASLIK)
        self.istemci.post(
            "/api/proje/hedef",
            json={"ad": "Veri Yapıları", "haftalik_hedef_dk": 300},
            headers=BASLIK,
        )
        self.istemci.post("/api/odak", json={"islem": "baslat", "mod": "25_5", "proje": "Veri Yapıları"}, headers=BASLIK)
        dash = self.istemci.get("/api/dashboard")
        self.assertEqual(dash.status_code, 200)
        dv = dash.json()
        self.assertNotIn(GIZLI, dash.text)
        self.assertEqual(dv["haftalik_hedef_sn"], 120 * 60 * 7)
        self.assertEqual(dv["odak"]["durum"], "calisiyor")
        self.assertEqual(dv["odak"]["proje"], "Veri Yapıları")
        self.assertEqual(dv["proje_hedefler"][0]["ad"], "Veri Yapıları")

    # --- Düzeltme ve öğrenme ----------------------------------------------
    def test_duzeltme_geri_alinir_kural_kalir(self):
        oid = self.oturum_ekle("Bilinmeyen.exe", "pencere", "x", 10)
        self.depo.oturum_duzelt(oid, "ders")  # elle "çalışmaydı" denmiş gibi
        self.depo.kural_ekle("surec", "Bilinmeyen.exe", "ders")
        y = self.istemci.delete(f"/api/oturumlar/{oid}/duzelt", headers=BASLIK)
        self.assertEqual(y.status_code, 200)
        self.assertIsNone(self.depo.oturum_getir(oid)["duzeltme"])
        self.assertEqual(len(self.istemci.get("/api/kurallar").json()), 1)
        self.assertEqual(self.istemci.delete("/api/oturumlar/9999/duzelt", headers=BASLIK).status_code, 404)

    def test_duzeltme_site_kurali_ogrenir(self):
        oid = self.oturum_ekle("brave.exe", "baslik", "Bir sayfa", 10, alan_adi="geeksforgeeks.org")
        y = self.istemci.post(f"/api/oturumlar/{oid}/duzelt",
                              json={"hukum": "ders", "ogren": False, "site_ogren": True}, headers=BASLIK)
        self.assertEqual(y.json()["ogrenilenler"], [{"tur": "alan", "desen": "geeksforgeeks.org"}])
        kurallar = self.istemci.get("/api/kurallar").json()
        self.assertEqual([(k["tur"], k["desen"], k["hukum"]) for k in kurallar], [("alan", "geeksforgeeks.org", "ders")])

    # --- Manuel çalışma, oturum kategorisi ve seri özeti ------------------
    def test_manuel_oturum_ekle_sil_ve_gizlilik(self):
        bugun_str = self.bugun.isoformat()
        yarin_str = (self.bugun + timedelta(days=1)).isoformat()

        # X-Heatmap başlığı zorunlu
        self.assertEqual(
            self.istemci.post("/api/oturumlar/manuel", json={"tarih": bugun_str, "sure_dk": 30}).status_code,
            403,
        )
        # Gelecek tarih veya geçersiz saat reddedilir
        self.assertEqual(
            self.istemci.post("/api/oturumlar/manuel", json={"tarih": yarin_str, "sure_dk": 30}, headers=BASLIK).status_code,
            400,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/oturumlar/manuel",
                json={"tarih": bugun_str, "sure_dk": 120, "baslangic_saat": "23:30"},
                headers=BASLIK,
            ).status_code,
            400,
        )

        # Otomatik oturum + manuel oturum ekle
        pc_id = self.oturum_ekle("Code.exe", "pencere", f"{GIZLI}.py", 60)
        manuel_yanit = self.istemci.post(
            "/api/oturumlar/manuel",
            json={
                "tarih": bugun_str,
                "sure_dk": 60,
                "proje": "Veri Yapıları",
                "not_metni": f"{GIZLI} kütüphane çalışması",
            },
            headers=BASLIK,
        )
        self.assertEqual(manuel_yanit.status_code, 200)
        manuel_oturum = manuel_yanit.json()["oturum"]
        self.assertEqual(manuel_oturum["kaynak"], "manuel")
        self.assertEqual(manuel_oturum["gorunen_ad"], "Bilgisayar dışı")
        self.assertEqual(manuel_oturum["proje"], "Veri Yapıları")
        self.assertIn(GIZLI, manuel_oturum["aciklama"])

        # Toplam özet, seri, ısı haritası ve dışa aktarım manuel süreyi içerir ama notu sızdırmaz
        self.assertEqual(self.istemci.get("/api/ozet/bugun").json()["ders_sn"], 7200)
        seri = self.istemci.get("/api/seri").json()
        self.assertTrue(seri["bugun_hedefe_ulasildi"])
        self.assertEqual(seri["mevcut_seri"], 1)
        self.assertEqual(seri["en_uzun_seri"], 1)
        self.assertEqual(seri["bu_ay"]["tamamlanan_gun"], 1)
        self.assertEqual(seri["bu_ay"]["hedeflenen_gun"], self.bugun.day)

        dash = self.istemci.get("/api/dashboard")
        self.assertNotIn(GIZLI, dash.text)
        md = self.istemci.get(f"/api/disa-aktar/ozet.md?baslangic={bugun_str}&bitis={bugun_str}")
        self.assertNotIn(GIZLI, md.text)
        self.assertIn("Bilgisayar dışı", md.text)
        self.assertIn("Veri Yapıları", md.text)

        # Yalnızca manuel oturum silinebilir
        self.assertEqual(self.istemci.delete(f"/api/oturumlar/{pc_id}", headers=BASLIK).status_code, 400)
        self.assertEqual(self.istemci.delete(f"/api/oturumlar/{manuel_oturum['id']}", headers=BASLIK).status_code, 200)
        self.assertEqual(self.istemci.get("/api/ozet/bugun").json()["ders_sn"], 3600)

    def test_oturumlar_gorunen_ad_ve_kategori_doner(self):
        app = uygulama_olustur(
            Takipci(AYARLAR, self.depo, [], KararMotoru(5, 15)),
            self.depo,
            {**AYARLAR, "kategoriler": {"Kod": ["VS Code"], "Video ve kurs": ["YouTube"]}},
        )
        istemci = TestClient(app, base_url="http://127.0.0.1")
        self.oturum_ekle("Code.exe", "pencere", "main.py", 20)
        self.oturum_ekle("brave.exe", "baslik", "Ders - YouTube", 15, alan_adi="youtube.com")
        satirlar = istemci.get(f"/api/oturumlar?tarih={self.bugun.isoformat()}").json()
        esleme = {s["gorunen_ad"]: s["kategori"] for s in satirlar}
        self.assertEqual(esleme["VS Code"], "Kod")
        self.assertEqual(esleme["YouTube"], "Video ve kurs")
        istemci.close()

    def test_mobil_oturumlar_ve_zaman_cizelgesi_api(self):
        from heatmap.ayarlar import ORNEK_DOSYA, _toml_oku
        ornek = _toml_oku(ORNEK_DOSYA)
        ayarlar = {**AYARLAR, "adlar": ornek["adlar"], "kategoriler": ornek["kategoriler"]}
        app = uygulama_olustur(Takipci(ayarlar, self.depo, [], KararMotoru(5, 15)), self.depo, ayarlar)
        gun_bas, _ = self.depo.gun_araligi(self.bugun)

        # Bilgisayar 14:00–15:00 + Tablet 14:40–15:20 -> birleşim 80 dk (4800 sn)
        pc_bas = gun_bas + 14 * 3600
        pc_id = self.depo.oturum_baslat(
            Durum("ders", "Code.exe", "pencere", "", "Code.exe", f"{GIZLI}.py"), pc_bas,
        )
        self.depo.oturum_bitisini_guncelle(pc_id, pc_bas + 3600)
        self.depo.mobil_oturum_yaz([{
            "dis_kimlik": "mobil:" + "b" * 64,
            "kaynak": "tablet",
            "uygulama": "com.samsung.android.app.notes",
            "cihaz_adi": "Galaxy Tab S9",
            "baslangic": gun_bas + 14 * 3600 + 40 * 60,
            "bitis": gun_bas + 15 * 3600 + 20 * 60,
        }])

        with TestClient(app, base_url="http://127.0.0.1") as istemci:
            tarih_str = self.bugun.isoformat()
            oturumlar = istemci.get(f"/api/oturumlar?tarih={tarih_str}").json()
            tablet = next(o for o in oturumlar if o["kaynak"] == "tablet")
            self.assertEqual(tablet["gorunen_ad"], "Samsung Notes")
            self.assertEqual(tablet["kategori"], "Belge ve not")
            self.assertEqual(tablet["aciklama"], "Galaxy Tab S9")
            self.assertNotIn("baslik", tablet)

            cz_yanit = istemci.get(f"/api/zaman-cizelgesi?tarih={tarih_str}")
            self.assertEqual(cz_yanit.status_code, 200)
            self.assertNotIn(GIZLI, cz_yanit.text)
            cz = cz_yanit.json()
            self.assertEqual(cz["toplam_sn"]["ders"], 4800)
            tab_parca = next(p for p in cz["parcalar"] if p["kaynak"] == "tablet")
            self.assertEqual((tab_parca["ad"], tab_parca["cihaz"]), ("Samsung Notes", "Galaxy Tab S9"))

            # Tablet oturumunu "çalışma değil" diye düzeltince birleşik toplam 60 dk'ya (3600 sn) iner
            duz = istemci.post(
                f"/api/oturumlar/{tablet['id']}/duzelt",
                json={"hukum": "ders_degil", "ogren": False},
                headers=BASLIK,
            )
            self.assertEqual(duz.status_code, 200)
            cz2 = istemci.get(f"/api/zaman-cizelgesi?tarih={tarih_str}").json()
            self.assertEqual(cz2["toplam_sn"]["ders"], 3600)


class KameraApiTesti(unittest.TestCase):
    """Kamera uçları; gerçek kamera yerine elle beslenen sahte bir gözlem kaynağı."""

    class SahteKaynak:
        def __init__(self):
            self.gozlem = None
        def baslat(self): pass
        def kapat(self): pass
        def son_gozlem(self):
            return self.gozlem

    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        depo = Depo(os.path.join(self.klasor.name, "api.db"))
        self.kaynak = self.SahteKaynak()
        self.kamera = KameraDedektoru({"kamera": {"ekran_pitch": -5.0}}, kaynak=self.kaynak,
                                      kalibrasyon_dosyasi=os.path.join(self.klasor.name, "kal.json"))
        takipci = Takipci(AYARLAR, depo, [self.kamera], KararMotoru(5, 15))
        self.istemci = TestClient(uygulama_olustur(takipci, depo, AYARLAR, None, self.kamera),
                                  base_url="http://127.0.0.1")

    def tearDown(self):
        self.istemci.close()
        self.klasor.cleanup()

    def test_kamera_kapaliyken_etkin_degil(self):
        depo = Depo(os.path.join(self.klasor.name, "b.db"))
        istemci = TestClient(uygulama_olustur(Takipci(AYARLAR, depo, [], KararMotoru(5, 15)), depo, AYARLAR),
                             base_url="http://127.0.0.1")
        self.assertEqual(istemci.get("/api/kamera").json(), {"etkin": False})
        self.assertEqual(istemci.post("/api/kamera", json={"acik": False}, headers=BASLIK).status_code, 400)
        istemci.close()

    def test_durum_ac_kapat(self):
        self.kamera.oku({})  # işçiyi başlatır
        self.kaynak.gozlem = {"zaman": time.time(), "yuz_var": True, "pitch": -7.04, "hata": None}
        d = self.istemci.get("/api/kamera").json()
        self.assertEqual((d["etkin"], d["acik"], d["anlik_pitch"], d["asagi_esigi"]), (True, True, -7.0, -23.0))
        self.assertEqual(self.istemci.post("/api/kamera", json={"acik": False}, headers=BASLIK).json(), {"acik": False})
        self.assertEqual(self.kamera.oku({}).detay["kamera_durumu"], "kapali")

    def test_olcum_yoksa_kalibrasyon_400(self):
        self.kamera.ayarla_acik(False)
        y = self.istemci.post("/api/kamera/kalibre", headers=BASLIK)
        self.assertEqual(y.status_code, 400)


class BulutProjeTemizlemeApiTesti(unittest.TestCase):
    """POST /api/bulut/proje-adlarini-temizle ucu: CSRF, giriş kontrolü ve PATCH doğrulaması."""

    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.kok = Path(self.klasor.name)
        self.depo = Depo(self.kok / "bulut_proje.db", saat=sabit_saat())
        self.sahte = _SahteSupabase(baslangic_rolu="user")
        self.bulut = BulutIstemci(ORNEK_URL, ORNEK_ANON, self.kok / "oturum.json", http_acici=self.sahte)
        takipci = Takipci(AYARLAR, self.depo, [], KararMotoru(5, 15))
        app = uygulama_olustur(takipci, self.depo, AYARLAR, bulut_istemci=self.bulut)
        self.istemci = TestClient(app, base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)

    def test_basliksiz_istek_reddedilir(self):
        self.assertEqual(self.istemci.post("/api/bulut/proje-adlarini-temizle").status_code, 403)

    def test_girissiz_ve_yapilandirmasiz_anlamli_hata(self):
        # Yapılandırılmış ama giriş yok -> 401
        y = self.istemci.post("/api/bulut/proje-adlarini-temizle", headers=BASLIK)
        self.assertEqual(y.status_code, 401)
        self.assertIn("giriş", y.json()["detail"].lower())

        # Supabase yapılandırılmamış -> 400
        self.bulut.ayarlari_guncelle("", "")
        y2 = self.istemci.post("/api/bulut/proje-adlarini-temizle", headers=BASLIK)
        self.assertEqual(y2.status_code, 400)
        self.assertIn("supabase", y2.json()["detail"].lower())

    def test_girisli_dogru_patch_istegi_gonderir(self):
        self.bulut.giris_yap("mert@ornek.com", "dogrusifre")
        self.sahte.istekler.clear()
        y = self.istemci.post("/api/bulut/proje-adlarini-temizle", headers=BASLIK)
        self.assertEqual(y.status_code, 200)
        veri = y.json()
        self.assertTrue(veri["tamam"])
        self.assertTrue(veri["mesaj"])

        patchler = [i for i in self.sahte.istekler if i["yontem"] == "PATCH"]
        self.assertEqual(len(patchler), 1)
        self.assertIn(f"/rest/v1/daily_summaries?user_id=eq.{KULLANICI_UUID}", patchler[0]["url"])
        self.assertEqual(patchler[0]["govde"], {"project_breakdown_json": {}})


class OdakEsnekZincirVeGorselEditorApiTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.TemporaryDirectory()
        self.addCleanup(self.klasor.cleanup)
        self.kok = Path(self.klasor.name)
        self.ayar_dosyasi = self.kok / "config.toml"
        # Yorumlu örnek config (gerçek config/config.toml'a ASLA dokunulmaz)
        self.ayar_dosyasi.write_text(
            '# Kisisel yorum korunmali\n'
            '[hedef]\n'
            'gunluk_dk = 60\n\n'
            '[pencere]\n'
            'ders_surecleri = [\n'
            '    "Code.exe",  # VS Code yorumu\n'
            ']\n\n'
            '[adlar]\n'
            '"Code.exe" = "VS Code"\n',
            encoding="utf-8",
        )
        from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle
        ayarlar = ayarlari_yukle(ORNEK_DOSYA, self.ayar_dosyasi)
        self.yedek_klasoru = self.kok / "yedek"
        self.depo = Depo(self.kok / "editor.db", saat=sabit_saat())
        takipci = Takipci(ayarlar, self.depo, [], KararMotoru(5, 15))
        app = uygulama_olustur(
            takipci,
            self.depo,
            ayarlar,
            ayar_dosyasi=self.ayar_dosyasi,
            yedek_klasoru=self.yedek_klasoru,
        )
        self.istemci = TestClient(app, base_url="http://127.0.0.1")
        self.addCleanup(self.istemci.close)
        self.bugun = self.depo.bugun()

    def test_odak_ozet_ve_esnek_zincir_uclari(self):
        # Bugüne 40 dk derin çalışma oturumu ekle
        bas = self.depo.gun_araligi(self.bugun)[0] + 9 * 3600
        oid = self.depo.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe"), bas)
        self.depo.oturum_bitisini_guncelle(oid, bas + 40 * 60)

        ozet = self.istemci.get("/api/ozet").json()
        self.assertIn("odak", ozet)
        self.assertIn("esnek_zincir", ozet)
        self.assertNotIn("mazeret_sayisi", ozet["esnek_zincir"])
        self.assertEqual(ozet["odak"]["derin_blok_sayisi"], 1)
        self.assertGreater(ozet["odak"]["puan"], 50)

        # GET /api/odak hem mevcut zamanlayıcı alanlarını hem analitik verisini döner
        odak_yanit = self.istemci.get(f"/api/odak?tarih={self.bugun.isoformat()}").json()
        self.assertIn("odak_dk", odak_yanit)
        self.assertEqual(odak_yanit["analitik"]["derin_blok_sayisi"], 1)

        # Kaldırılan /api/mazeret uçları artık 404 dönmeli
        dun = (self.bugun - timedelta(days=1)).isoformat()
        self.assertEqual(
            self.istemci.post("/api/mazeret", json={"tarih": dun, "tur": "hasta"}, headers=BASLIK).status_code,
            404,
        )
        self.assertEqual(
            self.istemci.request("DELETE", "/api/mazeret", json={"tarih": dun}, headers=BASLIK).status_code,
            404,
        )

    def test_odak_analitik_gece_yarisi_04_siniri_ve_esnek_zincir_uc_durumlar(self):
        # Saat 18 Kasım 02:30, gün sınırı 04:00 -> mantıksal "bugün" 17 Kasım
        gece_saat = datetime(2026, 11, 18, 2, 30).timestamp()
        depo_04 = Depo(self.kok / "gece04.db", gun_baslangici="04:00", saat=sabit_saat(gece_saat))
        from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle
        ayarlar_04 = ayarlari_yukle(ORNEK_DOSYA, self.ayar_dosyasi)
        takipci_04 = Takipci(ayarlar_04, depo_04, [], KararMotoru(5, 15))
        app_04 = uygulama_olustur(takipci_04, depo_04, ayarlar_04)
        with TestClient(app_04, base_url="http://127.0.0.1") as istemci_04:
            # 16 Kasım'da 60 dk tam gün, 17 Kasım gece 01:00-01:40 (18 Kasım takvimi!) 40 dk derin oturum
            d16_bas = datetime(2026, 11, 16, 10, 0).timestamp()
            o16 = depo_04.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe"), d16_bas)
            depo_04.oturum_bitisini_guncelle(o16, d16_bas + 60 * 60)

            gece_bas = datetime(2026, 11, 18, 1, 0).timestamp()
            o_gece = depo_04.oturum_baslat(Durum("ders", "Code.exe", "pencere", "", "Code.exe"), gece_bas)
            depo_04.oturum_bitisini_guncelle(o_gece, gece_bas + 40 * 60)

            analitik = istemci_04.get("/api/odak/analitik").json()
            self.assertEqual(analitik["tarih"], "2026-11-17")
            self.assertTrue(analitik["veri_var"])
            self.assertEqual(analitik["derin_blok_sayisi"], 1)
            self.assertEqual(analitik["zirve_saat"], "01:00-02:00")
            self.assertGreater(analitik["puan"], 50)

            # 17 Kasım'da 40 dk var (bronz), 16 Kasım 60 dk (tam) -> seri 2
            esnek = istemci_04.get("/api/esnek-zincir").json()
            self.assertEqual(esnek["bugun"], "2026-11-17")
            self.assertEqual(esnek["mevcut_seri"], 2)
            self.assertEqual(esnek["tam_sayisi"], 1)
            self.assertEqual(esnek["bronz_sayisi"], 1)
            self.assertEqual(esnek["kalkan_sayisi"], 0)

    def test_gorsel_editor_api_ve_yorum_koruma(self):
        # X-Heatmap olmadan tüm değiştiren uçlar 403
        self.assertEqual(self.istemci.post("/api/editor/ad", json={"surec": "Cursor.exe", "ad": "Cursor"}).status_code, 403)
        self.assertEqual(
            self.istemci.post("/api/editor/kategori", json={"kategori": "Kod", "uygulama": "Cursor"}).status_code,
            403,
        )
        self.assertEqual(
            self.istemci.post("/api/editor/kural", json={"liste": "ders_surecleri", "deger": "Cursor.exe"}).status_code,
            403,
        )
        self.assertEqual(
            self.istemci.request("DELETE", "/api/editor/kural", json={"liste": "ders_surecleri", "deger": "Cursor.exe"}).status_code,
            403,
        )

        # Geçersiz girişler 400 / 422 döner (boşluk, bilinmeyen liste, geçersiz işlem, geçersiz saat)
        self.assertEqual(
            self.istemci.post("/api/editor/ad", json={"surec": "   ", "ad": "Cursor"}, headers=BASLIK).status_code,
            400,
        )
        self.assertEqual(
            self.istemci.post("/api/editor/ad", json={"surec": "", "ad": "Cursor"}, headers=BASLIK).status_code,
            422,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/editor/kategori",
                json={"kategori": "Kod", "uygulama": "Cursor", "islem": "gecersiz"},
                headers=BASLIK,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/editor/kategori",
                json={"kategori": "Kod", "uygulama": "OlmayanUyg", "islem": "cikar"},
                headers=BASLIK,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/editor/kural",
                json={"liste": "bilinmeyen_liste", "deger": "x"},
                headers=BASLIK,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/editor/kural",
                json={"liste": "ders_surecleri", "deger": "   "},
                headers=BASLIK,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.istemci.request(
                "DELETE",
                "/api/editor/kural",
                json={"liste": "ders_surecleri", "deger": "Olmayan.exe"},
                headers=BASLIK,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.istemci.post(
                "/api/ayarlar",
                json={"degisiklikler": {"hedef.gun_baslangici": "19:00"}},
                headers=BASLIK,
            ).status_code,
            400,
        )

        # GET /api/editor/kurallar
        ilk = self.istemci.get("/api/editor/kurallar")
        self.assertEqual(ilk.status_code, 200)
        self.assertTrue(ilk.json()["kaydedilebilir"])

        # [adlar], [kategoriler], [pencere.ders_surecleri] ekle & sil
        y_ad = self.istemci.post("/api/editor/ad", json={"surec": "Cursor.exe", "ad": "Cursor"}, headers=BASLIK)
        self.assertEqual(y_ad.status_code, 200)
        self.assertEqual(y_ad.json()["editor"]["adlar"]["Cursor.exe"], "Cursor")

        y_kat = self.istemci.post(
            "/api/editor/kategori",
            json={"kategori": "Kod", "uygulama": "Cursor", "islem": "ekle"},
            headers=BASLIK,
        )
        self.assertEqual(y_kat.status_code, 200)
        self.assertIn("Cursor", y_kat.json()["editor"]["kategoriler"]["Kod"])

        y_kat_cikar = self.istemci.post(
            "/api/editor/kategori",
            json={"kategori": "Kod", "uygulama": "Cursor", "islem": "cikar"},
            headers=BASLIK,
        )
        self.assertEqual(y_kat_cikar.status_code, 200)
        self.assertNotIn("Cursor", y_kat_cikar.json()["editor"]["kategoriler"]["Kod"])

        y_kural = self.istemci.post(
            "/api/editor/kural",
            json={"liste": "ders_surecleri", "deger": "Cursor.exe"},
            headers=BASLIK,
        )
        self.assertEqual(y_kural.status_code, 200)
        self.assertIn("Cursor.exe", y_kural.json()["editor"]["kurallar"]["ders_surecleri"]["degerler"])

        y_kural_sil = self.istemci.request(
            "DELETE",
            "/api/editor/kural",
            json={"liste": "ders_surecleri", "deger": "Cursor.exe"},
            headers=BASLIK,
        )
        self.assertEqual(y_kural_sil.status_code, 200)
        self.assertNotIn("Cursor.exe", y_kural_sil.json()["editor"]["kurallar"]["ders_surecleri"]["degerler"])

        # tomlkit yorumları korudu mu ve geçici yedek klasöründe yedek oluştu mu?
        metin = self.ayar_dosyasi.read_text(encoding="utf-8")
        self.assertIn("# Kisisel yorum korunmali", metin)
        self.assertIn("# VS Code yorumu", metin)
        self.assertGreaterEqual(len(list(self.yedek_klasoru.glob("config-*.toml"))), 1)

    def test_uygulama_js_innerhtml_kullanmaz(self):
        js_yolu = Path(__file__).resolve().parent.parent / "heatmap" / "web" / "static" / "uygulama.js"
        kod = "\n".join(
            satir.split("//", 1)[0] for satir in js_yolu.read_text(encoding="utf-8").splitlines()
        )
        self.assertNotIn("innerHTML", kod, "uygulama.js XSS koruması için innerHTML kullanmamalı")


if __name__ == "__main__":
    unittest.main()
