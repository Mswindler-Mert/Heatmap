"""Heatmap Mobil: tablet / telefon ders oturumlarını buluttan çekip yerel veritabanına yazar.

Android uygulaması (Heatmap Mobil) kullanıcının seçtiği ders uygulamalarının ön plan oturumlarını
Supabase'deki `public.cihaz_oturumlari` tablosuna bırakır. Bu modül onları çeker, YENİDEN doğrular
ve `oturumlar` tablosuna `kaynak = "tablet"` / `"telefon"` olarak yazar. Süre hesabı birleşimi
kullandığı için (bkz. depo.ders_parcalari) bilgisayarla aynı dakikalar iki kez sayılmaz.

Varsayılan KAPALI (`[bulut] mobil_oturumlari_cek = false`); açılmadıkça hiçbir istek atılmaz.

Tasarım (checkpaper.py ile aynı düzen):
  - Zaman hep parametredir (`cek(simdi=...)`); modül içinde `time.time()` yoktur.
  - Durum `data/mobil_senkron.json` dosyasında, kullanıcı bazlı ve atomik tutulur.
  - Tekrar çekmek zararsızdır: yerel yazım `dis_kimlik` ile upsert yapar (kopya açılmaz,
    kullanıcının düzeltmesi korunur). Bu yüzden ilerleme işaretinden biraz geriye taşarak istenir.
  - Buluttan gelen veriye körü körüne güvenilmez: paket adı biçimi, YouTube yasağı, süre ve
    gelecek zaman sınırı burada da denetlenir; uymayan satır atlanır ve günlüğe yazılır.
Ayrıntılı tasarım: docs/heatmap-mobil-tasarim.md
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
import urllib.parse
from pathlib import Path

from heatmap.bulut import BulutHatasi, iso_zaman_coz
from heatmap.checkpaper import DurumDeposu
from heatmap.depo import EN_UZUN_MOBIL_OTURUM_SN, MOBIL_KAYNAKLARI

_gunluk = logging.getLogger("heatmap.mobil")

# --- Sözleşme sabitleri (supabase/schema.sql bölüm 4 ile aynı kurallar) --------------------
TABLO = "cihaz_oturumlari"
SUTUNLAR = "id,cihaz_adi,cihaz_turu,kategori,uygulama,baslangic,bitis,updated_at"
ILK_GERIYE_GUN = 14              # İlk çekişte geriye dönük gün sayısı
ORTUSME_SN = 10 * 60             # İlerleme işaretinden bu kadar geriden istenir (saat kayması, gecikmeli yazım)
GELECEK_PAYI_SN = 15 * 60        # bitis <= simdi + 15 dk (tabletin saati biraz ileride olabilir)
SAYFA_BOYUTU = 500               # Tek istekte en çok satır
EN_COK_SAYFA = 40                # Tek turda en çok 20.000 satır (ilk açılışta bile yeter)
DIS_KIMLIK_ONEKI = "mobil:"      # Yerel `oturumlar.dis_kimlik` = "mobil:<buluttaki id>"

_KIMLIK_RE = re.compile(r"^[0-9a-f]{64}$")
_PAKET_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
_PAKET_EN_UZUN = 150
# YouTube hiçbir zaman ders sayılmaz (uygulama, sunucu ve burası: üç katman).
_YASAKLI_PAKET_RE = re.compile(r"^com\.google\.android\.(youtube|apps\.youtube)")


def yasakli_paket_mi(paket: str) -> bool:
    """YouTube, YouTube Music, YouTube Kids... gibi ders sayılmayacak paketler."""
    return bool(_YASAKLI_PAKET_RE.match(paket or ""))


def _iso(epoch: float) -> str:
    """Sorgu için UTC ISO-8601 ("2026-11-18T10:00:00+00:00")."""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def satiri_coz(satir: object, simdi: float) -> dict | None:
    """Buluttaki tek satırı `depo.mobil_oturum_yaz` kaydına çevirir; geçersizse None (saf fonksiyon)."""
    if not isinstance(satir, dict):
        return None
    kimlik = str(satir.get("id") or "")
    paket = str(satir.get("uygulama") or "")
    tur = satir.get("cihaz_turu")
    if not _KIMLIK_RE.fullmatch(kimlik) or satir.get("kategori") != "ders" or tur not in MOBIL_KAYNAKLARI:
        return None
    if len(paket) > _PAKET_EN_UZUN or not _PAKET_RE.fullmatch(paket) or yasakli_paket_mi(paket):
        return None
    bas, bit = iso_zaman_coz(satir.get("baslangic")), iso_zaman_coz(satir.get("bitis"))
    if bas is None or bit is None or not 0 < bit - bas <= EN_UZUN_MOBIL_OTURUM_SN:
        return None
    if bit > simdi + GELECEK_PAYI_SN:
        return None
    # Cihaz adı yalnızca görüntü için; kontrol karakterleri atılır, en çok 60 karakter.
    cihaz = re.sub(r"[\x00-\x1f\x7f]", "", str(satir.get("cihaz_adi") or "")).strip()[:60]
    return {
        "dis_kimlik": DIS_KIMLIK_ONEKI + kimlik,
        "kaynak": tur,
        "uygulama": paket,
        "cihaz_adi": cihaz or ("Tablet" if tur == "tablet" else "Telefon"),
        "baslangic": bas,
        "bitis": bit,
    }


class MobilCekici:
    """Buluttaki tablet/telefon oturumlarını yerel veritabanına çeker. `cek(simdi)` her turda çağrılır."""

    def __init__(self, istemci, depo, durum_dosyasi: Path):
        self.istemci = istemci
        self.depo = depo
        self.durum_deposu = DurumDeposu(durum_dosyasi)

    # --- arayüz için ---
    def durum(self) -> dict:
        uid = self.istemci.kullanici_id()
        kayit = self.durum_deposu.getir(uid) if uid else {}
        return {
            "son_cekim": kayit.get("son_cekim"),
            "son_cekilen": int(kayit.get("son_cekilen") or 0),
            "atlanan": int(kayit.get("atlanan") or 0),
            "son_hata": kayit.get("son_hata") or "",
        }

    def _sayfa_iste(self, uid: str, esik: float, ofset: int) -> list:
        sorgu = (
            f"/rest/v1/{TABLO}?select={SUTUNLAR}"
            f"&user_id=eq.{urllib.parse.quote(uid, safe='')}"
            f"&updated_at=gte.{urllib.parse.quote(_iso(esik), safe='')}"
            f"&order=updated_at.asc,id.asc&limit={SAYFA_BOYUTU}&offset={ofset}"
        )
        yanit = self.istemci.yetkili_istek("GET", sorgu)
        return yanit if isinstance(yanit, list) else []

    # --- ana akış ---
    def cek(self, simdi: float) -> dict:
        """Son çekişten beri değişen satırları sayfa sayfa çeker ve yazar. `simdi` dışarıdan verilir."""
        if not self.istemci.giris_yapildi_mi():
            return {"tamam": False, "atlandi": True, "neden": "Giriş yapılmamış."}
        uid = self.istemci.kullanici_id()
        kayit = self.durum_deposu.getir(uid)
        isaret = kayit.get("isaret")
        esik = (float(isaret) - ORTUSME_SN if isinstance(isaret, (int, float))
                else simdi - ILK_GERIYE_GUN * 86_400)

        yazilan = atlanan = 0
        en_son_guncelleme = float(isaret) if isinstance(isaret, (int, float)) else None
        try:
            for sayfa_no in range(EN_COK_SAYFA):
                satirlar = self._sayfa_iste(uid, esik, sayfa_no * SAYFA_BOYUTU)
                kayitlar = []
                for satir in satirlar:
                    cozulen = satiri_coz(satir, simdi)
                    if cozulen is None:
                        atlanan += 1
                        continue
                    kayitlar.append(cozulen)
                    guncelleme = iso_zaman_coz(satir.get("updated_at"))
                    # İşaret şimdinin ötesine geçmesin (saati ileride bir sunucu sonraki turları kaçırtmasın).
                    if guncelleme is not None and guncelleme <= simdi + GELECEK_PAYI_SN:
                        en_son_guncelleme = max(en_son_guncelleme or guncelleme, guncelleme)
                yazilan += self.depo.mobil_oturum_yaz(kayitlar)
                # Her başarılı sayfadan sonra ilerleme kaydedilir: yarıda kesilirse buradan devam edilir.
                if en_son_guncelleme is not None:
                    kayit["isaret"] = en_son_guncelleme
                    self.durum_deposu.yaz(uid, kayit)
                if len(satirlar) < SAYFA_BOYUTU:
                    break
        except BulutHatasi as hata:
            kayit["son_hata"] = str(hata)[:300]
            self.durum_deposu.yaz(uid, kayit)
            return {"tamam": False, "yazilan": yazilan, "atlanan": atlanan, "hata": kayit["son_hata"]}

        if atlanan:
            _gunluk.warning("Buluttan gelen %d mobil oturum geçersiz bulunup atlandı.", atlanan)
        kayit.update({"son_cekim": _iso(simdi), "son_cekilen": yazilan, "atlanan": atlanan, "son_hata": ""})
        self.durum_deposu.yaz(uid, kayit)
        return {"tamam": True, "yazilan": yazilan, "atlanan": atlanan}
