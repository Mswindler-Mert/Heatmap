"""Özet yardımcıları: okunabilir adlar ve seri (üst üste gün) hesabı.

Veritabanında süreç adları ("Code.exe") ve ham sekme başlıkları durur.
Dökümde ve paylaşım kartında bunların yerine okunabilir adlar gösteririz:
    Code.exe                      -> "VS Code"      (ayar dosyası: [adlar])
    "... - YouTube" başlıklı sekme -> "YouTube"     (ayar dosyası: [siteler])
"""

import calendar
import re
from datetime import date, timedelta

from heatmap.dedektorler.baslik import alan_eslesir_mi, son_gecis_yeri
from heatmap.depo import MOBIL_KAYNAKLARI
from heatmap.proje import ETIKETSIZ_PROJE
from heatmap.sinyal import GIZLI, GIZLI_ADI

GUN_ADLARI = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
DIGER_WEB = "Diğer web"
DIGER_KATEGORI = "Diğer"
BILGISAYAR_DISI = "Bilgisayar dışı"


class Adlandirici:
    """Bir oturumu dökümde görünecek ada çevirir."""

    def __init__(self, ayarlar: dict):
        # Süreç adı karşılaştırması büyük/küçük harfe duyarsız olsun.
        self._adlar = {surec.lower(): ad for surec, ad in ayarlar.get("adlar", {}).items()}
        # {"YouTube": ["YouTube"], "claude.ai": ["Claude"], ...}
        self._siteler = ayarlar.get("siteler", {})
        # Görünen ad -> kategori, örn. {"vs code": "Kod", "youtube": "Video ve kurs"}
        self._kategori = {ad.lower(): kategori
                          for kategori, adlar in ayarlar.get("kategoriler", {}).items() for ad in adlar}

    def kategori(self, gorunen_ad: str) -> str:
        """'VS Code' -> 'Kod'. Hiçbir kategoride yoksa 'Diğer'."""
        return self._kategori.get(gorunen_ad.lower(), DIGER_KATEGORI)

    def kategorilere_grupla(self, dokum: list[dict]) -> list[dict]:
        """Uygulama/site dökümünü kategorilere toplar, çoktan aza.

        Girdi : [{"ad": "VS Code", "sure_sn": 5400, ...}, ...]
        Çıktı : [{"ad": "Kod", "tur": "kategori", "sure_sn": 5400, "icerik": ["VS Code", ...]}, ...]
        """
        gruplar: dict[str, dict] = {}
        for u in dokum:  # dokum zaten çoktan aza sıralı; içerik de öyle kalır
            kat = self.kategori(u["ad"])
            grup = gruplar.setdefault(kat, {"ad": kat, "tur": "kategori", "sure_sn": 0, "icerik": []})
            grup["sure_sn"] += u["sure_sn"]
            grup["icerik"].append(u["ad"])
        return sorted(gruplar.values(), key=lambda g: g["sure_sn"], reverse=True)

    def uygulama_adi(self, surec: str) -> str:
        """'Code.exe' -> 'VS Code'. Eşleme yoksa sadece '.exe' uzantısı atılır."""
        if not surec:
            return BILGISAYAR_DISI
        ad = self._adlar.get(surec.lower())
        if ad:
            return ad
        return re.sub(r"\.exe$", "", surec, flags=re.IGNORECASE)

    def site_adi(self, baslik: str) -> str:
        """Sekme başlığından site adını çıkarır; tanınmıyorsa 'Diğer web'.

        Site adı başlığın genellikle SONUNDA yer alır ("Video adı - YouTube").
        Bu yüzden birden çok site kelimesi geçiyorsa başlıkta en sonda geçeni
        seçiyoruz: "GitHub Tutorial - YouTube" -> YouTube.
        """
        en_iyi_site, en_iyi_yer = DIGER_WEB, -1
        for site, kelimeler in self._siteler.items():
            for kelime in kelimeler:
                yer = son_gecis_yeri(baslik, kelime)
                if yer > en_iyi_yer:
                    en_iyi_site, en_iyi_yer = site, yer
        return en_iyi_site

    def alan_adindan_site(self, alan_adi: str) -> str:
        """'www.youtube.com' -> 'YouTube' ([siteler] içinde nokta içeren öğelerle eşleşirse),
        eşleşmezse site adının kendisi ('geeksforgeeks.org')."""
        for site, kelimeler in self._siteler.items():
            if any("." in k and alan_eslesir_mi(alan_adi, k) for k in kelimeler):
                return site
        return alan_adi

    def etiket(self, oturum: dict) -> tuple[str, str]:
        """Bir oturum satırı için (görünen ad, tür) döndürür. Tür: 'site' ya da 'uygulama'.

        DİKKAT (gizlilik): Buradan dönen ad asla sekme başlığının kendisi değildir;
        yalnızca ayar dosyasındaki site/uygulama adlarından biridir.
        """
        if oturum.get("kaynak") == GIZLI:
            return GIZLI_ADI, "uygulama"
        if oturum.get("kaynak") == "baslik":  # Tarayıcı oturumu
            if oturum.get("alan_adi"):  # Eklenti site adını bildirmişse en güvenilir bilgi o
                return self.alan_adindan_site(oturum["alan_adi"]), "site"
            return self.site_adi(oturum.get("baslik") or ""), "site"
        return self.uygulama_adi(oturum.get("uygulama") or ""), "uygulama"


