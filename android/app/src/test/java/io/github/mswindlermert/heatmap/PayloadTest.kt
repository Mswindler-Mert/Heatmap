package io.github.mswindlermert.heatmap

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class PayloadTest {

    private val ornekUserId = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
    private val ornekCihazId = "550e8400-e29b-41d4-a716-446655440000"
    private val notlar = "com.samsung.android.app.notes"
    // 2026-12-19T14:00:00Z
    private val referansBaslangicMs = 1797688800000L

    @Test
    fun oturumKimligiDeterministikSha256VektoruIleBirebirEslesir() {
        val kimlik = Payload.oturumKimligi(
            cihazId = ornekCihazId,
            paket = notlar,
            baslangicMs = referansBaslangicMs
        )
        assertEquals(
            "1258b95bd6158a876dc589b3a79c4a8e75356a77fcf4ac500023a424ac76769c",
            kimlik
        )
        assertEquals(64, kimlik.length)
        assertTrue(kimlik.matches(Regex("^[0-9a-f]{64}$")))

        // Herhangi bir bilesen degistiginde farkli kimlik uretilmeli:
        val farkliZaman = Payload.oturumKimligi(ornekCihazId, notlar, referansBaslangicMs + 1000L)
        assertNotEquals(kimlik, farkliZaman)
    }

    @Test
    fun cihazAdiTemizlemeKontrolKarakteriKirpmaVeFallback() {
        assertEquals("Galaxy Tab S9", Payload.cihazAdiniTemizle("  Galaxy\u0000 Tab\nS9\r\t "))
        assertEquals("Android Cihaz", Payload.cihazAdiniTemizle(null))
        assertEquals("Android Cihaz", Payload.cihazAdiniTemizle("   \u0007\u001F\u007F  "))

        val uzunAd = "Samsung " + "X".repeat(80)
        val temizUzun = Payload.cihazAdiniTemizle(uzunAd)
        assertEquals(60, temizUzun.length)
    }

    @Test
    fun isoUtcBicimiSaniyeHassasiyetindeZSonEkliUretilir() {
        assertEquals("2026-12-19T14:00:00Z", Payload.isoUtc(referansBaslangicMs))
        assertEquals("2026-12-19T14:00:00Z", Payload.isoUtc(referansBaslangicMs + 950L))
        assertEquals("2026-12-19T15:30:00Z", Payload.isoUtc(referansBaslangicMs + 90L * 60_000L))
    }

    @Test
    fun satirOlusturVeJsonDizisiCihazOturumlariSemasiylaBirebirUyumlu() {
        val oturum = DersOturumu(
            paket = notlar,
            baslangicMs = referansBaslangicMs,
            bitisMs = referansBaslangicMs + 45L * 60_000L
        )
        val satir = Payload.satirOlustur(
            userId = ornekUserId,
            cihazId = ornekCihazId,
            cihazAdi = "Galaxy Tab S9",
            cihazTuru = "tablet",
            oturum = oturum
        )
        assertNotNull(satir)

        val jsonMetin = Payload.jsonDizisiOlustur(listOf(satir!!))
        val dizi = JSONArray(jsonMetin)
        assertEquals(1, dizi.length())

        val nesne = dizi.getJSONObject(0)
        assertEquals(9, nesne.length())
        assertEquals(ornekUserId, nesne.getString("user_id"))
        assertEquals(
            "1258b95bd6158a876dc589b3a79c4a8e75356a77fcf4ac500023a424ac76769c",
            nesne.getString("id")
        )
        assertEquals(ornekCihazId, nesne.getString("cihaz_id"))
        assertEquals("Galaxy Tab S9", nesne.getString("cihaz_adi"))
        assertEquals("tablet", nesne.getString("cihaz_turu"))
        assertEquals("ders", nesne.getString("kategori"))
        assertEquals(notlar, nesne.getString("uygulama"))
        assertEquals("2026-12-19T14:00:00Z", nesne.getString("baslangic"))
        assertEquals("2026-12-19T14:45:00Z", nesne.getString("bitis"))
    }

    @Test
    fun youtubeAltiSaatiAsanVeGecersizSatirlarReddedilir() {
        // 1) YouTube reddi
        assertNull(
            Payload.satirOlustur(
                userId = ornekUserId,
                cihazId = ornekCihazId,
                cihazAdi = "Tab",
                cihazTuru = "tablet",
                oturum = DersOturumu(
                    "com.google.android.youtube",
                    referansBaslangicMs,
                    referansBaslangicMs + 60_000L
                )
            )
        )

        // 2) > 6 saat reddi
        val altiSaatBirSn = (6L * 3600L + 1L) * 1000L
        assertNull(
            Payload.satirOlustur(
                userId = ornekUserId,
                cihazId = ornekCihazId,
                cihazAdi = "Tab",
                cihazTuru = "tablet",
                oturum = DersOturumu(
                    notlar,
                    referansBaslangicMs,
                    referansBaslangicMs + altiSaatBirSn
                )
            )
        )

        // 3) Saniye bazinda esit zaman (bitis == baslangic) reddi
        assertNull(
            Payload.satirOlustur(
                userId = ornekUserId,
                cihazId = ornekCihazId,
                cihazAdi = "Tab",
                cihazTuru = "tablet",
                oturum = DersOturumu(
                    notlar,
                    referansBaslangicMs + 100L,
                    referansBaslangicMs + 800L
                )
            )
        )

        // 4) Gecersiz cihaz turu reddi
        assertNull(
            Payload.satirOlustur(
                userId = ornekUserId,
                cihazId = ornekCihazId,
                cihazAdi = "Tab",
                cihazTuru = "masaustu",
                oturum = DersOturumu(
                    notlar,
                    referansBaslangicMs,
                    referansBaslangicMs + 60_000L
                )
            )
        )

        // 5) Gecersiz UUID reddi
        assertNull(
            Payload.satirOlustur(
                userId = "gecersiz-uuid",
                cihazId = ornekCihazId,
                cihazAdi = "Tab",
                cihazTuru = "telefon",
                oturum = DersOturumu(
                    notlar,
                    referansBaslangicMs,
                    referansBaslangicMs + 60_000L
                )
            )
        )
    }

    @Test
    fun supabasePublishableAnahtarVeHttpsKurallariDogrulanir() {
        val publishableBasliklar = SupabaseIstemci.oturumsuzBasliklar("sb_publishable_ornek123")
        assertEquals("sb_publishable_ornek123", publishableBasliklar["apikey"])
        assertFalse(publishableBasliklar.containsKey("Authorization"))

        val jwtBasliklar = SupabaseIstemci.oturumsuzBasliklar("eyJhbGciOiJIUzI1NiJ9.ornek")
        assertEquals("eyJhbGciOiJIUzI1NiJ9.ornek", jwtBasliklar["apikey"])
        assertEquals("Bearer eyJhbGciOiJIUzI1NiJ9.ornek", jwtBasliklar["Authorization"])

        assertEquals(
            "https://ornek.supabase.co",
            SupabaseIstemci.urlDogrula("https://ornek.supabase.co/")
        )

        try {
            SupabaseIstemci.urlDogrula("http://ornek.supabase.co")
            fail("HTTP adresi reddedilmeliydi")
        } catch (_: BulutIstemciHatasi) {
            // Beklenen guvenlik hatasi
        }
    }
}
