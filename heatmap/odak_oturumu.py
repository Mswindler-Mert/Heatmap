"""Odak Oturumu: kullanıcının bilerek başlattığı, sonunda karnesi çıkan çalışma oturumu.

İKİ PARÇA:
  1. karne_hesapla()          : saf hesap. Oturumun zaman aralığına bakıp süreleri kalemlere böler.
  2. OdakOturumuYoneticisi    : durum makinesi (BOSTA -> AKTIF <-> MOLA -> BITTI), kurtarma, bildirim.

ANA FİKİR: Distraction için ayrı kayıt TUTULMAZ. Pasif takip (takipci.py) her şeyi zaten `oturumlar`
tablosuna yazıyor; karne o satırları okur. Böylece çift sayım olmaz, kural motorunun / eklentinin /
tahmin modelinin kararları aynen kullanılır ve sonradan yapılan düzeltmeler karneye de yansır.

GİZLİLİK: Karnede pencere/sekme başlığı ASLA yer almaz; yalnızca `Adlandirici.etiket()` adları vardır.
"""

from collections import deque
from datetime import datetime
import threading

from heatmap.depo import _aralik_cikar, _araliklari_birlestir, ders_parcalari
from heatmap.mini_sayac import sure_kisa
from heatmap.odak import BLOK_HEDEF_SN, DERIN_BLOK_ESIK_SN, aralik_odak_hesapla, seviye_bul
from heatmap.ozet import Adlandirici
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL, GIZLI
from heatmap.takipci import UYKU_ESIGI_SN

BASLANGIC_PAYI_SN = 60        # Başlangıçta ve mola dönüşünde bu süre distraction sayılmaz
BITISIK_SN = 2.0              # Bu kadar aralıklı satırlar tek bir sapma sayılır
PUAN_EN_AZ_NET_SN = 5 * 60    # Daha kısa net odakta puan verilmez (1 dakikalık oturum 100 almasın)
EN_COK_TETIKLEYICI = 5

# Oturumun her saniyesi bu kalemlerden TAM BİRİNE yazılır; toplamları geçen süreye eşittir.
KALEMLER = ("mola", "net_odak", "distraction", "hazirlik", "kararsiz", "afk", "kayit_yok")


# =====================================================================
#  1. Karne (saf hesap)
# =====================================================================
class _Kapsam:
    """Zaman çizgisinin şimdiye kadar bir kaleme yazılmış kısmı. Önce gelen kalem dakikayı alır."""

    def __init__(self):
        self._araliklar: list[tuple[float, float]] = []

    def al(self, istenen: list[tuple]) -> list[tuple]:
        """[(bas, bit, ek), ...] içinden henüz alınmamış parçaları döndürür ve onları kapsama ekler."""
        baslar, bitler = [a[0] for a in self._araliklar], [a[1] for a in self._araliklar]
        alinan: list[tuple] = []
        en_ileri: float | None = None   # Aynı çağrıdaki çakışan aralıkları çift saymamak için
        for bas, bit, ek in sorted(istenen, key=lambda x: x[0]):
            if en_ileri is not None and bas < en_ileri:
                bas = en_ileri
            if bit <= bas:
                continue
            en_ileri = bit
            for p_bas, p_bit in _aralik_cikar(bas, bit, baslar, bitler):
                alinan.append((p_bas, p_bit, ek))
        if alinan:
            self._araliklar = _araliklari_birlestir(self._araliklar + [(a, b) for a, b, _ in alinan])
        return alinan


def _tam_saniyeler(sureler: dict[str, float]) -> dict[str, int]:
    """Süreleri, toplamları da tutacak biçimde tam saniyeye yuvarlar (birikimli yuvarlama)."""
    sonuc, birikim = {}, 0.0
    for ad, sure in sureler.items():
        sonuc[ad] = round(birikim + sure) - round(birikim)
        birikim += sure
    return sonuc


