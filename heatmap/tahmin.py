"""Düzeltmelerden öğrenen yerel sınıflandırıcı (Naive Bayes + kalibrasyon, ek paket yok).

Ne işe yarar? Kurallar yalnızca "aynı başlık" ya da "listedeki kelime"yi tanır. Bu model,
daha önce çalışma / çalışma değil diye bilinen tarayıcı oturumlarının başlıklarından öğrenir;
böylece hiç görülmemiş ama benzer başlıklara (aynı kanal, aynı ders adı, aynı kök kelimeler)
tahmin yürütebilir.

Özellikler (ozellikleri_cikar):
  * Tam kelimeler          (ağırlık 1.0) : küçük harf, tek harfliler ve dolgu kelimeler atılır.
  * Ardışık kelime ikilisi (ağırlık 1.0) : "i:veri yapıları" gibi iki kelimelik ifadeler.
  * Karakter 3 ve 4-gramı  (ağırlık 0.3) : "c:<alg", "c:algo"... Türkçe eklerde ("algoritma /
    algoritmalar / algoritmaları") ortak kökü yakalar; tek kelime onlarca parça ürettiği için
    ağırlığı düşük tutulur.
  * Site adı               (ağırlık 1.0) : "@youtube.com".

Nasıl çalışır? (Ağırlıklı çok terimli Naive Bayes)
  * Her sınıf (çalışma / çalışma değil) için her özelliğin ağırlıklı geçme sayısı toplanır.
  * Kullanıcının elle düzelttiği örnekler 3 kat ağırlıklıdır; aynı başlık bir kez sayılır.
  * Yeni bir başlık için ham log-oranı (log P(DERS) - log P(DERS_DEGIL)) hesaplanır.
  * Hiç görülmemiş özellikler için Laplace düzeltmesi (+1) kullanılır, sıfır olasılık olmaz.

Kapsam kuralı ("yalnızca siteyi tanıyorsa sus"):
  * Başlığın kendi kelimelerinden (site hariç) hiçbiri tanıdık değilse VEYA tanıdık kelime
    oranı %30'un (EN_AZ_TANIDIK_ORAN) altındaysa tahmin yapılmaz. Bir kelime ya birebir
    görülmüşse ya da uzun bir kelimeyse ve parçalarının %60'ı görülmüşse ("algoritmalar" ->
    "algoritmaları") tanıdık sayılır.
  * Aynı kural çapraz doğrulamada da uygulanır; böylece kapsam ve doğruluk dürüst ölçülür.

Dürüst ölçüm ve olasılık kalibrasyonu:
  * Gruplu 5 katlı çapraz doğrulama: başlığın kelimelerinden rakamlar atılıp alan adı eklenerek
    grup anahtarı çıkarılır; aynı dizinin bölümleri ("Ders 1", "Ders 10") aynı katmana düşer.
  * Naive Bayes ilişkili kelimeleri bağımsız saydığı için aşırı özgüvenli (%99.9) olur.
    Bunu düzeltmek için sıcaklık ölçekleme (temperature scaling) kullanılır:
      p = 1 / (1 + exp(-log_oran / T))
    T büyüdükçe model daha az emin konuşur. En iyi T, katman-dışı tahminlerin log-kaybını
    (log loss) en küçük yapan değer olarak seçilir ve modelle birlikte saklanır.

Model dosyaya kaydedilmez; açılışta ve her düzeltmeden sonra veritabanından yeniden eğitilir
(binlerce başlık için bile bir saniyeden kısa sürer).
"""

import math
import random
import re
import threading
import time
from collections import Counter, defaultdict

from heatmap.dedektorler.baslik import _kucult
from heatmap.sinyal import DERS, DERS_DEGIL

SINIFLAR = (DERS, DERS_DEGIL)
DUZELTME_AGIRLIGI = 3          # Kullanıcının düzelttiği örnek, kuralın karar verdiğinden bu kadar güçlü
EN_AZ_ORNEK = 8                # Toplam en az bu kadar farklı başlık olmadan tahmin yapılmaz
SINIF_BASINA_EN_AZ = 2         # Her sınıftan en az bu kadar örnek gerekir

