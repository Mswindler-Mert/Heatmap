"""Örnek verili Heatmap önizlemesi: tek komutla açılır, gerçek veriye dokunmaz.

Ne yapar?
    - Geçici bir klasörde UYDURMA bir veritabanı ve ayar dosyası oluşturur.
    - Arayüzü 8766 portunda açar (gerçek Heatmap 8765'te çalışmaya devam edebilir).
    - Saati her açılışta 14:47'den başlatır; böylece ekranlar hep aynı görünür ve sayaç canlı ilerler.
    - Gerçek pencereleri OKUMAZ: "VS Code açık" diyen sahte bir dedektör kullanır.
    - Windows başlangıç ayarına, data/ ve config/ klasörlerine ve buluta dokunmaz.

Çalıştırma (proje klasöründe):
    .venv\\Scripts\\python demo\\ornek_demo.py
    .venv\\Scripts\\python demo\\ornek_demo.py --hedef 110     (2 dakika sonra günlük hedef tutar)
    .venv\\Scripts\\python demo\\ornek_demo.py --bos           (hiç verisi olmayan yeni kullanıcı)
"""

import argparse
import random
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

import uvicorn  # noqa: E402

from heatmap import otomatik_baslatma  # noqa: E402
from heatmap.ayarlar import ORNEK_DOSYA, ayarlari_yukle  # noqa: E402
from heatmap.ayar_duzenleyici import dosyaya_yaz  # noqa: E402
from heatmap.depo import Depo  # noqa: E402
from heatmap.gun import ayardan_oku, ayardan_tasma_oku  # noqa: E402
from heatmap.motor import KararMotoru  # noqa: E402
from heatmap.odak_oturumu import OdakOturumuYoneticisi  # noqa: E402
from heatmap.sinyal import DERS, Dedektor, Sinyal  # noqa: E402
from heatmap.tahmin import Tahminci  # noqa: E402
from heatmap.takipci import Takipci  # noqa: E402
from heatmap.web.api import uygulama_olustur  # noqa: E402

PROJELER = ["Veritabanı", "Sayısal Analiz", "Bilgisayar Ağları"]

# (süreç, kaynak, başlık, site) -> çalışma sayılan örnek işler
CALISMA_ISLERI = [
    ("Code.exe", "pencere", "", ""),
    ("Code.exe", "pencere", "", ""),
    ("SumatraPDF.exe", "pencere", "", ""),
    ("WINWORD.EXE", "pencere", "", ""),
    ("brave.exe", "baslik", "İlişkisel cebir ders anlatımı", "youtube.com"),
    ("brave.exe", "baslik", "SQL join sorusu çözümü", "stackoverflow.com"),
    ("claude.exe", "pencere", "", ""),
]

# Karar bekleyen başlıklar bu parçalardan üretilir (hepsi uydurma).
DERS_KONULARI = ["Red-Black Tree", "B+ ağacı", "Normalizasyon", "SQL join", "TCP akış kontrolü", "Alt ağ maskesi",
                 "Newton-Raphson", "Lagrange interpolasyonu", "LU ayrıştırması", "Hash tablosu", "Dijkstra algoritması",
                 "ER diyagramı", "Transaction izolasyonu", "Runge-Kutta"]
DERS_KALIPLARI = ["{} ders anlatımı", "{} soru çözümü", "{} konu özeti", "{} ders notu pdf"]
BOS_KONULAR = ["Futbol", "Yarış oyunu", "Komik kedi", "Alışveriş", "Telefon kılıfı", "Dizi", "Pop müzik", "Yemek tarifi",
               "Tatil", "Araba", "Kulaklık indirimi", "Spor ayakkabı"]
BOS_KALIPLAR = ["{} oyun yayını özeti", "{} en iyi anlar eğlence", "{} sepet indirim kampanyası", "{} fragman eğlence"]
KARISIK_KONULAR = ["Lo-fi çalışma müziği", "Linked list forum başlığı", "Ödev deposu", "Haftalık plan", "Yeni sekme",
                   "Klavye kısayolları", "Takvim", "Posta kutusu", "Harita", "Çeviri", "Not listesi", "Blog yazısı",
                   "Sürücü dosyaları", "Staj ilanı", "Topluluk sohbeti", "Hava durumu", "Kitap önerisi"]


