package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CevrimdisiKuyrukTest {

    private val simdi = 1797688800000L // 2026-12-19T14:00:00Z
    private val gunMs = 24L * 3600L * 1000L
    private val kullanici = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
    private val cihaz = "550e8400-e29b-41d4-a716-446655440000"
    private val notlar = "com.samsung.android.app.notes"

    private fun satir(baslangicMs: Long, sureMs: Long = 60_000L, paket: String = notlar): BulutOturumSatiri =
        requireNotNull(
            Payload.satirOlustur(
                userId = kullanici,
                cihazId = cihaz,
                cihazAdi = "Galaxy Tab S9",
                cihazTuru = "tablet",
                oturum = DersOturumu(paket, baslangicMs, baslangicMs + sureMs)
            )
        )

    @Test
    fun yazOkuGidisDonusuSatirlariKorur() {
        val liste = listOf(satir(simdi - 3_600_000L), satir(simdi - 1_800_000L, 120_000L))
        val okunan = CevrimdisiKuyruk.oku(CevrimdisiKuyruk.yaz(liste), simdi)
        assertEquals(liste, okunan)
    }

    @Test
    fun bosVeBozukJsonBosListeVerir() {
        assertTrue(CevrimdisiKuyruk.oku(null).isEmpty())
        assertTrue(CevrimdisiKuyruk.oku("").isEmpty())
        assertTrue(CevrimdisiKuyruk.oku("{bozuk").isEmpty())
        assertTrue(CevrimdisiKuyruk.oku("""[1,"x",{"id":"yok"}]""").isEmpty())
        assertEquals("", CevrimdisiKuyruk.yaz(emptyList()))
    }

    @Test
    fun ayniOturumUzayinceGuncellenirKisalinceEzilmez() {
        val bas = simdi - 3_600_000L
        val kisa = satir(bas, 60_000L)
        val uzun = satir(bas, 600_000L)
        assertEquals(kisa.id, uzun.id)

        val uzayan = CevrimdisiKuyruk.birlestir(listOf(kisa), listOf(uzun), simdi)
        assertEquals(1, uzayan.size)
        assertEquals(uzun.bitis, uzayan[0].bitis)

        val kisalan = CevrimdisiKuyruk.birlestir(listOf(uzun), listOf(kisa), simdi)
        assertEquals(1, kisalan.size)
        assertEquals(uzun.bitis, kisalan[0].bitis)
    }

    @Test
    fun onDortGundenEskiVeGizlilikKurallarinaUymayanSatirlarElenir() {
        val taze = satir(simdi - 3_600_000L)
        val eski = satir(simdi - 15L * gunMs)
        val sinirdaki = satir(simdi - 13L * gunMs)
        val youtube = taze.copy(uygulama = "com.google.android.youtube")

        val sonuc = CevrimdisiKuyruk.birlestir(
            mevcut = listOf(eski, youtube),
            yeniler = listOf(taze, sinirdaki),
            simdiMs = simdi
        )
        assertEquals(listOf(sinirdaki, taze), sonuc)
        assertFalse(sonuc.any { it.uygulama.contains("youtube") })
    }

    @Test
    fun kapasiteBesYuzuAsinca100EnEskilerBudanir() {
        val ilk = simdi - 20L * 3_600_000L
        val satirlar = (0 until 520).map { satir(ilk + it * 120_000L) }
        val sonuc = CevrimdisiKuyruk.birlestir(emptyList(), satirlar, simdi)
        assertEquals(CevrimdisiKuyruk.AZAMI_KAPASITE, sonuc.size)
        assertEquals(satirlar[20], sonuc.first())
        assertEquals(satirlar[519], sonuc.last())
    }

    @Test
    fun gonderilenleriCikarYalnizcaGonderilenBitisiniYakalarKalaniKorur() {
        val a = satir(simdi - 3_600_000L, 60_000L)
        val b = satir(simdi - 1_800_000L, 60_000L)
        val aUzamis = satir(simdi - 3_600_000L, 300_000L)

        val kalan = CevrimdisiKuyruk.gonderilenleriCikar(listOf(aUzamis, b), listOf(a))
        // Gonderilen `a` daha kisaydi; kuyruktaki uzamis kayit korunmali.
        assertEquals(listOf(aUzamis, b), kalan)

        val temiz = CevrimdisiKuyruk.gonderilenleriCikar(listOf(a, b), listOf(a))
        assertEquals(listOf(b), temiz)

        assertEquals(listOf(a), CevrimdisiKuyruk.gonderilenleriCikar(listOf(a), emptyList()))
    }

    @Test
    fun bekleyenSayisiGecerliSatirlariSayar() {
        val json = CevrimdisiKuyruk.yaz(listOf(satir(simdi - 3_600_000L), satir(simdi - 7_200_000L)))
        assertEquals(2, CevrimdisiKuyruk.bekleyenSayisi(json, simdi))
        assertEquals(0, CevrimdisiKuyruk.bekleyenSayisi(json, simdi + 20L * gunMs))
        assertEquals(0, CevrimdisiKuyruk.bekleyenSayisi(null))
    }

    @Test
    fun satirGecerliMiSemaKurallariniUygular() {
        val iyi = satir(simdi - 3_600_000L)
        assertTrue(CevrimdisiKuyruk.satirGecerliMi(iyi))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(kategori = "oyun")))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(userId = "uuid-degil")))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(id = "abc")))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(cihazTuru = "bilgisayar")))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(bitis = iyi.baslangic)))
        assertFalse(CevrimdisiKuyruk.satirGecerliMi(iyi.copy(bitis = "yarin")))
    }
}