# Özellik ağırlıkları: tek bir kelimeden çok sayıda karakter 3/4-gramı üretildiği için
# bunların ağırlığı düşük (0.3) tutulur; yoksa karakter parçaları tam kelime sinyalini bastırır.
KELIME_AGIRLIGI = 1.0
IKILI_AGIRLIGI = 1.0
KARAKTER_NGRAM_AGIRLIGI = 0.3
SITE_AGIRLIGI = 1.0

# "Yalnızca siteyi tanıyorsa sus" eşiği: başlık kelimelerinin en az bu kadarı modelde tanıdık olmalı.
EN_AZ_TANIDIK_ORAN = 0.3

# Ekli kelimeler ("algoritmaları") için: birebir görülmemiş ama en az bu uzunlukta olan bir
# kelime, karakter 4-gramlarının en az bu oranı modelde biliniyorsa tanıdık sayılır.
BENZER_KELIME_EN_AZ_UZUNLUK = 5
BENZER_KELIME_ORANI = 0.6

# Kalibre olasılığı bu eşiği geçen katman-dışı tahminlerin gerçek doğruluğu ayrıca raporlanır.
YUKSEK_GUVEN_ESIGI = 0.9

# Sıcaklık ölçekleme (temperature scaling) ızgarası.
# T büyüdükçe log-oran küçülür ve model daha az emin konuşur (olasılıklar 0.5'e yaklaşır).
SICAKLIK_IZGARASI = (1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0, 24.0, 32.0)

_KELIME = re.compile(r"\w+", re.UNICODE)
_RAKAM = re.compile(r"\d+")
# Neredeyse her başlıkta geçen, bir şey anlatmayan kelimeler
_ANLAMSIZ = {"ve", "ile", "bir", "bu", "the", "and", "of", "to", "in", "a", "for", "on", "with",
             "youtube", "google", "chrome", "brave", "edge", "firefox", "new", "tab", "yeni", "sekme"}


def _baslik_kelimeleri(baslik: str) -> list[str]:
    """Başlıktan anlamlı kelimeleri çıkarır (küçük harf, tek harfliler ve dolgu kelimeler atılır)."""
    return [k for k in _KELIME.findall(_kucult(baslik or "")) if k not in _ANLAMSIZ and len(k) > 1]


def kelimelere_bol(baslik: str, alan_adi: str = "") -> list[str]:
    """'(3) ML Lecture 5 - YouTube' -> ['ml', 'lecture'] (+ '@youtube.com' site varsa)."""
    kelimeler = _baslik_kelimeleri(baslik)
    if alan_adi:
        kelimeler.append("@" + alan_adi.lower())
    return kelimeler


def ozellikleri_cikar(baslik: str, alan_adi: str = "") -> list[str]:
    """Başlık ve site adından sınıflandırıcının kullanacağı tüm özellikleri çıkarır.

    Özellik türleri çakışmasın diye öneklerle ayrılır:
      - kelime (öneksiz)         : 'algoritma' (yalnızca \\w karakterleri; ':' veya '@' içermez)
      - ardışık ikili ('i:')     : 'i:veri yapıları'
      - karakter 3/4-gram ('c:') : 'c:<alg', 'c:algo'... (kelime sınır işaretleriyle '<...>')
      - site ('@')               : '@youtube.com'
    """
    kelimeler = _baslik_kelimeleri(baslik)
    ozellikler: list[str] = list(kelimeler)

    # Ardışık kelime ikilileri (bigram): iki kelimenin yan yana gelişini yakalar.
    for i in range(len(kelimeler) - 1):
        ozellikler.append(f"i:{kelimeler[i]} {kelimeler[i + 1]}")

    # Karakter 3 ve 4-gramları: başa '<', sona '>' koyarak kök ve ek benzerliğini yakalar.
    for k in kelimeler:
        sinirli = f"<{k}>"
        uzunluk = len(sinirli)
        for j in range(uzunluk - 2):
            ozellikler.append("c:" + sinirli[j:j + 3])
        for j in range(uzunluk - 3):
            ozellikler.append("c:" + sinirli[j:j + 4])

    if alan_adi:
        ozellikler.append("@" + alan_adi.lower())
    return ozellikler


