package io.github.mswindlermert.heatmap

import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.util.Locale

/**
 * Aktif mantiksal gunun `[gunBaslangicMs, bitisMs]` penceresi.
 */
data class MantiksalGunPenceresi(
    val gunTarihi: LocalDate,
    val gunBaslangicMs: Long,
    val bitisMs: Long,
    val gunBaslangiciMetni: String
)

/**
 * Yerel cihazda hesaplanan gunluk ders ve derin odak ozeti.
 * Yalnizca cihaz ekraninda gosterilir; buluta hicbir ek ozet alani gonderilmez.
 */
data class GunlukOdakOzeti(
    val gunTarihi: LocalDate,
    val gunBaslangicMs: Long,
    val bitisMs: Long,
    val gunBaslangiciMetni: String,
    val toplamSaniye: Long,
    val derinBlokSayisi: Int,
    val enUzunBlokSaniye: Long,
    val paketSureleriSaniye: Map<String, Long>
) {
    val toplamMs: Long
        get() = toplamSaniye * 1000L

    val enUzunBlokMs: Long
        get() = enUzunBlokSaniye * 1000L
}

/**
 * Heatmap masaustu ve CheckPaper ile birebir uyumlu `04:00` mantiksal gun siniri ve
 * yerel derin odak (`>= 25 dk`) ozeti hesaplayicisi (saf JVM / `java.time`).
 */
object GunlukOzetHesabi {

    const val VARSAYILAN_GUN_BASLANGICI: String = "04:00"
    const val DERIN_BLOK_ESIK_SN: Long = 25L * 60L

    val SECENEK_SAATLER: List<String> = listOf("00:00", "03:00", "04:00", "05:00", "06:00")

    private val SAAT_DESENI: Regex = Regex("^(\\d{1,2}):(\\d{2})$")

    /**
     * `"00:00"` ile `"12:00"` arasindaki gun baslangic saatini dogrular ve `"HH:MM"` bicimine getirir.
     * Gecersiz degerlerde varsayilan `"04:00"` dondurur.
     */
    fun gunBaslangiciniDogrula(ham: String?): String {
        val eslesme = SAAT_DESENI.matchEntire(ham?.trim().orEmpty())
            ?: return VARSAYILAN_GUN_BASLANGICI
        val saat = eslesme.groupValues[1].toIntOrNull() ?: return VARSAYILAN_GUN_BASLANGICI
        val dakika = eslesme.groupValues[2].toIntOrNull() ?: return VARSAYILAN_GUN_BASLANGICI
        if (saat !in 0..12 || dakika !in 0..59) {
            return VARSAYILAN_GUN_BASLANGICI
        }
        if (saat == 12 && dakika > 0) {
            return VARSAYILAN_GUN_BASLANGICI
        }
        return String.format(Locale.ROOT, "%02d:%02d", saat, dakika)
    }

    /** Dogrulanmis gun baslangic saatini `LocalTime` olarak dondurur. */
    fun gunBaslangiciniCoz(ham: String?): LocalTime {
        val temiz = gunBaslangiciniDogrula(ham)
        val parcalar = temiz.split(":")
        return LocalTime.of(parcalar[0].toInt(), parcalar[1].toInt())
    }

    /**
     * Verilen `simdiMs` ve `saatDilimi` icin aktif mantiksal gunun `[gunBaslangicMs, simdiMs]`
     * penceresini hesaplar. Ornegin `04:00` sinirinda gece `01:30` bir onceki takvim gunune duser.
     */
    fun mantiksalGunPenceresi(
        simdiMs: Long,
        saatDilimi: ZoneId,
        gunBaslangici: String = VARSAYILAN_GUN_BASLANGICI
    ): MantiksalGunPenceresi {
        val temizBaslangic = gunBaslangiciniDogrula(gunBaslangici)
        val esikSaat = gunBaslangiciniCoz(temizBaslangic)

        val yerelSimdi = Instant.ofEpochMilli(simdiMs).atZone(saatDilimi)
        val yerelTarih = yerelSimdi.toLocalDate()
        val mantiksalTarih = if (yerelSimdi.toLocalTime().isBefore(esikSaat)) {
            yerelTarih.minusDays(1)
        } else {
            yerelTarih
        }

        val gunBaslangicMs = mantiksalTarih
            .atTime(esikSaat)
            .atZone(saatDilimi)
            .toInstant()
            .toEpochMilli()

        val guvenliBitisMs = maxOf(simdiMs, gunBaslangicMs)
        return MantiksalGunPenceresi(
            gunTarihi = mantiksalTarih,
            gunBaslangicMs = gunBaslangicMs,
            bitisMs = guvenliBitisMs,
            gunBaslangiciMetni = temizBaslangic
        )
    }

