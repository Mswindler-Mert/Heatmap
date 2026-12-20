package io.github.mswindlermert.heatmap

import java.util.Locale

/**
 * Ders sayilabilecek Android uygulama paketlerinin secim, dogrulama ve gizlilik kurallari.
 *
 * Tasarim notu (CheckPaper izinli paket listesinden uyarlanmistir):
 * - Yalnizca gecerli Android paket adlari (`<= 150` karakter) kabul edilir.
 * - YouTube ve turevleri (`com.google.android.youtube*`, `com.google.android.apps.youtube*`)
 *   hicbir zaman ders uygulamasi olarak secilemez ve esitlenemez.
 * - Varsayilan olarak yalnizca Samsung Notes (`com.samsung.android.app.notes`) secilidir.
 */
object DersUygulamalari {

    const val SAMSUNG_NOTES_PAKETI: String = "com.samsung.android.app.notes"
    const val EN_UZUN_PAKET_BOYUTU: Int = 150

    /** Ilk kurulumda varsayilan ders uygulamasi listesi. */
    val VARSAYILAN_PAKETLER: Set<String> = setOf(SAMSUNG_NOTES_PAKETI)

    /** Supabase `cihaz_oturumlari.uygulama` sutun kisitiyla birebir ayni paket adi deseni. */
    private val PAKET_DESENI: Regex =
        Regex("^[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z0-9_]+)+$")

    /** YouTube, YouTube Music, YouTube Kids vb. paketleri kesin olarak engelleyen desen. */
    private val YOUTUBE_YASAK_DESENI: Regex =
        Regex("^com\\.google\\.android\\.(youtube|apps\\.youtube)", RegexOption.IGNORE_CASE)

    /**
     * Mobil tarayici paketleri. Android, baska uygulamanin icindeki sekme basligini veya URL'yi
     * paylasmadigi icin kullanici bir tarayiciyi ders uygulamasi olarak isaretlerse uyari gosterilir.
     */
    private val BILINEN_TARAYICILAR: Set<String> = setOf(
        "com.sec.android.app.sbrowser",
        "com.android.chrome",
        "org.mozilla.firefox",
        "com.brave.browser",
        "com.microsoft.emmx",
        "com.opera.browser",
        "com.vivaldi.browser"
    )

    /** Paket adinin YouTube ailesine ait olup olmadigini kontrol eder. */
    fun yasakliMi(paket: String?): Boolean {
        val temiz = paket?.trim() ?: return false
        if (temiz.isEmpty()) return false
        return YOUTUBE_YASAK_DESENI.containsMatchIn(temiz)
    }

    /** Paket adinin bicim ve uzunluk (`<= 150`) acisindan gecerli olup olmadigini dogrular. */
    fun paketGecerliMi(paket: String?): Boolean {
        val temiz = paket?.trim() ?: return false
        if (temiz.isEmpty() || temiz.length > EN_UZUN_PAKET_BOYUTU) return false
        return PAKET_DESENI.matches(temiz)
    }

    /** Paketin ders uygulamasi olarak secilip buluta gonderilebilecegini kontrol eder. */
    fun secilebilirMi(paket: String?): Boolean {
        return paketGecerliMi(paket) && !yasakliMi(paket)
    }

    /** Verilen kumedeki gecersiz veya YouTube paketlerini ayiklayarak temiz kume dondurur. */
    fun listeyiTemizle(paketler: Set<String>): Set<String> {
        val temizListe = LinkedHashSet<String>()
        for (ham in paketler) {
            val temiz = ham.trim()
            if (secilebilirMi(temiz)) {
                temizListe.add(temiz)
            }
        }
        return temizListe
    }

    /** Paketin bilinen bir web tarayicisi olup olmadigini dondurur (arayuz uyarisi icin). */
    fun tarayiciMi(paket: String?): Boolean {
        val temiz = paket?.trim()?.lowercase(Locale.ROOT) ?: return false
        return temiz in BILINEN_TARAYICILAR
    }
}