def _ozellik_turu(ozellik: str) -> str:
    """Özelliğin önekinden türünü döndürür: 'karakter', 'ikili', 'site' veya 'kelime'."""
    if ozellik.startswith("c:"):
        return "karakter"
    if ozellik.startswith("i:"):
        return "ikili"
    if ozellik.startswith("@"):
        return "site"
    return "kelime"


def _ozellik_agirligi(ozellik: str) -> float:
    """Özellik türüne göre Naive Bayes ağırlığını döndürür."""
    if ozellik.startswith("c:"):
        return KARAKTER_NGRAM_AGIRLIGI
    if ozellik.startswith("i:"):
        return IKILI_AGIRLIGI
    if ozellik.startswith("@"):
        return SITE_AGIRLIGI
    return KELIME_AGIRLIGI


def grup_anahtari(baslik: str, alan_adi: str = "") -> str:
    """Aynı dizinin farklı bölümlerini ('Ders 1', 'Ders 10') aynı gruba toplayan anahtar.

    Başlığın kelimelerinden rakamlar atılır ve alan adı eklenir; böylece çapraz doğrulamada
    aynı dizinin bölümleri farklı katmanlara düşüp ölçümü yapay olarak şişiremez.
    """
    kelimeler = [temiz for k in _baslik_kelimeleri(baslik) if (temiz := _RAKAM.sub("", k))]
    return f"{' '.join(kelimeler)}|{(alan_adi or '').lower()}"


def _ozelliklerden_grup_anahtari(ozellikler: list[str]) -> str:
    """Özellik listesinden grup anahtarını çıkarır (grup_anahtari ile birebir aynı kural)."""
    kelimeler = []
    alan = ""
    for oz in ozellikler:
        tur = _ozellik_turu(oz)
        if tur == "kelime":
            temiz = _RAKAM.sub("", oz)
            if temiz:
                kelimeler.append(temiz)
        elif tur == "site" and not alan:
            alan = oz[1:]
    return f"{' '.join(kelimeler)}|{alan}"


def _sigmoid(z: float) -> float:
    """Sayısal taşma olmadan 1 / (1 + e^-z) olasılığını (0..1) hesaplar."""
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _log_kayip(log_oran: float, gercek_sinif: str, sicaklik: float) -> float:
    """Tek bir tahmin için log-kayıp (log loss): emin olup yanılırsa çok ağır cezalandırır.

    Kalibre olasılık p = sigmoid(log_oran / T) için:
      gerçek sınıf DERS ise       -log(p)     = log(1 + e^(-z))
      gerçek sınıf DERS_DEGIL ise -log(1 - p) = log(1 + e^(+z))
    Taşma olmasın diye u > 0 iken log(1 + e^u) = u + log(1 + e^-u) özdeşliği kullanılır.
    """
    z = log_oran / sicaklik
    u = -z if gercek_sinif == DERS else z
    return u + math.log1p(math.exp(-u)) if u > 0 else math.log1p(math.exp(u))


def en_iyi_sicaklik(katman_disi: list[tuple[float, str]]) -> float:
    """Katman-dışı (ham_log_oran, gerçek_sınıf) verisi üzerinde log-kaybı en küçük yapan T'yi bulur.

    T büyüdükçe model daha az emin konuşur. Örnek sayısı azsa (< EN_AZ_ORNEK) kalibrasyon
    güvenilir olmayacağından T = 1.0 (ölçeklemesiz) döndürülür.
    """
    if len(katman_disi) < EN_AZ_ORNEK:
        return 1.0
    return min(
        SICAKLIK_IZGARASI,
        key=lambda t: sum(_log_kayip(oran, sinif, t) for oran, sinif in katman_disi),
    )


