package io.github.mswindlermert.heatmap

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId

class EsitlemeGuncluguTest {

    private val utc: ZoneId = ZoneId.of("UTC")
    private val simdi = 1797688800000L // 2026-12-19T14:00:00Z

    private fun kayit(zaman: Long, tur: GunlukTuru = GunlukTuru.BASARILI, mesaj: String = "", gonderilen: Int = 0, bekleyen: Int = 0) =
        GunlukKaydi(zaman, tur, mesaj, gonderilen, bekleyen)

    @Test
    fun yazOkuGidisDonusuAlanlariKorur() {
        val liste = listOf(
            kayit(simdi, GunlukTuru.BASARILI, gonderilen = 3),
            kayit(simdi - 1000L, GunlukTuru.HATA, "Sunucu kapalı", bekleyen = 2),
            kayit(simdi - 2000L, GunlukTuru.ATLANDI, "Giriş yok")
        )
        assertEquals(liste, EsitlemeGunlugu.oku(EsitlemeGunlugu.yaz(liste)))
    }

    @Test
    fun bosVeBozukJsonBosListeVerir() {
        assertTrue(EsitlemeGunlugu.oku(null).isEmpty())
        assertTrue(EsitlemeGunlugu.oku("").isEmpty())
        assertTrue(EsitlemeGunlugu.oku("[bozuk").isEmpty())
        assertTrue(EsitlemeGunlugu.oku("""[{"tur":"bilinmeyen","zaman":5},{"tur":"ok"},3]""").isEmpty())
        assertEquals("", EsitlemeGunlugu.yaz(emptyList()))
    }

    @Test
    fun ekleEnYeniyiBastaTutarVeOtuzKayitlaSinirlar() {
        var liste = emptyList<GunlukKaydi>()
        for (i in 0 until 45) {
            liste = EsitlemeGunlugu.ekle(liste, kayit(simdi + i * 1000L, gonderilen = i))
        }
        assertEquals(EsitlemeGunlugu.AZAMI_KAYIT, liste.size)
        assertEquals(44, liste.first().gonderilen)
        assertEquals(15, liste.last().gonderilen)
    }

    @Test
    fun mesajTemizlenirKirpilirVeSatirSonuIcermez() {
        val ham = "Hata\r\nikinci   satır\u0000" + "x".repeat(300)
        val temiz = EsitlemeGunlugu.mesajiTemizle(ham)
        assertFalse(temiz.contains('\n'))
        assertFalse(temiz.contains('\r'))
        assertFalse(temiz.contains('\u0000'))
        assertTrue(temiz.length <= EsitlemeGunlugu.AZAMI_MESAJ_UZUNLUGU)
        assertTrue(temiz.endsWith("…"))
        assertEquals("", EsitlemeGunlugu.mesajiTemizle(null))
    }

    @Test
    fun negatifSayilarSifirlanir() {
        val liste = EsitlemeGunlugu.ekle(emptyList(), kayit(simdi, gonderilen = -4, bekleyen = -1))
        assertEquals(0, liste[0].gonderilen)
        assertEquals(0, liste[0].bekleyen)
    }

    @Test
    fun satirMetniTurunaGoreAlanlariGosterir() {
        assertEquals(
            "19.12.2026 14:00 · Başarılı · 3 oturum",
            EsitlemeGunlugu.satirMetni(kayit(simdi, gonderilen = 3), utc)
        )
        assertEquals(
            "19.12.2026 14:00 · Hata · Sunucu kapalı · 2 bekliyor",
            EsitlemeGunlugu.satirMetni(kayit(simdi, GunlukTuru.HATA, "Sunucu kapalı", bekleyen = 2), utc)
        )
        assertEquals(
            "19.12.2026 14:00 · Atlandı · Giriş yok",
            EsitlemeGunlugu.satirMetni(kayit(simdi, GunlukTuru.ATLANDI, "Giriş yok"), utc)
        )
    }
}