def _afk_paylari(satirlar: list[dict], bosta_esik_sn: float) -> list[tuple[float, float]]:
    """Her AFK satırından hemen önceki `bosta_esik_sn` saniye.

    "Bilgisayar başında değil" kararı ancak eşik dolunca verilir; yani kişi o süredir zaten yoktur.
    Bu pay yalnızca distraction'dan düşülür; net odakta günlük sayaçla aynı kalsın diye düşülmez.
    """
    return [(s["baslangic"] - bosta_esik_sn, s["baslangic"]) for s in satirlar
            if s.get("kaynak") == "bosta" and _etkin(s) == DERS_DEGIL]


def _etkin(satir: dict) -> str:
    return satir.get("duzeltme") or satir.get("hukum") or ""


def karne_hesapla(oturum: dict, molalar: list[dict], satirlar: list[dict], simdi: float, adlandirici,
                  bosta_esik_sn: float = 120, acik_satir_id: int | None = None) -> dict:
    """Bir odak oturumunun karnesi (süren oturum için `simdi`ye kadar).

    satirlar      : `depo.oturumlari_getir(...)` çıktısı (oturum aralığına değen pasif kayıtlar)
    acik_satir_id : takipçinin hâlâ yazdığı satır; veritabanındaki bitişi birkaç saniye geridedir.
    """
    from heatmap.checkpaper import aktif_pc_mi   # "gerçek PC kullanımı mı" tanımı tek yerde dursun

    bas = oturum["baslangic"]
    bit = max(bas, oturum["bitis"] if oturum["bitis"] is not None else simdi)

    def kirp(a: float, b: float, ek=None) -> tuple:
        return max(a, bas), min(b, bit), ek

    satirlar = sorted(({**s, "bitis": max(s["bitis"], bit)} if s["id"] == acik_satir_id else s for s in satirlar),
                      key=lambda s: (s["baslangic"], s["id"]))
    mola_araliklari = [kirp(m["baslangic"], m["bitis"] if m["bitis"] is not None else bit) for m in molalar]

    # Öncelik sırası: mola > net odak > distraction > kararsız > AFK > kayıt yok
    kapsam = _Kapsam()
    mola = kapsam.al(mola_araliklari)
    net = kapsam.al([(p_bas, p_bit, s) for s, p_bas, p_bit in
                     ders_parcalari([s for s in satirlar if _etkin(s) == DERS], bas, bit)])

    # Boşta, kilit ekranı, "masada değil" ve tablet elenir. Gizli pencere buluta gitmez ama bilgisayar
    # kullanımıdır: sayılmazsa odak oturumunda dağılma yerine "başında değil" görünürdü.
    aktif = [s for s in satirlar if aktif_pc_mi(s) or s.get("kaynak") == GIZLI]
    sapmalar = [kirp(s["baslangic"], s["bitis"], s) for s in aktif if _etkin(s) == DERS_DEGIL]
    # Sapma sayılmayan dakikalar önce ayrılır: fark edilmemiş AFK ve başlangıç/dönüş payı
    afk_payi = _Kesisim(_afk_paylari(satirlar, bosta_esik_sn))
    baslangic_payi = _Kesisim([(a, a + BASLANGIC_PAYI_SN) for a in [bas] + [b for _, b, _ in mola_araliklari]])
    afk = kapsam.al(afk_payi.kes(sapmalar))
    hazirlik = kapsam.al(baslangic_payi.kes(sapmalar))
    distraction = kapsam.al(sapmalar)

    kararsiz = kapsam.al([kirp(s["baslangic"], s["bitis"], s) for s in aktif if _etkin(s) == BELIRSIZ])
    # Çalışma olmayan her bilgisayar satırının kalanı: boşta, kilit ekranı, kamera "masada değil"
    afk += kapsam.al([kirp(s["baslangic"], s["bitis"], s) for s in satirlar
                      if _etkin(s) != DERS and s.get("kaynak") not in ("tablet", "telefon", "manuel")])
    kayit_yok = kapsam.al([(bas, bit, None)])

    parcalar = {"mola": mola, "net_odak": net, "distraction": distraction, "hazirlik": hazirlik,
                "kararsiz": kararsiz, "afk": afk, "kayit_yok": kayit_yok}
    sureler = _tam_saniyeler({ad: sum(b - a for a, b, _ in parcalar[ad]) for ad in KALEMLER})

    sapma_listesi = _araliklari_birlestir([(a, b + BITISIK_SN) for a, b, _ in distraction])
    sapma_listesi = [(a, b - BITISIK_SN) for a, b in sapma_listesi]
    # Mola ritmi sayacını yalnızca ritim molası ya da en az onun kadar süren bir ara sıfırlar;
    # iki dakikalık bir duraklama "molaya 5 dk kaldı"yı baştan başlatmaz.
    ritim_mola_sn = (oturum.get("ritim_mola_dk") or 0) * 60
    son_mola_bitisi = max((b for m, (a, b, _) in zip(molalar, mola_araliklari, strict=True)
                           if m["neden"] == "ritim" or b - a >= ritim_mola_sn), default=bas)
    etkin_sonlar = [b for ad in ("mola", "net_odak", "distraction", "hazirlik", "kararsiz") for _, b, _ in parcalar[ad]]

    hedef = oturum.get("hedef_sn")
    net_sn, distraction_sn = sureler["net_odak"], sureler["distraction"]
    tetikleyiciler = _tetikleyiciler(distraction, adlandirici)
    return {
        "gecen_sn": sum(sureler.values()),
        **{f"{ad}_sn": sn for ad, sn in sureler.items()},
        "hedef_sn": hedef,
        "hedef_orani": round(net_sn / hedef, 4) if hedef else None,
        "sapma_sayisi": len(sapma_listesi),
        "en_uzun_sapma_sn": round(max((b - a for a, b in sapma_listesi), default=0)),
        "tetikleyiciler": tetikleyiciler[:EN_COK_TETIKLEYICI],
        **_oturum_puani(satirlar, mola_araliklari, bas, bit, net_sn, distraction_sn,
                        sureler["mola"], tetikleyiciler, adlandirici),
        # Durum makinesinin kullandığı ara değerler
        "son_etkinlik": max(etkin_sonlar, default=bas),
        "son_moladan_beri_net_sn": sum(max(0.0, b - max(a, son_mola_bitisi)) for a, b, _ in net),
        "suren_sapma": _suren_sapma(sapma_listesi, distraction, bit, adlandirici),
    }