def zaman_cizelgesi(depo, adlandirici: "Adlandirici", gun: date) -> dict:
    """Bir günün saat saat şeridi için oturum parçaları (gece yarısını geçenler o güne kırpılır).

    Her parça: başlangıç/bitiş (günün başından itibaren dakika), geçerli hüküm, okunabilir ad.
    GİZLİLİK: pencere/sekme başlığı DÖNMEZ; yalnızca uygulama/site adı.
    """
    gun_bas, gun_bit = depo.gun_araligi(gun)
    # Dakikalar saat sınırından sayılır: gece taşan günün şeridi 24 saati aşar (en çok 27), ertesi
    # günün şeridi ise boş başlar.
    serit_bas, serit_bit = depo.saat_araligi(gun)
    parcalar = []
    toplamlar = {"ders": 0.0, "ders_degil": 0.0, "belirsiz": 0.0}
    for o in reversed(depo.oturumlari_getir(gun_bas, gun_bit)):  # eskiden yeniye
        bas, bit = max(o["baslangic"], gun_bas), min(o["bitis"], gun_bit)
        if bit - bas < 1:
            continue  # 1 saniyeden kısa parçalar çizilmez
        hukum = o["duzeltme"] or o["hukum"]
        if o["kaynak"] == "bosta":
            ad, tur = "Bilgisayar başında değil", "bosta"
        elif o["kaynak"] in ("pencere", "baslik", GIZLI):
            ad, tur = adlandirici.etiket(o)
        else:
            ad, tur = adlandirici.uygulama_adi(o["uygulama"] or ""), "uygulama"
        parca = {
            "id": o["id"],
            "bas_dk": round((bas - serit_bas) / 60, 2),
            "bit_dk": round((bit - serit_bas) / 60, 2),
            "sure_sn": round(bit - bas),
            "hukum": hukum,
            "ad": ad,
            "tur": tur,
            "kaynak": o["kaynak"],
            "duzeltildi": bool(o["duzeltme"]),
        }
        # Mobil oturumlarda yalnızca cihaz adı (aciklama) eklenir; masaüstü başlık/açıklama ASLA dönmez.
        if o["kaynak"] in MOBIL_KAYNAKLARI:
            parca["cihaz"] = o.get("aciklama") or ""
        parcalar.append(parca)
        if hukum != "ders":
            toplamlar[hukum] = toplamlar.get(hukum, 0.0) + (bit - bas)
    # Çalışma toplamı birleşik aralık hesabıdır: bilgisayar + tablet çakışan dakikalar iki kez sayılmaz.
    toplamlar["ders"] = depo.ders_suresi(gun_bas, gun_bit)
    return {
        "tarih": gun.isoformat(),
        # Şeridin 0. dakikası günün başıdır; eksen etiketleri (dk + gun_baslangici_dk) % 1440 ile yazılır.
        "gun_baslangici_dk": depo.gun_baslangici_dk,
        "uzunluk_dk": round(max(gun_bit, serit_bit) / 60 - serit_bas / 60, 2),
        "parcalar": parcalar,
        "toplam_sn": {k: round(v) for k, v in toplamlar.items()},
    }


def _seri_say_geriye(gunler: list[dict], hedef_sn: int, bugun_muaf: bool = True) -> tuple[int, bool]:
    """Artan sıralı gün listesinden sondan geriye doğru kesintisiz hedef günlerini sayar.

    Döndürür: (seri_gun, pencere_basina_dayandi_mi).
    """
    if hedef_sn <= 0 or not gunler:
        return 0, False
    seri = 0
    for sira, gun in enumerate(reversed(gunler)):
        if gun["ders_sn"] >= hedef_sn:
            seri += 1
        elif bugun_muaf and sira == 0:  # sira 0 = bugün; bugün henüz bitmedi, seriyi bozmaz
            continue
        else:
            return seri, False
    return seri, True


