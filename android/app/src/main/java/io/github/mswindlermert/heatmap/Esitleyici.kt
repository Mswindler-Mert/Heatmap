package io.github.mswindlermert.heatmap

/**
 * Yerel kullanim olaylarini okuyup `public.cihaz_oturumlari` tablosuna parcali gonderen esitleyici.
 *
 * Tasarim notu (CheckPaper artimli esitleme penceresinden uyarlanmistir):
 * - Ilk esitlemede son 36 saat taranir.
 * - Sonraki esitlemelerde acik/uzayan oturumlarin bitis zamanini guncelleyebilmek icin
 *   `sonBasariliMs - 2 saat` noktasindan taranir (en fazla 3 gun geriye gidilir). O an bir oturumun
 *   ortasina dusuyorsa tarama oturumun basindan baslar; uzun oturumun kimligi degismez, bitisi uzar.
 * - PostgREST istekleri en fazla 100'er satirlik paketlere bolunur.
 * - Hata olursa `sonBasariliMs` ilerletilmez; sonraki denemede veri kaybi yasanmaz.
 * - Hata mesajlarina hicbir zaman erisim/yenileme jetonu veya sifre yazilmaz.
 */
data class OturumBilgisi(
    val userId: String,
    val eposta: String,
    val erisimJetoni: String,
    val yenilemeJetoni: String
)

open class BulutIstemciHatasi(
    val kullaniciMesaji: String,
    val durumKodu: Int? = null,
    sebep: Throwable? = null
) : Exception(kullaniciMesaji, sebep)

class BulutYetkiHatasi(
    kullaniciMesaji: String,
    durumKodu: Int? = 401
) : BulutIstemciHatasi(kullaniciMesaji, durumKodu)

interface OlayKaynagi {
    fun olaylariOku(baslangicMs: Long, bitisMs: Long): List<KullanimOlayi>
}

interface BulutGonderici {
    fun tokenYenile(yenilemeJetoni: String): OturumBilgisi
    fun oturumlariGonder(erisimJetoni: String, satirlar: List<BulutOturumSatiri>)
}

interface EsitlemeDeposu {
    val cihazId: String
    val cihazAdi: String
    val cihazTuru: String
    var userId: String
    var yenilemeJetoni: String
    var dersPaketleri: Set<String>
    var sonBasariliMs: Long?

    /** Sonraki taramanin baslangici (`OturumToplayici.bolmeyenBaslangic`); null = henuz kaydedilmedi. */
    val sonrakiTaramaMs: Long?
    var sonHata: String
    var sonGonderilenSayisi: Int
    var bekleyenOturumlarJson: String
        get() = ""
        set(_) = Unit

    /** Son esitleme denemelerinin yerel gunlugu (`EsitlemeGunlugu` JSON'u). Varsayilan: kayit tutmaz. */
    var esitlemeGunluguJson: String
        get() = ""
        set(_) = Unit

    fun basariliEsitlemeKaydet(zamanMs: Long, gonderilenSayisi: Int, sonrakiTaramaMs: Long)
    fun hataKaydet(mesaj: String)
}

fun interface Saat {
    fun simdiMs(): Long
}

sealed class EsitlemeSonucu {
    data class Basarili(
        val gonderilenSayisi: Int,
        val istekSayisi: Int,
        val pencereBaslangicMs: Long,
        val pencereBitisMs: Long
    ) : EsitlemeSonucu()

    data class Atlandi(val neden: String) : EsitlemeSonucu()

    data class Hata(
        val mesaj: String,
        val geciciMi: Boolean
    ) : EsitlemeSonucu()
}

