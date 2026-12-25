package io.github.mswindlermert.heatmap

/**
 * Android `UsageEvents` akisini temiz, cakismasiz ders oturumlarina donusturen saf hesaplayici.
 *
 * Tasarim notu (CheckPaper olay-tabanli kullanim toplayicisindan uyarlanmistir):
 * - Zaman disaridan parametre (`pencereBitisMs` ve `KullanimOlayi.zamanMs`) olarak verilir;
 *   sistem saati dogrudan okunmaz, boylece birim testleri deterministik calisir.
 * - Ders listesinde olmayan uygulamalar hicbir zaman kaydedilmez; yalnizca acik ders oturumunu
 *   o anda kapatmak icin kullanilir.
 * - Ekran kapandiginda veya cihaz kapandiginda acik oturum derhal sonlandirilir.
 * - Ayni uygulama icindeki ekran gecislerinden kaynaklanan `<= 5 sn` bosluklar birlestirilir.
 * - `6 saat` ust sinirini asan kesintisiz bloklar veri kaybetmeden 6 saatlik parcalara bolunur.
 */
enum class OlayTuru {
    ON_PLANA,
    ARKA_PLANA,
    EKRAN_KAPANDI,
    CIHAZ_KAPANDI
}

data class KullanimOlayi(
    val zamanMs: Long,
    val paket: String?,
    val tur: OlayTuru
)

data class DersOturumu(
    val paket: String,
    val baslangicMs: Long,
    val bitisMs: Long
) {
    val sureMs: Long
        get() = (bitisMs - baslangicMs).coerceAtLeast(0L)
}

object OturumToplayici {

    /** Ayni paketin ardisik iki oturumu arasindaki en buyuk birlestirme boslugu (5 saniye). */
    const val BIRLESTIRME_BOSLUGU_MS: Long = 5_000L

    /** Tek bir bulut oturum satirinin alabilecegi en uzun sure (6 saat). */
    const val EN_UZUN_OTURUM_MS: Long = 6L * 3600L * 1000L

    /**
     * Ham kullanim olaylarini izinli ders paketlerine gore suzer, birlestirir ve parcalar.
     */
    fun topla(
        olaylar: List<KullanimOlayi>,
        dersPaketleri: Set<String>,
        pencereBitisMs: Long
    ): List<DersOturumu> = altiSaatlikParcalaraBol(birlesikOturumlar(olaylar, dersPaketleri, pencereBitisMs))

    /**
     * [adayMs] bir oturumun icine dusuyorsa o oturumun baslangicini, dusmuyorsa [adayMs] degerini dondurur.
     *
     * Sonraki tarama buradan baslar. Tarama oturumun ortasindan baslarsa one gelme olayi gorunmez: uzun oturum
     * uzamaz, icindeki ekran degisimi de yeni kimlikli ve ust uste binen ikinci bir satir uretir.
     */
    fun bolmeyenBaslangic(
        olaylar: List<KullanimOlayi>,
        dersPaketleri: Set<String>,
        pencereBitisMs: Long,
        adayMs: Long
    ): Long = birlesikOturumlar(olaylar, dersPaketleri, pencereBitisMs)
        .firstOrNull { adayMs in it.baslangicMs..it.bitisMs }
        ?.baslangicMs
        ?: adayMs