def seri_hesapla(depo, hedef_sn: int, bugun: date, bugun_muaf: bool = True) -> int:
    """Günlük hedefe üst üste kaç gündür ulaşıldığını sayar.

    Bugün hedefe henüz ulaşılmadıysa seri bozulmuş sayılmaz (gün daha bitmedi);
    dünden geriye doğru sayılır. 365 günü aşan serilerde pencere geriye doğru genişletilir.
    """
    if hedef_sn <= 0:
        return 0
    toplam = 0
    pencere_sonu = bugun
    muaf = bugun_muaf
    while True:
        pencere_basi = pencere_sonu - timedelta(days=365)
        gunler = depo.gunluk_sureler(pencere_basi, pencere_sonu)
        parca, dayandi = _seri_say_geriye(gunler, hedef_sn, bugun_muaf=muaf)
        toplam += parca
        if not dayandi or parca == 0:
            break
        pencere_sonu = pencere_basi - timedelta(days=1)
        muaf = False
    return toplam


def en_uzun_seri(gunler: list[dict], hedef_sn: int) -> int:
    """Verilen gün listesinde hedefe üst üste ulaşılan en uzun gün sayısı."""
    if hedef_sn <= 0:
        return 0
    en_uzun = simdiki = 0
    for gun in gunler:
        simdiki = simdiki + 1 if gun["ders_sn"] >= hedef_sn else 0
        en_uzun = max(en_uzun, simdiki)
    return en_uzun


def seri_ozeti(depo, hedef_sn: int, bugun: date) -> dict:
    """Mevcut seri, son 12 aydaki en uzun seri ve bu ay hedeflenen/tamamlanan gün oranı."""
    ay_bas = bugun.replace(day=1)
    ay_toplam_gun = calendar.monthrange(bugun.year, bugun.month)[1]
    yillik_bas = bugun - timedelta(days=365)
    gunler = depo.gunluk_sureler(min(yillik_bas, ay_bas), bugun)
    yillik_bas_str = yillik_bas.isoformat()
    ay_bas_str = ay_bas.isoformat()
    yillik_gunler = [g for g in gunler if g["tarih"] >= yillik_bas_str]
    ay_gunler = [g for g in gunler if g["tarih"] >= ay_bas_str]

    mevcut, dayandi = _seri_say_geriye(yillik_gunler, hedef_sn, bugun_muaf=True)
    if dayandi and mevcut > 0:
        mevcut += seri_hesapla(depo, hedef_sn, yillik_bas - timedelta(days=1), bugun_muaf=False)

    en_uzun = max(en_uzun_seri(yillik_gunler, hedef_sn), mevcut)
    bugun_sn = ay_gunler[-1]["ders_sn"] if ay_gunler else 0
    hedeflenen_gun = bugun.day
    tamamlanan_gun = sum(1 for g in ay_gunler if hedef_sn > 0 and g["ders_sn"] >= hedef_sn)
    oran = round(tamamlanan_gun / hedeflenen_gun, 3) if (hedef_sn > 0 and hedeflenen_gun > 0) else 0.0

    return {
        "hedef_sn": hedef_sn,
        "seri_gun": mevcut,
        "mevcut_seri": mevcut,
        "en_uzun_seri": en_uzun,
        "bugun_sn": bugun_sn,
        "bugun_hedefe_ulasildi": bool(hedef_sn) and bugun_sn >= hedef_sn,
        "bu_ay": {
            "baslangic": ay_bas_str,
            "bugun": bugun.isoformat(),
            "hedeflenen_gun": hedeflenen_gun,
            "ay_toplam_gun": ay_toplam_gun,
            "tamamlanan_gun": tamamlanan_gun,
            "oran": oran,
        },
    }


