"""Tema paleti tutarlılığı, sabit renk bekçisi ve WCAG kontrast testleri (T-C1, T-C2)."""

from pathlib import Path
import re
import unittest

from heatmap.kart import KART_TEMALARI

STATIK = Path(__file__).resolve().parent.parent / "heatmap" / "web" / "static"
TEMALAR_CSS = STATIK / "temalar.css"
STIL_CSS = STATIK / "stil.css"
SEHIR_CSS = STATIK / "sehir.css"
INDEX_HTML = STATIK / "index.html"
DASHBOARD_HTML = STATIK / "dashboard.html"
UYGULAMA_JS = STATIK / "uygulama.js"

# Yalnızca :root içinde tanımlanan ortak sabit değişkenler (temaya göre değişmeyen)
ORTAK_SABITLER = {
    "--mono", "--yazi-tipi",
    "--ornek-sehir", "--ornek-sehir-vurgu",
    "--ornek-gece", "--ornek-gece-vurgu",
    "--ornek-kagit", "--ornek-kagit-vurgu",
    "--ornek-orman", "--ornek-orman-vurgu",
    "--ornek-karbon", "--ornek-karbon-vurgu",
    "--ornek-gruvbox", "--ornek-gruvbox-vurgu",
}


def _yorumlari_temizle(css: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", "", css)


def _tema_bloklarini_ayristir(css: str) -> dict[str, dict[str, str]]:
    """CSS içindeki :root (gece) ve body[data-tema='X'] bloklarındaki --degisken: deger çiftlerini döndürür."""
    temiz = _yorumlari_temizle(css)
    bloklar: dict[str, dict[str, str]] = {}
    for eslesme in re.finditer(r"(:root|body\[data-tema=\"([^\"]+)\"\])\s*\{([^}]*)\}", temiz):
        ad = "gece" if eslesme.group(1) == ":root" else eslesme.group(2)
        govde = eslesme.group(3)
        degiskenler: dict[str, str] = {}
        for satir in govde.split(";"):
            satir = satir.strip()
            if satir.startswith("--") and ":" in satir:
                anahtar, deger = satir.split(":", 1)
                degiskenler[anahtar.strip()] = deger.strip()
        if degiskenler:
            bloklar[ad] = degiskenler
    return bloklar


def _hex_to_rgb(renk: str) -> tuple[int, int, int]:
    temiz = renk.strip().lstrip("#")
    if len(temiz) == 3:
        temiz = "".join(c * 2 for c in temiz)
    if len(temiz) != 6:
        raise ValueError(f"Geçersiz hex renk: {renk!r}")
    return int(temiz[0:2], 16), int(temiz[2:4], 16), int(temiz[4:6], 16)


def _goreli_parlaklik(hex_renk: str) -> float:
    """WCAG 2.1 göreli parlaklık hesabı (0.0 siyah .. 1.0 beyaz)."""
    kanallar = []
    for c in _hex_to_rgb(hex_renk):
        s = c / 255.0
        kanallar.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * kanallar[0] + 0.7152 * kanallar[1] + 0.0722 * kanallar[2]


def _kontrast_orani(renk1: str, renk2: str) -> float:
    l1 = _goreli_parlaklik(renk1)
    l2 = _goreli_parlaklik(renk2)
    acik, koyu = max(l1, l2), min(l1, l2)
    return (acik + 0.05) / (koyu + 0.05)


class TemaTutarlilikTesti(unittest.TestCase):
    """T-C1: tek kaynak tema paleti, değişken kümesi eşitliği ve kart temaları uyumu."""

    def setUp(self):
        self.temalar_metin = TEMALAR_CSS.read_text(encoding="utf-8")
        self.bloklar = _tema_bloklarini_ayristir(self.temalar_metin)

    def test_tek_kaynak_temalar_css_yuklenir_ve_kopya_blok_yok(self):
        index_html = INDEX_HTML.read_text(encoding="utf-8")
        dashboard_html = DASHBOARD_HTML.read_text(encoding="utf-8")
        stil_css = STIL_CSS.read_text(encoding="utf-8")

        self.assertIn('/static/temalar.css', index_html)
        self.assertIn('/static/temalar.css', dashboard_html)
        # Kopya tema bloğu olmamalı (tek kaynak yalnızca temalar.css)
        self.assertEqual(_tema_bloklarini_ayristir(stil_css), {})
        dash_stil = re.search(r"<style>([\s\S]*?)</style>", dashboard_html).group(1)
        self.assertEqual(_tema_bloklarini_ayristir(dash_stil), {})

    def test_kart_temalari_ile_css_tema_adlari_ayni_kume(self):
        self.assertEqual(set(self.bloklar.keys()), set(KART_TEMALARI))

    def test_her_tema_ayni_degisken_kumesini_tanimlar(self):
        gece_anahtarlar = set(self.bloklar["gece"].keys()) - ORTAK_SABITLER
        self.assertGreater(len(gece_anahtarlar), 25)
        for tema, degiskenler in self.bloklar.items():
            if tema == "gece":
                continue
            fark_eksik = gece_anahtarlar - set(degiskenler.keys())
            fark_fazla = set(degiskenler.keys()) - gece_anahtarlar
            self.assertEqual(fark_eksik, set(), f"{tema} temasında eksik değişkenler: {fark_eksik}")
            self.assertEqual(fark_fazla, set(), f"{tema} temasında fazla değişkenler: {fark_fazla}")

    def test_tema_onizleme_renkleri_gercek_kart_renkleriyle_uyumlu(self):
        root = self.bloklar["gece"]
        for tema in KART_TEMALARI:
            self.assertEqual(
                root[f"--ornek-{tema}"],
                self.bloklar[tema]["--kart"],
                f"--ornek-{tema} gerçek --kart rengiyle uyuşmuyor",
            )


class TemaSabitRenkVeKontrastTesti(unittest.TestCase):
    """T-C2: tema dışı sabit renk bekçisi ve WCAG 2.1 kontrast denetimi (O8)."""

    def setUp(self):
        self.bloklar = _tema_bloklarini_ayristir(TEMALAR_CSS.read_text(encoding="utf-8"))

    def test_stil_css_ve_dashboard_tema_disi_sabit_renk_icermez(self):
        renk_deseni = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(")
        stil_temiz = _yorumlari_temizle(STIL_CSS.read_text(encoding="utf-8"))
        self.assertEqual(renk_deseni.findall(stil_temiz), [], "stil.css içinde sabit renk kodu bulundu")
        sehir_temiz = _yorumlari_temizle(SEHIR_CSS.read_text(encoding="utf-8"))
        self.assertEqual(renk_deseni.findall(sehir_temiz), [], "sehir.css içinde sabit renk kodu bulundu")

        dash_html = DASHBOARD_HTML.read_text(encoding="utf-8")
        dash_stil = _yorumlari_temizle(re.search(r"<style>([\s\S]*?)</style>", dash_html).group(1))
        self.assertEqual(renk_deseni.findall(dash_stil), [], "dashboard.html <style> içinde sabit renk bulundu")

        js = UYGULAMA_JS.read_text(encoding="utf-8")
        self.assertNotIn('stroke", "#18181b"', js)

    def test_tum_temalarda_vurgu_yesil_kirmizi_ve_metin_wcag_kontrasti_yeterli(self):
        # WCAG AA normal metin >= 4.5:1
        ciftler = (
            ("--turuncu", "--vurgu-uzeri-yazi"),
            ("--yesil", "--yesil-uzeri-yazi"),
            ("--kirmizi", "--kirmizi-uzeri-yazi"),
            ("--zemin", "--yazi"),
            ("--kart", "--yazi"),
            ("--isik3", "--isik-yazi"),        # Dolu vagon
            ("--tente-krem", "--isik-yazi"),   # Ay tabelası
            ("--isaret", "--isaret-yazi"),     # "Buradasın" baloncuğu
            ("--ikincil", "--ikincil-yazi"),
            ("--secili", "--secili-yazi"),
        )
        for tema, degiskenler in self.bloklar.items():
            for zemin_ad, yazi_ad in ciftler:
                with self.subTest(tema=tema, zemin=zemin_ad, yazi=yazi_ad):
                    oran = _kontrast_orani(degiskenler[zemin_ad], degiskenler[yazi_ad])
                    self.assertGreaterEqual(
                        oran,
                        4.5,
                        f"{tema}: {zemin_ad}({degiskenler[zemin_ad]}) / {yazi_ad}({degiskenler[yazi_ad]}) "
                        f"kontrastı {oran:.2f}:1 (< 4.5:1)",
                    )


class YerlesimTestleri(unittest.TestCase):
    """Dar pencerede yatay taşma ve ısı haritası gün etiketi hatalarının geri gelmemesi için."""

    def test_isi_haritasi_gun_etiketleri_pazartesiden_baslar(self):
        # Izgara Pazartesi'den başlar (ozet.isi_haritasi, bulut.arkadas_isi_ve_kiyaslama_hesapla)
        html = INDEX_HTML.read_text(encoding="utf-8")
        bloklar = re.findall(r'<div class="isi-gun-adlari">(.*?)</div>', html)
        self.assertEqual(len(bloklar), 2)  # Kendi haritam ve arkadaş haritası
        for blok in bloklar:
            etiketler = re.findall(r"<span>(.*?)</span>", blok)
            self.assertEqual(etiketler, ["Pzt", "", "Çar", "", "Cum", "", ""])

    def test_ana_sutunlar_icerige_gore_genislemez(self):
        # Düz "1fr" sütunu içeriğinden dar olamaz; geniş ısı haritası sayfayı sağa taşırır
        css = _yorumlari_temizle(SEHIR_CSS.read_text(encoding="utf-8"))
        kabuk = re.findall(r"\.kabuk\s*\{[^}]*grid-template-columns:\s*([^;]+);", css)
        self.assertEqual(kabuk, ["minmax(0, 1fr)"])


if __name__ == "__main__":
    unittest.main()
