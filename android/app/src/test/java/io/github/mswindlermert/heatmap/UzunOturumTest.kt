package io.github.mswindlermert.heatmap

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 15 dakikada bir esitlenen tabletin benzetimi: olay kaynagi yalnizca istenen pencereyi verir,
 * sahte bulut satirlari kimlige gore gunceller (upsert).
 */
class UzunOturumTest {

    private val notlar = "com.samsung.android.app.notes"
    private val pdf = "com.xodo.pdf.reader"
    private val gun = 1797638400000L // 2026-12-19T00:00:00Z

    private fun saat(s: Int, dk: Int = 0, sn: Int = 0): Long = gun + (s * 3600L + dk * 60L + sn) * 1000L

    private fun on(ms: Long, paket: String? = notlar) = KullanimOlayi(ms, paket, OlayTuru.ON_PLANA)
    private fun arka(ms: Long, paket: String = notlar) = KullanimOlayi(ms, paket, OlayTuru.ARKA_PLANA)

    private data class Satir(val uygulama: String, val baslangicMs: Long, val bitisMs: Long)

    private class SahteDepo(paketler: Set<String>) : EsitlemeDeposu {
        override val cihazId: String = "550e8400-e29b-41d4-a716-446655440000"
        override val cihazAdi: String = "Galaxy Tab S9"
        override val cihazTuru: String = "tablet"
        override var userId: String = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
        override var yenilemeJetoni: String = "jeton"
        override var dersPaketleri: Set<String> = paketler
        override var sonBasariliMs: Long? = null
        override var sonrakiTaramaMs: Long? = null
        override var sonHata: String = ""
        override var sonGonderilenSayisi: Int = 0
        override var bekleyenOturumlarJson: String = ""

        override fun basariliEsitlemeKaydet(zamanMs: Long, gonderilenSayisi: Int, sonrakiTaramaMs: Long) {
            sonBasariliMs = zamanMs
            sonGonderilenSayisi = gonderilenSayisi
            this.sonrakiTaramaMs = sonrakiTaramaMs
        }

        override fun hataKaydet(mesaj: String) {
            sonHata = mesaj
        }
    }

    private inner class Tablet(private val olaylar: List<KullanimOlayi>) : OlayKaynagi, BulutGonderici {
        val depo = SahteDepo(setOf(notlar, pdf))
        val bulut = LinkedHashMap<String, Satir>()
        var agVar = true
        var sonPencere: Pair<Long, Long> = Pair(0L, 0L)

        override fun olaylariOku(baslangicMs: Long, bitisMs: Long): List<KullanimOlayi> {
            sonPencere = Pair(baslangicMs, bitisMs)
            return olaylar.filter { it.zamanMs in baslangicMs until bitisMs }
        }

        override fun tokenYenile(yenilemeJetoni: String): OturumBilgisi {
            if (!agVar) throw BulutIstemciHatasi("baglanti yok")
            return OturumBilgisi(depo.userId, "ogrenci@ornek.com", "erisim", yenilemeJetoni)
        }

        override fun oturumlariGonder(erisimJetoni: String, satirlar: List<BulutOturumSatiri>) {
            for (satir in satirlar) {
                bulut[satir.id] = Satir(
                    satir.uygulama,
                    Instant.parse(satir.baslangic).toEpochMilli(),
                    Instant.parse(satir.bitis).toEpochMilli()
                )
            }
        }

        fun esitle(ms: Long): EsitlemeSonucu = Esitleyici(this, this, depo, Saat { ms }).esitle()

        fun esitleArasi(basMs: Long, bitMs: Long) {
            for (ms in basMs..bitMs step 15L * 60_000L) esitle(ms)
        }

        fun satirlar(): List<Satir> = bulut.values.sortedBy { it.baslangicMs }
    }

    @Test
    fun ucBucukSaatlikTekEkranSonunaKadarUzar() {
        val tablet = Tablet(listOf(on(saat(10)), arka(saat(13, 30))))
        tablet.esitleArasi(saat(9, 50), saat(12, 50))
        // Oturum surerken de her esitlemede uzar.
        assertEquals(listOf(Satir(notlar, saat(10), saat(12, 50))), tablet.satirlar())
        tablet.esitleArasi(saat(13, 5), saat(18))
        assertEquals(listOf(Satir(notlar, saat(10), saat(13, 30))), tablet.satirlar())
    }

    @Test
    fun ekranDegisimliUzunOturumTekSatirKalir() {
        val tablet = Tablet(
            listOf(
                on(saat(10)), arka(saat(11)),
                on(saat(11, 0, 1)), arka(saat(12, 40)),
                on(saat(12, 40, 1)), arka(saat(13, 30))
            )
        )
        tablet.esitleArasi(saat(9, 50), saat(18))
        assertEquals(listOf(Satir(notlar, saat(10), saat(13, 30))), tablet.satirlar())
    }