def seviye(sure_sn: int, hedef_sn: int) -> int:
    """Isı haritasındaki renk koyuluğu: 0 (hiç) ... 4 (hedef tuttu).

    Hedef varsa seviyeler hedefe göre: 1 = hedefin üçte birinden az,
    2 = üçte ikisinden az, 3 = hedefe yakın, 4 = hedef tuttu.
    Hedef yoksa sabit eşikler: 30 dk, 1 sa, 2 sa.
    """
    if sure_sn <= 0:
        return 0
    if hedef_sn > 0:
        oran = sure_sn / hedef_sn
        return 1 if oran < 1 / 3 else 2 if oran < 2 / 3 else 3 if oran < 1 else 4
    return 1 if sure_sn < 1800 else 2 if sure_sn < 3600 else 3 if sure_sn < 7200 else 4


def isi_haritasi(depo, hedef_sn: int, bugun: date, hafta_sayisi: int = 53) -> dict:
    """GitHub katkı grafiği gibi ısı haritası verisi.

    Izgara Pazartesi'den başlayan `hafta_sayisi` haftadan oluşur ve bugünün haftasıyla
    biter. Her gün: tarih, süre, seviye (0-4); bugünden sonraki günler `gelecek=True`.
    """
    bu_pazartesi = bugun - timedelta(days=bugun.weekday())
    ilk_gun = bu_pazartesi - timedelta(weeks=hafta_sayisi - 1)
    son_gun = bu_pazartesi + timedelta(days=6)
    gecmis = depo.gunluk_sureler(ilk_gun, bugun)

    gunler = []
    for kayit in gecmis:
        gunler.append({**kayit, "seviye": seviye(kayit["ders_sn"], hedef_sn), "gelecek": False})
    gun = bugun + timedelta(days=1)
    while gun <= son_gun:  # Bu haftanın kalan günleri (ızgara tam olsun diye)
        gunler.append({"tarih": gun.isoformat(), "ders_sn": 0, "seviye": 0, "gelecek": True})
        gun += timedelta(days=1)

    aktif = [g for g in gecmis if g["ders_sn"] > 0]
    toplam = sum(g["ders_sn"] for g in gecmis)
    return {
        "baslangic": ilk_gun.isoformat(),
        "bitis": son_gun.isoformat(),
        "hedef_sn": hedef_sn,
        "gunler": gunler,
        "toplam_sn": toplam,
        "aktif_gun": len(aktif),
        "hedef_gunu": sum(1 for g in gecmis if hedef_sn and g["ders_sn"] >= hedef_sn),
        "en_uzun_seri": en_uzun_seri(gecmis, hedef_sn),
        "simdiki_seri": seri_hesapla(depo, hedef_sn, bugun),
        "aktif_gun_ortalamasi_sn": round(toplam / len(aktif)) if aktif else 0,
    }


def verimli_saatler(depo, bugun: date, gun_sayisi: int = 30) -> dict:
    """Son `gun_sayisi` günde hangi saatlerde daha çok çalışıldığını çıkarır (0..23)."""
    ilk_gun = bugun - timedelta(days=max(0, gun_sayisi - 1))
    saatler = depo.saatlik_dagilim(ilk_gun, bugun)
    toplam = sum(s["ders_sn"] for s in saatler)
    en_cok = max((s["ders_sn"] for s in saatler), default=0)

    for s in saatler:
        s["oran"] = round(s["ders_sn"] / en_cok, 3) if en_cok else 0.0

    en_verimli_saat = max(saatler, key=lambda s: s["ders_sn"])["saat"] if en_cok > 0 else None

    # Günün 4 zaman diliminden hangisinde daha çok çalışma var?
    dilimler = [
        ("Sabah (06:00–12:00)", range(6, 12)),
        ("Öğleden sonra (12:00–18:00)", range(12, 18)),
        ("Akşam (18:00–22:00)", range(18, 22)),
        ("Gece (22:00–06:00)", [22, 23, 0, 1, 2, 3, 4, 5]),
    ]
    dilim_toplamlari = [(ad, sum(saatler[h]["ders_sn"] for h in aral)) for ad, aral in dilimler]
    en_iyi_dilim = max(dilim_toplamlari, key=lambda d: d[1])[0] if toplam > 0 else None

    return {
        "gun_sayisi": gun_sayisi,
        "baslangic": ilk_gun.isoformat(),
        "bitis": bugun.isoformat(),
        "toplam_sn": toplam,
        "en_verimli_saat": en_verimli_saat,
        "en_verimli_dilim": en_iyi_dilim,
        "saatler": saatler,
    }


def _matris_seviye(sure_sn: int, en_cok: int) -> int:
    """Saat × Gün matrisi için 0..4 yoğunluk seviyesi (maksimum hücreye göre)."""
    if sure_sn <= 0 or en_cok <= 0:
        return 0
    oran = sure_sn / en_cok
    return 1 if oran < 0.25 else 2 if oran < 0.5 else 3 if oran < 0.75 else 4