class Esitleyici(
    private val olayKaynagi: OlayKaynagi,
    private val bulutGonderici: BulutGonderici,
    private val depo: EsitlemeDeposu,
    private val saat: Saat
) {

    /** Esitlemeyi calistirir ve sonucu yerel gunluge yazar (jeton/sifre icermez). */
    fun esitle(): EsitlemeSonucu {
        val sonuc = esitleIc()
        try {
            gunlugeYaz(sonuc)
        } catch (_: Exception) {
            // Gunluk yazimi esitleme sonucunu asla bozmaz.
        }
        return sonuc
    }

    private fun gunlugeYaz(sonuc: EsitlemeSonucu) {
        val kayit = when (sonuc) {
            is EsitlemeSonucu.Basarili -> GunlukKaydi(
                zamanMs = saat.simdiMs(),
                tur = GunlukTuru.BASARILI,
                mesaj = "",
                gonderilen = sonuc.gonderilenSayisi
            )
            is EsitlemeSonucu.Atlandi -> GunlukKaydi(
                zamanMs = saat.simdiMs(),
                tur = GunlukTuru.ATLANDI,
                mesaj = sonuc.neden
            )
            is EsitlemeSonucu.Hata -> GunlukKaydi(
                zamanMs = saat.simdiMs(),
                tur = GunlukTuru.HATA,
                mesaj = if (sonuc.geciciMi) "${sonuc.mesaj} (otomatik yeniden denenecek)" else sonuc.mesaj
            )
        }
        val bekleyen = CevrimdisiKuyruk.bekleyenSayisi(depo.bekleyenOturumlarJson)
        val mevcut = EsitlemeGunlugu.oku(depo.esitlemeGunluguJson)
        depo.esitlemeGunluguJson =
            EsitlemeGunlugu.yaz(EsitlemeGunlugu.ekle(mevcut, kayit.copy(bekleyen = bekleyen)))
    }

    private fun esitleIc(): EsitlemeSonucu {
        val kayitliJeton = depo.yenilemeJetoni.trim()
        val kayitliUserId = depo.userId.trim()
        if (kayitliJeton.isEmpty() || kayitliUserId.isEmpty()) {
            return EsitlemeSonucu.Atlandi("Bulut hesabına henüz giriş yapılmamış.")
        }

        val temizPaketler = DersUygulamalari.listeyiTemizle(depo.dersPaketleri)
        val simdi = saat.simdiMs()
        val (pencereBaslangicMs, pencereBitisMs) = taramaPenceresi(simdi, depo.sonBasariliMs, depo.sonrakiTaramaMs)

        return try {
            val hamOlaylar = if (temizPaketler.isEmpty()) {
                emptyList()
            } else {
                olayKaynagi.olaylariOku(pencereBaslangicMs, pencereBitisMs)
            }
            val oturumlar = OturumToplayici.topla(
                olaylar = hamOlaylar,
                dersPaketleri = temizPaketler,
                pencereBitisMs = pencereBitisMs
            )

            // 1. Adim: Ag isteginden ONCE toplanan oturumlari kalici cevrimdisi kuyruga al.
            // Boylece internet yoksa veya UsageStatsManager eski olaylari budasa bile veri kaybolmaz.
            val mevcutKuyruk = CevrimdisiKuyruk.oku(depo.bekleyenOturumlarJson, simdi)
            var kuyruk = if (Payload.uuidGecerliMi(kayitliUserId)) {
                val yerelSatirlar = satirlaraCevir(oturumlar, kayitliUserId)
                val birlesmis = CevrimdisiKuyruk.birlestir(mevcutKuyruk, yerelSatirlar, simdi)
                depo.bekleyenOturumlarJson = CevrimdisiKuyruk.yaz(birlesmis)
                birlesmis
            } else {
                mevcutKuyruk
            }

            // 2. Adim: Token yenileme: erisim jetonu yalnizca bu metodun yerel degiskeninde kalir.
            val yeniOturum = bulutGonderici.tokenYenile(kayitliJeton)
            val donenYenileme = yeniOturum.yenilemeJetoni.trim()
            if (donenYenileme.isNotEmpty() && donenYenileme != kayitliJeton) {
                depo.yenilemeJetoni = donenYenileme
            }

            val etkinUserId = yeniOturum.userId.trim().ifEmpty { kayitliUserId }
            if (etkinUserId != kayitliUserId && Payload.uuidGecerliMi(etkinUserId)) {
                depo.userId = etkinUserId
                val guncelSatirlar = satirlaraCevir(oturumlar, etkinUserId)
                kuyruk = CevrimdisiKuyruk.birlestir(mevcutKuyruk, guncelSatirlar, simdi)
                depo.bekleyenOturumlarJson = CevrimdisiKuyruk.yaz(kuyruk)
            }

            // 3. Adim: Kuyruktaki satirlari 100'erlik paketlerle gonder; her basarili paketi dus.
            val gonderilecekler = kuyruk.filter { it.userId == etkinUserId }
            val gruplar = gonderilecekler.chunked(PAKET_BOYUTU)
            var kalanKuyruk = kuyruk
            var toplamGonderilen = 0
            for (grup in gruplar) {
                bulutGonderici.oturumlariGonder(yeniOturum.erisimJetoni, grup)
                toplamGonderilen += grup.size
                kalanKuyruk = CevrimdisiKuyruk.gonderilenleriCikar(kalanKuyruk, grup)
                depo.bekleyenOturumlarJson = CevrimdisiKuyruk.yaz(kalanKuyruk)
            }

            depo.basariliEsitlemeKaydet(
                zamanMs = simdi,
                gonderilenSayisi = toplamGonderilen,
                sonrakiTaramaMs = OturumToplayici.bolmeyenBaslangic(
                    olaylar = hamOlaylar,
                    dersPaketleri = temizPaketler,
                    pencereBitisMs = pencereBitisMs,
                    adayMs = simdi - ORTUSME_SAAT * SAAT_MS
                )
            )
            EsitlemeSonucu.Basarili(
                gonderilenSayisi = toplamGonderilen,
                istekSayisi = gruplar.size,
                pencereBaslangicMs = pencereBaslangicMs,
                pencereBitisMs = pencereBitisMs
            )
        } catch (yetkiHatasi: BulutYetkiHatasi) {
            val temizMesaj = hataMesajiniTemizle(yetkiHatasi.kullaniciMesaji)
            depo.hataKaydet(temizMesaj)
            EsitlemeSonucu.Hata(mesaj = temizMesaj, geciciMi = false)
        } catch (istemciHatasi: BulutIstemciHatasi) {
            val kod = istemciHatasi.durumKodu
            val gecici = kod == null || kod == 408 || kod == 429 || kod >= 500
            val temizMesaj = hataMesajiniTemizle(istemciHatasi.kullaniciMesaji)
            depo.hataKaydet(temizMesaj)
            EsitlemeSonucu.Hata(mesaj = temizMesaj, geciciMi = gecici)
        } catch (_: Exception) {
            val genelMesaj = "Eşitleme sırasında beklenmeyen ağ veya okuma hatası oluştu."
            depo.hataKaydet(genelMesaj)
            EsitlemeSonucu.Hata(mesaj = genelMesaj, geciciMi = true)
        }
    }

    private fun satirlaraCevir(
        oturumlar: List<DersOturumu>,
        hedefUserId: String
    ): List<BulutOturumSatiri> {
        return oturumlar.mapNotNull { oturum ->
            Payload.satirOlustur(
                userId = hedefUserId,
                cihazId = depo.cihazId,
                cihazAdi = depo.cihazAdi,
                cihazTuru = depo.cihazTuru,
                oturum = oturum
            )
        }
    }

    companion object {
        const val ILK_TARAMA_SAAT: Long = 36L
        const val ORTUSME_SAAT: Long = 2L
        const val EN_FAZLA_GERIYE_GUN: Long = 3L
        const val PAKET_BOYUTU: Int = 100

        private const val SAAT_MS: Long = 3600L * 1000L
        private const val GUN_MS: Long = 24L * SAAT_MS

        private val GIZLI_JETON_DESENI: Regex =
            Regex("(Bearer\\s+\\S+|eyJ[A-Za-z0-9_-]+\\.[A-Za-z0-9_.-]+|sb_(publishable|secret)_[A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE)

        /**
         * Simdiki zamana ve son basarili esitlemeye gore `[baslangicMs, bitisMs]` uretir.
         * [sonrakiTaramaMs] yoksa (bu alani bilmeyen surumden guncelleme) 2 saatlik ortusme kullanilir.
         */
        fun taramaPenceresi(
            simdiMs: Long,
            sonBasariliMs: Long?,
            sonrakiTaramaMs: Long? = null
        ): Pair<Long, Long> {
            val hamBaslangic = if (sonBasariliMs == null) {
                simdiMs - ILK_TARAMA_SAAT * SAAT_MS
            } else {
                val ortusmeli = sonrakiTaramaMs ?: (sonBasariliMs - ORTUSME_SAAT * SAAT_MS)
                val enEski = simdiMs - EN_FAZLA_GERIYE_GUN * GUN_MS
                maxOf(ortusmeli, enEski)
            }
            val guvenliBaslangic = if (hamBaslangic >= simdiMs) {
                (simdiMs - ORTUSME_SAAT * SAAT_MS).coerceAtLeast(0L)
            } else {
                hamBaslangic.coerceAtLeast(0L)
            }
            return Pair(guvenliBaslangic, simdiMs)
        }

        /** Hata metninde kazara jeton veya anahtar bulunmasini onler. */
        fun hataMesajiniTemizle(hamMesaj: String?): String {
            val temiz = (hamMesaj ?: "")
                .replace(GIZLI_JETON_DESENI, "[gizli]")
                .replace(Regex("\\s+"), " ")
                .trim()
                .take(180)
            return temiz.ifEmpty { "Bulut eşitlemesi tamamlanamadı." }
        }
    }
}
