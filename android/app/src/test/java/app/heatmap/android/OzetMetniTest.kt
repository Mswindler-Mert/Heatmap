package app.heatmap.android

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
    fun hedefMetniVeYuzdesi() {
        assertNull(OzetMetni.hedefMetni(600L, 0))
        assertEquals("Hedefe 20 dk kaldı", OzetMetni.hedefMetni(40L * 60L, 60))
        assertEquals("Hedefe 1 dk kaldı", OzetMetni.hedefMetni(3_570L, 60))
        assertEquals("Hedef tuttu", OzetMetni.hedefMetni(3_600L, 60))
        assertEquals(0, OzetMetni.hedefYuzdesi(600L, 0))
        assertEquals(50, OzetMetni.hedefYuzdesi(1_800L, 60))
        assertEquals(100, OzetMetni.hedefYuzdesi(9_000L, 60))
    }

    @Test
    fun uyariYalnizSorunVarkenVeOnemSirasinaGoreGelir() {
        fun sec(izin: Boolean = true, secili: Boolean = true, hata: String = "", pil: Boolean = true, son: Long? = simdi) =
            OzetMetni.uyariSec(izin, secili, hata, pil, son, simdi)

        assertNull(sec())
        assertEquals(UyariTuru.IZIN_YOK, sec(izin = false, secili = false, hata = "x", pil = false))
        assertEquals(UyariTuru.UYGULAMA_YOK, sec(secili = false, hata = "x"))
        assertEquals(UyariTuru.ESITLEME_HATASI, sec(hata = "Ağ yok", pil = false))
        // Pil kısıtlı ama eşitleme yürüyorsa rahatsız etme
        assertNull(sec(pil = false))
        assertNull(sec(pil = false, son = null))
        assertEquals(UyariTuru.PIL_KISITLI, sec(pil = false, son = simdi - 7L * 3_600_000L))
    }

    @Test
    fun esitlemeSatiriVeHedefliWidget() {
        assertEquals("Henüz eşitlenmedi", OzetMetni.esitlemeSatiri(null, 0, simdi))
        assertEquals("Son eşitleme: 12 dk önce, 3 oturum bekliyor", OzetMetni.esitlemeSatiri(simdi - 12L * 60_000L, 3, simdi))
        val tuttu = OzetMetni.widgetIcerigi(true, true, ozet(toplamSn = 3_700L), 0, simdi, simdi, hedefDk = 60)
        assertEquals("Hedef tuttu", tuttu.detay)
    }

    @Test
    fun widgetKucukkenYalnizSiganSatirlarKalir() {
        assertEquals(WidgetSatirlari(cubuk = false, altSatir = false), OzetMetni.widgetSatirlari(70))
        assertEquals(WidgetSatirlari(cubuk = true, altSatir = false), OzetMetni.widgetSatirlari(90))
        assertEquals(WidgetSatirlari(cubuk = true, altSatir = true), OzetMetni.widgetSatirlari(110))
        assertEquals(WidgetSatirlari(cubuk = true, altSatir = false), OzetMetni.widgetSatirlari(0))
    }

    @Test
    fun sehirHesabi() {
        assertEquals(0, SehirHesabi.yananPencere(0L))
        assertEquals(1, SehirHesabi.yananPencere(5L))
        assertEquals(5, SehirHesabi.yananPencere(25L * 60L))
        assertEquals(2, SehirHesabi.katSayisi(60L, 8))
        assertEquals(4, SehirHesabi.katSayisi(60L * 60L, 8))
        assertEquals(8, SehirHesabi.katSayisi(5L * 3_600L, 8))
        assertEquals(0.5f, SehirHesabi.ayOrani(0L, 0), 0.001f)
        assertEquals(1f, SehirHesabi.ayOrani(9_000L, 60), 0.001f)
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