def saat_gun_matrisi(depo, bugun: date, gun_sayisi: int = 30) -> dict:
    """Son `gun_sayisi` günde haftanın günleri (Pzt..Paz) × 2'şer saatlik dilimler odak matrisi.

    Ek olarak 24 saat üzerinden en yoğun 2 saatlik çalışma aralığını (örn. '21:00–23:00')
    ve en verimli günü özetler.
    """
    ilk_gun = bugun - timedelta(days=max(0, gun_sayisi - 1))
    ham = depo.gun_saat_matrisi(ilk_gun, bugun)  # 7 × 24

    # 2'şer saatlik 12 dilim: 00–02, 02–04, ..., 22–24
    iki_saatlik_ham = [
        [ham[g][s] + ham[g][s + 1] for s in range(0, 24, 2)]
        for g in range(7)
    ]
    en_cok_hucre = max((sn for satir in iki_saatlik_ham for sn in satir), default=0)
    toplam = sum(sn for satir in iki_saatlik_ham for sn in satir)

    satirlar = []
    en_yogun_hucre = None
    for g in range(7):
        dilimler = []
        gun_toplam = 0
        for d_idx, bas_saat in enumerate(range(0, 24, 2)):
            sure_sn = iki_saatlik_ham[g][d_idx]
            gun_toplam += sure_sn
            etiket = f"{bas_saat:02d}:00–{bas_saat + 2:02d}:00"
            hucre = {
                "bas_saat": bas_saat,
                "bit_saat": bas_saat + 2,
                "etiket": etiket,
                "ders_sn": sure_sn,
                "seviye": _matris_seviye(sure_sn, en_cok_hucre),
            }
            dilimler.append(hucre)
            if sure_sn > 0 and (en_yogun_hucre is None or sure_sn > en_yogun_hucre["ders_sn"]):
                en_yogun_hucre = {"gun_adi": GUN_ADLARI[g], "aralik": etiket, "ders_sn": sure_sn}
        satirlar.append({
            "gun_indeks": g,
            "gun_adi": GUN_ADLARI[g],
            "toplam_sn": gun_toplam,
            "dilimler": dilimler,
        })

    # En verimli çalışma aralığı (tüm günler toplamında ardışık 2 saatlik pencere, ör. 21:00–23:00)
    saatlik_toplam = [sum(ham[g][s] for g in range(7)) for s in range(24)]
    en_verimli_aralik = None
    if toplam > 0:
        en_iyi_pencere = max(
            range(24),
            key=lambda s: saatlik_toplam[s] + saatlik_toplam[(s + 1) % 24],
        )
        pencere_sn = saatlik_toplam[en_iyi_pencere] + saatlik_toplam[(en_iyi_pencere + 1) % 24]
        bit_saat = (en_iyi_pencere + 2) % 24
        en_verimli_aralik = {
            "bas_saat": en_iyi_pencere,
            "bit_saat": bit_saat,
            "etiket": f"{en_iyi_pencere:02d}:00–{bit_saat:02d}:00",
            "ders_sn": pencere_sn,
        }

    en_verimli_gun = (
        max(satirlar, key=lambda r: r["toplam_sn"])["gun_adi"]
        if toplam > 0 else None
    )

    return {
        "gun_sayisi": gun_sayisi,
        "baslangic": ilk_gun.isoformat(),
        "bitis": bugun.isoformat(),
        "toplam_sn": toplam,
        "en_verimli_aralik": en_verimli_aralik,
        "en_verimli_gun": en_verimli_gun,
        "en_yogun_hucre": en_yogun_hucre,
        "satirlar": satirlar,
    }