class _Kesisim:
    """Aralık listesinin, verilen pencerelerle kesişen kısımlarını verir."""

    def __init__(self, pencereler: list[tuple[float, float]]):
        self._pencereler = _araliklari_birlestir(pencereler)

    def kes(self, araliklar: list[tuple]) -> list[tuple]:
        return [(max(a, p_bas), min(b, p_bit), ek) for a, b, ek in araliklar
                for p_bas, p_bit in self._pencereler if min(b, p_bit) > max(a, p_bas)]


def _tetikleyiciler(distraction: list[tuple], adlandirici) -> list[dict]:
    """Dikkati dağıtan uygulama/siteler, çoktan aza."""
    sureler: dict[tuple[str, str], float] = {}
    for a, b, satir in distraction:
        anahtar = adlandirici.etiket(satir)
        sureler[anahtar] = sureler.get(anahtar, 0.0) + (b - a)
    liste = [{"ad": ad, "tur": tur, "sure_sn": round(sn)} for (ad, tur), sn in sureler.items() if round(sn) > 0]
    return sorted(liste, key=lambda t: (-t["sure_sn"], t["ad"]))


def _suren_sapma(sapma_listesi, distraction, bit: float, adlandirici) -> dict | None:
    """Oturumun son anı hâlâ sapmaysa: ne zaman başladı, kaç saniyedir sürüyor, şu an hangi uygulamada."""
    if not sapma_listesi or sapma_listesi[-1][1] < bit - 0.5:
        return None
    son_parca = max(distraction, key=lambda p: p[1])
    return {"baslangic": sapma_listesi[-1][0], "sure_sn": round(bit - sapma_listesi[-1][0]),
            "ad": adlandirici.etiket(son_parca[2])[0]}


