"""Odak Puanı (0-100) ve Derin Çalışma analitiği: günlük puan ile oturum karnesinin ortak çekirdeği.

Saf hesaptır; zaman dışarıdan verilir. Kullanıcının başlattığı oturumlar: heatmap/odak_oturumu.py
"""

from datetime import date, datetime, time as dt_time

from heatmap import gun as gun_modulu
from heatmap.depo import ders_parcalari
from heatmap.ozet import Adlandirici
from heatmap.sinyal import DERS, GIZLI

DERIN_BLOK_ESIK_SN = 25 * 60     # >= 25 dk kesintisiz çalışma derin odak bloğu sayılır
MIKRO_BOSLUK_SN = 2 * 60         # <= 2 dk mikro geçiş boşlukları aynı bloğa birleştirilir
BLOK_HEDEF_SN = 50 * 60          # En uzun blok bu uzunluğa ulaşınca blok puanı tam olur
GECIS_PENCERE_SN = 15 * 60       # Ardışık oturumlar arası bu süreden büyük boşluk yeni oturum sayılır


def _oturum_etiketi(oturum: dict, adlandirici: Adlandirici | None) -> tuple[str, str]:
    """Bağlam değişimi sayımı için oturumun (görünen_ad, kategori) ikilisini döndürür."""
    kaynak = oturum.get("kaynak") or ""
    if adlandirici is not None:
        if kaynak in ("pencere", "baslik", GIZLI):
            ad, _ = adlandirici.etiket(oturum)
        else:
            ad = adlandirici.uygulama_adi(oturum.get("uygulama") or "")
        return ad.lower(), adlandirici.kategori(ad).lower()
    ad = (oturum.get("alan_adi") or oturum.get("uygulama") or kaynak or "").strip().lower()
    hukum = (oturum.get("duzeltme") or oturum.get("hukum") or "").lower()
    return ad, hukum


def seviye_bul(puan: int) -> tuple[str, str]:
    """Puanın (seviye_kodu, seviye_etiketi) karşılığı; günlük puan ve oturum karnesi ortak kullanır."""
    if puan >= 80:
        return "derin", "Derin Odak"
    if puan >= 60:
        return "dengeli", "Dengeli"
    if puan >= 40:
        return "parcali", "Parçalı"
    return "daginik", "Dağınık"


def _seviye_ve_geri_bildirim(
    puan: int,
    toplam_ders_sn: int,
    derin_blok_sayisi: int,
    en_uzun_blok_dk: int,
    saatlik_gecis: float,
    zirve_saat: str | None,
) -> tuple[str, str, str]:
    """Odak puanına göre (seviye_kodu, seviye_etiketi, tek_cumle_geri_bildirim) üretir."""
    if toplam_ders_sn <= 0:
        return "bos", "Veri Yok", "Bu gün için henüz çalışma kaydı yok."

    kod, etiket = seviye_bul(puan)
    if kod == "derin":
        zirve_eki = f" En verimli saatin {zirve_saat} oldu." if zirve_saat else ""
        mesaj = f"{derin_blok_sayisi} derin blok ve en uzun {en_uzun_blok_dk} dk kesintisiz odakla güçlü bir gün.{zirve_eki}"
    elif kod == "dengeli":
        if saatlik_gecis > 8:
            mesaj = f"Çalışma ritmin dengeli ancak saatte {saatlik_gecis:.1f} geçişi azaltmak derinliği artırır."
        else:
            mesaj = f"En uzun {en_uzun_blok_dk} dk blokla dengeli ilerledin; 25+ dk blokları artırmayı hedefle."
    elif kod == "parcali":
        if derin_blok_sayisi == 0:
            mesaj = f"Henüz 25+ dk derin blok oluşmadı (en uzun {en_uzun_blok_dk} dk); bildirimleri susturup tek işe odaklan."
        else:
            mesaj = f"Saatte {saatlik_gecis:.1f} bağlam değişimi odağını bölmüş; tek uygulama bloklarını uzat."
    else:
        if saatlik_gecis >= 12:
            mesaj = f"Saatte {saatlik_gecis:.1f} bağlam değişimiyle odak çok bölünmüş; 25 dakikalık tek görev denemesi yap."
        else:
            mesaj = f"Kısa ve parçalı çalışma parçaları ağırlıkta (en uzun {en_uzun_blok_dk} dk); kesintisiz bir blokla başla."
    return kod, etiket, mesaj


