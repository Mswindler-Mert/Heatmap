"""Verini CSV dosyası olarak dışa aktarma (Excel, Google E-Tablolar vb. için).

Dosyalar Türkçe Excel'de çift tıklayınca doğru açılsın diye:
  - Ayraç noktalı virgül (;)  -> Türkçe Excel virgülü ondalık işareti sayar
  - UTF-8 BOM ile başlar     -> Excel Türkçe karakterleri doğru gösterir
  - Sayılar tam sayıdır      -> ondalık nokta/virgül karışıklığı olmaz

GİZLİLİK: Oturum dosyasında pencere/sekme başlıkları VARSAYILAN OLARAK YOKTUR
(dosya başkasıyla paylaşılabilir). İstenirse `basliklar=True` ile eklenir.
"""

import csv
import io
from datetime import date, datetime

from heatmap.depo import Depo
from heatmap.ozet import Adlandirici
from heatmap.sinyal import GIZLI

_BOM = "﻿"
_FORMUL_ONEKLERI = ("=", "+", "-", "@", "\t", "\r")


def _csv_hucre(deger):
    """Excel/Calc formül enjeksiyonuna karşı tehlikeli önekli metinlerin başına ' ekler."""
    if isinstance(deger, str) and deger.startswith(_FORMUL_ONEKLERI):
        return "'" + deger
    return deger


def _csv_metni(basliklar: list[str], satirlar: list[list]) -> str:
    tampon = io.StringIO()
    yazici = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
    yazici.writerow(basliklar)
    yazici.writerows([_csv_hucre(h) for h in satir] for satir in satirlar)
    return _BOM + tampon.getvalue()


def _bos_degilse(deger):
    return "" if deger is None else deger


def gunluk_csv(depo: Depo, ilk_gun: date, son_gun: date) -> str:
    """Her gün bir satır: çalışma dakikası ve (varsa) sağlık verisi."""
    satirlar = [
        [g["tarih"], round(g["ders_sn"] / 60), _bos_degilse(g["adim"]),
         _bos_degilse(g["egzersiz_dk"]), _bos_degilse(g["uyku_dk"])]
        for g in depo.gunluk_birlesik(ilk_gun, son_gun)
    ]
    return _csv_metni(["tarih", "calisma_dk", "adim", "egzersiz_dk", "uyku_dk"], satirlar)


def oturumlar_csv(depo: Depo, adlandirici: Adlandirici, ilk_gun: date, son_gun: date,
                  basliklar: bool = False) -> str:
    """Her oturum bir satır, eskiden yeniye. Uygulama/site okunabilir adıyla yazılır."""
    bas, _ = depo.gun_araligi(ilk_gun)
    _, bit = depo.gun_araligi(son_gun)
    sutunlar = ["baslangic", "bitis", "sure_sn", "hukum", "duzeltildi", "uygulama", "site", "kaynak"]
    if basliklar:
        sutunlar.append("pencere_basligi")

    satirlar = []
    for o in reversed(depo.oturumlari_getir(bas, bit)):  # oturumlari_getir yeniden eskiye verir
        ad, tur = adlandirici.etiket(o) if o["kaynak"] in ("pencere", "baslik", "manuel", GIZLI) else ("", "")
        satir = [
            datetime.fromtimestamp(o["baslangic"]).isoformat(sep=" ", timespec="seconds"),
            datetime.fromtimestamp(o["bitis"]).isoformat(sep=" ", timespec="seconds"),
            round(o["bitis"] - o["baslangic"]),
            o["duzeltme"] or o["hukum"],
            "evet" if o["duzeltme"] else "",
            ad if tur == "uygulama" else (o["uygulama"] or ""),
            ad if tur == "site" else "",
            o["kaynak"] or "",
        ]
        if basliklar:
            satir.append(o["baslik"] or "")
        satirlar.append(satir)
    return _csv_metni(sutunlar, satirlar)