class SaatliSahteSaat:
    """Gerçek saat gibi akar ama istediğimiz andan başlar (ekranlar her zaman aynı görünsün diye)."""

    def __init__(self, baslangic: datetime):
        self._fark = baslangic.timestamp() - time.time()

    def __call__(self) -> float:
        return time.time() + self._fark


class SahtePencere(Dedektor):
    """Gerçek pencereleri okumaz; hep "VS Code'da Veritabanı projesi açık" der."""

    ad = "pencere"

    def oku(self, onceki):
        return Sinyal(self.ad, DERS, "Code.exe: çalışma uygulamaları listesinde",
                      {"surec": "Code.exe", "baslik": "sorgular.sql - Veritabanı - Visual Studio Code", "tarayici": False})


def _an(gun: date, saat: int, dakika: int = 0) -> float:
    return datetime(gun.year, gun.month, gun.day, saat, dakika).timestamp()


def _gecmisi_yaz(satirlar: list, bugun: date, hedef_dk: int, rastgele: random.Random) -> None:
    """Son 12 ay: yazın az, sınav aylarında çok; son 11 gün hedef hep tutmuş."""
    for once in range(1, 372):
        gun = bugun - timedelta(days=once)
        if once <= 11:
            toplam_dk = hedef_dk + rastgele.randint(3, 40)
        elif once == 12:
            continue   # Zincir 11 gün önce başlasın
        else:
            yaz = gun.month in (7, 8)
            if rastgele.random() < (0.6 if yaz else 0.24):
                continue
            toplam_dk = rastgele.randint(20, 110) if yaz else rastgele.choice([45, 80, 110, 150, 165, 190, 240])
        an = _an(gun, rastgele.choice([9, 10, 13, 14, 14, 15, 20]), rastgele.choice([5, 10, 20, 35]))
        while toplam_dk > 0:
            parca = min(toplam_dk, rastgele.choice([24, 35, 42, 50, 65]))
            surec, kaynak, baslik, site = rastgele.choice(CALISMA_ISLERI)
            proje = rastgele.choices(PROJELER + [None], [42, 27, 22, 9])[0]
            satirlar.append((an, an + parca * 60, "ders", None, kaynak, surec, baslik, site or None, proje))
            an += parca * 60
            toplam_dk -= parca
            if rastgele.random() < 0.5:   # Arada dağılma ya da mola
                ara = rastgele.choice([4, 8, 15, 25])
                if rastgele.random() < 0.5:
                    satirlar.append((an, an + ara * 60, "ders_degil", None, "pencere", "Discord.exe", "", None, None))
                else:
                    satirlar.append((an, an + ara * 60, "ders_degil", None, "bosta", "", "Bilgisayar başında değil",
                                     None, None))
                an += ara * 60


def _kararlari_yaz(satirlar: list, bugun: date, rastgele: random.Random) -> None:
    """Modelin öğrendiği etiketli başlıklar + karar bekleyen yüzlerce kayıt."""
    def ekle(baslik: str, site: str, hukum: str, dakika: float, once: int, duzeltme=None):
        bas = _an(bugun - timedelta(days=once), rastgele.choice([21, 22]), rastgele.randint(0, 50))
        satirlar.append((bas, bas + dakika * 60, hukum, duzeltme, "baslik", "brave.exe", baslik, site, None))

    # Modelin öğrenmesi için: kararı verilmiş başlıklar
    for konu in DERS_KONULARI:
        for kalip in DERS_KALIPLARI[:3]:
            ekle(kalip.format(konu), "youtube.com", "belirsiz", 0.5, rastgele.randint(20, 120), "ders")
    for konu in BOS_KONULAR:
        for kalip in BOS_KALIPLAR:
            ekle(kalip.format(konu), "youtube.com", "belirsiz", 0.5, rastgele.randint(20, 120), "ders_degil")

    # Kararı beklenenler: bir kısmından model emin, bir kısmı gerçekten karışık
    for sira in range(26):
        konu = DERS_KONULARI[sira % len(DERS_KONULARI)]
        ekle(f"{konu} ders anlatımı bölüm {sira + 2}", "youtube.com", "belirsiz", rastgele.randint(1, 9),
             rastgele.randint(1, 60))
    for sira in range(120):
        kalip = BOS_KALIPLAR[sira % len(BOS_KALIPLAR)]
        ekle(f"{kalip.format(BOS_KONULAR[sira % len(BOS_KONULAR)])} {sira + 2}. bölüm", "youtube.com", "belirsiz",
             rastgele.randint(1, 5), rastgele.randint(1, 60))
    siteler = ["github.com", "google.com", "medium.com", "forum.example", "drive.google.com"]
    for sira in range(150):
        konu = KARISIK_KONULAR[sira % len(KARISIK_KONULAR)]
        uzun = sira < 22   # İlk 22 kayıt sürenin çoğunu tutsun (gerçekte de böyle)
        ekle(konu if sira < len(KARISIK_KONULAR) else f"{konu} {sira}", siteler[sira % len(siteler)], "belirsiz",
             rastgele.randint(18, 48) if uzun else rastgele.choice([0.5, 1, 2, 3, 4]), rastgele.randint(1, 60))


