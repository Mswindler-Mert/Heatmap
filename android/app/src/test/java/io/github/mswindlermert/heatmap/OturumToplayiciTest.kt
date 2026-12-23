package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class OturumToplayiciTest {

    private val notlar = "com.samsung.android.app.notes"
    private val pdfOkuyucu = "com.xodo.pdf.reader"
    private val varsayilanDersler = setOf(notlar, pdfOkuyucu)

    @Test
    fun basitOnPlanArkaPlanTekOturumUretir() {
        val olaylar = listOf(
            KullanimOlayi(10_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(70_000L, notlar, OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 100_000L)
        assertEquals(1, sonuc.size)
        assertEquals(DersOturumu(notlar, 10_000L, 70_000L), sonuc[0])
    }

    @Test
    fun ekranVeCihazKapanmasiAcikOturumuDerhalBitirir() {
        val olaylar = listOf(
            KullanimOlayi(10_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(40_000L, null, OlayTuru.EKRAN_KAPANDI),
            KullanimOlayi(80_000L, pdfOkuyucu, OlayTuru.ON_PLANA),
            KullanimOlayi(110_000L, null, OlayTuru.CIHAZ_KAPANDI)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 200_000L)
        assertEquals(
            listOf(
                DersOturumu(notlar, 10_000L, 40_000L),
                DersOturumu(pdfOkuyucu, 80_000L, 110_000L)
            ),
            sonuc
        )
    }

    @Test
    fun pencereSonundaAcikKalanOturumPencereBitisindeKapatilir() {
        val olaylar = listOf(
            KullanimOlayi(15_000L, notlar, OlayTuru.ON_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 95_000L)
        assertEquals(listOf(DersOturumu(notlar, 15_000L, 95_000L)), sonuc)
    }

    @Test
    fun besSaniyeBoslukBirlesirBesBinBirMilisaniyeBirlesmez() {
        val olaylar = listOf(
            // Ilk iki parca arasinda tam 5000 ms var -> birlesmeli (10_000..65_000)
            KullanimOlayi(10_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(30_000L, notlar, OlayTuru.ARKA_PLANA),
            KullanimOlayi(35_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(65_000L, notlar, OlayTuru.ARKA_PLANA),
            // Ucuncu parca ile arasinda 5001 ms var -> ayri oturum kalmali
            KullanimOlayi(70_001L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(90_000L, notlar, OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 100_000L)
        assertEquals(
            listOf(
                DersOturumu(notlar, 10_000L, 65_000L),
                DersOturumu(notlar, 70_001L, 90_000L)
            ),
            sonuc
        )
    }

    @Test
    fun altiSaattenUzunKesintisizOturumAltiSaatlikParcalaraBolunur() {
        val saatMs = 3600L * 1000L
        val baslangic = 1_000_000L
        val yediBucukSaatSonra = baslangic + (7L * saatMs) + (30L * 60L * 1000L)

        val olaylar = listOf(
            KullanimOlayi(baslangic, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(yediBucukSaatSonra, notlar, OlayTuru.ARKA_PLANA)
        )

        val sonuc = OturumToplayici.topla(
            olaylar = olaylar,
            dersPaketleri = varsayilanDersler,
            pencereBitisMs = yediBucukSaatSonra + 10_000L
        )

        assertEquals(2, sonuc.size)
        assertEquals(DersOturumu(notlar, baslangic, baslangic + 6L * saatMs), sonuc[0])
        assertEquals(DersOturumu(notlar, baslangic + 6L * saatMs, yediBucukSaatSonra), sonuc[1])
        assertTrue(sonuc.all { it.sureMs in 1L..OturumToplayici.EN_UZUN_OTURUM_MS })
    }

    @Test
    fun birlesinceAltiSaatiAsacakIkiOturumBirlestirilmez() {
        val saatMs = 3600L * 1000L
        val t0 = 10_000L
        val t1 = t0 + 4L * saatMs
        val t2 = t1 + 2_000L // 2 sn bosluk ama toplam sure 7 saati asiyor
        val t3 = t2 + 3L * saatMs

        val olaylar = listOf(
            KullanimOlayi(t0, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(t1, notlar, OlayTuru.ARKA_PLANA),
            KullanimOlayi(t2, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(t3, notlar, OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = t3 + 1_000L)
        assertEquals(
            listOf(
                DersOturumu(notlar, t0, t1),
                DersOturumu(notlar, t2, t3)
            ),
            sonuc
        )
    }

    @Test
    fun dersDisiUygulamaAcikOturumuKeserVeKendisiKaydedilmez() {
        val olaylar = listOf(
            KullanimOlayi(10_000L, notlar, OlayTuru.ON_PLANA),
            // Ders disi uygulama (veya UsageOlayKaynagi'nin gonderdigi null paket) on plana geldi:
            KullanimOlayi(50_000L, "com.instagram.android", OlayTuru.ON_PLANA),
            KullanimOlayi(90_000L, null, OlayTuru.ON_PLANA),
            KullanimOlayi(120_000L, pdfOkuyucu, OlayTuru.ON_PLANA),
            KullanimOlayi(180_000L, pdfOkuyucu, OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 200_000L)
        assertEquals(
            listOf(
                DersOturumu(notlar, 10_000L, 50_000L),
                DersOturumu(pdfOkuyucu, 120_000L, 180_000L)
            ),
            sonuc
        )
    }

    @Test
    fun youtubeDersListesineSizsaBileCiftGuvenlikleReddedilir() {
        val kirliListe = setOf(notlar, "com.google.android.youtube")
        val olaylar = listOf(
            KullanimOlayi(10_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(40_000L, "com.google.android.youtube", OlayTuru.ON_PLANA),
            KullanimOlayi(100_000L, "com.google.android.youtube", OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, kirliListe, pencereBitisMs = 120_000L)
        assertEquals(listOf(DersOturumu(notlar, 10_000L, 40_000L)), sonuc)
    }

    @Test
    fun sirasizOlaylarZamanaGoreSiralanirVeSifirSureAtilir() {
        val olaylar = listOf(
            KullanimOlayi(80_000L, notlar, OlayTuru.ARKA_PLANA),
            KullanimOlayi(20_000L, notlar, OlayTuru.ON_PLANA),
            // Sifir sureli ac-kapa gurultusu:
            KullanimOlayi(100_000L, pdfOkuyucu, OlayTuru.ON_PLANA),
            KullanimOlayi(100_000L, pdfOkuyucu, OlayTuru.ARKA_PLANA)
        )
        val sonuc = OturumToplayici.topla(olaylar, varsayilanDersler, pencereBitisMs = 100_000L)
        assertEquals(listOf(DersOturumu(notlar, 20_000L, 80_000L)), sonuc)
    }
}
