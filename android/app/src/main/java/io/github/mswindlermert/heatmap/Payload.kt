package io.github.mswindlermert.heatmap

import org.json.JSONArray
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.time.Instant
import java.util.Locale

/**
 * Supabase `public.cihaz_oturumlari` tablosu icin deterministik kimlik ve JSON ureticisi.
 *
 * Tasarim notu (CheckPaper deterministik satir kimligi ve sozlesme bekcisinden uyarlanmistir):
 * - Ayni oturum birden fazla kez esitlendiginde cift kayit olusmamasi icin `id`,
 *   `sha256("hm-v1|$cihazId|$paket|$baslangicMs")` ozetinden uretilir.
 * - Veritabani kisitlarina uymayan (YouTube, gecersiz paket, `<= 0` veya `> 6 saat` sure,
 *   gecersiz `cihaz_turu` veya UUID) hicbir satir JSON'a donusturulmez (`null` doner).
 */
data class BulutOturumSatiri(
    val userId: String,
    val id: String,
    val cihazId: String,
    val cihazAdi: String,
    val cihazTuru: String,
    val kategori: String,
    val uygulama: String,
    val baslangic: String,
    val bitis: String
)

object Payload {

    const val KATEGORI_DERS: String = "ders"
    const val VARSAYILAN_CIHAZ_ADI: String = "Android Cihaz"
    const val EN_UZUN_CIHAZ_ADI: Int = 60
    const val EN_UZUN_OTURUM_SN: Long = 6L * 3600L

    val GECERLI_CIHAZ_TURLERI: Set<String> = setOf("tablet", "telefon")

    private val UUID_DESENI: Regex =
        Regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

    private val HEX_64_DESENI: Regex = Regex("^[0-9a-f]{64}$")
    private val BOSLUK_KARAKTERLERI: Regex = Regex("\\s+")
    private val KONTROL_KARAKTERLERI: Regex = Regex("[\\u0000-\\u0008\\u000B\\u000C\\u000E-\\u001F\\u007F]+")
    private val HEX_KARAKTERLER: CharArray = "0123456789abcdef".toCharArray()

    /** Verilen metnin standart UUID biciminde olup olmadigini kontrol eder. */
    fun uuidGecerliMi(deger: String?): Boolean {
        val temiz = deger?.trim() ?: return false
        return UUID_DESENI.matches(temiz)
    }

    /**
     * `"hm-v1|$cihazId|$paket|$baslangicMs"` metninin 64 karakterlik kucuk harf SHA-256 hex ozeti.
     */
    fun oturumKimligi(cihazId: String, paket: String, baslangicMs: Long): String {
        val girdi = "hm-v1|${cihazId.trim()}|${paket.trim()}|$baslangicMs"
        val ozet = MessageDigest.getInstance("SHA-256")
            .digest(girdi.toByteArray(StandardCharsets.UTF_8))
        val karakterler = CharArray(ozet.size * 2)
        for (i in ozet.indices) {
            val bayt = ozet[i].toInt() and 0xFF
            karakterler[i * 2] = HEX_KARAKTERLER[bayt ushr 4]
            karakterler[i * 2 + 1] = HEX_KARAKTERLER[bayt and 0x0F]
        }
        return String(karakterler)
    }

    /**
     * Cihaz adindaki ASCII kontrol karakterlerini (`0x00..0x1F`, `0x7F`) siler, bosluklari
     * kirpar ve en fazla 60 karaktere sinirlar. Bos kalirsa `"Android Cihaz"` dondurur.
     */
    fun cihazAdiniTemizle(ham: String?): String {
        if (ham == null) return VARSAYILAN_CIHAZ_ADI
        val kontrolsuz = KONTROL_KARAKTERLERI.replace(ham, "")
        val duzenli = BOSLUK_KARAKTERLERI.replace(kontrolsuz, " ").trim()
        val kirpilmis = duzenli.take(EN_UZUN_CIHAZ_ADI).trim()
        return kirpilmis.ifEmpty { VARSAYILAN_CIHAZ_ADI }
    }

    /** Epoch milisaniyesini saniye hassasiyetinde UTC ISO-8601 (`2026-12-19T14:00:00Z`) yapar. */
    fun isoUtc(epochMs: Long): String {
        val epochSn = Math.floorDiv(epochMs, 1000L)
        return Instant.ofEpochSecond(epochSn).toString()
    }

    /**
     * Yerel ders oturumunu bulut tablosu sozlesmesine uygun satira cevirir.
     * Gizlilik veya sema kurallarina uymayan oturumlar icin `null` dondurur.
     */
    fun satirOlustur(
        userId: String,
        cihazId: String,
        cihazAdi: String?,
        cihazTuru: String,
        oturum: DersOturumu
    ): BulutOturumSatiri? {
        val temizUserId = userId.trim()
        val temizCihazId = cihazId.trim()
        if (!uuidGecerliMi(temizUserId) || !uuidGecerliMi(temizCihazId)) {
            return null
        }

        val temizTur = cihazTuru.trim().lowercase(Locale.ROOT)
        if (temizTur !in GECERLI_CIHAZ_TURLERI) {
            return null
        }

        val temizPaket = oturum.paket.trim()
        if (!DersUygulamalari.secilebilirMi(temizPaket)) {
            return null
        }

        if (oturum.baslangicMs < 0L || oturum.bitisMs <= oturum.baslangicMs) {
            return null
        }
        val sureMs = oturum.bitisMs - oturum.baslangicMs
        if (sureMs > OturumToplayici.EN_UZUN_OTURUM_MS) {
            return null
        }

        // PostgreSQL timestamptz karsilastirmasinda `bitis > baslangic` ve `<= 6 saat` garantisi:
        val baslangicSn = Math.floorDiv(oturum.baslangicMs, 1000L)
        val bitisSn = Math.floorDiv(oturum.bitisMs, 1000L)
        val sureSn = bitisSn - baslangicSn
        if (sureSn <= 0L || sureSn > EN_UZUN_OTURUM_SN) {
            return null
        }

        val kimlik = oturumKimligi(temizCihazId, temizPaket, oturum.baslangicMs)
        if (!HEX_64_DESENI.matches(kimlik)) {
            return null
        }

        return BulutOturumSatiri(
            userId = temizUserId,
            id = kimlik,
            cihazId = temizCihazId,
            cihazAdi = cihazAdiniTemizle(cihazAdi),
            cihazTuru = temizTur,
            kategori = KATEGORI_DERS,
            uygulama = temizPaket,
            baslangic = isoUtc(oturum.baslangicMs),
            bitis = isoUtc(oturum.bitisMs)
        )
    }

    /** Tek bir satiri `public.cihaz_oturumlari` sutun adlariyla `JSONObject`'e donusturur. */
    fun satirJson(satir: BulutOturumSatiri): JSONObject {
        return JSONObject()
            .put("user_id", satir.userId)
            .put("id", satir.id)
            .put("cihaz_id", satir.cihazId)
            .put("cihaz_adi", satir.cihazAdi)
            .put("cihaz_turu", satir.cihazTuru)
            .put("kategori", satir.kategori)
            .put("uygulama", satir.uygulama)
            .put("baslangic", satir.baslangic)
            .put("bitis", satir.bitis)
    }

    /** Satir listesini PostgREST toplu upsert govdesi icin JSON dizisi metnine cevirir. */
    fun jsonDizisiOlustur(satirlar: List<BulutOturumSatiri>): String {
        val dizi = JSONArray()
        for (satir in satirlar) {
            dizi.put(satirJson(satir))
        }
        return dizi.toString()
    }
}
