"""Takip döngüsü: programın kalbi.

Arka planda (ayrı bir thread'de) saniyede bir şunları yapar:
    1. Bütün dedektörleri sırayla okur            -> sinyaller
    2. Sinyalleri birleştirir                      -> anlık karar
    3. Anlık kararı tolerans süzgecinden geçirir   -> (varsa) geçiş
    4. Geçiş olduysa eski oturumu kapatır, yenisini açar
    5. Arayüzün göstereceği "şu anki durum" özetini günceller
"""

from dataclasses import replace
import threading
import time
from datetime import datetime

from heatmap.dedektorler.baslik import alan_eslesir_mi, kelime_gecer_mi
from heatmap.dedektorler.tarayici import alan_adini_temizle
from heatmap.depo import Depo
from heatmap.motor import Durum, KararMotoru, anlik_karar
from heatmap.proje import proje_ayristir, proje_kurali_eslestir, proje_temizle
from heatmap.sinyal import DERS, DERS_DEGIL, DEVAM, FIKRIM_YOK, GIZLI, GIZLI_ADI, Dedektor, Sinyal

# İki tarama arasında bundan uzun boşluk varsa bilgisayar uyumuş demektir.
UYKU_ESIGI_SN = 30
# Saat bundan fazla geri giderse oturum kapatılıp motor sıfırlanır; daha küçük oynamalar
# olağan saat eşitlemesidir ve oturumu bölmez.
SAAT_GERI_ESIGI_SN = 5
# Süren oturumun bitiş anı veritabanına bu sıklıkta yazılır. Program çökse
# ya da elektrik kesilse bile en fazla bu kadar saniye kaybolur.
KAYIT_ARALIGI_SN = 5
# Bundan kısa gizli kelime yok sayılır: "x" ya da "ai" ders sekmelerini de gizlerdi.
GIZLI_EN_KISA = 3


def gizli_listeyi_oku(ayarlar: dict) -> list[str]:
    """[gizlilik] gizli_liste: kaydında adı ve başlığı yazılmayacak uygulama, site ve kelimeler."""
    liste = ayarlar.get("gizlilik", {}).get("gizli_liste", [])
    return [k.strip() for k in liste if isinstance(k, str) and len(k.strip()) >= GIZLI_EN_KISA]


def _site_ogesi(oge: str) -> str:
    """Listeye adres gibi yazılan girdiyi eklentinin bildirdiği biçime getirir; adres değilse "".

    "https://www.reddit.com/r/x" -> "reddit.com", "twitter.com" -> "x.com".
    """
    if " " in oge or "." not in oge:
        return ""
    return alan_adini_temizle(oge.split("://", 1)[-1].split("/", 1)[0])


def gorunen_adlari_oku(ayarlar: dict) -> dict[str, str]:
    """[adlar] tablosu, küçük harfli süreç adıyla: {"code.exe": "VS Code"}."""
    return {surec.lower(): ad for surec, ad in ayarlar.get("adlar", {}).items() if isinstance(ad, str)}


