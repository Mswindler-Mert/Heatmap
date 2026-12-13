"""Modül 5 - Tarayıcı eklentisi dedektörü.

Bu modül kendi başına bir şey ölçmez: Brave/Chrome eklentisi (eklenti/ klasörü)
birkaç saniyede bir /api/tarayici adresine rapor gönderir, web sunucusu bunu
rapor_al() ile buraya bırakır. oku() en son raporu diğer modüllere aktarır:

    alan_adi : öndeki sekmenin sitesi, örn. "youtube.com"
    sesli    : sekme ses çalıyor mu (video gerçekten oynuyor mu)

Hüküm vermez (hep FIKRIM_YOK); başlık dedektörü bu bilgiyi kullanır.
Eklenti kurulu değilse ya da rapor bayatsa "bagli: False" der ve her şey
eskisi gibi (yalnızca sekme başlığıyla) çalışır.
"""

import re
import threading
import time

from heatmap.sinyal import FIKRIM_YOK, Dedektor, Sinyal

# Eklenti olay olmasa da 30 sn'de bir rapor gönderir; bundan eski rapora güvenmeyiz.
TAZELIK_SN = 75
_ALAN_ADI = re.compile(r"^[a-z0-9.-]{1,253}$")

# CheckPaper eşitlemesi için TEK istisna: Chess Coach'un GitHub Pages yolu. Yalnızca bu yol ön eki
# korunur (diğer hiçbir adres yolu alınmaz); böylece "mswindler-mert.github.io" altındaki başka
# sayfalar chess-coach sayılmaz.
CHESS_COACH_ALANI = "mswindler-mert.github.io/chess-coach"
# Mobil/www ön ekleri atılır: "m.youtube.com" -> "youtube.com".
_ATILAN_ONEKLER = ("www.", "m.", "mobile.")
# Eski/kısa adresler tek ada çevrilir.
_ALAN_TAKMA_ADLARI = {"twitter.com": "x.com", "youtu.be": "youtube.com"}


def alan_adini_temizle(alan_adi: str) -> str:
    """Gelen site adını küçültür; www./m./mobile. ön eklerini atar; geçersizse boş döner.

    - twitter.com -> x.com, youtu.be -> youtube.com
    - Yol (/...) YALNIZCA `mswindler-mert.github.io/chess-coach` için korunur (büyük/küçük harf duyarsız,
      nokta/eğik çizgi sınırıyla); başka her yol içeren değer boş döner.
    """
    alan = (alan_adi or "").strip().lower()
    if alan == CHESS_COACH_ALANI or alan.startswith(CHESS_COACH_ALANI + "/"):
        return CHESS_COACH_ALANI
    degisti = True
    while degisti:   # "www.m.x.com" gibi üst üste ön ekler için
        degisti = False
        for onek in _ATILAN_ONEKLER:
            # Ön ekten sonra en az bir nokta kalmalı ("m.com" -> "com" olmasın)
            if alan.startswith(onek) and "." in alan[len(onek):]:
                alan = alan[len(onek):]
                degisti = True
    alan = _ALAN_TAKMA_ADLARI.get(alan, alan)
    return alan if _ALAN_ADI.match(alan) else ""


class TarayiciDedektoru(Dedektor):
    ad = "tarayici"

    def __init__(self, saat=time.time):
        """saat: şimdiki zamanı veren fonksiyon (testlerde sahte saat verilir)."""
        self.saat = saat
        self._kilit = threading.Lock()  # Web sunucusu yazar, takip döngüsü okur
        self._rapor = None
        self._rapor_zamani = 0.0

    def rapor_al(self, alan_adi: str, sesli: bool, odakta: bool) -> None:
        """Eklentiden gelen raporu saklar (web sunucusu thread'inden çağrılır)."""
        with self._kilit:
            self._rapor = {"alan_adi": alan_adini_temizle(alan_adi), "sesli": bool(sesli), "odakta": bool(odakta)}
            self._rapor_zamani = self.saat()

    def oku(self, onceki: dict[str, Sinyal]) -> Sinyal:
        pencere = onceki.get("pencere")
        if pencere is None or not pencere.detay.get("tarayici"):
            return Sinyal(self.ad, FIKRIM_YOK, "Önde tarayıcı yok", {"bagli": False})

        with self._kilit:
            rapor, zaman = self._rapor, self._rapor_zamani
        if rapor is None or self.saat() - zaman > TAZELIK_SN:
            return Sinyal(self.ad, FIKRIM_YOK, "Eklentiden haber yok (yalnızca başlığa bakılıyor)", {"bagli": False})
        if not rapor["odakta"]:
            # Önde bir tarayıcı var ama eklentili tarayıcı değil (başka tarayıcı ya da profil).
            return Sinyal(self.ad, FIKRIM_YOK, "Öndeki tarayıcıda eklenti yok", {"bagli": False})

        site = rapor["alan_adi"] or "tarayıcı sayfası"
        ses = "ses çalıyor" if rapor["sesli"] else "ses yok"
        return Sinyal(self.ad, FIKRIM_YOK, f"{site} · {ses}",
                      {"bagli": True, "alan_adi": rapor["alan_adi"], "sesli": rapor["sesli"]})