    /**
     * Verilen ders oturumlarini aktif mantiksal gun penceresiyle kirpar, ortusen/bitisik
     * araliklari birlestirir ve derin calisma / paket dokumu ozetini uretir.
     */
    fun hesapla(
        oturumlar: List<DersOturumu>,
        simdiMs: Long,
        saatDilimi: ZoneId,
        gunBaslangici: String = VARSAYILAN_GUN_BASLANGICI
    ): GunlukOdakOzeti {
        val pencere = mantiksalGunPenceresi(
            simdiMs = simdiMs,
            saatDilimi = saatDilimi,
            gunBaslangici = gunBaslangici
        )

        val kirpilmisGenel = mutableListOf<Pair<Long, Long>>()
        val paketAraliklari = LinkedHashMap<String, MutableList<Pair<Long, Long>>>()

        for (oturum in oturumlar) {
            val temizPaket = oturum.paket.trim()
            if (!DersUygulamalari.secilebilirMi(temizPaket)) {
                continue
            }
            val bas = maxOf(oturum.baslangicMs, pencere.gunBaslangicMs)
            val bit = minOf(oturum.bitisMs, pencere.bitisMs)
            if (bit <= bas) {
                continue
            }
            kirpilmisGenel.add(Pair(bas, bit))
            paketAraliklari.getOrPut(temizPaket) { mutableListOf() }.add(Pair(bas, bit))
        }

        val birlesikBloklar = araliklariBirlestir(kirpilmisGenel)
        var toplamSaniye = 0L
        var derinBlokSayisi = 0
        var enUzunBlokSaniye = 0L

        for ((bas, bit) in birlesikBloklar) {
            val sureSn = (bit - bas) / 1000L
            if (sureSn <= 0L) continue
            toplamSaniye += sureSn
            if (sureSn >= DERIN_BLOK_ESIK_SN) {
                derinBlokSayisi++
            }
            if (sureSn > enUzunBlokSaniye) {
                enUzunBlokSaniye = sureSn
            }
        }

        val paketSureListesi = mutableListOf<Pair<String, Long>>()
        for ((paket, hamAraliklar) in paketAraliklari) {
            val birlesik = araliklariBirlestir(hamAraliklar)
            var paketSn = 0L
            for ((bas, bit) in birlesik) {
                val sureSn = (bit - bas) / 1000L
                if (sureSn > 0L) {
                    paketSn += sureSn
                }
            }
            if (paketSn > 0L) {
                paketSureListesi.add(Pair(paket, paketSn))
            }
        }

        val siraliPaketSureleri = LinkedHashMap<String, Long>()
        for ((paket, sureSn) in paketSureListesi.sortedWith(
            compareByDescending<Pair<String, Long>> { it.second }.thenBy { it.first }
        )) {
            siraliPaketSureleri[paket] = sureSn
        }

        return GunlukOdakOzeti(
            gunTarihi = pencere.gunTarihi,
            gunBaslangicMs = pencere.gunBaslangicMs,
            bitisMs = pencere.bitisMs,
            gunBaslangiciMetni = pencere.gunBaslangiciMetni,
            toplamSaniye = toplamSaniye,
            derinBlokSayisi = derinBlokSayisi,
            enUzunBlokSaniye = enUzunBlokSaniye,
            paketSureleriSaniye = siraliPaketSureleri
        )
    }

    private fun araliklariBirlestir(araliklar: List<Pair<Long, Long>>): List<Pair<Long, Long>> {
        if (araliklar.isEmpty()) return emptyList()
        val sirali = araliklar.sortedWith(
            compareBy<Pair<Long, Long>> { it.first }.thenBy { it.second }
        )
        val sonuc = mutableListOf<Pair<Long, Long>>()
        for (aralik in sirali) {
            val son = sonuc.lastOrNull()
            if (son != null && aralik.first <= son.second) {
                sonuc[sonuc.lastIndex] = Pair(son.first, maxOf(son.second, aralik.second))
            } else {
                sonuc.add(aralik)
            }
        }
        return sonuc
    }
}
