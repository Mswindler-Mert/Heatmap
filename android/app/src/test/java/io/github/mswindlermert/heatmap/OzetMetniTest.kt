package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

class OzetMetniTest {

    private val simdi = 1797688800000L

    private fun ozet(toplamSn: Long = 0L, derin: Int = 0, enUzunSn: Long = 0L, paketler: Map<String, Long> = emptyMap()) =
        GunlukOdakOzeti(
            gunTarihi = LocalDate.of(2026, 12, 19),
            gunBaslangicMs = simdi - 13L * 3_600_000L,
            bitisMs = simdi,
            gunBaslangiciMetni = "04:00",
            toplamSaniye = toplamSn,
            derinBlokSayisi = derin,
            enUzunBlokSaniye = enUzunSn,
            paketSureleriSaniye = paketler
        )

    @Test
    fun sureBicimiTurkceVeTutarli() {
        assertEquals("0 dk", OzetMetni.sure(0L))
        assertEquals("0 dk", OzetMetni.sure(-5L))
        assertEquals("45 sn", OzetMetni.sure(45_000L))
        assertEquals("24 dk", OzetMetni.sure(24L * 60_000L))
        assertEquals("1 sa", OzetMetni.sure(3_600_000L))
        assertEquals("1 sa 35 dk", OzetMetni.sure(95L * 60_000L))
    }

    @Test
    fun odakDetayVeWidgetDetayMetinleri() {
        assertEquals(
            "Derin odak (≥25 dk): 2 blok · Gün başlangıcı: 04:00",
            OzetMetni.odakDetay(ozet(derin = 2))
        )
        assertEquals("Henüz ders süresi yok", OzetMetni.widgetDetay(ozet()))
        assertEquals(
            "En uzun blok 40 dk · 1 derin blok",
            OzetMetni.widgetDetay(ozet(toplamSn = 3000L, derin = 1, enUzunSn = 2400L))
        )
    }

    @Test
    fun bekleyenMetniYalnizKuyrukVarkenGelir() {
        assertNull(OzetMetni.bekleyenMetni(0))
        assertTrue(OzetMetni.bekleyenMetni(4)!!.startsWith("4 oturum"))
    }

    @Test
    fun filtreSatirlariSecilileriSureyeGoreSiralarSecilmeyeniAlmaz() {
        val satirlar = OzetMetni.filtreSatirlari(
            seciliPaketler = setOf("com.samsung.android.app.notes", "com.example.ders", "com.google.android.youtube"),
            paketSureleriSaniye = mapOf(
                "com.example.ders" to 900L,
                "com.baska.secilmemis" to 5000L
            )
        )
        assertEquals(listOf("com.example.ders", "com.samsung.android.app.notes"), satirlar.map { it.paket })
        assertEquals(listOf(900L, 0L), satirlar.map { it.sureSaniye })
        assertFalse(satirlar.any { it.paket.contains("youtube") || it.paket.contains("secilmemis") })
    }

    @Test
    fun widgetIcerigiDurumlaraGoreYonlendirir() {
        val girisYok = OzetMetni.widgetIcerigi(false, true, null, 0, null, simdi)
        assertEquals("—", girisYok.sure)
        assertTrue(girisYok.detay.contains("giriş"))

        val izinYok = OzetMetni.widgetIcerigi(true, false, null, 0, null, simdi)
        assertTrue(izinYok.detay.contains("izni"))

        val tam = OzetMetni.widgetIcerigi(
            true, true, ozet(toplamSn = 5700L, derin = 1, enUzunSn = 3000L), 0, simdi - 12L * 60_000L, simdi
        )
        assertEquals("1 sa 35 dk", tam.sure)
        assertEquals("Son eşitleme: 12 dk önce", tam.alt)

        val bekleyenli = OzetMetni.widgetIcerigi(true, true, ozet(), 3, simdi, simdi)
        assertEquals("3 oturum eşitleme bekliyor", bekleyenli.alt)

        val ilk = OzetMetni.widgetIcerigi(true, true, ozet(), 0, null, simdi)
        assertEquals("Henüz bulut eşitlemesi yok", ilk.alt)
    }

    @Test
    fun eskiMetniAraliklari() {
        assertEquals("şimdi", OzetMetni.eskiMetni(30_000L))
        assertEquals("şimdi", OzetMetni.eskiMetni(-1L))
        assertEquals("59 dk önce", OzetMetni.eskiMetni(59L * 60_000L))
        assertEquals("3 sa önce", OzetMetni.eskiMetni(3L * 3_600_000L + 5L * 60_000L))
        assertEquals("2 gün önce", OzetMetni.eskiMetni(49L * 3_600_000L))
    }
}