def _sure_yaz(sn: int) -> str:
    """Saniyeyi okunabilir Türkçe süre metnine çevirir: '2 sa 15 dk' veya '45 dk'."""
    sn = max(0, round(sn))
    if sn < 60:
        return f"{sn} sn"
    dk = sn // 60
    saat, kalan_dk = divmod(dk, 60)
    return f"{saat} sa {kalan_dk} dk" if saat else f"{kalan_dk} dk"


def _md_hucre(metin: str) -> str:
    """Markdown tablo hücresini bozan karakterleri güvenli hale getirir."""
    return str(metin).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def ozet_markdown(depo: Depo, adlandirici: Adlandirici, ilk_gun: date, son_gun: date) -> str:
    """Seçili tarih aralığı için Markdown formatında çalışma özeti üretir.

    GİZLİLİK: Pencere ve sekme başlıkları dahil edilmez; yalnızca okunabilir uygulama/site
    adları, ders/proje etiketleri ve günlük süreler yazılır.
    """
    bas, _ = depo.gun_araligi(ilk_gun)
    _, bit = depo.gun_araligi(son_gun)
    gunluk = depo.gunluk_birlesik(ilk_gun, son_gun)
    toplam_sn = sum(g["ders_sn"] for g in gunluk)
    aktif_gun = sum(1 for g in gunluk if g["ders_sn"] > 0)
    ortalama_sn = round(toplam_sn / aktif_gun) if aktif_gun else 0

    projeler = depo.proje_dokumu(bas, bit)
    uygulamalar = depo.uygulama_dokumu(bas, bit, adlandirici.etiket)

    satirlar = [
        f"# Heatmap Çalışma Özeti ({ilk_gun.isoformat()} – {son_gun.isoformat()})",
        "",
        "## Genel Bakış",
        f"- **Tarih aralığı:** {ilk_gun.isoformat()} – {son_gun.isoformat()} ({len(gunluk)} gün)",
        f"- **Toplam çalışma süresi:** {_sure_yaz(toplam_sn)}",
        f"- **Aktif gün sayısı:** {aktif_gun}",
        f"- **Aktif gün ortalaması:** {_sure_yaz(ortalama_sn)}",
        "",
    ]

    satirlar.append("## Ders & Proje Dağılımı")
    if projeler and toplam_sn > 0:
        satirlar.extend(["| Ders / Proje | Süre | Pay |", "| --- | --- | --- |"])
        for p in projeler:
            pay = round(p["sure_sn"] / toplam_sn * 100)
            satirlar.append(f"| {_md_hucre(p['ad'])} | {_sure_yaz(p['sure_sn'])} | %{pay} |")
    else:
        satirlar.append("_Bu aralıkta kayıtlı çalışma süresi yok._")
    satirlar.append("")

    satirlar.append("## Uygulama & Site Dağılımı")
    if uygulamalar and toplam_sn > 0:
        satirlar.extend(["| Uygulama / Site | Tür | Süre | Pay |", "| --- | --- | --- | --- |"])
        for u in uygulamalar[:15]:
            pay = round(u["sure_sn"] / toplam_sn * 100)
            tur_ad = "Site" if u["tur"] == "site" else "Uygulama"
            satirlar.append(f"| {_md_hucre(u['ad'])} | {tur_ad} | {_sure_yaz(u['sure_sn'])} | %{pay} |")
    else:
        satirlar.append("_Bu aralıkta uygulama/site kaydı yok._")
    satirlar.append("")

    satirlar.append("## Günlük Döküm")
    satirlar.extend(["| Tarih | Çalışma | Adım | Egzersiz | Uyku |", "| --- | --- | --- | --- | --- |"])
    for g in gunluk:
        adim = str(g["adim"]) if g["adim"] is not None else "—"
        egzersiz = f"{g['egzersiz_dk']} dk" if g["egzersiz_dk"] is not None else "—"
        uyku = f"{g['uyku_dk'] / 60:.1f} sa" if g["uyku_dk"] is not None else "—"
        satirlar.append(f"| {g['tarih']} | {_sure_yaz(g['ders_sn'])} | {adim} | {egzersiz} | {uyku} |")
    satirlar.append("")
    return "\n".join(satirlar)
