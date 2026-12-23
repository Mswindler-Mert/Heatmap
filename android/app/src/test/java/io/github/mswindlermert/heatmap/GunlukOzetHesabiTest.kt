package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class GunlukOzetHesabiTest {

    private val istanbul: ZoneId = ZoneId.of("Europe/Istanbul")
    private val saatMs = 3_600_000L
    private val dkMs = 60_000L

    // 2026-12-19T14:00:00Z = 17:00 Istanbul (UTC+3); 04:00 mantiksal gun siniri = 13 saat once.
    private val simdi = 1797688800000L
    private val gunBas = simdi - 13L * saatMs
    private val notlar = "com.samsung.android.app.notes"
    private val baska = "com.example.ders"

    @Test
    fun gunBaslangiciDogrulamaGecersizDegerlerdeVarsayilanaDoner() {
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula(null))
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula("abc"))
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula("13:00"))
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula("04:60"))
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula("12:30"))
        assertEquals("12:00", GunlukOzetHesabi.gunBaslangiciniDogrula("12:00"))
        assertEquals("04:00", GunlukOzetHesabi.gunBaslangiciniDogrula("4:00"))
        assertEquals("00:00", GunlukOzetHesabi.gunBaslangiciniDogrula(" 0:00 "))
    }

    @Test
    fun ogleSonrasiAyniTakvimGunuPenceresi() {
        val p = GunlukOzetHesabi.mantiksalGunPenceresi(simdi, istanbul, "04:00")
        assertEquals(LocalDate.of(2026, 12, 19), p.gunTarihi)
        assertEquals(gunBas, p.gunBaslangicMs)
        assertEquals(simdi, p.bitisMs)
    }

    @Test
    fun gece0130OncekiMantiksalGuneDuser() {
        val geceYarisiSonrasi = simdi + 8L * saatMs + 30L * dkMs // 2026-12-20 01:30 Istanbul
        val p = GunlukOzetHesabi.mantiksalGunPenceresi(geceYarisiSonrasi, istanbul, "04:00")
        assertEquals(LocalDate.of(2026, 12, 19), p.gunTarihi)
        assertEquals(gunBas, p.gunBaslangicMs)

        val gece00 = GunlukOzetHesabi.mantiksalGunPenceresi(geceYarisiSonrasi, istanbul, "00:00")
        assertEquals(LocalDate.of(2026, 12, 20), gece00.gunTarihi)
    }

    @Test
    fun hesaplaGunSinirinaKirparBirlestirirVeDerinBloklariSayar() {
        val oturumlar = listOf(
            // 03:00-05:00 -> yalniz 04:00-05:00 (60 dk) sayilir.
            DersOturumu(notlar, gunBas - saatMs, gunBas + saatMs),
            // 09:00-09:20 + 09:20-09:40 bitisik -> tek 40 dk derin blok.
            DersOturumu(notlar, gunBas + 5L * saatMs, gunBas + 5L * saatMs + 20L * dkMs),
            DersOturumu(notlar, gunBas + 5L * saatMs + 20L * dkMs, gunBas + 5L * saatMs + 40L * dkMs),
            // Baska bir ders uygulamasinda 10 dk (derin degil).
            DersOturumu(baska, gunBas + 6L * saatMs, gunBas + 6L * saatMs + 10L * dkMs),
            // YouTube asla sayilmaz.
            DersOturumu("com.google.android.youtube", gunBas + 7L * saatMs, gunBas + 8L * saatMs),
            // Simdiden sonra: tamamen disarida.
            DersOturumu(notlar, simdi + saatMs, simdi + 2L * saatMs)
        )

        val ozet = GunlukOzetHesabi.hesapla(oturumlar, simdi, istanbul, "04:00")
        assertEquals(110L * 60L, ozet.toplamSaniye)
        assertEquals(2, ozet.derinBlokSayisi)
        assertEquals(60L * 60L, ozet.enUzunBlokSaniye)
        assertEquals(110L * 60L * 1000L, ozet.toplamMs)
        assertEquals(mapOf(notlar to 100L * 60L, baska to 10L * 60L), ozet.paketSureleriSaniye)
        assertEquals(listOf(notlar, baska), ozet.paketSureleriSaniye.keys.toList())
        assertEquals("04:00", ozet.gunBaslangiciMetni)
    }

    @Test
    fun devamEdenOturumSimdidenSonraKirpilir() {
        val ozet = GunlukOzetHesabi.hesapla(
            listOf(DersOturumu(notlar, simdi - 30L * dkMs, simdi + 30L * dkMs)),
            simdi,
            istanbul
        )
        assertEquals(30L * 60L, ozet.toplamSaniye)
        assertEquals(1, ozet.derinBlokSayisi)
    }

    @Test
    fun ortusenOturumlarCiftSayilmaz() {
        val ozet = GunlukOzetHesabi.hesapla(
            listOf(
                DersOturumu(notlar, gunBas + saatMs, gunBas + 2L * saatMs),
                DersOturumu(baska, gunBas + saatMs + 30L * dkMs, gunBas + 2L * saatMs + 30L * dkMs)
            ),
            simdi,
            istanbul
        )
        assertEquals(90L * 60L, ozet.toplamSaniye)
        assertEquals(1, ozet.derinBlokSayisi)
        assertEquals(60L * 60L, ozet.paketSureleriSaniye[notlar])
        assertEquals(60L * 60L, ozet.paketSureleriSaniye[baska])
    }

    @Test
    fun oturumYoksaSifirOzetVerir() {
        val ozet = GunlukOzetHesabi.hesapla(emptyList(), simdi, istanbul)
        assertEquals(0L, ozet.toplamSaniye)
        assertEquals(0, ozet.derinBlokSayisi)
        assertTrue(ozet.paketSureleriSaniye.isEmpty())
    }

    @Test
    fun yirmiBesDakikaTamEsiktirYirmiDortDakikaDegil() {
        val tam = GunlukOzetHesabi.hesapla(
            listOf(DersOturumu(notlar, gunBas + saatMs, gunBas + saatMs + 25L * dkMs)),
            simdi,
            istanbul
        )
        val eksik = GunlukOzetHesabi.hesapla(
            listOf(DersOturumu(notlar, gunBas + saatMs, gunBas + saatMs + 24L * dkMs + 59_000L)),
            simdi,
            istanbul
        )
        assertEquals(1, tam.derinBlokSayisi)
        assertEquals(0, eksik.derinBlokSayisi)
    }
}