def _oturum_puani(satirlar, molalar, bas, bit, net_sn, distraction_sn, mola_sn, tetikleyiciler, adlandirici) -> dict:
    """Oturuma özel Odak Puanı: günlük formülün aynısı, iki farkla.

      1. Mola hariç 50 dakikadan kısa oturumda derin blok (25 dk) ve en uzun blok (50 dk) eşikleri
         oranla küçülür; yoksa kusursuz bir 24:50 "Dağınık" çıkardı.
      2. Sonuç net / (net + distraction) ile çarpılır; formül tek başına sondaki uzun sapmayı görmez.
    """
    if net_sn < PUAN_EN_AZ_NET_SN:
        return {"puan": None, "seviye": "", "seviye_kodu": "bos",
                "geri_bildirim": "Puan için en az 5 dakika net odak gerekiyor."}
    olcek = min(1.0, max(1.0, bit - bas - mola_sn) / BLOK_HEDEF_SN)
    birlesik_mola = _araliklari_birlestir([(a, b) for a, b, _ in molalar if b > a])
    mola_bas, mola_bit = [a for a, _ in birlesik_mola], [b for _, b in birlesik_mola]
    molasiz = [{**s, "baslangic": a, "bitis": b} for s in satirlar
               for a, b in _aralik_cikar(s["baslangic"], s["bitis"], mola_bas, mola_bit)]
    analiz = aralik_odak_hesapla(molasiz, bas, bit, adlandirici, derin_blok_esik_sn=DERIN_BLOK_ESIK_SN * olcek,
                                 blok_hedef_sn=BLOK_HEDEF_SN * olcek)
    puan = round(analiz["puan"] * net_sn / (net_sn + distraction_sn))
    kod, etiket = seviye_bul(puan)
    if tetikleyiciler and distraction_sn >= 0.2 * (net_sn + distraction_sn):
        mesaj = f"Dikkatini en çok {tetikleyiciler[0]['ad']} dağıttı; bir sonraki oturumda kapalı tutmayı dene."
    elif kod == "derin":
        mesaj = f"En uzun {analiz['en_uzun_blok_dk']} dk kesintisiz blokla temiz bir oturum."
    elif analiz["saatlik_gecis"] > 8:
        mesaj = f"Saatte {analiz['saatlik_gecis']:.0f} kez uygulama değiştirdin; tek işte kalmak puanı yükseltir."
    elif analiz["en_uzun_blok_sn"] >= BLOK_HEDEF_SN:
        mesaj = f"En uzun bloğun {analiz['en_uzun_blok_dk']} dk; oturumun kalanı daha parçalı geçti."
    else:
        mesaj = f"En uzun bloğun {analiz['en_uzun_blok_dk']} dk; molaları biraz seyrelterek blokları uzatabilirsin."
    return {"puan": puan, "seviye": etiket, "seviye_kodu": kod, "geri_bildirim": mesaj}


# =====================================================================
#  2. Durum makinesi
# =====================================================================
#
#   BOSTA --baslat--> AKTIF <--mola_ver / devam_et--> MOLA
#                       └---------- bitir -----------┴--> BITTI (karne)
#
# Durum ayrıca saklanmaz, veritabanındaki açık satırlardan okunur: açık oturum yoksa BOSTA, açık molası
# varsa MOLA, yoksa AKTIF. Bu yüzden program çökse de yarıda kalan oturum tutarsız duruma düşmez.
BOSTA, AKTIF, MOLA = "bosta", "aktif", "mola"

BIRAKILDI_SN = 90 * 60        # Bu kadar süren kesinti / AFK / mola: oturum o anda bırakılmış sayılır
NABIZ_ARALIGI_SN = 15         # `son_nabiz` bu sıklıkta yazılır
UYARI_ARASI_SN = 10 * 60      # İki distraction bildirimi arasında en az bu kadar süre
EN_UZUN_HEDEF_DK = 16 * 60
RITIMLER = {"25_5": (25, 5), "50_10": (50, 10)}