def _bugunu_yaz(satirlar: list, bugun: date) -> None:
    """Bugünün akışı: çizimdeki gün. VS Code oturumu 14:05'te başladı ve hâlâ sürüyor."""
    def ekle(s1, d1, s2, d2, hukum, kaynak, surec, baslik="", site=None, proje=None):
        satirlar.append((_an(bugun, s1, d1), _an(bugun, s2, d2), hukum, None, kaynak, surec, baslik, site, proje))

    ekle(9, 10, 9, 52, "ders", "pencere", "WINWORD.EXE", proje="Bilgisayar Ağları")
    ekle(10, 0, 10, 25, "ders_degil", "pencere", "Discord.exe")
    ekle(11, 20, 11, 44, "ders", "pencere", "SumatraPDF.exe", proje="Sayısal Analiz")
    ekle(11, 50, 12, 10, "belirsiz", "baslik", "brave.exe", "Haftalık çalışma planı videosu", "youtube.com")
    ekle(12, 30, 13, 30, "ders_degil", "bosta", "", "Bilgisayar başında değil")
    for sira in range(12):   # 30 saniyelik kırıntılar: listede "12 kısa geçiş" diye toplanır
        bas = _an(bugun, 13, 32) + sira * 120
        satirlar.append((bas, bas + 30, "ders_degil", None, "pencere", "explorer.exe", "", None, None))


def veritabanini_doldur(depo: Depo, bugun: date, hedef_dk: int) -> None:
    rastgele = random.Random(7)
    satirlar: list[tuple] = []
    _gecmisi_yaz(satirlar, bugun, hedef_dk, rastgele)
    _kararlari_yaz(satirlar, bugun, rastgele)
    _bugunu_yaz(satirlar, bugun)
    vt = sqlite3.connect(depo.yol)
    with vt:
        vt.executemany("INSERT INTO oturumlar (baslangic, bitis, hukum, duzeltme, kaynak, uygulama, baslik, alan_adi, proje)"
                       " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", satirlar)
    vt.close()

    for ad, hedef, kalan_gun in (("Veritabanı", 360, 9), ("Sayısal Analiz", 240, 16), ("Bilgisayar Ağları", 180, None)):
        depo.proje_etiketi_ekle(ad)
        teslim = (bugun + timedelta(days=kalan_gun)).isoformat() if kalan_gun else None
        depo.proje_hedef_guncelle(ad, hedef, teslim)

    # Bitmiş birkaç odak oturumu (Geçmiş ekranındaki karneler için)
    for once, saat, dakika, hedef in ((1, 14, 50, 50), (2, 15, 50, 50), (4, 20, 25, 25)):
        bas = _an(bugun - timedelta(days=once), saat)
        kimlik = depo.odak_oturumu_baslat(bas, "hedefli", hedef * 60, proje=PROJELER[once % 3])
        depo.odak_oturumu_bitir(kimlik, bas + dakika * 60, "kullanici")


def baslangicta_baslatmayi_taklit_et() -> None:
    """Demo, Windows'un gerçek Run anahtarını ne okusun ne değiştirsin."""
    durum = {"acik": False}

    def ayarla(deger: bool, *_):
        durum["acik"] = bool(deger)
        return durum["acik"]

    otomatik_baslatma.acik_mi = lambda *_: durum["acik"]
    otomatik_baslatma.ayarla = ayarla