    @Test
    fun kapanmisOturumTaramaSinirindaBolunmez() {
        val tablet = Tablet(
            listOf(on(saat(10)), arka(saat(10, 30)), on(saat(10, 30, 1)), arka(saat(10, 40)))
        )
        tablet.esitleArasi(saat(9, 50), saat(16))
        assertEquals(listOf(Satir(notlar, saat(10), saat(10, 40))), tablet.satirlar())
    }

    @Test
    fun baskaUygulamayaGecisIkiAyriOturumdur() {
        val tablet = Tablet(
            listOf(on(saat(9)), on(saat(12), pdf), arka(saat(12), notlar), arka(saat(15), pdf))
        )
        tablet.esitleArasi(saat(8, 50), saat(20))
        assertEquals(
            listOf(Satir(notlar, saat(9), saat(12)), Satir(pdf, saat(12), saat(15))),
            tablet.satirlar()
        )
    }

    @Test
    fun ekranKapanincaUzunOturumBiter() {
        val tablet = Tablet(
            listOf(
                on(saat(10)),
                KullanimOlayi(saat(13), null, OlayTuru.EKRAN_KAPANDI),
                on(saat(13, 20)), arka(saat(13, 25))
            )
        )
        tablet.esitleArasi(saat(9, 50), saat(18))
        assertEquals(
            listOf(Satir(notlar, saat(10), saat(13)), Satir(notlar, saat(13, 20), saat(13, 25))),
            tablet.satirlar()
        )
    }

    @Test
    fun altiSaatiAsanOturumAyniParcalaraBolunur() {
        val tablet = Tablet(listOf(on(saat(8)), arka(saat(17))))
        tablet.esitleArasi(saat(7, 50), saat(22))
        assertEquals(
            listOf(Satir(notlar, saat(8), saat(14)), Satir(notlar, saat(14), saat(17))),
            tablet.satirlar()
        )
    }

    @Test
    fun ekranDegisimiyleAltiSaatAsilincaSatirlarUstUsteBinmez() {
        val tablet = Tablet(
            listOf(on(saat(8)), arka(saat(12)), on(saat(12, 0, 1)), arka(saat(15)))
        )
        tablet.esitleArasi(saat(7, 50), saat(20))
        assertEquals(
            listOf(Satir(notlar, saat(8), saat(12)), Satir(notlar, saat(12, 0, 1), saat(15))),
            tablet.satirlar()
        )
    }

    @Test
    fun internetKesintisindenSonraOturumAyniSatirdaTamamlanir() {
        val tablet = Tablet(
            listOf(on(saat(10)), arka(saat(12)), on(saat(12, 0, 1)), arka(saat(13, 30)))
        )
        tablet.esitleArasi(saat(9, 50), saat(12, 20))
        val tarama = tablet.depo.sonrakiTaramaMs

        tablet.agVar = false
        tablet.esitleArasi(saat(12, 35), saat(15, 20))
        assertEquals(tarama, tablet.depo.sonrakiTaramaMs)

        tablet.agVar = true
        tablet.esitleArasi(saat(15, 35), saat(18))
        assertEquals(listOf(Satir(notlar, saat(10), saat(13, 30))), tablet.satirlar())
        assertEquals("", tablet.depo.bekleyenOturumlarJson)
    }

    @Test
    fun oturumYokkenTaramaIkiSaatOrtusur() {
        val tablet = Tablet(emptyList())
        assertTrue(tablet.esitle(saat(10)) is EsitlemeSonucu.Basarili)
        tablet.esitle(saat(10, 15))
        assertEquals(Pair(saat(8), saat(10, 15)), tablet.sonPencere)
    }

    @Test
    fun taramaUcGundenGeriyeGitmez() {
        val tablet = Tablet(listOf(on(saat(10))))
        tablet.esitle(saat(10, 5))
        assertEquals(saat(10, 5) - 2L * 3600_000L, tablet.depo.sonrakiTaramaMs)
        tablet.esitle(saat(24 * 5))
        assertEquals(saat(24 * 2), tablet.sonPencere.first)
    }

    @Test
    fun bulutVerisiSilinincaIlkTaramayaDonulur() {
        val tablet = Tablet(listOf(on(saat(10))))
        tablet.esitleArasi(saat(10, 5), saat(13, 5))
        assertEquals(saat(10), tablet.depo.sonrakiTaramaMs)

        tablet.depo.sonBasariliMs = null // MainActivity bulut verisini silince bunu yapar
        tablet.esitle(saat(13, 20))
        assertEquals(saat(13, 20) - 36L * 3600_000L, tablet.sonPencere.first)
    }
}
