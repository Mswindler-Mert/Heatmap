"""Modül 2 - Tarayıcı / YouTube başlık sınıflandırıcı.

Tarayıcı öndeyken pencere başlığı sekmenin adıdır, örn:
    "(3) Database Normalization Lecture 5 - YouTube - Google Chrome"

Bu modül başlığı temizler ve şu sırayla karar verir:
    1. Öğrenilen "tam başlık" kuralı   (bu başlığı daha önce sen düzelttin)
    2. Öğrenilen anahtar kelimeler      (düzeltme ekranında sen ekledin)
    3. Ayar dosyasındaki anahtar kelimeler
    4. Hiçbiri tutmazsa ya da çelişirse -> BELİRSİZ
"""

import re

from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL, DEVAM, FIKRIM_YOK, Dedektor, Sinyal

# Başlığın sonundaki " - Google Chrome" gibi tarayıcı adını yakalar.
# (Edge, adının içine görünmez bir karakter koyduğu için "Microsoft.{0,3}Edge".)
_TARAYICI_SONEKI = re.compile(
    r"\s+[-–—]\s+(Google Chrome|Microsoft.{0,3}Edge|Mozilla Firefox( Private Browsing)?"
    r"|Brave|Opera|Vivaldi)\s*$"
)
# Edge ayrıca profil adını ve "and 3 more pages" bilgisini ekler.
_EDGE_PROFIL = re.compile(r"\s+[-–—]\s+(Personal|Kişisel|Work|İş|Profile? \d+)\s*$")
_EDGE_SAYFA = re.compile(r"\s+(and \d+ more pages?|ve \d+ sayfa daha)\s*$")
# YouTube'un başa koyduğu bildirim sayısı: "(3) Video adı"
_BILDIRIM_SAYISI = re.compile(r"^\(\d+\+?\)\s*")


def basligi_temizle(baslik: str) -> str:
    """Tarayıcı adını, profil adını ve bildirim sayısını başlıktan atar."""
    temiz = _TARAYICI_SONEKI.sub("", baslik)
    temiz = _EDGE_PROFIL.sub("", temiz)
    temiz = _EDGE_SAYFA.sub("", temiz)
    temiz = _BILDIRIM_SAYISI.sub("", temiz)
    return temiz.strip()


def _kucult(metin: str) -> str:
    """Karşılaştırma için küçük harfe çevirir (Türkçe 'İ' harfine dikkat ederek)."""
    return metin.replace("İ", "i").lower()


def kelime_gecer_mi(metin: str, kelime: str) -> bool:
    """`kelime`, `metin` içinde TAM kelime olarak geçiyor mu?

    "ML" kelimesi "ML Lecture 3" içinde geçer ama "HTML" içinde geçmez.
    (?<!\\w) = "öncesinde harf/rakam yok", (?!\\w) = "sonrasında harf/rakam yok".
    """
    kelime = kelime.strip()
    if not kelime:
        return False
    desen = r"(?<!\w)" + re.escape(_kucult(kelime)) + r"(?!\w)"
    return re.search(desen, _kucult(metin)) is not None


def son_gecis_yeri(metin: str, kelime: str) -> int:
    """`kelime`nin `metin` içinde tam kelime olarak geçtiği SON yerin konumu; geçmiyorsa -1."""
    kelime = kelime.strip()
    if not kelime:
        return -1
    desen = r"(?<!\w)" + re.escape(_kucult(kelime)) + r"(?!\w)"
    yer = -1
    for eslesme in re.finditer(desen, _kucult(metin)):
        yer = eslesme.start()
    return yer


def alan_eslesir_mi(alan_adi: str, liste_ogesi: str) -> bool:
    """Site adı listedeki öğeyle ya da onun bir alt alan adıyla eşleşiyor mu?

    "github.com" öğesi hem "github.com" hem "gist.github.com" ile eşleşir,
    ama "notgithub.com" ile eşleşmez.
    """
    alan, oge = alan_adi.lower(), liste_ogesi.lower().strip()
    return bool(oge) and (alan == oge or alan.endswith("." + oge))


def _kelimelerle_karar(metin: str, ders_kelimeleri, ders_degil_kelimeleri):
    """Kelime listelerine göre (hüküm, eşleşen kelimeler) döndürür.

    Hiç eşleşme yoksa hüküm None olur. İki listeden de eşleşme varsa
    çelişki var demektir -> BELİRSİZ.
    """
    dersler = [k for k in ders_kelimeleri if kelime_gecer_mi(metin, k)]
    degiller = [k for k in ders_degil_kelimeleri if kelime_gecer_mi(metin, k)]

    if dersler and degiller:
        return BELIRSIZ, dersler + degiller
    if dersler:
        return DERS, dersler
    if degiller:
        return DERS_DEGIL, degiller
    return None, []