    /** Bosluklari birlestirilmis, henuz 6 saatlik parcalara bolunmemis oturumlar. */
    private fun birlesikOturumlar(
        olaylar: List<KullanimOlayi>,
        dersPaketleri: Set<String>,
        pencereBitisMs: Long
    ): List<DersOturumu> {
        // Cift guvenlik: YouTube veya bicimi bozuk paketler burada da elenir.
        val izinliler = DersUygulamalari.listeyiTemizle(dersPaketleri)
        if (izinliler.isEmpty()) return emptyList()

        val siraliOlaylar = olaylar.sortedBy { it.zamanMs }
        val hamOturumlar = mutableListOf<DersOturumu>()

        var acikPaket: String? = null
        var acikBaslangicMs = 0L

        fun acikOturumuKapat(bitisMs: Long) {
            val mevcutPaket = acikPaket ?: return
            if (bitisMs > acikBaslangicMs) {
                hamOturumlar.add(
                    DersOturumu(
                        paket = mevcutPaket,
                        baslangicMs = acikBaslangicMs,
                        bitisMs = bitisMs
                    )
                )
            }
            acikPaket = null
            acikBaslangicMs = 0L
        }

        for (olay in siraliOlaylar) {
            if (olay.zamanMs > pencereBitisMs) {
                // Tarama penceresinin sonrasina dusen olaylari pencere sinirinda durdur.
                break
            }

            when (olay.tur) {
                OlayTuru.ON_PLANA -> {
                    val temizPaket = olay.paket?.trim()
                    if (temizPaket != null && temizPaket in izinliler) {
                        if (acikPaket != temizPaket) {
                            acikOturumuKapat(olay.zamanMs)
                            acikPaket = temizPaket
                            acikBaslangicMs = olay.zamanMs
                        }
                    } else {
                        // Ders disi uygulama on plana geldi: acik ders oturumunu kapat, digerini kaydetme.
                        acikOturumuKapat(olay.zamanMs)
                    }
                }

                OlayTuru.ARKA_PLANA -> {
                    val temizPaket = olay.paket?.trim()
                    if (acikPaket != null && temizPaket == acikPaket) {
                        acikOturumuKapat(olay.zamanMs)
                    }
                }

                OlayTuru.EKRAN_KAPANDI,
                OlayTuru.CIHAZ_KAPANDI -> {
                    acikOturumuKapat(olay.zamanMs)
                }
            }
        }

        // Pencere sonunda hala acik kalan ders oturumu varsa pencereBitisMs aninda kapat.
        if (acikPaket != null && pencereBitisMs > acikBaslangicMs) {
            acikOturumuKapat(pencereBitisMs)
        }

        if (hamOturumlar.isEmpty()) return emptyList()

        // Ayni paketin <= 5 sn bosluklu ardisik parcalarini (6 saati asmadikca) birlestir.
        val birlesmis = mutableListOf<DersOturumu>()
        for (oturum in hamOturumlar) {
            if (oturum.bitisMs <= oturum.baslangicMs) continue
            val son = birlesmis.lastOrNull()
            if (son != null && son.paket == oturum.paket) {
                val boslukMs = oturum.baslangicMs - son.bitisMs
                val yeniBitisMs = maxOf(son.bitisMs, oturum.bitisMs)
                val birlesikSureMs = yeniBitisMs - son.baslangicMs
                if (boslukMs in 0L..BIRLESTIRME_BOSLUGU_MS && birlesikSureMs <= EN_UZUN_OTURUM_MS) {
                    birlesmis[birlesmis.lastIndex] = son.copy(bitisMs = yeniBitisMs)
                    continue
                }
            }
            birlesmis.add(oturum)
        }

        return birlesmis
    }

    /** Tek basina 6 saati asan bloklari veri kaybetmeden 6 saatlik parcalara boler. */
    private fun altiSaatlikParcalaraBol(oturumlar: List<DersOturumu>): List<DersOturumu> {
        val sonuc = mutableListOf<DersOturumu>()
        for (oturum in oturumlar) {
            var imlec = oturum.baslangicMs
            while (oturum.bitisMs - imlec > EN_UZUN_OTURUM_MS) {
                val parcaBitis = imlec + EN_UZUN_OTURUM_MS
                sonuc.add(
                    DersOturumu(
                        paket = oturum.paket,
                        baslangicMs = imlec,
                        bitisMs = parcaBitis
                    )
                )
                imlec = parcaBitis
            }
            if (oturum.bitisMs > imlec) {
                sonuc.add(
                    DersOturumu(
                        paket = oturum.paket,
                        baslangicMs = imlec,
                        bitisMs = oturum.bitisMs
                    )
                )
            }
        }

        return sonuc
    }
}
