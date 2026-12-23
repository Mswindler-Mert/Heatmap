package io.github.mswindlermert.heatmap

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Esitleme denemesinin sonuc turu (yerel gunluk ekrani icin). */
enum class GunlukTuru(val kod: String, val etiket: String) {
    BASARILI("ok", "Başarılı"),
    HATA("hata", "Hata"),
    ATLANDI("atlandi", "Atlandı");

    companion object {
        fun koddan(kod: String?): GunlukTuru? = values().firstOrNull { it.kod == kod }
    }
}

/**
 * Tek bir esitleme denemesinin yerel kaydi. Yalnizca cihazda tutulur, buluta gonderilmez.
 * `mesaj` jeton/sifre icermez (kayit sirasinda `Esitleyici.hataMesajiniTemizle` uygulanir).
 */
data class GunlukKaydi(
    val zamanMs: Long,
    val tur: GunlukTuru,
    val mesaj: String,
    val gonderilen: Int = 0,
    val bekleyen: Int = 0
)

/**
 * "Son esitleme gunlugu" icin saf JVM halka tampon (en cok [AZAMI_KAYIT] kayit, en yeni basta).
 * JSON olarak `AyarDeposu`nda saklanir; bozuk veri sessizce bos listeye doner.
 */
object EsitlemeGunlugu {

    const val AZAMI_KAYIT: Int = 30
    const val AZAMI_MESAJ_UZUNLUGU: Int = 160

    /** Yeni kaydi basa ekler, sirayi zamana gore (yeni -> eski) tutar ve kapasiteyi sinirlar. */
    fun ekle(mevcut: List<GunlukKaydi>, yeni: GunlukKaydi): List<GunlukKaydi> {
        val temiz = yeni.copy(
            mesaj = mesajiTemizle(yeni.mesaj),
            gonderilen = yeni.gonderilen.coerceAtLeast(0),
            bekleyen = yeni.bekleyen.coerceAtLeast(0)
        )
        return (listOf(temiz) + mevcut)
            .sortedByDescending { it.zamanMs }
            .take(AZAMI_KAYIT)
    }

    fun oku(hamJson: String?): List<GunlukKaydi> {
        val metin = hamJson?.trim().orEmpty()
        if (metin.isEmpty()) return emptyList()
        val dizi = try {
            JSONArray(metin)
        } catch (_: Exception) {
            return emptyList()
        }
        val sonuc = mutableListOf<GunlukKaydi>()
        for (i in 0 until dizi.length()) {
            val nesne = dizi.optJSONObject(i) ?: continue
            val tur = GunlukTuru.koddan(nesne.optString("tur", "")) ?: continue
            val zaman = nesne.optLong("zaman", -1L)
            if (zaman < 0L) continue
            sonuc.add(
                GunlukKaydi(
                    zamanMs = zaman,
                    tur = tur,
                    mesaj = mesajiTemizle(nesne.optString("mesaj", "")),
                    gonderilen = nesne.optInt("gonderilen", 0).coerceAtLeast(0),
                    bekleyen = nesne.optInt("bekleyen", 0).coerceAtLeast(0)
                )
            )
        }
        return sonuc.sortedByDescending { it.zamanMs }.take(AZAMI_KAYIT)
    }

    /** Bos listede bos metin (`""`) dondurur. */
    fun yaz(kayitlar: List<GunlukKaydi>): String {
        if (kayitlar.isEmpty()) return ""
        val dizi = JSONArray()
        for (kayit in kayitlar.take(AZAMI_KAYIT)) {
            dizi.put(
                JSONObject()
                    .put("zaman", kayit.zamanMs)
                    .put("tur", kayit.tur.kod)
                    .put("mesaj", mesajiTemizle(kayit.mesaj))
                    .put("gonderilen", kayit.gonderilen)
                    .put("bekleyen", kayit.bekleyen)
            )
        }
        return dizi.toString()
    }

    /** Tek satirlik, kullaniciya gosterilecek ozet: `19.12.2026 14:00 · Başarılı · 3 oturum`. */
    fun satirMetni(kayit: GunlukKaydi, saatDilimi: ZoneId = ZoneId.systemDefault()): String {
        val zaman = Instant.ofEpochMilli(kayit.zamanMs)
            .atZone(saatDilimi)
            .format(ZAMAN_BICIMI)
        val parcalar = mutableListOf(zaman, kayit.tur.etiket)
        if (kayit.tur == GunlukTuru.BASARILI) {
            parcalar.add("${kayit.gonderilen} oturum")
        }
        if (kayit.mesaj.isNotEmpty()) {
            parcalar.add(kayit.mesaj)
        }
        if (kayit.bekleyen > 0) {
            parcalar.add("${kayit.bekleyen} bekliyor")
        }
        return parcalar.joinToString(" · ")
    }

    /** Satir sonlarini ve kontrol karakterlerini atar, uzun metni kirpar. */
    fun mesajiTemizle(ham: String?): String {
        val kontrolsuz = ham.orEmpty().replace(KONTROL_DESENI, " ").replace(BOSLUK_DESENI, " ").trim()
        return if (kontrolsuz.length > AZAMI_MESAJ_UZUNLUGU) {
            kontrolsuz.take(AZAMI_MESAJ_UZUNLUGU - 1).trimEnd() + "…"
        } else {
            kontrolsuz
        }
    }

    private val ZAMAN_BICIMI: DateTimeFormatter =
        DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm", Locale.forLanguageTag("tr-TR"))
    private val KONTROL_DESENI: Regex = Regex("[\\p{Cntrl}]")
    private val BOSLUK_DESENI: Regex = Regex("\\s{2,}")
}