def gunluk_odak_hesapla(
    oturumlar_veya_depo,
    gun: date,
    gun_baslangici: str | dt_time = gun_modulu.GUN_BASLANGICI_VARSAYILAN,
    adlandirici: Adlandirici | None = None,
    simdi: float | None = None,
    derin_blok_esik_sn: int = DERIN_BLOK_ESIK_SN,
    mikro_bosluk_sn: int = MIKRO_BOSLUK_SN,
) -> dict:
    """Rize tarzı günlük Odak Puanı (0–100) ve Derin Çalışma analitiği.

    Saf hesap işlevidir; zamanı dışarıdan (`gun`, `gun_baslangici`, isteğe bağlı `simdi`) alır.
    `oturumlar_veya_depo` doğrudan oturum sözlük listesi veya `Depo` nesnesi olabilir.
    """
    if hasattr(oturumlar_veya_depo, "oturumlari_getir"):
        depo = oturumlar_veya_depo
        gb = depo.gun_baslangici
        gun_bas, gun_bit = depo.gun_araligi(gun)
        ham_oturumlar = depo.oturumlari_getir(gun_bas, gun_bit)
    else:
        gb = gun_modulu.gun_baslangici_coz(gun_baslangici)
        gun_bas, gun_bit = gun_modulu.gun_araligi(gun, gb)
        ham_oturumlar = list(oturumlar_veya_depo)

    ust_sinir = gun_bit
    if simdi is not None and gun_bas < simdi < gun_bit:
        ust_sinir = simdi

    analiz = aralik_odak_hesapla(ham_oturumlar, gun_bas, ust_sinir, adlandirici,
                                 derin_blok_esik_sn, mikro_bosluk_sn)
    return {"tarih": gun.isoformat(), **analiz}


