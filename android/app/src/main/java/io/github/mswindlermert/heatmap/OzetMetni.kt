package io.github.mswindlermert.heatmap

/** Satir: yerel filtre ekraninda gosterilen secili ders uygulamasi ve bugunku suresi. */
data class FiltreSatiri(
    val paket: String,
    val sureSaniye: Long
)

/** Ana ekran widget'inda gosterilecek uc satir. */
data class WidgetIcerigi(
    val sure: String,
    val detay: String,
    val alt: String
)

/**
 * Ekran ve ana ekran widget'i icin saf JVM metin bicimleyicileri (Android sinifi kullanmaz).
 */
object OzetMetni {

    /** Milisaniye cinsinden sureyi okunakli Turkce metne (`1 sa 35 dk`, `24 dk`, `0 dk`) cevirir. */
    fun sure(sureMs: Long): String {
        val toplamSn = sureMs.coerceAtLeast(0L) / 1000L
        if (toplamSn in 1L..59L) {
            return "$toplamSn sn"
        }
        val toplamDk = toplamSn / 60L
        val saat = toplamDk / 60L
        val dakika = toplamDk % 60L
        return when {
            saat > 0L && dakika > 0L -> "$saat sa $dakika dk"
            saat > 0L -> "$saat sa"
            else -> "$dakika dk"
        }
    }

    /** `Derin odak (≥25 dk): 2 blok · Gün başlangıcı: 04:00` */
    fun odakDetay(ozet: GunlukOdakOzeti): String {
        return "Derin odak (≥25 dk): ${ozet.derinBlokSayisi} blok · Gün başlangıcı: ${ozet.gunBaslangiciMetni}"
    }

    /** Widget ikinci satiri: en uzun blok ve derin blok sayisi. */
    fun widgetDetay(ozet: GunlukOdakOzeti): String {
        if (ozet.toplamSaniye <= 0L) {
            return "Henüz ders süresi yok"
        }
        return "En uzun blok ${sure(ozet.enUzunBlokMs)} · ${ozet.derinBlokSayisi} derin blok"
    }

    /** Bekleyen cevrimdisi kuyruk uyarisi; kuyruk bossa `null`. */
    fun bekleyenMetni(bekleyenSayisi: Int): String? {
        if (bekleyenSayisi <= 0) return null
        return "$bekleyenSayisi oturum bulut eşitlemesini bekliyor (cihazda güvende)"
    }

    /**
     * Secili ders paketlerini bugunku sureleriyle eslestirir: secili ama bugun suresi olmayanlar `0` ile
     * listelenir, secili olmayan paketler asla listeye girmez. Sira: sure azalan, sonra paket adi.
     */
    fun filtreSatirlari(
        seciliPaketler: Set<String>,
        paketSureleriSaniye: Map<String, Long>
    ): List<FiltreSatiri> {
        return seciliPaketler
            .filter { DersUygulamalari.secilebilirMi(it) }
            .map { FiltreSatiri(it, paketSureleriSaniye[it]?.coerceAtLeast(0L) ?: 0L) }
            .sortedWith(compareByDescending<FiltreSatiri> { it.sureSaniye }.thenBy { it.paket })
    }

    /**
     * Widget metnini cihaz durumuna gore uretir. Giris yoksa / izin yoksa sure yerine yonlendirme gosterilir;
     * widget hicbir durumda buluta ek veri gondermez.
     */
    fun widgetIcerigi(
        girisYapildi: Boolean,
        kullanimIzniVar: Boolean,
        ozet: GunlukOdakOzeti?,
        bekleyenSayisi: Int,
        sonBasariliMs: Long?,
        simdiMs: Long
    ): WidgetIcerigi {
        if (!girisYapildi) {
            return WidgetIcerigi("—", "Heatmap Mobil'e giriş yap", "")
        }
        if (!kullanimIzniVar || ozet == null) {
            return WidgetIcerigi("—", "Kullanım erişimi izni gerekli", "")
        }
        val alt = when {
            bekleyenSayisi > 0 -> "$bekleyenSayisi oturum eşitleme bekliyor"
            sonBasariliMs == null -> "Henüz bulut eşitlemesi yok"
            else -> "Son eşitleme: ${eskiMetni(simdiMs - sonBasariliMs)}"
        }
        return WidgetIcerigi(sure(ozet.toplamMs), widgetDetay(ozet), alt)
    }

    /** `şimdi`, `12 dk önce`, `3 sa önce`, `2 gün önce`. */
    fun eskiMetni(farkMs: Long): String {
        val dk = farkMs.coerceAtLeast(0L) / 60_000L
        return when {
            dk < 1L -> "şimdi"
            dk < 60L -> "$dk dk önce"
            dk < 24L * 60L -> "${dk / 60L} sa önce"
            else -> "${dk / (24L * 60L)} gün önce"
        }
    }
}
