package app.heatmap.android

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

/** Widget'ta sure ve hedef satiri hep var; digerleri yalnizca yer varsa gorunur. */
data class WidgetSatirlari(val cubuk: Boolean, val altSatir: Boolean)

/** Ana ekranda en cok bir uyari gorunur; sira onem sirasidir. */
enum class UyariTuru { IZIN_YOK, UYGULAMA_YOK, ESITLEME_HATASI, PIL_KISITLI }

/**
 * Ekran ve ana ekran widget'i icin saf JVM metin bicimleyicileri (Android sinifi kullanmaz).
 */
object OzetMetni {

    private const val PIL_UYARI_MS: Long = 6L * 3_600_000L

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

    /** `Hedefe 20 dk kaldı` / `Hedef tuttu`; hedef kapaliysa (`0`) `null`. */
    fun hedefMetni(toplamSaniye: Long, hedefDk: Int): String? {
        if (hedefDk <= 0) return null
        val kalanSn = hedefDk * 60L - toplamSaniye
        if (kalanSn <= 0L) return "Hedef tuttu"
        // Yukari yuvarla: 30 saniye kala "0 dk kaldi" yazmasin.
        return "Hedefe ${sure((kalanSn + 59L) / 60L * 60_000L)} kaldı"
    }

    /** Hedefin yuzde kaci doldu (0-100); hedef kapaliysa 0. */
    fun hedefYuzdesi(toplamSaniye: Long, hedefDk: Int): Int {
        if (hedefDk <= 0) return 0
        return (toplamSaniye * 100L / (hedefDk * 60L)).coerceIn(0L, 100L).toInt()
    }

    /**
     * Ana ekranda gosterilecek tek uyari; her sey yolundaysa `null`. Pil kisitlamasi tek basina uyari
     * degildir: yalnizca esitleme gercekten gecikmisse ([PIL_UYARI_MS]) soylenir.
     */
    fun uyariSec(
        kullanimIzniVar: Boolean,
        uygulamaSecili: Boolean,
        sonHata: String,
        pilMuaf: Boolean,
        sonBasariliMs: Long?,
        simdiMs: Long
    ): UyariTuru? = when {
        !kullanimIzniVar -> UyariTuru.IZIN_YOK
        !uygulamaSecili -> UyariTuru.UYGULAMA_YOK
        sonHata.isNotBlank() -> UyariTuru.ESITLEME_HATASI
        !pilMuaf && sonBasariliMs != null && simdiMs - sonBasariliMs > PIL_UYARI_MS -> UyariTuru.PIL_KISITLI
        else -> null
    }

    /** Ana ekranin alt satiri: `Son eşitleme 12 dk önce` ve varsa bekleyen oturumlar. */
    fun esitlemeSatiri(sonBasariliMs: Long?, bekleyenSayisi: Int, simdiMs: Long): String {
        val son = if (sonBasariliMs == null) {
            "Henüz eşitlenmedi"
        } else {
            "Son eşitleme: ${eskiMetni(simdiMs - sonBasariliMs)}"
        }
        return if (bekleyenSayisi > 0) "$son, $bekleyenSayisi oturum bekliyor" else son
    }

    /** Widget yuksekligine (dp) sigan satirlar; yukseklik bilinmiyorsa (`0`) yalnizca cubuk. */
    fun widgetSatirlari(boyDp: Int): WidgetSatirlari =
        WidgetSatirlari(cubuk = boyDp <= 0 || boyDp >= 84, altSatir = boyDp >= 100)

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
        simdiMs: Long,
        hedefDk: Int = 0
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
        val detay = hedefMetni(ozet.toplamSaniye, hedefDk) ?: widgetDetay(ozet)
        return WidgetIcerigi(sure(ozet.toplamMs), detay, alt)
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