def proje_hedef_ozeti(depo, bugun: date) -> list[dict]:
    """Kayıtlı ders/proje etiketlerinin haftalık hedef ilerlemesi ve sınav/teslim geri sayımı."""
    pazartesi = bugun - timedelta(days=bugun.weekday())
    pazar = pazartesi + timedelta(days=6)
    bas, _ = depo.gun_araligi(pazartesi)
    _, bit = depo.gun_araligi(pazar)

    haftalik_sureler: dict[str, int] = {}
    for kayit in depo.proje_dokumu(bas, bit):
        anahtar = kayit["ad"].lower()
        haftalik_sureler[anahtar] = haftalik_sureler.get(anahtar, 0) + kayit["sure_sn"]

    sonuc = []
    for etiket in depo.proje_etiket_detaylari():
        hedef_dk = etiket.get("haftalik_hedef_dk")
        hedef_sn = int(hedef_dk) * 60 if hedef_dk and hedef_dk > 0 else 0
        bu_hafta_sn = haftalik_sureler.get(etiket["ad"].lower(), 0)
        teslim = etiket.get("teslim_tarihi") or None
        kalan_gun = None
        if teslim:
            try:
                kalan_gun = (date.fromisoformat(teslim) - bugun).days
            except ValueError:
                teslim = None
        sonuc.append({
            "ad": etiket["ad"],
            "haftalik_hedef_dk": int(hedef_dk) if hedef_sn > 0 else None,
            "haftalik_hedef_sn": hedef_sn,
            "bu_hafta_sn": bu_hafta_sn,
            "ilerleme_orani": round(bu_hafta_sn / hedef_sn, 3) if hedef_sn > 0 else None,
            "hedef_tamam": bool(hedef_sn > 0 and bu_hafta_sn >= hedef_sn),
            "teslim_tarihi": teslim,
            "kalan_gun": kalan_gun,
        })
    return sonuc


def _tek_hafta_ozeti(depo, ilk_gun: date, son_gun: date) -> dict:
    bas, _ = depo.gun_araligi(ilk_gun)
    _, bit = depo.gun_araligi(son_gun)
    toplam_sn = round(depo.ders_suresi(bas, bit))
    en_uzun_blok_sn = depo.en_uzun_ders_blogu(bas, bit)
    projeler = [p for p in depo.proje_dokumu(bas, bit) if p["ad"] != ETIKETSIZ_PROJE and p["sure_sn"] > 0]
    en_aktif = {"ad": projeler[0]["ad"], "sure_sn": projeler[0]["sure_sn"]} if projeler else None
    return {
        "baslangic": ilk_gun.isoformat(),
        "bitis": son_gun.isoformat(),
        "toplam_sn": toplam_sn,
        "en_uzun_blok_sn": en_uzun_blok_sn,
        "en_aktif_proje": en_aktif,
    }


def haftalik_kiyaslama(depo, bugun: date) -> dict:
    """Bu hafta (Pzt-Paz) ile geçen haftanın toplam süre, en uzun odak bloğu ve en aktif proje kıyası.

    fark_sn / degisim_yuzde geçen haftanın TAMAMIYLA, ayni_gun_* alanları aynı güne kadarki kısmıyla
    kıyaslar. Arayüz ikincisini gösterir: hafta bitmeden hep geride görünmek yanıltıcıydı.
    """
    bu_pazartesi = bugun - timedelta(days=bugun.weekday())
    bu_pazar = bu_pazartesi + timedelta(days=6)
    gecen_pazartesi = bu_pazartesi - timedelta(days=7)
    gecen_pazar = bu_pazartesi - timedelta(days=1)

    bu = _tek_hafta_ozeti(depo, bu_pazartesi, bu_pazar)
    gecen = _tek_hafta_ozeti(depo, gecen_pazartesi, gecen_pazar)
    fark_sn = bu["toplam_sn"] - gecen["toplam_sn"]
    if gecen["toplam_sn"] > 0:
        degisim_yuzde: int | None = round(fark_sn / gecen["toplam_sn"] * 100)
    elif bu["toplam_sn"] == 0:
        degisim_yuzde = 0
    else:
        degisim_yuzde = None

    gecen_bas, _ = depo.gun_araligi(gecen_pazartesi)
    _, gecen_bit = depo.gun_araligi(bugun - timedelta(days=7))
    gecen_ayni_gun_sn = round(depo.ders_suresi(gecen_bas, gecen_bit))
    ayni_gun_fark_sn = bu["toplam_sn"] - gecen_ayni_gun_sn

    return {
        "bu_hafta": bu,
        "gecen_hafta": gecen,
        "gecen_ayni_gun_sn": gecen_ayni_gun_sn,
        "ayni_gun_fark_sn": ayni_gun_fark_sn,
        "ayni_gun_degisim_yuzde": (round(ayni_gun_fark_sn / gecen_ayni_gun_sn * 100) if gecen_ayni_gun_sn
                                   else None if bu["toplam_sn"] else 0),
        "fark_sn": fark_sn,
        "degisim_yuzde": degisim_yuzde,
        "blok_fark_sn": bu["en_uzun_blok_sn"] - gecen["en_uzun_blok_sn"],
    }