def main() -> None:
    # Çıktı dosyaya yönlendirilse de Türkçe harfler bozulmasın.
    sys.stdout.reconfigure(encoding="utf-8")
    secenek = argparse.ArgumentParser(description="Örnek verili Heatmap önizlemesi")
    secenek.add_argument("--port", type=int, default=8766)
    secenek.add_argument("--hedef", type=int, default=150, help="günlük hedef (dakika)")
    secenek.add_argument("--saat", default="14:47", help="önizlemenin başlayacağı saat")
    secenek.add_argument("--tarih", default="", help="önizlemenin günü (YYYY-AA-GG); boşsa bugün")
    secenek.add_argument("--bos", action="store_true", help="hiç verisi olmayan yeni kullanıcı")
    secenek.add_argument("--tarayici-acma", action="store_true")
    s = secenek.parse_args()
    if s.port == 8765:
        sys.exit("8765 gerçek Heatmap'in portu; demo başka bir port kullanmalı.")

    baslangicta_baslatmayi_taklit_et()
    klasor = Path(tempfile.mkdtemp(prefix="heatmap-demo-"))
    ayar_dosyasi = klasor / "config.toml"
    ayarlari_yukle(ORNEK_DOSYA, ayar_dosyasi)   # Örneği geçici klasöre kopyalar
    dosyaya_yaz(ayar_dosyasi, {"hedef.gunluk_dk": s.hedef})
    ayarlar = ayarlari_yukle(ORNEK_DOSYA, ayar_dosyasi)

    gun = date.fromisoformat(s.tarih) if s.tarih else date.today()
    saat, dakika = (int(p) for p in s.saat.split(":"))
    sahte_saat = SaatliSahteSaat(datetime(gun.year, gun.month, gun.day, saat, dakika))
    depo = Depo(klasor / "demo.db", gun_baslangici=ayardan_oku(ayarlar), tasma_baslangic=ayardan_tasma_oku(ayarlar),
                saat=sahte_saat)
    if not s.bos:
        veritabanini_doldur(depo, gun, s.hedef)

    takipci = Takipci(ayarlar, depo, [] if s.bos else [SahtePencere()], KararMotoru(1, 15))
    odak = OdakOturumuYoneticisi(depo, takipci, lambda: ortak["ayarlar"])
    ortak = {"ayarlar": ayarlar}
    if not s.bos:   # Süren oturum 14:05'te başlamış olsun
        bas = _an(gun, 14, 5)
        takipci.tik(bas - 1)
        takipci.tik(bas)
        an = bas
        while an < sahte_saat():
            an += 20
            takipci.tik(min(an, sahte_saat()))

    bitti = threading.Event()

    def dongu() -> None:
        while not bitti.wait(1):
            try:
                takipci.tik(sahte_saat())
                odak.tik(sahte_saat())
            except Exception as hata:
                print(f"[demo] {hata!r}", flush=True)

    def yeniden_yukle():
        yeni = ayarlari_yukle(ORNEK_DOSYA, ayar_dosyasi)
        takipci.ayarlari_uygula(yeni, takipci.dedektorler)
        depo.gun_baslangicini_ayarla(ayardan_oku(yeni))
        ortak["ayarlar"] = yeni
        return yeni, None, None

    tahminci = Tahminci(depo)
    tahminci.yeniden_egit()
    threading.Thread(target=dongu, name="demo-takip", daemon=True).start()
    uygulama = uygulama_olustur(takipci, depo, ayarlar, ayar_dosyasi=ayar_dosyasi, yedek_klasoru=klasor / "yedek",
                                yeniden_yukleyici=yeniden_yukle, tahminci=tahminci, odak_oturumu=odak)
    adres = f"http://127.0.0.1:{s.port}"
    print(f"Örnek verili Heatmap: {adres}   (kapatmak için Ctrl+C)", flush=True)
    if not s.tarayici_acma:
        threading.Timer(1.0, webbrowser.open, [adres]).start()
    try:
        uvicorn.run(uygulama, host="127.0.0.1", port=s.port, log_level="warning")
    finally:
        bitti.set()
        shutil.rmtree(klasor, ignore_errors=True)


if __name__ == "__main__":
    main()
