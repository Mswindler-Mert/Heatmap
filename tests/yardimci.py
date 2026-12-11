"""Testler için ortak yardımcılar: SABİT SAAT.

Testler gerçek saate bakmaz; `Depo(..., saat=sabit_saat())` ile verilen sabit bir "şimdi" kullanır.
Böylece testler gecenin hangi saatinde (örn. gün sınırından önceki 00:00-04:00 arasında) ya da hangi
gün çalışırsa çalışsın aynı sonucu verir. (Bunu tests/test_gun.py içindeki bekçi test de denetler.)
"""

from datetime import datetime

# 18 Kasım 2026 Çarşamba 14:30 (yerel saat): gün sınırı ayarı ne olursa olsun "gün ortası".
SABIT_SIMDI = datetime(2026, 11, 18, 14, 30).timestamp()


def sabit_saat(simdi: float = SABIT_SIMDI):
    """Her çağrıldığında aynı epoch saniyesini veren işlev (Depo ve BulutSenkronlayici `saat=` parametresi)."""
    return lambda: simdi