class OdakHatasi(ValueError):
    """Şu anki durumda yapılamayacak istek (örn. oturum açıkken yeniden başlatmak)."""


class OdakOturumuYoneticisi:
    """Odak oturumunu yürütür. Takip döngüsü `tik()`i, arayüz `durum()` ve düğme işlevlerini çağırır.

    Pasif takibe hiçbir şey YAZMAZ; takipçiden yalnızca "duraklatıldı mı" ve açık satır numarasını okur.
    Zaman hep parametredir; verilmezse deponun saati kullanılır.
    """

    def __init__(self, depo, takipci, ayarlar_kaynagi, adlandirici_kaynagi=None):
        self.depo = depo
        self.takipci = takipci
        self.ayarlar_kaynagi = ayarlar_kaynagi
        self.adlandirici_kaynagi = adlandirici_kaynagi or self._adlandirici
        self._adlandirici_onbellek: tuple[dict, Adlandirici] | None = None
        self._kilit = threading.RLock()
        self._bildirimler: deque[tuple[str, str]] = deque(maxlen=10)   # Tepsi yoksa birikip şişmesin
        self._onbellek: tuple[float, dict] | None = None               # (hesaplandığı an, durum)
        self._son_karne: tuple[float, dict] | None = None              # Süren oturumun son karnesi
        self._son_uyari: float | None = None
        self._biten_ritim_molasi: int | None = None                    # Bildirimi verilmiş molanın numarası
        self._yukle()
        self._son_an = self._oturum["son_nabiz"] if self._oturum else None

    def _adlandirici(self) -> Adlandirici:
        """Ayarlar değişmedikçe aynı nesne (her saniye yeniden kurulmasın)."""
        ayarlar = self.ayarlar_kaynagi()
        if self._adlandirici_onbellek is None or self._adlandirici_onbellek[0] is not ayarlar:
            self._adlandirici_onbellek = (ayarlar, Adlandirici(ayarlar))
        return self._adlandirici_onbellek[1]

    # --- veritabanı durumu ------------------------------------------------
    def _yukle(self) -> None:
        self._oturum = self.depo.acik_odak_oturumu()
        self._molalar = self.depo.odak_molalari(self._oturum["id"]) if self._oturum else []
        self._onbellek = self._son_karne = None

    def _acik_mola(self) -> dict | None:
        return next((m for m in self._molalar if m["bitis"] is None), None)

    def _durum_kodu(self) -> str:
        if self._oturum is None:
            return BOSTA
        return MOLA if self._acik_mola() else AKTIF

    def _bitir(self, zaman: float, neden: str) -> int:
        odak_id = self._oturum["id"]
        self.depo.odak_oturumu_bitir(odak_id, max(zaman, self._oturum["baslangic"]), neden)
        self._yukle()
        return odak_id

    # --- karne ------------------------------------------------------------
    def _karne(self, oturum: dict, molalar: list[dict], simdi: float) -> dict:
        son = oturum["bitis"] if oturum["bitis"] is not None else simdi
        satirlar = self.depo.oturumlari_getir(oturum["baslangic"], max(son, oturum["baslangic"]))
        ayarlar = self.ayarlar_kaynagi()
        return karne_hesapla(
            oturum, molalar, satirlar, simdi, self.adlandirici_kaynagi(),
            bosta_esik_sn=ayarlar.get("bosta", {}).get("esik_sn", 120),
            # Bitmiş oturumda da gerekir: "Bitir"e basıldığı an açık satır 5 sn'ye kadar geride olabilir.
            acik_satir_id=self.takipci.acik_oturum_id(),
        )

    def _suren_karne(self, simdi: float) -> dict:
        """Süren oturumun karnesi; tik() ile durum() aynı saniyede veritabanını iki kez okumasın."""
        if self._son_karne is None or not 0 <= simdi - self._son_karne[0] < 1.0:
            self._son_karne = (simdi, self._karne(self._oturum, self._molalar, simdi))
        return self._son_karne[1]

    def karne_getir(self, odak_id: int) -> dict | None:
        """Bitmiş (ya da süren) bir oturumun başlığı + karnesi; yoksa None."""
        oturum = self.depo.odak_oturumu_getir(odak_id)
        return self._karne_ozeti(oturum) if oturum else None

    def gecmis(self, baslangic: float, bitis: float) -> list[dict]:
        return [self._karne_ozeti(o) for o in self.depo.odak_oturumlari(baslangic, bitis)]

    def _karne_ozeti(self, oturum: dict) -> dict:
        karne = self._karne(oturum, self.depo.odak_molalari(oturum["id"]), self.depo.simdi())
        return {
            "id": oturum["id"],
            "tur": oturum["tur"],
            "proje": oturum["proje"] or "",
            "gun": self.depo.anin_gunu(oturum["baslangic"]).isoformat(),   # Başladığı çalışma günü
            "baslangic": _iso(oturum["baslangic"]),
            "bitis": _iso(oturum["bitis"]) if oturum["bitis"] is not None else None,
            "bitis_nedeni": oturum["bitis_nedeni"] or "",
            "karne": _disari(karne),
        }

    # --- takip döngüsü ----------------------------------------------------
    def tik(self, simdi: float) -> None:
        """Saniyede bir: kurtarma, unutulan oturum, ritim, hedef ve distraction bildirimi."""
        with self._kilit:
            onceki, self._son_an = self._son_an, simdi
            if self._oturum is None:
                return
            if onceki is not None and simdi - onceki > UYKU_ESIGI_SN:
                self._kesintiyi_isle(onceki, simdi)
            if self._oturum is not None:
                self._takip_durumunu_isle(simdi)
                if self._durum_kodu() == MOLA:
                    self._molayi_isle(simdi)
                else:
                    self._aktifi_isle(simdi)
            if self._oturum is not None and simdi - self._oturum["son_nabiz"] >= NABIZ_ARALIGI_SN:
                self._nabiz_yaz(simdi)

    def _nabiz_yaz(self, simdi: float) -> None:
        self.depo.odak_nabiz(self._oturum["id"], simdi)
        self._oturum["son_nabiz"] = simdi

    def _kesintiyi_isle(self, son_ayakta: float, simdi: float) -> None:
        """Uyku, çökme ya da programın kapalı kalması: `son_ayakta` anından beri kimse ölçmedi."""
        if self._durum_kodu() == MOLA:
            return   # Mola zaten sürüyor; uzunluğuna _molayi_isle bakar
        if simdi - son_ayakta >= BIRAKILDI_SN:
            self._bitir(son_ayakta, "kesinti")
        else:
            self.depo.odak_mola_ekle(self._oturum["id"], son_ayakta, simdi, "kesinti")
            self._yukle()

    def _takip_durumunu_isle(self, simdi: float) -> None:
        """Tepsiden "Takibi duraklat" denirse oturum da molaya geçer; takip açılınca sürer."""
        mola = self._acik_mola()
        if self.takipci.duraklatildi and mola is None:
            self.depo.odak_mola_ekle(self._oturum["id"], simdi, None, "takip_duraklatildi")
            self._yukle()
        elif not self.takipci.duraklatildi and mola is not None and mola["neden"] == "takip_duraklatildi" \
                and simdi - mola["baslangic"] < BIRAKILDI_SN:
            self.depo.odak_mola_bitir(self._oturum["id"], simdi)
            self._yukle()

    def _molayi_isle(self, simdi: float) -> None:
        mola = self._acik_mola()
        gecen = simdi - mola["baslangic"]
        if gecen >= BIRAKILDI_SN:
            self._bitir(mola["baslangic"], "uzun_mola")
        elif mola["neden"] == "ritim" and gecen >= self._oturum["ritim_mola_dk"] * 60 \
                and self._biten_ritim_molasi != mola["id"]:
            self._biten_ritim_molasi = mola["id"]
            self._bildirimler.append(("Heatmap · Mola bitti!", "Hazır olduğunda oturuma devam et."))

    def _aktifi_isle(self, simdi: float) -> None:
        oturum = self._oturum
        karne = self._suren_karne(simdi)
        if simdi - karne["son_etkinlik"] >= BIRAKILDI_SN:
            self._bitir(karne["son_etkinlik"], "afk")
            return

        if oturum["hedef_sn"] and karne["net_odak_sn"] >= oturum["hedef_sn"] and oturum["hedef_bildirildi"] is None:
            self.depo.odak_hedef_bildirildi(oturum["id"], simdi)
            oturum["hedef_bildirildi"] = simdi
            self._bildirimler.append(("Heatmap · Oturum hedefi tamam!",
                                      f"{sure_kisa(oturum['hedef_sn'])} net odağa ulaştın. Oturum sen bitirene kadar sürer."))

        self._sapma_uyarisi(karne["suren_sapma"], simdi)

        if oturum["ritim_odak_dk"] and karne["son_moladan_beri_net_sn"] >= oturum["ritim_odak_dk"] * 60:
            self.depo.odak_mola_ekle(oturum["id"], simdi, None, "ritim")
            self._yukle()
            self._bildirimler.append(("Heatmap · Mola zamanı!", f"{oturum['ritim_odak_dk']} dk net odak tamamlandı. "
                                                                f"{oturum['ritim_mola_dk']} dk mola başladı."))

    def _sapma_uyarisi(self, sapma: dict | None, simdi: float) -> None:
        ayar = self.ayarlar_kaynagi().get("odak", {})
        if sapma is None or not ayar.get("distraction_bildirim", True):
            return
        if sapma["sure_sn"] < max(1, ayar.get("distraction_bildirim_dk", 2)) * 60:
            return
        if self._son_uyari is not None and simdi - self._son_uyari < UYARI_ARASI_SN:
            return
        self._son_uyari = simdi
        self._bildirimler.append(("Heatmap · Dikkatin dağıldı mı?",
                                  f"{sure_kisa(sapma['sure_sn'])} süredir {sapma['ad']} açık. Oturumun seni bekliyor."))

    def bildirimleri_al(self) -> list[tuple[str, str]]:
        with self._kilit:
            liste = list(self._bildirimler)
            self._bildirimler.clear()
            return liste

    def kapat(self, simdi: float) -> None:
        """Program düzgün kapanırken: oturum BİTMEZ, yalnızca son ayakta anı yazılır (açılınca kurtarılır)."""
        with self._kilit:
            if self._oturum is None:
                return
            if self._son_an is not None and simdi - self._son_an > UYKU_ESIGI_SN:
                self._kesintiyi_isle(self._son_an, simdi)
            self._son_an = simdi
            if self._oturum is not None:
                self._nabiz_yaz(simdi)

    # --- kullanıcı düğmeleri ----------------------------------------------
    def baslatilabilir_olmali(self, simdi: float | None = None) -> None:
        """Yeni oturum açılamayacaksa OdakHatasi verir."""
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            self.tik(simdi)
            if self._oturum is not None:
                raise OdakHatasi("Zaten süren bir odak oturumu var.")
            self._takip_acik_olmali()

    def baslat(self, tur: str = "acik", hedef_dk: int | None = None, ritim: tuple[int, int] | None = None,
               proje: str | None = None, simdi: float | None = None) -> dict:
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            self.baslatilabilir_olmali(simdi)
            if tur not in ("hedefli", "acik"):
                raise OdakHatasi("Oturum türü 'hedefli' ya da 'acik' olmalı.")
            if tur == "hedefli" and not (hedef_dk and 1 <= hedef_dk <= EN_UZUN_HEDEF_DK):
                raise OdakHatasi(f"Hedef 1 ile {EN_UZUN_HEDEF_DK} dakika arasında olmalı.")
            if ritim is not None and not (1 <= ritim[0] <= 240 and 1 <= ritim[1] <= 120):
                raise OdakHatasi("Ritim: odak 1-240 dk, mola 1-120 dk olmalı.")
            ritim_odak, ritim_mola = ritim or (None, None)
            self.depo.odak_oturumu_baslat(simdi, tur, hedef_dk * 60 if tur == "hedefli" else None,
                                          ritim_odak, ritim_mola, proje)
            self._son_uyari = None
            self._yukle()
            return self.durum(simdi)

    def mola_ver(self, simdi: float | None = None) -> dict:
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            self._acik_olmali(simdi)
            if self._durum_kodu() == MOLA:
                raise OdakHatasi("Oturum zaten molada.")
            self.depo.odak_mola_ekle(self._oturum["id"], simdi, None, "kullanici")
            self._yukle()
            return self.durum(simdi)

    def devam_et(self, simdi: float | None = None) -> dict:
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            self._acik_olmali(simdi)
            if self._durum_kodu() != MOLA:
                raise OdakHatasi("Oturum molada değil.")
            self._takip_acik_olmali()
            self.depo.odak_mola_bitir(self._oturum["id"], simdi)
            self._yukle()
            return self.durum(simdi)

    def bitir(self, simdi: float | None = None) -> dict:
        """Oturumu bitirir ve karnesini döndürür."""
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            self._acik_olmali(simdi)
            return self.karne_getir(self._bitir(simdi, "kullanici"))

    def _acik_olmali(self, simdi: float) -> None:
        self.tik(simdi)   # Uykudan hemen sonra basıldıysa önce kesinti işlensin
        if self._oturum is None:
            raise OdakHatasi("Süren bir odak oturumu yok.")

    def _takip_acik_olmali(self) -> None:
        if self.takipci.duraklatildi:
            raise OdakHatasi("Takip duraklatılmış. Önce takibi devam ettir.")

    # --- arayüz -----------------------------------------------------------
    def durum(self, simdi: float | None = None) -> dict:
        """Arayüzün göstereceği özet. Mini sayaç saniyede 4 kez sorduğu için 1 sn önbellekli."""
        simdi = self.depo.simdi() if simdi is None else simdi
        with self._kilit:
            if self._onbellek is not None and 0 <= simdi - self._onbellek[0] < 1.0:
                return self._onbellek[1]
            sonuc = self._durum_hesapla(simdi)
            self._onbellek = (simdi, sonuc)
            return sonuc

    def _durum_hesapla(self, simdi: float) -> dict:
        kod = self._durum_kodu()
        if kod == BOSTA:
            return {"durum": BOSTA}
        oturum, mola = self._oturum, self._acik_mola()
        karne = self._suren_karne(simdi)
        ritim = None
        if oturum["ritim_odak_dk"]:
            ritim = {"odak_dk": oturum["ritim_odak_dk"], "mola_dk": oturum["ritim_mola_dk"],
                     "tamamlanan_tur": sum(1 for m in self._molalar if m["neden"] == "ritim"),
                     "molaya_kalan_sn": max(0, round(oturum["ritim_odak_dk"] * 60 - karne["son_moladan_beri_net_sn"]))}
        mola_ozeti = None
        if mola is not None:
            gecen = max(0, round(simdi - mola["baslangic"]))
            kalan = max(0, oturum["ritim_mola_dk"] * 60 - gecen) if mola["neden"] == "ritim" else None
            mola_ozeti = {"neden": mola["neden"], "sure_sn": gecen, "kalan_sn": kalan}
        return {
            "durum": kod,
            "id": oturum["id"],
            "tur": oturum["tur"],
            "proje": oturum["proje"] or "",
            "baslangic": _iso(oturum["baslangic"]),
            "ritim": ritim,
            "mola": mola_ozeti,
            "suren_sapma": None if karne["suren_sapma"] is None or mola is not None else
            {"sure_sn": karne["suren_sapma"]["sure_sn"], "ad": karne["suren_sapma"]["ad"]},
            "karne": _disari(karne),
        }


def _iso(zaman: float) -> str:
    return datetime.fromtimestamp(zaman).isoformat(timespec="seconds")


def _disari(karne: dict) -> dict:
    """Karnenin arayüze giden kısmı (durum makinesinin ara değerleri hariç)."""
    return {ad: deger for ad, deger in karne.items()
            if ad not in ("son_etkinlik", "son_moladan_beri_net_sn", "suren_sapma")}
