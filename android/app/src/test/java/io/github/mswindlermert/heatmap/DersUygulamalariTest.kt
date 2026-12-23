package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale

class DersUygulamalariTest {

    @Test
    fun varsayilanPaketSamsungNotesVeSecilebilir() {
        assertEquals(
            setOf("com.samsung.android.app.notes"),
            DersUygulamalari.VARSAYILAN_PAKETLER
        )
        assertTrue(DersUygulamalari.secilebilirMi("com.samsung.android.app.notes"))
    }

    @Test
    fun youtubeVeTumTurevleriKesinlikleYasakli() {
        val yasaklilar = listOf(
            "com.google.android.youtube",
            "com.google.android.youtube.tv",
            "com.google.android.youtube.music",
            "com.google.android.apps.youtube.music",
            "com.google.android.apps.youtube.kids",
            "com.google.android.apps.youtube.creator",
            "COM.GOOGLE.ANDROID.YOUTUBE",
            "  com.google.android.apps.youtube.music  "
        )
        for (paket in yasaklilar) {
            assertTrue("$paket yasakli sayilmali", DersUygulamalari.yasakliMi(paket))
            assertFalse("$paket secilebilir olmamali", DersUygulamalari.secilebilirMi(paket))
        }
    }

    @Test
    fun paketBicimDogrulamasiVeUzunlukSiniri() {
        assertTrue(DersUygulamalari.paketGecerliMi("com.samsung.android.app.notes"))
        assertTrue(DersUygulamalari.paketGecerliMi("com.xodo.pdf.reader"))
        assertTrue(DersUygulamalari.paketGecerliMi("org.readera_app.v2"))

        // Tam 150 karakterlik gecerli paket adi kabul edilmeli, 151 karakter reddedilmeli.
        val tam150 = "com." + "a".repeat(146)
        val tam151 = "com." + "a".repeat(147)
        assertEquals(150, tam150.length)
        assertEquals(151, tam151.length)
        assertTrue(DersUygulamalari.paketGecerliMi(tam150))
        assertFalse(DersUygulamalari.paketGecerliMi(tam151))

        val gecersizler = listOf(
            null,
            "",
            "   ",
            "tekbolum",
            "1com.ornek.uygulama",
            "com..uygulama",
            "com.ornek.",
            ".com.ornek",
            "com.ornek-tire.uygulama",
            "com.ornek bosluk.uygulama",
            "com.ornek/yol"
        )
        for (paket in gecersizler) {
            assertFalse("'$paket' gecersiz olmali", DersUygulamalari.paketGecerliMi(paket))
            assertFalse("'$paket' secilememeli", DersUygulamalari.secilebilirMi(paket))
        }
    }

    @Test
    fun tarayiciTespitiTurkceYerelAyardaDaDogruCalisir() {
        val eskiLocale = Locale.getDefault()
        try {
            Locale.setDefault(Locale.forLanguageTag("tr-TR"))
            assertTrue(DersUygulamalari.tarayiciMi("com.sec.android.app.sbrowser"))
            assertTrue(DersUygulamalari.tarayiciMi("com.android.chrome"))
            assertTrue(DersUygulamalari.tarayiciMi("org.mozilla.firefox"))
            assertTrue(DersUygulamalari.tarayiciMi("com.brave.browser"))
            assertTrue(DersUygulamalari.tarayiciMi("com.microsoft.emmx"))
            assertTrue(DersUygulamalari.tarayiciMi("com.opera.browser"))
            assertTrue(DersUygulamalari.tarayiciMi("COM.VIVALDI.BROWSER"))

            assertFalse(DersUygulamalari.tarayiciMi("com.samsung.android.app.notes"))
            assertFalse(DersUygulamalari.tarayiciMi(null))
        } finally {
            Locale.setDefault(eskiLocale)
        }
    }

    @Test
    fun listeyiTemizleYoutubeVeBozukPaketleriAyiklar() {
        val karisik = setOf(
            "  com.samsung.android.app.notes ",
            "com.google.android.youtube",
            "com.google.android.apps.youtube.kids",
            "gecersiz-paket",
            "",
            "com.xodo.pdf.reader"
        )
        val temiz = DersUygulamalari.listeyiTemizle(karisik)
        assertEquals(
            setOf("com.samsung.android.app.notes", "com.xodo.pdf.reader"),
            temiz
        )
    }
}