def _sayimlari_topla(
    ornekler: list[tuple[list[str], str, float]],
) -> tuple[dict[str, dict[str, float]], Counter]:
    """Örneklerin ağırlıklı özellik sayımlarını ve sınıf belge ağırlıklarını toplar."""
    sayimlar: dict[str, dict[str, float]] = {s: defaultdict(float) for s in SINIFLAR}
    belge: Counter = Counter()
    for ozellikler, sinif, agirlik in ornekler:
        belge[sinif] += agirlik
        hedef = sayimlar[sinif]
        for oz in ozellikler:
            hedef[oz] += agirlik * _ozellik_agirligi(oz)
    return sayimlar, belge


class NaiveBayes:
    """İki sınıflı ağırlıklı çok terimli Naive Bayes + sıcaklık kalibrasyonu.

    ornekler: [(ozellikler, sinif, agirlik), ...]
    sicaklik: T >= 1. T büyüdükçe model daha az emin konuşur.
    """

    def __init__(self, ornekler: list[tuple[list[str], str, float]], sicaklik: float = 1.0):
        sayimlar, belge = _sayimlari_topla(ornekler)
        self._kur(sayimlar, belge, len(ornekler), sicaklik)

    @classmethod
    def sayimlardan(
        cls,
        sayimlar: dict[str, dict[str, float]],
        belge: Counter,
        ornek_sayisi: int,
        sicaklik: float = 1.0,
    ) -> "NaiveBayes":
        """Hazır özellik sayımlarından (örn. çapraz doğrulama katmanlarından) model kurar."""
        model = cls.__new__(cls)
        model._kur(sayimlar, belge, ornek_sayisi, sicaklik)
        return model

    def _kur(
        self,
        sayimlar: dict[str, dict[str, float]],
        belge: Counter,
        ornek_sayisi: int,
        sicaklik: float,
    ) -> None:
        self.sayimlar = {s: Counter(sayimlar[s]) for s in SINIFLAR}
        self.belge = Counter(belge)
        self.kelime_dagarcigi = set().union(*(set(c) for c in self.sayimlar.values()))
        self.toplam = {s: sum(c.values()) for s, c in self.sayimlar.items()}
        self.ornek_sayisi = ornek_sayisi
        self.sicaklik = float(sicaklik) if sicaklik > 0 else 1.0

    def kelime_tanidik_mi(self, kelime: str) -> bool:
        """Tek bir başlık kelimesi modelde tanıdık mı?

        Ya kelimenin kendisi görülmüştür ya da (en az BENZER_KELIME_EN_AZ_UZUNLUK harfli bir
        kelimeyse) karakter 4-gramlarının en az BENZER_KELIME_ORANI kadarı görülmüştür.
        İkinci yol Türkçe ekler içindir: model "algoritmalar"ı biliyorsa "algoritmaları" da
        tanıdık sayılır (12 parçanın 10'u ortak). Kısa kelimelerde rastgele parça eşleşmesi
        kolay olduğundan bu yol yalnızca uzun kelimelerde kullanılır.
        """
        dagarcik = self.kelime_dagarcigi
        if kelime in dagarcik:
            return True
        if len(kelime) < BENZER_KELIME_EN_AZ_UZUNLUK:
            return False
        sinirli = f"<{kelime}>"
        parcalar = ["c:" + sinirli[j:j + 4] for j in range(len(sinirli) - 3)]
        bilinen = sum(1 for p in parcalar if p in dagarcik)
        return bilinen / len(parcalar) >= BENZER_KELIME_ORANI

    def yeterince_tanidik_mi(self, ozellikler: list[str]) -> bool:
        """Başlığın kendi kelimeleri (site hariç) yeterince tanıdık mı?

        En az 1 başlık kelimesi tanıdık olmalı VE tanıdık kelime oranı EN_AZ_TANIDIK_ORAN
        (0.3) eşiğinin altında olmamalıdır. Bir kelimenin tanıdık sayılması için kendisinin ya
        da parçalarının çoğunun görülmüş olması gerekir (bkz. kelime_tanidik_mi); tek tük ortak
        karakter parçası yetmez. Site sayılmaz ("yalnızca siteyi tanıyorsa sus").
        """
        kelimeler = [oz for oz in ozellikler if _ozellik_turu(oz) == "kelime"]
        if not kelimeler:
            return False
        tanidik = sum(1 for k in kelimeler if self.kelime_tanidik_mi(k))
        return tanidik >= 1 and (tanidik / len(kelimeler)) >= EN_AZ_TANIDIK_ORAN

    def log_oran(self, ozellikler: list[str]) -> float:
        """Ham log-oranı: log P(DERS) - log P(DERS_DEGIL).

        Pozitif değer DERS, negatif değer DERS_DEGIL lehinedir. Bilinmeyen özellikler atılır;
        bilinen her özellik kendi ağırlığıyla (kelime 1.0, karakter n-gram 0.3...) katkı verir.
        """
        v = len(self.kelime_dagarcigi) or 1
        ders_sayim = self.sayimlar[DERS]
        degil_sayim = self.sayimlar[DERS_DEGIL]
        # Önsel oran: log((belge[DERS]+1)/(toplam+2)) - log((belge[DERS_DEGIL]+1)/(toplam+2))
        oran = math.log((self.belge[DERS] + 1.0) / (self.belge[DERS_DEGIL] + 1.0))
        # Her özellikte ortak olan payda farkı tek sefer hesaplanır.
        payda_farki = math.log((self.toplam[DERS_DEGIL] + v) / (self.toplam[DERS] + v))
        dagarcik = self.kelime_dagarcigi
        for oz in ozellikler:
            if oz not in dagarcik:
                continue
            w = _ozellik_agirligi(oz)
            oran += w * (
                math.log((ders_sayim.get(oz, 0.0) + 1.0) / (degil_sayim.get(oz, 0.0) + 1.0))
                + payda_farki
            )
        return oran

    def tahmin(self, ozellikler: list[str]) -> tuple[str, float, list[str]]:
        """(sınıf, kalibre olasılık 0.5..1.0, kararı en çok etkileyen okunabilir kelimeler) döndürür."""
        oran = self.log_oran(ozellikler)
        # Sıcaklık ölçekleme: T büyüdükçe model daha az emin konuşur.
        p_ders = _sigmoid(oran / self.sicaklik)
        if p_ders >= 0.5:
            sinif, olasilik = DERS, p_ders
        else:
            sinif, olasilik = DERS_DEGIL, 1.0 - p_ders

        # Kullanıcıya yalnızca okunabilir kelimeler ve site gösterilir; 'i:'/'c:' n-gramları gizlenir.
        diger = DERS_DEGIL if sinif == DERS else DERS
        dagarcik = self.kelime_dagarcigi
        okunabilir = {oz for oz in ozellikler if oz in dagarcik and _ozellik_turu(oz) in ("kelime", "site")}
        sinif_sayim = self.sayimlar[sinif]
        diger_sayim = self.sayimlar[diger]
        sinif_toplam = self.toplam[sinif] + 1.0
        diger_toplam = self.toplam[diger] + 1.0
        etki = sorted(
            okunabilir,
            reverse=True,
            key=lambda k: (
                math.log((sinif_sayim.get(k, 0.0) + 1.0) / sinif_toplam)
                - math.log((diger_sayim.get(k, 0.0) + 1.0) / diger_toplam)
            ),
        )
        return sinif, olasilik, etki[:3]


