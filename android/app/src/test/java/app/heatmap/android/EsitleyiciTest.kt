package app.heatmap.android

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EsitleyiciTest {

    private val saatMs = 3600L * 1000L
    private val gunMs = 24L * saatMs
    private val simdiSabit = 1797688800000L // 2026-12-19T14:00:00Z
    private val notlar = "com.samsung.android.app.notes"

    private class SahteOlayKaynagi(
        var olaylar: List<KullanimOlayi> = emptyList()
    ) : OlayKaynagi {
        var sonBaslangicMs: Long = -1L
        var sonBitisMs: Long = -1L
        var okumaSayisi: Int = 0
        var izinVar: Boolean = true

        override fun izinVarMi(): Boolean = izinVar

        override fun olaylariOku(baslangicMs: Long, bitisMs: Long): List<KullanimOlayi> {
            okumaSayisi++
            sonBaslangicMs = baslangicMs
            sonBitisMs = bitisMs
            return olaylar
        }
    }

    private class SahteBulutGonderici : BulutGonderici {
        var tokenYenileSayisi: Int = 0
        var donenYenilemeJetoni: String = "yeni-refresh-token"
        var donenUserId: String = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
        var firlatilacakHata: Exception? = null
        var gondermeHatasi: Exception? = null
        var yenilemeSirasinda: () -> Unit = {}
        val gonderilenGruplar: MutableList<List<BulutOturumSatiri>> = mutableListOf()

        override fun tokenYenile(yenilemeJetoni: String): OturumBilgisi {
            tokenYenileSayisi++
            yenilemeSirasinda()
            firlatilacakHata?.let { throw it }
            return OturumBilgisi(
                userId = donenUserId,
                eposta = "ogrenci@ornek.com",
                erisimJetoni = "gecici-access-token",
                yenilemeJetoni = donenYenilemeJetoni
            )
        }

        override fun oturumlariGonder(erisimJetoni: String, satirlar: List<BulutOturumSatiri>) {
            firlatilacakHata?.let { throw it }
            gondermeHatasi?.let { throw it }
            gonderilenGruplar.add(satirlar)
        }
    }

    private class SahteEsitlemeDeposu : EsitlemeDeposu {
        override val cihazId: String = "550e8400-e29b-41d4-a716-446655440000"
        override val cihazAdi: String = "Galaxy Tab S9"
        override val cihazTuru: String = "tablet"
        override var userId: String = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"
        override var yenilemeJetoni: String = "ilk-refresh-token"
        override var dersPaketleri: Set<String> = setOf("com.samsung.android.app.notes")
        override var sonBasariliMs: Long? = null
        override var sonrakiTaramaMs: Long? = null
        override var taramaAltSiniriMs: Long? = null
        override var oturumNesli: Long = 0L
        override var sonHata: String = ""
        override var sonGonderilenSayisi: Int = 0
        override var bekleyenOturumlarJson: String = ""
        override var esitlemeGunluguJson: String = ""

        override fun basariliEsitlemeKaydet(zamanMs: Long, gonderilenSayisi: Int, sonrakiTaramaMs: Long) {
            sonBasariliMs = zamanMs
            this.sonrakiTaramaMs = sonrakiTaramaMs
            sonGonderilenSayisi = gonderilenSayisi
            sonHata = ""
        }

        override fun hataKaydet(mesaj: String) {
            sonHata = mesaj
        }
    }

    private fun ikiDakikalikOturum() = listOf(
        KullanimOlayi(simdiSabit - 180_000L, notlar, OlayTuru.ON_PLANA),
        KullanimOlayi(simdiSabit - 60_000L, notlar, OlayTuru.ARKA_PLANA)
    )

    @Test
    fun kullanimIzniYokkenImlecIlerlemez() {
        val kaynak = SahteOlayKaynagi().apply { izinVar = false }
        val bulut = SahteBulutGonderici()
        val depo = SahteEsitlemeDeposu()

        val sonuc = Esitleyici(kaynak, bulut, depo, Saat { simdiSabit }).esitle()

        assertTrue(sonuc is EsitlemeSonucu.Atlandi)
        assertNull(depo.sonBasariliMs)
        assertEquals(0, kaynak.okumaSayisi)
        assertEquals(0, bulut.tokenYenileSayisi)
    }

    @Test
    fun altSinirOncesiYenidenTaranmaz() {
        val sinir = simdiSabit - saatMs
        val kaynak = SahteOlayKaynagi()
        val depo = SahteEsitlemeDeposu().apply { taramaAltSiniriMs = sinir }

        Esitleyici(kaynak, SahteBulutGonderici(), depo, Saat { simdiSabit }).esitle()

        assertEquals(sinir, kaynak.sonBaslangicMs)
    }

    @Test
    fun esitlemeSirasindaCikisYapilirsaJetonVeKuyrukGeriYazilmaz() {
        val depo = SahteEsitlemeDeposu()
        val bulut = SahteBulutGonderici().apply {
            yenilemeSirasinda = {
                depo.oturumNesli++
                depo.yenilemeJetoni = ""
                depo.bekleyenOturumlarJson = ""
            }
        }

        val sonuc = Esitleyici(SahteOlayKaynagi(ikiDakikalikOturum()), bulut, depo, Saat { simdiSabit }).esitle()

        assertTrue(sonuc is EsitlemeSonucu.Atlandi)
        assertEquals("", depo.yenilemeJetoni)
        assertEquals("", depo.bekleyenOturumlarJson)
        assertEquals("", depo.esitlemeGunluguJson)
        assertTrue(bulut.gonderilenGruplar.isEmpty())
        assertNull(depo.sonBasariliMs)
    }

    @Test
    fun agYokkenOturumlarKuyrugaAlinirImlecIlerlemez() {
        val bulut = SahteBulutGonderici()
        val depo = SahteEsitlemeDeposu()

        Esitleyici(SahteOlayKaynagi(ikiDakikalikOturum()), bulut, depo, Saat { simdiSabit }).kuyrugaTopla()

        assertEquals(1, CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdiSabit))
        assertEquals(0, bulut.tokenYenileSayisi)
        assertNull(depo.sonBasariliMs)
    }

    @Test
    fun ilkEsitlemedeOtuzAltiSaatGeriyeTarar() {
        val (bas, bit) = Esitleyici.taramaPenceresi(simdiMs = simdiSabit, sonBasariliMs = null)
        assertEquals(simdiSabit - 36L * saatMs, bas)
        assertEquals(simdiSabit, bit)
    }

    @Test
    fun sonrakiEsitlemedeSonBasarilidanIkiSaatGeriyeTarar() {
        val sonBasarili = simdiSabit - 5L * saatMs
        val (bas, bit) = Esitleyici.taramaPenceresi(simdiMs = simdiSabit, sonBasariliMs = sonBasarili)
        assertEquals(sonBasarili - 2L * saatMs, bas)
        assertEquals(simdiSabit, bit)
    }

    @Test
    fun cokEskiSonBasariliDurumundaEnFazlaUcGunGeriyeGider() {
        val onGunOnce = simdiSabit - 10L * gunMs
        val (bas, bit) = Esitleyici.taramaPenceresi(simdiMs = simdiSabit, sonBasariliMs = onGunOnce)
        assertEquals(simdiSabit - 3L * gunMs, bas)
        assertEquals(simdiSabit, bit)
    }

    @Test
    fun yuzlukGruplaraBolerekGonderirVeYeniRefreshTokenKaydeder() {
        // 230 ayri ders oturumu (> 5 sn aralikli ki birlesmesin) -> 100 + 100 + 30 = 3 istek
        val olaylar = mutableListOf<KullanimOlayi>()
        var imlec = simdiSabit - 30L * saatMs
        repeat(230) {
            olaylar.add(KullanimOlayi(imlec, notlar, OlayTuru.ON_PLANA))
            olaylar.add(KullanimOlayi(imlec + 60_000L, notlar, OlayTuru.ARKA_PLANA))
            imlec += 120_000L // oturumlar arasi 60 sn bosluk (> 5 sn)
        }

        val kaynak = SahteOlayKaynagi(olaylar)
        val bulut = SahteBulutGonderici().apply {
            donenYenilemeJetoni = "rotasyonlu-refresh-token-2"
        }
        val depo = SahteEsitlemeDeposu()
        val esitleyici = Esitleyici(kaynak, bulut, depo, Saat { simdiSabit })

        val sonuc = esitleyici.esitle()
        assertTrue(sonuc is EsitlemeSonucu.Basarili)
        val basarili = sonuc as EsitlemeSonucu.Basarili

        assertEquals(230, basarili.gonderilenSayisi)
        assertEquals(3, basarili.istekSayisi)
        assertEquals(listOf(100, 100, 30), bulut.gonderilenGruplar.map { it.size })
        assertEquals("rotasyonlu-refresh-token-2", depo.yenilemeJetoni)
        assertEquals(simdiSabit, depo.sonBasariliMs)
        assertEquals(230, depo.sonGonderilenSayisi)
        assertEquals("", depo.sonHata)
    }

    @Test
    fun sunucuVeyaAgHatasindaSonBasariliIlerlemezVeJetonMesajaSizmaz() {
        val kaynak = SahteOlayKaynagi(
            listOf(
                KullanimOlayi(simdiSabit - 120_000L, notlar, OlayTuru.ON_PLANA),
                KullanimOlayi(simdiSabit - 60_000L, notlar, OlayTuru.ARKA_PLANA)
            )
        )
        val bulut = SahteBulutGonderici().apply {
            firlatilacakHata = BulutIstemciHatasi(
                "Sunucu yanit vermedi Bearer gizliJeton123",
                durumKodu = 503
            )
        }
        val oncekiBasarili = simdiSabit - 3L * saatMs
        val depo = SahteEsitlemeDeposu().apply {
            sonBasariliMs = oncekiBasarili
        }

        val sonuc = Esitleyici(kaynak, bulut, depo, Saat { simdiSabit }).esitle()
        assertTrue(sonuc is EsitlemeSonucu.Hata)
        val hata = sonuc as EsitlemeSonucu.Hata
        assertTrue(hata.geciciMi)
        assertEquals(oncekiBasarili, depo.sonBasariliMs)
        assertFalse(depo.sonHata.contains("gizliJeton123"))
        assertTrue(depo.sonHata.isNotBlank())
    }

    @Test
    fun girisYapilmamissaAtlanirVeHicHttpIstegiAtilmaz() {
        val kaynak = SahteOlayKaynagi()
        val bulut = SahteBulutGonderici()
        val depo = SahteEsitlemeDeposu().apply {
            yenilemeJetoni = ""
        }

        val sonuc = Esitleyici(kaynak, bulut, depo, Saat { simdiSabit }).esitle()
        assertTrue(sonuc is EsitlemeSonucu.Atlandi)
        assertEquals(0, kaynak.okumaSayisi)
        assertEquals(0, bulut.tokenYenileSayisi)
        assertTrue(bulut.gonderilenGruplar.isEmpty())
        assertNull(depo.sonBasariliMs)
    }

    @Test
    fun gizlilikDersDisiUygulamalarVeYoutubeGonderilenListeyeAslaGirmez() {
        val t0 = simdiSabit - 600_000L
        val olaylar = listOf(
            KullanimOlayi(t0, notlar, OlayTuru.ON_PLANA),
            // YouTube acildigi anda Samsung Notes oturumu kesilmeli ve YouTube hic gonderilmemeli:
            KullanimOlayi(t0 + 180_000L, "com.google.android.youtube", OlayTuru.ON_PLANA),
            KullanimOlayi(t0 + 300_000L, "com.whatsapp", OlayTuru.ON_PLANA),
            KullanimOlayi(t0 + 420_000L, notlar, OlayTuru.ON_PLANA),
            KullanimOlayi(t0 + 540_000L, notlar, OlayTuru.ARKA_PLANA)
        )

        val kaynak = SahteOlayKaynagi(olaylar)
        val bulut = SahteBulutGonderici()
        val depo = SahteEsitlemeDeposu().apply {
            // Depoya kazara YouTube yazilmis olsa bile gonderilmemeli!
            dersPaketleri = setOf(notlar, "com.google.android.youtube")
        }

        val sonuc = Esitleyici(kaynak, bulut, depo, Saat { simdiSabit }).esitle()
        assertTrue(sonuc is EsitlemeSonucu.Basarili)
        assertEquals(1, bulut.gonderilenGruplar.size)

        val gonderilenSatirlar = bulut.gonderilenGruplar.flatten()
        assertEquals(2, gonderilenSatirlar.size)
        assertTrue(gonderilenSatirlar.all { it.uygulama == notlar })
        assertTrue(gonderilenSatirlar.all { it.kategori == "ders" })
    }

    private fun tekOturumOlaylari(): List<KullanimOlayi> = listOf(
        KullanimOlayi(simdiSabit - 300_000L, notlar, OlayTuru.ON_PLANA),
        KullanimOlayi(simdiSabit - 120_000L, notlar, OlayTuru.ARKA_PLANA)
    )

    @Test
    fun gondermeBasarisizOlursaOturumlarKuyruktaKalirVeSonrakiDenemedeGider() {
        val depo = SahteEsitlemeDeposu()
        val bulut = SahteBulutGonderici().apply {
            gondermeHatasi = BulutIstemciHatasi("Sunucu kapali", durumKodu = 503)
        }

        val ilk = Esitleyici(SahteOlayKaynagi(tekOturumOlaylari()), bulut, depo, Saat { simdiSabit }).esitle()
        assertTrue(ilk is EsitlemeSonucu.Hata)
        assertNull(depo.sonBasariliMs)
        assertEquals(1, CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdiSabit))

        // Ag geri geldi; UsageStats bu olaylari artik dondurmese bile kuyruktaki oturum gider.
        bulut.gondermeHatasi = null
        val sonraki = Esitleyici(SahteOlayKaynagi(emptyList()), bulut, depo, Saat { simdiSabit + 60_000L }).esitle()
        assertTrue(sonraki is EsitlemeSonucu.Basarili)
        assertEquals(1, (sonraki as EsitlemeSonucu.Basarili).gonderilenSayisi)
        assertEquals(1, bulut.gonderilenGruplar.flatten().size)
        assertEquals("", depo.bekleyenOturumlarJson)
    }

    @Test
    fun ayniOturumKuyruktaCiftlenmezVeBasariliGonderimdenSonraKuyrukBosalir() {
        val depo = SahteEsitlemeDeposu()
        val bulut = SahteBulutGonderici().apply {
            gondermeHatasi = BulutIstemciHatasi("gecici", durumKodu = 500)
        }
        repeat(3) {
            Esitleyici(SahteOlayKaynagi(tekOturumOlaylari()), bulut, depo, Saat { simdiSabit }).esitle()
        }
        assertEquals(1, CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdiSabit))

        bulut.gondermeHatasi = null
        Esitleyici(SahteOlayKaynagi(tekOturumOlaylari()), bulut, depo, Saat { simdiSabit }).esitle()
        assertEquals(1, bulut.gonderilenGruplar.flatten().size)
        assertEquals(0, CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson, simdiSabit))
    }

    @Test
    fun esitlemeGunluguBasariVeHatayiYazarJetonSizdirmaz() {
        val depo = SahteEsitlemeDeposu()
        val bulut = SahteBulutGonderici().apply {
            gondermeHatasi = BulutIstemciHatasi("Hata Bearer gizliJeton123", durumKodu = 503)
        }
        Esitleyici(SahteOlayKaynagi(tekOturumOlaylari()), bulut, depo, Saat { simdiSabit }).esitle()
        bulut.gondermeHatasi = null
        Esitleyici(SahteOlayKaynagi(emptyList()), bulut, depo, Saat { simdiSabit + 900_000L }).esitle()

        val kayitlar = EsitlemeGunlugu.oku(depo.esitlemeGunluguJson)
        assertEquals(2, kayitlar.size)
        assertEquals(GunlukTuru.BASARILI, kayitlar[0].tur)
        assertEquals(1, kayitlar[0].gonderilen)
        assertEquals(0, kayitlar[0].bekleyen)
        assertEquals(GunlukTuru.HATA, kayitlar[1].tur)
        assertEquals(1, kayitlar[1].bekleyen)
        assertFalse(depo.esitlemeGunluguJson.contains("gizliJeton123"))
    }

    @Test
    fun girisYokkenAtlandiKaydiGunlugeYazilir() {
        val depo = SahteEsitlemeDeposu().apply { yenilemeJetoni = "" }
        Esitleyici(SahteOlayKaynagi(), SahteBulutGonderici(), depo, Saat { simdiSabit }).esitle()
        assertEquals(GunlukTuru.ATLANDI, EsitlemeGunlugu.oku(depo.esitlemeGunluguJson).single().tur)
    }
}