class BaslikDedektoru(Dedektor):
    ad = "baslik"

    def __init__(self, ayarlar: dict, kural_kaynagi=None, tahminci=None):
        """tahminci: heatmap.tahmin.Tahminci (düzeltmelerden öğrenen model) ya da None."""
        bolum = ayarlar["baslik"]
        self.ders_kelimeleri = bolum["ders_kelimeleri"]
        self.ders_degil_kelimeleri = bolum["ders_degil_kelimeleri"]
        self.video_isaretleri = bolum["video_isaretleri"]
        # Eklenti kuruluysa site adına göre karar (örn. "claude.ai" her zaman çalışma).
        self.ders_alanlari = [a.lower() for a in bolum.get("ders_alanlari", [])]
        self.ders_degil_alanlari = [a.lower() for a in bolum.get("ders_degil_alanlari", [])]
        # Bu başlıklar sayacı hiç etkilemez (örn. takip panelinin kendi sekmesi).
        self.yok_sayilanlar = bolum.get("yok_sayilan_basliklar", [])
        self.kural_kaynagi = kural_kaynagi or (lambda: [])
        # Öğrenen tahmin: yalnızca ayarlardan açıkça izin verilirse ve kalibre güven eşiği geçilirse karar verir.
        tahmin = ayarlar.get("tahmin", {})
        self.tahminci = tahminci
        self.tahmin_otomatik = bool(tahmin.get("etkin", True) and tahmin.get("otomatik_karar", False))
        self.tahmin_esigi = tahmin.get("esik_yuzde", 90) / 100

    def siniflandir(self, temiz_baslik: str, alan_adi: str = "") -> tuple[str, str]:
        """Temizlenmiş başlık (ve eklenti varsa site adı) için (hüküm, açıklama) döndürür."""
        if not temiz_baslik and not alan_adi:
            return BELIRSIZ, "Sekme başlığı boş"

        kurallar = self.kural_kaynagi()

        # 1) Bu başlığın aynısını daha önce düzelttin mi?
        for kural in kurallar:
            if kural["tur"] == "baslik" and _kucult(kural["desen"]) == _kucult(temiz_baslik):
                return kural["hukum"], "Bu başlığı daha önce sen işaretledin"

        # 2) Senin eklediğin anahtar kelimeler
        ogrenilen_ders = [k["desen"] for k in kurallar if k["tur"] == "kelime" and k["hukum"] == DERS]
        ogrenilen_degil = [k["desen"] for k in kurallar if k["tur"] == "kelime" and k["hukum"] == DERS_DEGIL]
        hukum, eslesen = _kelimelerle_karar(temiz_baslik, ogrenilen_ders, ogrenilen_degil)
        if hukum is not None:
            return hukum, "Öğrenilen kelime: " + ", ".join(eslesen)

        # 3) Site kuralları (yalnızca eklenti site adını bildirdiyse):
        #    önce senin düzeltme ekranında öğrettiğin siteler, sonra ayar dosyasındaki listeler.
        if alan_adi:
            for kural in kurallar:
                if kural["tur"] == "alan" and alan_eslesir_mi(alan_adi, kural["desen"]):
                    return kural["hukum"], f"Site: {alan_adi} (senin düzeltmenden öğrenildi)"
            if any(alan_eslesir_mi(alan_adi, a) for a in self.ders_degil_alanlari):
                return DERS_DEGIL, f"Site: {alan_adi} (çalışma dışı siteler listesinde)"
            if any(alan_eslesir_mi(alan_adi, a) for a in self.ders_alanlari):
                return DERS, f"Site: {alan_adi} (çalışma siteleri listesinde)"

        # 4) Ayar dosyasındaki anahtar kelimeler
        hukum, eslesen = _kelimelerle_karar(temiz_baslik, self.ders_kelimeleri, self.ders_degil_kelimeleri)
        if hukum is not None:
            return hukum, "Anahtar kelime: " + ", ".join(eslesen)

        # 5) Hiçbir kural tutmadı: izin verildiyse öğrenen modelin kalibre güvenli tahmini
        if self.tahminci is not None and self.tahmin_otomatik:
            tahmin = self.tahminci.tahmin_et(temiz_baslik, alan_adi)
            if tahmin and tahmin["olasilik"] >= self.tahmin_esigi:
                return tahmin["hukum"], (f"Tahmin %{round(tahmin['olasilik'] * 100)}: benzer başlıklardan "
                                         f"({', '.join(tahmin['kelimeler'])})")

        # 6) Karar verilemedi
        return BELIRSIZ, "Başlıkta tanıdık bir kelime yok"

    def oku(self, onceki: dict[str, Sinyal]) -> Sinyal:
        pencere = onceki.get("pencere")
        # Önde tarayıcı yoksa bu modülün söyleyeceği bir şey yok.
        if pencere is None or not pencere.detay.get("tarayici"):
            return Sinyal(self.ad, FIKRIM_YOK, "Önde tarayıcı yok")

        temiz = basligi_temizle(pencere.detay.get("baslik", ""))

        # Yok sayılan sekme: "önceki durum neyse o sürsün" de.
        if any(kelime_gecer_mi(temiz, yok) for yok in self.yok_sayilanlar):
            return Sinyal(self.ad, DEVAM, "Yok sayılan sekme: önceki durum sürüyor",
                          {"temiz_baslik": temiz, "video": False})

        # Eklenti bağlıysa site adını ve "sekme ses çalıyor mu" bilgisini kullan.
        tarayici = onceki.get("tarayici")
        bagli = bool(tarayici and tarayici.detay.get("bagli"))
        alan_adi = tarayici.detay.get("alan_adi", "") if bagli else ""
        if bagli:
            # Gerçek bilgi: video yalnızca sekme gerçekten ses çalıyorsa "oynuyor" sayılır.
            # Böylece duraklatılmış video boşta kalma kuralından muaf olmaz.
            video = tarayici.detay.get("sesli", False)
        else:
            # Tahmin: başlıkta "YouTube" gibi bir işaret varsa video izleniyor say.
            video = any(_kucult(isaret) in _kucult(temiz) for isaret in self.video_isaretleri)
        hukum, aciklama = self.siniflandir(temiz, alan_adi)
        return Sinyal(self.ad, hukum, aciklama, {"temiz_baslik": temiz, "video": video, "alan_adi": alan_adi})