def gruplari_katmanlara_bol(
    ornekler: list[tuple[list[str], str, float]],
    katman: int = 5,
    tohum: int = 7,
) -> list[list[tuple[list[str], str, float]]]:
    """Örnekleri grup anahtarına göre katmanlara dağıtır; aynı grup tek bir katmanda kalır."""
    gruplar: dict[str, list[tuple[list[str], str, float]]] = defaultdict(list)
    for ornek in ornekler:
        gruplar[_ozelliklerden_grup_anahtari(ornek[0])].append(ornek)
    anahtarlar = sorted(gruplar)
    random.Random(tohum).shuffle(anahtarlar)
    katmanlar: list[list[tuple[list[str], str, float]]] = [[] for _ in range(katman)]
    for anahtar in anahtarlar:
        # Her grubu o an en az örneği olan katmana koy: gruplar bölünmez, katmanlar dengeli kalır.
        en_kucuk = min(range(katman), key=lambda i: len(katmanlar[i]))
        katmanlar[en_kucuk].extend(gruplar[anahtar])
    return katmanlar


def capraz_dogrulama(
    ornekler: list[tuple[list[str], str, float]],
    katman: int = 5,
    tohum: int = 7,
) -> dict | None:
    """Gruplu k katlı çapraz doğrulama ve sıcaklık kalibrasyonu; örnek azsa None.

    Aynı dizinin bölümleri ('Ders 1', 'Ders 10') aynı katmana düşer; böylece model
    ezberlediği değil gerçekten görmediği başlıklarda ölçülür.

    Gerçek kullanımdaki gibi başlık kelimeleri yeterince tanıdık olmayan örneklere tahmin yapılmaz:
      dogruluk               = tahmin yapılabilenlerin kaçı doğru (hiç tahmin yoksa None)
      kapsam                 = başlıkların kaçına tahmin yapılabildi
      sicaklik               = katman-dışı log-kaybı en küçük yapan T (T büyüdükçe daha az emin)
      yuksek_guven_dogrulugu = kalibre olasılığı >= 0.9 olanların gerçek doğruluğu (hiç yoksa None)
      yuksek_guven_sayisi    = kalibre olasılığı >= 0.9 olan katman-dışı tahmin sayısı
    """
    if len(ornekler) < max(EN_AZ_ORNEK, katman):
        return None

    katmanlar = gruplari_katmanlara_bol(ornekler, katman=katman, tohum=tohum)
    # Her katmanın kendi sayımlarını bir kez çıkar; her eğitim katmanı için diğer (k-1)
    # katmanın sayımlarını toplayarak hızlıca eğitim modeli kur (çıkarma yapmıyoruz ki
    # kayan nokta yuvarlama hatasıyla test kelimesi eğitim dağarcığına sızmasın).
    katman_sayimlari = [_sayimlari_topla(k) for k in katmanlar]

    katman_disi: list[tuple[float, str]] = []  # (ham_log_oran, gercek_sinif)
    for i, test in enumerate(katmanlar):
        if not test:
            continue
        egitim_sayim: dict[str, dict[str, float]] = {s: defaultdict(float) for s in SINIFLAR}
        egitim_belge: Counter = Counter()
        egitim_adet = 0
        for j, (sayim_j, belge_j) in enumerate(katman_sayimlari):
            if j == i:
                continue
            egitim_adet += len(katmanlar[j])
            egitim_belge += belge_j
            for s in SINIFLAR:
                hedef = egitim_sayim[s]
                for oz, deger in sayim_j[s].items():
                    hedef[oz] += deger
        if egitim_adet == 0:
            continue
        model = NaiveBayes.sayimlardan(egitim_sayim, egitim_belge, egitim_adet)
        for ozellikler, sinif, _ in test:
            if not model.yeterince_tanidik_mi(ozellikler):
                continue
            katman_disi.append((model.log_oran(ozellikler), sinif))

    sicaklik = en_iyi_sicaklik(katman_disi)
    tahmin_edilen = len(katman_disi)
    dogru = 0
    yuksek_dogru = 0
    yuksek_sayisi = 0
    for oran, gercek in katman_disi:
        p_ders = _sigmoid(oran / sicaklik)
        if p_ders >= 0.5:
            tahmin_sinif, olasilik = DERS, p_ders
        else:
            tahmin_sinif, olasilik = DERS_DEGIL, 1.0 - p_ders
        bildi = tahmin_sinif == gercek
        if bildi:
            dogru += 1
        if olasilik >= YUKSEK_GUVEN_ESIGI:
            yuksek_sayisi += 1
            if bildi:
                yuksek_dogru += 1

    return {
        "dogruluk": dogru / tahmin_edilen if tahmin_edilen else None,
        "kapsam": tahmin_edilen / len(ornekler),
        "sicaklik": sicaklik,
        "yuksek_guven_dogrulugu": yuksek_dogru / yuksek_sayisi if yuksek_sayisi else None,
        "yuksek_guven_sayisi": yuksek_sayisi,
    }