def aralik_odak_hesapla(
    ham_oturumlar: list[dict],
    aralik_bas: float,
    aralik_bit: float,
    adlandirici: Adlandirici | None = None,
    derin_blok_esik_sn: float = DERIN_BLOK_ESIK_SN,
    mikro_bosluk_sn: float = MIKRO_BOSLUK_SN,
    blok_hedef_sn: float = BLOK_HEDEF_SN,
) -> dict:
    """[aralik_bas, aralik_bit) içindeki oturumların Odak Puanı ve derin çalışma ölçüleri (saf hesap).

    Günlük puan (gunluk_odak_hesapla) ve odak oturumu karnesi (heatmap/odak_oturumu.py) bu ortak
    çekirdeği kullanır; karne yalnızca eşikleri kısa oturumlara göre küçültür.
    """
    # Aralık sınırlarına kırpılmış geçerli oturumlar (eskiden yeniye)
    kirpilmis: list[dict] = []
    for o in ham_oturumlar:
        bas = max(float(o["baslangic"]), aralik_bas)
        bit = min(float(o["bitis"]), aralik_bit)
        if bit - bas < 1.0:
            continue
        etkin_hukum = o.get("duzeltme") or o.get("hukum") or ""
        kirpilmis.append({
            **o,
            "_bas": bas,
            "_bit": bit,
            "_sure": bit - bas,
            "_hukum": etkin_hukum,
        })
    kirpilmis.sort(key=lambda x: (x["_bas"], x["_bit"]))

    # Süre = aralıkların BİRLEŞİMİ: tablet ya da elle eklenen kayıt bilgisayar oturumuyla çakışıyorsa
    # o dakikalar bir kez sayılır (bkz. depo.ders_parcalari; öncelik bilgisayar > manuel > tablet).
    ders_oturumlari = sorted(
        ({**o, "_bas": bas, "_bit": bit, "_sure": bit - bas}
         for o, bas, bit in ders_parcalari([o for o in kirpilmis if o["_hukum"] == DERS], aralik_bas, aralik_bit)),
        key=lambda x: (x["_bas"], x["_bit"]),
    )
    toplam_ders_sn = round(sum(o["_sure"] for o in ders_oturumlari))

    if toplam_ders_sn <= 0:
        kod, etiket, mesaj = _seviye_ve_geri_bildirim(0, 0, 0, 0, 0.0, None)
        return {
            "veri_var": False,
            "puan": 0,
            "seviye": etiket,
            "seviye_kodu": kod,
            "geri_bildirim": mesaj,
            "toplam_ders_sn": 0,
            "derin_calisma_sn": 0,
            "derin_calisma_orani": 0.0,
            "derin_blok_sayisi": 0,
            "en_uzun_blok_sn": 0,
            "en_uzun_blok_dk": 0,
            "gecis_sayisi": 0,
            "saatlik_gecis": 0.0,
            "parcalanma_orani": 0.0,
            "zirve_saat": None,
            "zirve_saat_sn": 0,
        }

    # 1) Derin çalışma blokları: <= mikro_bosluk_sn boşluklarla ayrılmış DERS aralıklarını birleştir
    bloklar: list[dict] = []
    for o in ders_oturumlari:
        bas, bit, sure = o["_bas"], o["_bit"], o["_sure"]
        if not bloklar or bas > bloklar[-1]["bitis"] + mikro_bosluk_sn:
            bloklar.append({"baslangic": bas, "bitis": bit, "ders_sn": sure})
        else:
            # Çakışma varsa fazla saymamak için yalnızca yeni eklenen parçayı ekle
            yeni_bas = max(bas, bloklar[-1]["bitis"])
            if bit > yeni_bas:
                bloklar[-1]["ders_sn"] += bit - yeni_bas
                bloklar[-1]["bitis"] = bit

    derin_bloklar = [b for b in bloklar if b["ders_sn"] >= derin_blok_esik_sn]
    derin_calisma_sn = round(sum(b["ders_sn"] for b in derin_bloklar))
    derin_blok_sayisi = len(derin_bloklar)
    en_uzun_blok_sn = round(max((b["ders_sn"] for b in bloklar), default=0.0))
    en_uzun_blok_dk = round(en_uzun_blok_sn / 60.0)
    derin_oran = min(1.0, derin_calisma_sn / toplam_ders_sn)
    parcalanma_orani = round(max(0.0, 1.0 - derin_oran), 3)

    # 2) Bağlam değiştirme hızı (ilk DERS ile son DERS arasındaki bosta dışı oturumlarda)
    ilk_ders_bas = ders_oturumlari[0]["_bas"]
    son_ders_bit = ders_oturumlari[-1]["_bit"]
    # Çalışma satırları burada da çakışmasız parçalardır: bilgisayarın altında kalan tablet geçiş sayılmaz.
    zaman_cizgisi = sorted(ders_oturumlari + [o for o in kirpilmis if o["_hukum"] != DERS],
                           key=lambda x: (x["_bas"], x["_bit"]))
    aktif_oturumlar = [
        o for o in zaman_cizgisi
        if (o.get("kaynak") or "") != "bosta"
        and o["_bit"] > ilk_ders_bas
        and o["_bas"] < son_ders_bit
    ]
    gecis_sayisi = 0
    onceki_kimlik: tuple[str, str, str] | None = None
    onceki_bitis: float | None = None
    for o in aktif_oturumlar:
        ad, kat = _oturum_etiketi(o, adlandirici)
        kimlik = (ad, kat, o["_hukum"])
        if onceki_kimlik is not None and onceki_bitis is not None:
            bosluk = o["_bas"] - onceki_bitis
            if bosluk <= GECIS_PENCERE_SN and kimlik != onceki_kimlik:
                gecis_sayisi += 1
        onceki_kimlik = kimlik
        onceki_bitis = o["_bit"]

    calisma_saat = max(toplam_ders_sn / 3600.0, 0.25)
    saatlik_gecis = round(gecis_sayisi / calisma_saat, 1)

    # 3) Günün en verimli saat dilimi (duvar saati 00..23)
    saatlik_sn = [0.0] * 24
    for o in ders_oturumlari:
        bas, bit = o["_bas"], o["_bit"]
        while bas < bit:
            dt = datetime.fromtimestamp(bas)
            saat_sonu = datetime(dt.year, dt.month, dt.day, dt.hour).timestamp() + 3600.0
            parca_bit = min(bit, saat_sonu)
            saatlik_sn[dt.hour] += parca_bit - bas
            bas = parca_bit
    zirve_h = max(range(24), key=lambda h: saatlik_sn[h])
    zirve_saat_sn = round(saatlik_sn[zirve_h])
    zirve_saat = f"{zirve_h:02d}:00-{(zirve_h + 1) % 24:02d}:00" if zirve_saat_sn > 0 else None

    # 4) Bileşik Odak Puanı (0..100): %50 derin çalışma oranı + %25 en uzun blok + %25 geçiş istikrarı
    derin_puan = 50.0 * derin_oran
    blok_puan = 25.0 * min(1.0, en_uzun_blok_sn / blok_hedef_sn)
    gecis_puan = 25.0 * max(0.0, 1.0 - max(0.0, saatlik_gecis - 2.0) / 18.0)
    puan = max(0, min(100, round(derin_puan + blok_puan + gecis_puan)))

    kod, etiket, mesaj = _seviye_ve_geri_bildirim(
        puan, toplam_ders_sn, derin_blok_sayisi, en_uzun_blok_dk, saatlik_gecis, zirve_saat
    )
    return {
        "veri_var": True,
        "puan": puan,
        "seviye": etiket,
        "seviye_kodu": kod,
        "geri_bildirim": mesaj,
        "toplam_ders_sn": toplam_ders_sn,
        "derin_calisma_sn": derin_calisma_sn,
        "derin_calisma_orani": round(derin_oran, 3),
        "derin_blok_sayisi": derin_blok_sayisi,
        "en_uzun_blok_sn": en_uzun_blok_sn,
        "en_uzun_blok_dk": en_uzun_blok_dk,
        "gecis_sayisi": gecis_sayisi,
        "saatlik_gecis": saatlik_gecis,
        "parcalanma_orani": parcalanma_orani,
        "zirve_saat": zirve_saat,
        "zirve_saat_sn": zirve_saat_sn,
    }