class Takipci:
    def __init__(self, ayarlar: dict, depo: Depo, dedektorler: list[Dedektor], motor: KararMotoru,
                 oturum_bitis_kancasi=None):
        self.aralik_sn = ayarlar["genel"]["tarama_araligi_sn"]
        self.depo = depo
        self.dedektorler = dedektorler
        self.motor = motor
        self.oturum_bitis_kancasi = oturum_bitis_kancasi
        self.tik_kancasi = None         # Her taramadan sonra çağrılır: tik_kancasi(simdi) (Odak Oturumu)

        self.duraklatildi = False
        self._aktif_proje: str | None = None
        self._proje_kurallari: dict[str, list[str]] = dict(ayarlar.get("proje_kurallari", {}))
        self._gizli_liste = gizli_listeyi_oku(ayarlar)
        self._gorunen_adlar = gorunen_adlari_oku(ayarlar)
        self._oturum_id = None          # Şu an açık olan oturumun veritabanı numarası
        self._oturum_baslangic = None
        self._son_kayit = 0.0           # Açık oturumun veritabanına yazılmış son bitiş anı
        self._son_tik = None            # Bir önceki taramanın zamanı
        self._goruntu = {}              # Arayüz için hazır tutulan özet

        # Takip thread'i ile web sunucusu aynı değişkenlere dokunuyor;
        # kilit, ikisinin aynı anda girmesini engeller.
        self._kilit = threading.RLock()
        self._dur = threading.Event()
        self._thread = None

    # ------------------------------------------------------------------
    #  Başlat / durdur
    # ------------------------------------------------------------------
    def baslat(self) -> None:
        self._thread = threading.Thread(target=self._dongu, name="takipci", daemon=True)
        self._thread.start()

    def _kapanis_zamani(self, simdi: float) -> float:
        """Döngü uyku veya saat gerilemesinden sonra henüz tik atmadıysa son tarama anında kapat."""
        if self._son_tik is not None and (simdi - self._son_tik > UYKU_ESIGI_SN or simdi < self._son_tik):
            return self._son_tik
        return simdi

    def durdur(self) -> None:
        """Programdan çıkarken: döngüyü bitir, açık oturumu kapat."""
        self._dur.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._kilit:
            self._oturumu_kapat(self._kapanis_zamani(time.time()))
        for dedektor in self.dedektorler:
            dedektor.kapat()

    def duraklat(self, deger: bool) -> None:
        """Takibi elle duraklat / devam ettir (tepsi menüsünden)."""
        with self._kilit:
            self.duraklatildi = deger
            if deger:
                self._oturumu_kapat(self._kapanis_zamani(time.time()))
                self.motor.sifirla()
                self._goruntu = {}

    def ayarlari_uygula(self, ayarlar: dict, dedektorler: list[Dedektor]) -> None:
        """Ayarlar arayüzden değişince: yeni dedektörleri ve süreleri ÇALIŞIRKEN uygular.

        Karar motoru sıfırlanmaz (açık oturum bölünmez); yalnızca tolerans süreleri değişir.
        Eski dedektörleri kapatmak (örn. kamera işçisini durdurmak) çağıranın işidir.
        """
        with self._kilit:  # tik() aynı anda dedektör listesini dolaşıyor olabilir
            self.dedektorler = dedektorler
            if "tarama_araligi_sn" in ayarlar.get("genel", {}):
                self.aralik_sn = ayarlar["genel"]["tarama_araligi_sn"]
            tolerans = ayarlar.get("tolerans", {})
            if "baslatma_sn" in tolerans:
                self.motor.baslatma_sn = tolerans["baslatma_sn"]
            if "durdurma_sn" in tolerans:
                self.motor.durdurma_sn = tolerans["durdurma_sn"]
            self._proje_kurallari = dict(ayarlar.get("proje_kurallari", {}))
            self._gizli_liste = gizli_listeyi_oku(ayarlar)
            self._gorunen_adlar = gorunen_adlari_oku(ayarlar)

    def _gizliyse_ortu(self, anlik: Durum, sinyaller: dict[str, Sinyal]) -> Durum:
        """Öndeki pencere [gizlilik] gizli_liste'deyse adı, başlığı ve sitesi olmayan bir durum döndürür.

        Burada, kayıttan ve arayüz özetinden ÖNCE yapılır: gizli bir ad veritabanına, canlı duruma,
        karar listesine, tahmin modeline ya da buluta hiç ulaşmaz.
        """
        if not self._gizli_liste:
            return anlik
        pencere = sinyaller["pencere"].detay if "pencere" in sinyaller else {}
        sekme = sinyaller["baslik"].detay if "baslik" in sinyaller else {}
        surec = pencere.get("surec", "") or anlik.uygulama
        # Görünen ad da aranır: kullanıcı listeye "Code.exe" değil "VS Code" yazar.
        metinler = [surec, self._gorunen_adlar.get(surec.lower(), ""), pencere.get("baslik", ""),
                    anlik.baslik, sekme.get("alan_adi", "") or anlik.alan_adi]
        site = sekme.get("alan_adi", "") or anlik.alan_adi
        if not any(kelime_gecer_mi(metin, gizli) for gizli in self._gizli_liste for metin in metinler if metin) \
                and not any(site and alan_eslesir_mi(site, _site_ogesi(g)) for g in self._gizli_liste):
            return anlik
        sinyaller.clear()   # Modül açıklamalarında da uygulama adı geçiyor
        sinyaller[GIZLI] = Sinyal(GIZLI, DERS_DEGIL, "Gizli listende")
        if anlik.kaynak == "bosta":
            return anlik    # Bu kararın içinde zaten ad ve başlık yok
        if anlik.hukum == DEVAM:
            return replace(anlik, baglam=GIZLI, uygulama="", baslik="", alan_adi="")
        if anlik.kaynak == "kamera" and anlik.hukum == DERS_DEGIL:
            return replace(anlik, uygulama="", baslik="", alan_adi="")   # Masada değil: karar kalır, ad gider
        return Durum(DERS_DEGIL, baglam=GIZLI, kaynak=GIZLI, aciklama="Gizli listende", baslik=GIZLI_ADI,
                     geriye_sn=anlik.geriye_sn)

    def _proje_coz(self, durum: Durum) -> tuple[str, str]:
        """(proje_adi, kaynak_turu) döndürür: manuel > [proje_kurallari] > otomatik IDE; bosta hariç."""
        if durum.kaynak in ("bosta", GIZLI):
            return "", ""
        if self._aktif_proje:
            return self._aktif_proje, "manuel"
        if durum.kaynak in ("pencere", "baslik"):
            ide_proje = proje_ayristir(durum.uygulama, durum.baslik) if durum.kaynak == "pencere" else None
            kural_proje = proje_kurali_eslestir(
                self._proje_kurallari,
                baslik=durum.baslik,
                alan_adi=durum.alan_adi,
                ide_proje=ide_proje,
            )
            if kural_proje:
                return kural_proje, "kural"
            if ide_proje:
                return ide_proje, "otomatik"
        return "", ""

    @staticmethod
    def _baglama_proje_ekle(durum: Durum, proje: str) -> Durum:
        temel = durum.baglam.split("|proje:", 1)[0]
        baglam = f"{temel}|proje:{proje}" if proje else temel
        return replace(durum, baglam=baglam, proje=proje)

    def aktif_proje(self) -> str | None:
        with self._kilit:
            return self._aktif_proje

    def aktif_projeyi_ayarla(self, proje: str | None, simdi: float) -> str | None:
        """Manuel ders/proje etiketini açar/değiştirir/kapatır; açık oturumu `simdi` anında böler."""
        with self._kilit:
            temiz = proje_temizle(proje)
            if temiz == self._aktif_proje:
                return self._aktif_proje
            self._aktif_proje = temiz

            if not self.duraklatildi and self._oturum_id is not None and self.motor.mevcut is not None:
                mevcut = self.motor.mevcut
                yeni_proje, yeni_kaynak = self._proje_coz(mevcut)
                if yeni_proje != mevcut.proje:
                    gecis_zamani = max(simdi, self._oturum_baslangic or simdi)
                    self._oturumu_kapat(gecis_zamani)
                    yeni_durum = self._baglama_proje_ekle(mevcut, yeni_proje)
                    self.motor.durumu_degistir(yeni_durum, gecis_zamani)
                    self._oturum_id = self.depo.oturum_baslat(yeni_durum, gecis_zamani)
                    self._oturum_baslangic = gecis_zamani
                    self._son_kayit = gecis_zamani
                    if self._goruntu:
                        self._goruntu["proje"] = yeni_durum.proje
                        self._goruntu["proje_kaynagi"] = yeni_kaynak
                        self._goruntu["oturum_id"] = self._oturum_id
                        self._goruntu["oturum_baslangic"] = datetime.fromtimestamp(
                            self._oturum_baslangic
                        ).isoformat(timespec="seconds")
                        self._goruntu["oturum_suresi_sn"] = 0
                        if "anlik" in self._goruntu:
                            self._goruntu["anlik"]["proje"] = yeni_durum.proje
            return self._aktif_proje

    def _dongu(self) -> None:
        # wait(): aralık kadar bekler; durdur() çağrılırsa beklemeyi kesip True döner.
        while not self._dur.wait(self.aralik_sn):
            simdi = time.time()
            try:
                self.tik(simdi)
            except Exception as hata:  # Tek bir hata bütün takibi öldürmesin
                print(f"[takipci] hata: {hata!r}", flush=True)
            self._kancayi_calistir(simdi)

    def _kancayi_calistir(self, simdi: float) -> None:
        """Kilit DIŞINDA ve hatası yakalanarak: odak oturumundaki bir sorun pasif takibi etkileyemez."""
        if self.tik_kancasi is None:
            return
        try:
            self.tik_kancasi(simdi)
        except Exception as hata:
            print(f"[odak oturumu] hata: {hata!r}", flush=True)

    # ------------------------------------------------------------------
    #  Tek bir tarama
    # ------------------------------------------------------------------
    def tik(self, simdi: float) -> None:
        with self._kilit:
            if self.duraklatildi:
                self._son_tik = simdi
                return

            if self._son_tik is not None:
                if simdi - self._son_tik > UYKU_ESIGI_SN:
                    # Bilgisayar uykudan döndüyse: eski oturumu uyumadan önceki anda kapat.
                    self._oturumu_kapat(self._son_tik)
                    self.motor.sifirla()
                elif self._son_tik - simdi > SAAT_GERI_ESIGI_SN:
                    # Saat geriye alındıysa: yeni oturumla çakışmasın diye simdi'de kapat,
                    # ama bitiş başlangıçtan önce olmasın.
                    kapanis = max(self._oturum_baslangic, simdi) if self._oturum_baslangic is not None else simdi
                    self._oturumu_kapat(kapanis)
                    self.motor.sifirla()
            self._son_tik = simdi

            # 1) Dedektörleri sırayla oku. Her biri öncekilerin sinyallerini görebilir.
            sinyaller: dict[str, Sinyal] = {}
            for dedektor in self.dedektorler:
                try:
                    sinyaller[dedektor.ad] = dedektor.oku(sinyaller)
                except Exception as hata:
                    # Bozuk bir modül diğerlerini etkilemesin.
                    sinyaller[dedektor.ad] = Sinyal(dedektor.ad, FIKRIM_YOK, f"Modül hatası: {hata}")

            # 2) ve 3) Karar + aktif ders/proje etiketi
            anlik = self._gizliyse_ortu(anlik_karar(sinyaller), sinyaller)
            if anlik.hukum != DEVAM:
                etkin_proje, _ = self._proje_coz(anlik)
                anlik = self._baglama_proje_ekle(anlik, etkin_proje)
            gecis = self.motor.guncelle(anlik, simdi)

            # 4) Durum değiştiyse veritabanını güncelle
            if gecis is not None:
                self._oturumu_kapat(gecis.zaman)
                self._oturum_id = self.depo.oturum_baslat(gecis.durum, gecis.zaman)
                self._oturum_baslangic = gecis.zaman
                self._son_kayit = gecis.zaman

            if self._oturum_id is not None and simdi - self._son_kayit >= KAYIT_ARALIGI_SN:
                self.depo.oturum_bitisini_guncelle(self._oturum_id, simdi)
                self._son_kayit = simdi

            # 5) Arayüz için özet
            mevcut = self.motor.mevcut
            if mevcut is None:
                # Program açılır açılmaz yok sayılan bir sekmeye bakılıyor: henüz durum yok.
                self._goruntu = {}
                return
            proje_kaynagi = ""
            if mevcut.proje:
                if self._aktif_proje and mevcut.proje == self._aktif_proje and mevcut.kaynak != "bosta":
                    proje_kaynagi = "manuel"
                else:
                    cozulen_proje, cozulen_kaynak = self._proje_coz(mevcut)
                    proje_kaynagi = cozulen_kaynak if cozulen_proje == mevcut.proje else "otomatik"
            anlik_proje = mevcut.proje if anlik.hukum == DEVAM else anlik.proje
            self._goruntu = {
                "hukum": mevcut.hukum,
                "kaynak": mevcut.kaynak,
                "aciklama": mevcut.aciklama,
                "uygulama": mevcut.uygulama,
                "baslik": mevcut.baslik,
                "alan_adi": mevcut.alan_adi,
                "proje": mevcut.proje,
                "proje_kaynagi": proje_kaynagi,
                "oturum_id": self._oturum_id,
                "oturum_baslangic": datetime.fromtimestamp(self._oturum_baslangic).isoformat(timespec="seconds"),
                "oturum_suresi_sn": max(0, round(simdi - self._oturum_baslangic)),
                "anlik": {
                    "hukum": anlik.hukum,
                    "kaynak": anlik.kaynak,
                    "uygulama": anlik.uygulama,
                    "baslik": anlik.baslik,
                    "alan_adi": anlik.alan_adi,
                    "aciklama": anlik.aciklama,
                    "proje": anlik_proje,
                },
                "bekleyen_gecis": self.motor.bekleyen(anlik, simdi),
                "sinyaller": [
                    {"kaynak": s.kaynak, "hukum": s.hukum, "aciklama": s.aciklama}
                    for s in sinyaller.values()
                ],
            }

    def acik_oturum_id(self) -> int | None:
        """Şu an açık (henüz kapanmamış) oturumun numarası; yoksa None.

        CheckPaper eşitlemesi, açık oturumu içeren son bloğu kapanana kadar bekletir: karar motoru
        geçişi geriye çekebildiği için süren bir oturumun bitişi kısalabilir.
        """
        with self._kilit:
            return self._oturum_id

    def _oturumu_kapat(self, zaman: float) -> None:
        kapandi = self._oturum_id is not None
        if kapandi:
            self.depo.oturum_bitisini_guncelle(self._oturum_id, zaman)
        self._oturum_id = None
        self._oturum_baslangic = None
        if kapandi and self.oturum_bitis_kancasi is not None:
            try:
                self.oturum_bitis_kancasi()
            except Exception:
                pass

    # ------------------------------------------------------------------
    #  Arayüz / API için
    # ------------------------------------------------------------------
    def durum(self) -> dict:
        """Şu an ne algılanıyor, sayaç ne durumda, bugün toplam ne kadar çalışıldı."""
        with self._kilit:
            goruntu = dict(self._goruntu)
            calisiyor = goruntu.get("hukum") == DERS and not self.duraklatildi
            # Veritabanına henüz yazılmamış son birkaç saniye (sayaç akıcı görünsün diye).
            yazilmamis = max(0.0, self._son_tik - self._son_kayit) if calisiyor and self._son_tik is not None else 0.0
            duraklatildi = self.duraklatildi
            aktif_manuel = self._aktif_proje

        bugun_gunu = self.depo.bugun()
        bas, bit = self.depo.gun_araligi(bugun_gunu)
        bugun = self.depo.ders_suresi(bas, bit) + yazilmamis
        return {
            # Arayüz "bugün"ü tarayıcı saatinden değil buradan alır (gun_baslangici'na göre mantıksal gün).
            "bugun": bugun_gunu.isoformat(),
            "gun_baslangici_dk": self.depo.gun_baslangici_dk,
            "duraklatildi": duraklatildi,
            "calisiyor": calisiyor,          # Sayaç şu an ilerliyor mu?
            "bugun_ders_sn": round(bugun),
            "aktif_manuel_proje": aktif_manuel or "",
            **goruntu,
        }

    def aralik_ders_ozeti(self, baslangic: float, bitis: float, simdi: float | None = None) -> tuple[int, int]:
        """Verilen [baslangic, bitis] aralığındaki (toplam_saniye, oturum_sayisi) değerini hesaplar.

        Süren çalışma oturumunun henüz veritabanına yazılmamış son birkaç saniyesi de aralığa kırpılarak eklenir.
        """
        if bitis <= baslangic:
            return 0, 0
        with self._kilit:
            calisiyor = self._goruntu.get("hukum") == DERS and not self.duraklatildi
            if simdi is None:
                son_tik = self._son_tik
            elif self._son_tik is not None and simdi - self._son_tik > UYKU_ESIGI_SN:
                # Döngü uyku sonrası henüz tik atmadıysa uyku süresini ek süre olarak sayma.
                son_tik = self._son_tik
            else:
                son_tik = simdi
            son_kayit = self._son_kayit
            oturum_bas = self._oturum_baslangic

        kayitli_sn, adet = self.depo.aralik_ders_ozeti(baslangic, bitis)
        ek_sn = 0.0
        if calisiyor and son_tik is not None and son_kayit > 0 and son_tik > son_kayit:
            ek_bas = max(baslangic, son_kayit)
            ek_bit = min(bitis, son_tik)
            if ek_bit > ek_bas:
                ek_sn = ek_bit - ek_bas
                # Oturum henüz veritabanına sıfır uzunluklu yazılmışsa oturum sayısına dahil et
                if oturum_bas is not None and son_kayit <= oturum_bas and oturum_bas < bitis:
                    adet = max(1, adet)
        return round(kayitli_sn + ek_sn), adet