class Tahminci:
    """Veritabanından eğitilen, iş parçacıkları arasında paylaşılan kalibre model."""

    def __init__(self, depo, saat=time.time):
        self.depo = depo
        self.saat = saat
        self._kilit = threading.Lock()
        self._model: NaiveBayes | None = None
        self.bilgi = {
            "ornek_sayisi": 0,
            "sinif_sayilari": {},
            "dogruluk": None,
            "kapsam": None,
            "sicaklik": 1.0,
            "yuksek_guven_dogrulugu": None,
            "yuksek_guven_sayisi": 0,
            "egitim_zamani": None,
            "hazir": False,
            "en_az_ornek": EN_AZ_ORNEK,
        }

    def egitim_ornekleri(self) -> list[tuple[list[str], str, float]]:
        """Her farklı (başlık, site) için tek örnek; düzeltilmişse ağırlığı fazla."""
        gorulen: dict[tuple[str, str], tuple[str, str, str, float]] = {}
        for o in self.depo.etiketli_tarayici_oturumlari():
            baslik = o["baslik"] or ""
            alan = o["alan_adi"] or ""
            anahtar = (_kucult(baslik), alan.lower())
            agirlik = DUZELTME_AGIRLIGI if o["duzeltme"] else 1
            onceki = gorulen.get(anahtar)
            if onceki is None or agirlik > onceki[3]:  # Düzeltilmiş olan kazanır
                gorulen[anahtar] = (baslik, alan, o["hukum"], agirlik)
        sonuc = []
        for baslik, alan, hukum, agirlik in gorulen.values():
            ozellikler = ozellikleri_cikar(baslik, alan)
            if ozellikler:
                sonuc.append((ozellikler, hukum, agirlik))
        return sonuc

    def yeniden_egit(self) -> dict:
        ornekler = self.egitim_ornekleri()
        sayilar = Counter(sinif for _, sinif, _ in ornekler)
        hazir = len(ornekler) >= EN_AZ_ORNEK and all(sayilar[s] >= SINIF_BASINA_EN_AZ for s in SINIFLAR)
        olcum = capraz_dogrulama(ornekler) if hazir else None
        sicaklik = olcum["sicaklik"] if olcum else 1.0
        model = NaiveBayes(ornekler, sicaklik=sicaklik) if hazir else None
        dogruluk = olcum["dogruluk"] if olcum else None
        kapsam = olcum["kapsam"] if olcum else None
        yuksek_guven_dogrulugu = olcum["yuksek_guven_dogrulugu"] if olcum else None
        yuksek_guven_sayisi = olcum["yuksek_guven_sayisi"] if olcum else 0
        bilgi = {
            "ornek_sayisi": len(ornekler),
            "sinif_sayilari": {s: sayilar[s] for s in SINIFLAR},
            "dogruluk": round(dogruluk, 3) if dogruluk is not None else None,
            "kapsam": round(kapsam, 3) if kapsam is not None else None,
            "sicaklik": sicaklik,
            "yuksek_guven_dogrulugu": round(yuksek_guven_dogrulugu, 3) if yuksek_guven_dogrulugu is not None else None,
            "yuksek_guven_sayisi": yuksek_guven_sayisi,
            "egitim_zamani": self.saat(),
            "hazir": hazir,
            "en_az_ornek": EN_AZ_ORNEK,
        }
        with self._kilit:
            self._model, self.bilgi = model, bilgi
        return bilgi

    def tahmin_et(self, baslik: str, alan_adi: str = "") -> dict | None:
        """{"hukum", "olasilik", "kelimeler"} ya da (model hazır değilse / yeterince tanıdık değilse) None.

        Döndürülen "olasilik" sıcaklık ölçeklemeyle kalibre edilmiş olasılıktır (0.5..1.0).
        """
        with self._kilit:
            model = self._model
        if model is None:
            return None
        ozellikler = ozellikleri_cikar(baslik, alan_adi)
        if not model.yeterince_tanidik_mi(ozellikler):
            return None  # Başlık kelimeleri yeterince tanıdık değil (yalnızca site/n-gram yetmez)
        sinif, olasilik, etkili = model.tahmin(ozellikler)
        return {"hukum": sinif, "olasilik": round(olasilik, 3), "kelimeler": etkili}
