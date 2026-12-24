"""Odak Oturumu: kullanıcının bilerek başlattığı, sonunda karnesi çıkan çalışma oturumu.

İKİ PARÇA:
  1. karne_hesapla()          : saf hesap. Oturumun zaman aralığına bakıp süreleri kalemlere böler.
  2. OdakOturumuYoneticisi    : durum makinesi (BOSTA -> AKTIF <-> MOLA -> BITTI), kurtarma, bildirim.

ANA FİKİR: Distraction için ayrı kayıt TUTULMAZ. Pasif takip (takipci.py) her şeyi zaten `oturumlar`
tablosuna yazıyor; karne o satırları okur. Böylece çift sayım olmaz, kural motorunun / eklentinin /
tahmin modelinin kararları aynen kullanılır ve sonradan yapılan düzeltmeler karneye de yansır.

GİZLİLİK: Karnede pencere/sekme başlığı ASLA yer almaz; yalnızca `Adlandirici.etiket()` adları vardır.
"""

from heatmap.depo import _aralik_cikar, _araliklari_birlestir, ders_parcalari
from heatmap.odak import BLOK_HEDEF_SN, DERIN_BLOK_ESIK_SN, aralik_odak_hesapla, seviye_bul
from heatmap.sinyal import BELIRSIZ, DERS, DERS_DEGIL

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
        alinan = [(p_bas, p_bit, ek) for bas, bit, ek in istenen if bit > bas
                  for p_bas, p_bit in _aralik_cikar(bas, bit, baslar, bitler)]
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

    aktif = [s for s in satirlar if aktif_pc_mi(s)]   # Boşta, kilit ekranı, "masada değil" ve tablet elenir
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
    son_mola_bitisi = max((b for _, b, _ in mola_araliklari), default=bas)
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
    else:
        mesaj = f"En uzun bloğun {analiz['en_uzun_blok_dk']} dk; molaları biraz seyrelterek blokları uzatabilirsin."
    return {"puan": puan, "seviye": etiket, "seviye_kodu": kod, "geri_bildirim": mesaj}
